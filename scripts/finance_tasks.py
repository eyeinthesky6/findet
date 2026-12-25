#!/usr/bin/env python3
"""Prepare owner decisions, manage reminders and authorize one scoped host action at a time."""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import sqlite3
import sys
import time
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

if sys.flags.isolated:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from analysis_capacity import capacity
from case_manager import (
    CaseError, _append_jsonl, _check_non_accusatory, _ensure_case_exists, _load_tasks_doc, _read_jsonl, _verify_evidence_integrity,
    atomic_write_json, dir_lock, project_tasks, read_json, task_continuation, task_handoffs, task_time, task_timing, unmet_task_dependencies, utc_now,
)
from finance_department import ROLES
from finance_decisions import FinanceDecisions
from finance_handoff import brief_status, message_intact, reminder_policy, reminder_proposal, reminder_status, review_inputs
from finance_operations import _local, _user_approval
from finmath import FinDataError, atomic_write_text, configured_workspace, sha256_file
from security_guard import validate_safe_input_file
from state_store import stable_hash
from workspace_memory import record_case


def agenda(tasks: list[dict[str, Any]], now: datetime) -> list[dict[str, Any]]:
    waiting = unmet_task_dependencies(tasks)
    rows = []
    for task in tasks:
        if task["status"] == "done":
            continue
        row = {key: task[key] for key in ("id", "title", "status", "blocker", "owner", "due_at", "linked_ids", "handling") if task.get(key)}
        row["waiting_for"] = waiting[task["id"]]
        timing = task_timing(task, now)
        row["due"] = timing == "due"
        row["can_prepare"] = not row["waiting_for"] and task["status"] in {"pending", "in_progress"}
        row["ready"] = row["can_prepare"] and timing != "not_due"
        rows.append(row)
    return sorted(rows, key=lambda r: (task_time(r["due_at"]).timestamp() if r.get("due_at") else float("inf"),
                                       not r["ready"]))


_LOCAL_TOOLS = {
    "duckdb": ("duckdb", "scale"), "rapidfuzz": ("rapidfuzz", "scale"),
    "xlrd": ("xlrd", "optional"), "pdfplumber": ("pdfplumber", "optional"),
    "python-calamine": ("python_calamine", "optional"),
}


def _local_setup(case: Path, tool: str) -> dict[str, Any]:
    """Plan only the selected optional package. The authorized host owns execution."""
    root = configured_workspace()
    if root is None or tool not in _LOCAL_TOOLS:
        raise CaseError("Choose a supported local tool in the authorized workspace.")
    module, group = _LOCAL_TOOLS[tool]
    if importlib.util.find_spec(module) is not None:
        raise CaseError("This package is already available. Check it locally before proposing another installation.")
    destination = _local(case / ".findet-tools" / tool, case)
    if destination.exists():
        raise CaseError("The local tool directory already exists. Check that environment before installing.")
    plan = capacity([], str(case))
    if plan["status"] == "hold" or plan["available_memory_mib"] is None or plan["free_disk_mib"] < 1024:
        raise CaseError("Insufficient confirmed room for setup. Use a smaller export or an approved alternate machine.")
    requirements = Path(__file__).resolve().parents[1] / f"requirements-{group}.txt"
    spec = next((line for line in requirements.read_text(encoding="utf-8").splitlines()
                 if re.fullmatch(re.escape(tool) + r">=[0-9]+(?:\.[0-9]+)+", line)), None)
    if not spec:
        raise CaseError("The selected package has no approved requirement in this installation.")
    python = destination / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    return {"package": spec, "environment": str(destination),
            "steps": [[sys.executable, "-I", "-m", "venv", str(destination)],
                      [str(python), "-I", "-m", "pip", "--isolated", "install", "--only-binary=:all:", spec],
                      [str(python), "-I", "-B", str(Path(__file__).with_name("extract_optional.py").resolve()), "check"]]}


def _message(kind: str, body: Any) -> dict[str, str]:
    fields = {"account", "to", "subject", "body"} if kind == "email" else {"account", "calendar", "title", "start", "end"}
    if kind == "compute":
        fields = {"provider", "account", "region", "machine", "image", "purpose", "currency", "cost_ceiling",
                  "stop_at", "cleanup", "data_scope"}
    if kind == "local-tool":
        fields = {"tool"}
    if not isinstance(body, dict) or set(body) != fields or any(
        not isinstance(v, str) or not v.strip() or len(v) > 8000 or "\x00" in v
        or (k != "body" and (v != v.strip() or not v.isprintable())) for k, v in body.items()
    ):
        raise CaseError("Supply only these non-empty fields for the action: " + ", ".join(sorted(fields)))
    if kind == "email":
        if not re.fullmatch(r"[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}", body["to"]):
            raise CaseError("Use one explicit email address without a display name or additional recipients.")
    elif kind == "local-tool":
        if body["tool"] not in _LOCAL_TOOLS:
            raise CaseError("Pick one of the supported lightweight packages.")
    elif kind == "compute":
        if body["data_scope"] != "synthetic_only":
            raise CaseError("Provisioning allows a synthetic test only. Obtain separate authority to transfer company data.")
        if not re.fullmatch(r"[A-Z]{3}", body["currency"]) or not re.fullmatch(r"[0-9]{1,10}(?:\.[0-9]{1,3})?", body["cost_ceiling"]):
            raise CaseError("Specify a currency code and an exact maximum total cost including storage and traffic.")
        if Decimal(body["cost_ceiling"]) <= 0 or task_time(body["stop_at"]) <= datetime.now(timezone.utc):
            raise CaseError("A new paid instance requires a positive spending limit and a future stop time.")
        if body["cleanup"] not in {"delete_instance_and_temporary_storage", "stop_and_review_storage"}:
            raise CaseError("Specify the approved cleanup operation.")
    elif task_time(body["start"]) >= task_time(body["end"]):
        raise CaseError("The calendar event must finish after it starts.")
    return body


def _review_inputs(manifest: dict[str, Any], task_id: str, ids: list[str]) -> str:
    """A task draft must still have all its named sources before preparation or claim."""
    if set(ids) - {row["evidence_id"] for row in manifest.get("evidence", [])}:
        raise CaseError("A source behind this draft is missing. Review the evidence before acting.")
    return review_inputs(manifest, task_id, ids)


def _check_brief(case: Path, manifest: dict[str, Any], task_id: str, link: dict[str, Any]) -> None:
    target = _local(case / link["path"], case / "working")
    if not target.is_file() or sha256_file(target) != link["sha256"] or not message_intact(case, link):
        raise CaseError("The recommendation changed or is missing. Review the current brief before acting.")
    ids = link["evidence_ids"]
    if link.get("review_inputs") != _review_inputs(manifest, task_id, ids):
        raise CaseError("The evidence available to this task changed. Review new records and refresh the brief.")
    sources = [row for row in manifest.get("evidence", []) if row["evidence_id"] in ids]
    if len(sources) != len(set(ids)) or any(
            row["integrity"] != "ok" for row in _verify_evidence_integrity({"evidence": sources})):
        raise CaseError("A source behind the recommendation changed or is missing. Refresh the evidence and brief.")


def _decision_binding(register: FinanceDecisions, decision_id: str) -> dict[str, str]:
    item = next((r for r in register.snapshot(live=True) if r["decision_id"] == decision_id), None)
    if (not item or item["status"] != "accepted" or item.get("compare_with")
            or item["outcome_review"]["period"] > register.scope["period"]):
        raise CaseError("Confirm the current owner decision and resolve competing options before acting.")
    for citation in item["citations"]:
        if citation.get("source_file") and citation.get("sha256"):
            path = Path(citation["source_file"])
            if not path.is_file() or sha256_file(path) != citation["sha256"]:
                raise CaseError("A decision source changed. Recheck the recommendation and approval.")
    return {"decision_id": decision_id, "decision_version": stable_hash(item)}


def _proposal(case: Path, manifest: dict[str, Any], tasks: list[dict[str, Any]], kind: str,
              task_id: str = "", draft: Path | None = None, *, brief: dict[str, Any] | None = None,
              decision: dict[str, str] | None = None) -> dict[str, Any]:
    scope = {"case": str(case), "case_id": manifest["case_id"], "company_id": manifest.get("company_id"),
             "review_scope": manifest.get("case_meta", {}).get("review_scope")}
    if kind == "reminders":
        if decision:
            raise CaseError("A reminder policy cannot authorize a finance decision.")
        return reminder_proposal(case, manifest)
    if kind not in {"email", "calendar", "compute", "local-tool"}:
        raise CaseError("Unknown action.")
    task = next((row for row in tasks if row["id"] == task_id), None)
    if not task or task["status"] not in {"pending", "in_progress"} or unmet_task_dependencies(tasks)[task_id]:
        raise CaseError("Use an open, ready task after completing its prerequisites.")
    if draft is None:
        raise CaseError("Provide the private draft in the case working folder.")
    path = validate_safe_input_file(_local(draft.absolute(), case / "working"), max_bytes=32768,
                                    allow_nul=False, error_cls=FinDataError)
    payload = _message(kind, read_json(path))
    if brief:
        _check_brief(case, manifest, task_id, brief)
        if "decision" in brief and brief["decision"] != decision:
            raise CaseError("The decision linked to this brief changed. Review the owner's instructions before acting.")
        scope["brief_version"] = stable_hash(brief)
    if decision:
        scope.update(decision)
    return {**scope, "operation": kind, "task_id": task_id, "task_version": stable_hash(task),
            "draft": path.relative_to(case).as_posix(), "payload_sha256": stable_hash(payload),
            **({"setup": _local_setup(case, payload["tool"])} if kind == "local-tool" else {})}


def _reminder_spec(case: Path, root: Path, approval: str, proposal: dict[str, Any]) -> dict[str, Any]:
    argv = [sys.executable, "-B", str(Path(__file__).resolve()), "--workspace", str(root),
            "tick", "--binding", stable_hash([approval, proposal]), "--case-dir", str(case)]
    return {"status": "enabled", "interval_seconds": 60, "overlap": "skip",
            "argv": argv, "signal_argv": [*argv, "--signal-only"]}


def _claim(case: Path, manifest: dict[str, Any], doc: dict[str, Any], state: dict[str, Any],
           approval: str, root: Path, register: FinanceDecisions | None) -> dict[str, Any]:
    entry = _user_approval(case, approval)
    approved = json.loads(entry["text"])
    if not isinstance(approved, dict):
        raise CaseError("Record the exact proposed action after approval.")
    kind = approved.get("operation", "")
    draft = case / approved["draft"] if "draft" in approved else None
    task_id = approved.get("task_id", "")
    decision_id = approved.get("decision_id")
    if decision_id and not register:
        raise CaseError("Reopen this approval in the original company case.")
    proposal = _proposal(case, manifest, doc["tasks"], kind, task_id, draft,
                         brief=doc.get("briefs", {}).get(task_id),
                         decision=_decision_binding(register, decision_id) if register and decision_id else None)
    if stable_hash(approved) != stable_hash(proposal):
        raise CaseError("The case, task or action changed. Review the current proposal and obtain fresh approval.")
    if approval in state["consumed"]:
        raise CaseError("This approval was already used. Check the agenda before taking any further action.")
    if kind == "reminders":
        if state.get("enabled"):
            raise CaseError("Reminders are already enabled.")
        if approval in state.get("revoked", []):
            raise CaseError("Record a new approval after pausing reminders.")
        state["enabled"] = approval
        state.pop("last_timer", None)
        result = _reminder_spec(case, root, approval, proposal)
    else:
        if approval in state.get("invalidated", {}).get(proposal["task_id"], []):
            raise CaseError("A prior attempt failed. Review the evidence and obtain a fresh approval before retrying.")
        for action in state["actions"].values():
            if action["task_id"] == proposal["task_id"] and action["status"] != "not_executed":
                raise CaseError("A handoff already exists for this task. Check its provider receipt before proceeding.")
        payload = _message(kind, read_json(_local(case / proposal["draft"], case / "working")))
        if stable_hash(payload) != proposal["payload_sha256"]:
            raise CaseError("The draft changed during approval. Review it again.")
        state["actions"][approval] = {"task_id": proposal["task_id"], "operation": kind, "status": "unconfirmed",
                                      "claimed_at": utc_now(), "digest": stable_hash(proposal)}
        if kind in {"email", "calendar"}:
            state["actions"][approval]["target_digest"] = stable_hash(
                [payload["account"], payload["to" if kind == "email" else "calendar"]])
        result = {"status": "claimed", "approval_ref": approval, "operation": kind, "payload": payload,
                  "payload_sha256": proposal["payload_sha256"],
                  "next_step": "Use the authorized host tool once. Record its receipt or leave the outcome unconfirmed."}
        if kind == "compute":
            result["next_step"] = ("Verify account, live quote, spending limit and automatic stop before provisioning. "
                                   "Test synthetic input only. Record instance and cleanup receipts separately.")
        if kind == "local-tool":
            result.update(setup=proposal["setup"], next_step="Run the approved steps in order. Check the selected tool "
                          "on synthetic data before using it with authorized records.")
    state["consumed"].append(approval)
    return result


def _match_receipt(case: Path, state: dict[str, Any], action: dict[str, Any], args: argparse.Namespace) -> str:
    """Validate a host's provider record against the original claim without replaying an external action."""
    if args.outcome != "confirmed" or action["operation"] not in {"email", "calendar"}:
        raise CaseError("Use a provider record only to reconcile a completed email or calendar operation.")
    path = validate_safe_input_file(_local(args.receipt_file.absolute(), case / "working"), max_bytes=32768,
                                    allow_nul=False, error_cls=FinDataError)
    record = read_json(path)
    fields = {"operation", "account", "destination", "provider_id", "payload_sha256"}
    if (not isinstance(record, dict) or set(record) != fields
            or any(not isinstance(v, str) or not v.strip() or not v.isprintable()
                   or v.strip() != v or len(v) > 512 for v in record.values())):
        raise CaseError("Supply the provider ID, operation, account, destination and payload hash.")
    approved = json.loads(_user_approval(case, args.approval_ref)["text"])
    if (stable_hash(approved) != action["digest"] or record["operation"] != action["operation"]
            or approved["payload_sha256"] != record["payload_sha256"]
            or stable_hash([record["account"], record["destination"]]) != action.get("target_digest")):
        raise CaseError("The provider record does not match the original approved action. Check the destination.")
    key = stable_hash([record["operation"], record["account"], record["provider_id"]])
    if any(item.get("provider_key") == key for item in state["actions"].values()):
        raise CaseError("This provider record already belongs to another action in the case.")
    action.update(provider_key=key, receipt_digest=stable_hash(record))
    provider_id: str = record["provider_id"]
    return provider_id


def _tick(case: Path, manifest: dict[str, Any], tasks: list[dict[str, Any]], state: dict[str, Any],
          items: list[dict[str, Any]]) -> dict[str, Any]:
    if not state.get("enabled"):
        return {"status": "paused", "alerts": []}
    saved = json.loads(_user_approval(case, state["enabled"])["text"])
    if saved != _proposal(case, manifest, tasks, "reminders"):
        raise CaseError("The reminder scope has changed. Pause this schedule and review it again.")
    alerts = []
    for item in items:
        if item["due"]:
            key = stable_hash([item["id"], item["due_at"], item["ready"]])
            if key not in state["alerts"]:
                state["alerts"][key] = {"task_id": item["id"], "due_at": item["due_at"],
                                        "ready": item["ready"], "raised_at": utc_now()}
                alerts.append("A FinDet task is due." if item["ready"] else "A due FinDet task is waiting for input.")
    return {"status": "checked", "alerts": alerts}


def _brief(case: Path, manifest: dict[str, Any], doc: dict[str, Any], args: argparse.Namespace,
           decision: dict[str, str] | None = None) -> dict[str, Any]:
    """Keep the model's proposed action and conversation with the source task, without sending it."""
    task = next((item for item in doc["tasks"] if item["id"] == args.task_id), None)
    if not task or task["status"] == "done" or not task.get("owner"):
        raise CaseError("Choose an open task and record the responsible person or role first.")
    linked = doc.get("briefs", {}).get(args.task_id, {}).get("decision")
    if linked and (not decision or decision["decision_id"] != linked["decision_id"]):
        raise CaseError("Keep the original decision linked to this task. For another decision, use its own task.")
    path = validate_safe_input_file(_local(args.payload_file.absolute(), case / "working"),
                                    max_bytes=32768, allow_nul=False, error_cls=FinDataError)
    body = read_json(path)
    fields = ("observation", "recommendation", "alternative", "audience", "draft", "follow_up")
    if not isinstance(body, dict) or set(body) - {"subject"} != {*fields, "evidence_ids"}:
        raise CaseError("Provide observation, recommendation, alternative, audience, draft, follow_up and evidence_ids.")
    business = str((manifest.get("case_meta") or {}).get("business") or "")
    if "subject" in body:
        subject = body["subject"]
        if not isinstance(subject, str) or not subject.strip() or len(subject) > 160 or any(
            ord(c) < 32 or c in "\u2028\u2029" for c in subject
        ):
            raise CaseError("Use a short single-line email subject.")
        _check_non_accusatory(subject, "subject", business)
    for field in fields:
        value = body[field]
        if not isinstance(value, str) or not value.strip() or len(value) > 6000:
            raise CaseError(f"Provide a short, specific {field} for the handoff.")
        _check_non_accusatory(value, field, business)
    records = {r["evidence_id"]: r for r in manifest.get("evidence", [])}
    ids = body["evidence_ids"]
    if not isinstance(ids, list) or not ids or any(not isinstance(k, str) or k not in records for k in ids):
        raise CaseError("Link the draft to original evidence registered in this case.")
    selected = [records[k] for k in dict.fromkeys(ids)]
    if any(r["integrity"] != "ok" for r in _verify_evidence_integrity({"evidence": selected})):
        raise CaseError("The supporting records have changed. Refresh the evidence and reconsider the draft.")
    identity = [args.role, task["id"], task["title"], task["owner"], task.get("due_at"), body,
                [r["sha256"] for r in selected]]
    if decision:
        identity.append(decision)
    version = stable_hash(identity)[:24]
    target = _local(case / "working" / f"decision-{version}.txt", case)
    markdown = _local(target.with_suffix(".md"), case)
    role = ROLES[args.role]

    def render(title_prefix: str = "", heading: str = "") -> str:
        lines = [f"{title_prefix}{task['title']}", "", f"Internal draft for review · {role.title}", "",
                 *([f"Owner decision · {decision['decision_id']}", ""] if decision else []),
                 *([role.review_limit, ""] if role.review_limit else []),
                 heading + "Recommended next step", "", body["recommendation"], "", body["observation"], "",
                 heading + "Alternative and trade-off", "", body["alternative"], "",
                 f"{heading}Suggested wording for {body['audience']}", "",
                 *([f"Subject: {body['subject']}", ""] if "subject" in body else []), body["draft"], "",
                 heading + "Check the outcome", "", f"Owner · {task['owner']}"]
        if task.get("due_at"):
            lines.append(f"\nCheck by {task['due_at']}")
        lines.extend(["", body["follow_up"], "", heading + "Sources", ""])
        lines.extend(f"- {r['evidence_id']} · {r['filename']}" for r in selected)
        return "\n".join(lines) + "\n"

    message = _local(target.with_name(f"message-{version}.txt"), case)
    wording = (f"Subject: {body['subject']}\n\n" if "subject" in body else "") + body["draft"] + "\n"
    outputs = {target: render(), markdown: render("# ", "## "), message: wording}
    for output, content in outputs.items():
        if output.exists() and output.read_text(encoding="utf-8") != content:
            raise CaseError("A saved draft changed. Preserve the edit and prepare a new version.")
    for output, content in outputs.items():
        if not output.exists():
            atomic_write_text(output, content)
    digest = sha256_file(target)
    journal = _read_jsonl(_local(case / "investigation-log.jsonl", case))
    entry = next((row for row in journal if row.get("brief_version") == version
                  and (row.get("outputs") or {}).get("out_file") == str(target)), None)
    if entry is None:
        entry = _append_jsonl(case / "investigation-log.jsonl", {
            "action": "prepare_brief", "tool": "finance_tasks.py", "task_id": args.task_id,
            "brief_version": version, "evidence_ids": ids, "status": "draft",
            "message_file": message.relative_to(case).as_posix(), "message_sha256": sha256_file(message),
            "summary": "Prepared a private recommendation and conversation for review.",
            "outputs": {"out_file": str(target), "out_sha256": digest},
        })
    link = {"path": target.relative_to(case).as_posix(), "sha256": digest, "evidence_ids": ids, "role": args.role,
            "message_path": message.relative_to(case).as_posix(), "message_sha256": sha256_file(message),
            "review_inputs": _review_inputs(manifest, args.task_id, ids)}
    if decision:
        link["decision"] = decision
    if doc.setdefault("briefs", {}).get(args.task_id) != link:
        doc["briefs"][args.task_id] = link
        atomic_write_json(_local(case / "tasks.json", case), doc)
    return {"status": "draft", "file": str(target), "task_id": args.task_id, "role": args.role, "_entry": entry,
            "markdown": str(markdown), "message_file": str(message),
            "next_step": "Review this draft against the evidence. No message was sent and the task remains open."}


def run(args: argparse.Namespace, root: Path) -> dict[str, Any]:
    case = _local(args.case_dir.absolute(), root)
    if not case.is_dir():
        raise CaseError("Open an initialized case in this workspace.")
    _ensure_case_exists(case)
    if args.command == "brief":
        register = FinanceDecisions(case, read_only=True) if args.decision_id else None
        with dir_lock(case):
            manifest, doc = _case_state(case)
            draft = _brief(case, manifest, doc, args,
                           _decision_binding(register, args.decision_id) if register else None)
            draft["continuation"] = task_continuation(doc, manifest)
        draft["workspace_memory"] = record_case(case, manifest, [draft.pop("_entry")])
        project_tasks(case)
        return draft
    result = _workflow(case, root, args)
    if args.command in {"claim", "resolve"}:
        project_tasks(case)
    return result


def _case_state(case: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    manifest = read_json(_local(case / "evidence-manifest.json", case))
    _local(case / "tasks.json", case)
    doc = _load_tasks_doc(case, manifest["case_id"])
    if doc["case_id"] != manifest["case_id"]:
        raise CaseError("The taskboard belongs to another case.")
    return manifest, doc


def _workflow(case: Path, root: Path, args: argparse.Namespace) -> dict[str, Any]:
    decision_id = getattr(args, "decision_id", None)
    if args.command == "prepare" and args.task_id and not decision_id:
        # Recheck the binding under the case lock in _proposal before using it.
        board = read_json(_local(case / "tasks.json", case))
        decision_id = board.get("briefs", {}).get(args.task_id, {}).get("decision", {}).get("decision_id")
    if args.command == "claim":
        approved = json.loads(_user_approval(case, args.approval_ref)["text"])
        if isinstance(approved, dict):
            decision_id = approved.get("decision_id")
    # Resolve the shared database before entering the narrower case write boundary.
    register = FinanceDecisions(case, read_only=True) if decision_id else None
    linked_versions: dict[str, str] = {}
    if args.command == "agenda":
        saved = read_json(_local(case / "tasks.json", case))
        if any(link.get("decision") for link in saved.get("briefs", {}).values()):
            try:
                current = FinanceDecisions(case, read_only=True).snapshot(live=True)
                linked_versions = {entry["decision_id"]: stable_hash(entry) for entry in current
                                   if entry["status"] == "accepted" and not entry.get("compare_with")}
            except (CaseError, FinDataError, OSError, ValueError, sqlite3.Error):
                # No linked draft can be used until the company register is available again.
                linked_versions = {}
    with dir_lock(case):
        manifest, doc = _case_state(case)
        board = _local(case / "tasks.json", case)
        tasks = doc["tasks"]
        now = datetime.now(timezone.utc)
        items = agenda(tasks, now)
        state = doc.setdefault("workflow", {"actions": {}, "alerts": {}, "consumed": []})
        provider_states = task_handoffs(doc)
        for item in items:
            if item["id"] in provider_states:
                item["handoff_status"] = provider_states[item["id"]]
                item["can_prepare"] = False
                item["ready"] = False
        if args.command == "schedule-spec":
            approval = state.get("enabled")
            if not approval:
                raise CaseError("Enable reminders for this case first.")
            proposal = _proposal(case, manifest, tasks, "reminders")
            if json.loads(_user_approval(case, approval)["text"]) != proposal:
                raise CaseError("The reminder scope has changed. Review it again.")
            return _reminder_spec(case, root, approval, proposal)
        if args.command == "agenda":
            policy = reminder_policy(case, manifest, state, _read_jsonl(_local(case / "user-inputs.jsonl", case)))
            review_steps = {step["id"]: step["step"] for step in task_continuation(doc, manifest, limit=len(tasks))["next"]
                            if step["step"] in {"review_new_evidence", "review_exceptions"}}
            for item in items:
                item["reminder"] = reminder_status(item, now, policy, state, item["ready"])
                if item["id"] in review_steps and item["id"] not in provider_states:
                    item["review_step"] = review_steps[item["id"]]
                    item["handling"] = "agent"
                if link := doc.get("briefs", {}).get(item["id"]):
                    target = _local(case / link["path"], case / "working")
                    status = brief_status(case, manifest, item["id"], link, linked_versions)
                    if status != "draft_recheck_sources":
                        item["can_prepare"] = False
                        item["ready"] = False
                    item["proposal"] = {"role": link["role"], "evidence_ids": link["evidence_ids"],
                                        **({"decision_id": link["decision"]["decision_id"]} if "decision" in link else {}),
                                        "file": str(target) if status == "draft_recheck_sources" else None,
                                        **({"message_file": str(case / link["message_path"])}
                                           if status == "draft_recheck_sources" and "message_path" in link else {}),
                                        "status": status}
            proposals = {row["id"]: row["proposal"]["status"] for row in items if "proposal" in row}
            start, limit = getattr(args, "offset", 0), getattr(args, "limit", None)
            if start < 0 or (limit is not None and limit < 1):
                raise CaseError("Use a positive limit and nonnegative offset.")
            end = start + limit if limit else len(items)
            visible = items[start:end]
            actions = state["actions"]
            if limit or start:
                page = {item["id"] for item in visible}
                actions = {k: v for k, v in actions.items() if v.get("task_id") in page}
            return {"items": visible, "total": len(items), "next_offset": end if end < len(items) else None,
                    "reminders_enabled": policy["status"] == "local_enabled", "notifications": policy, "handoffs": actions,
                    "continuation": task_continuation(doc, manifest, proposals=proposals),
                    "last_timer": state.get("last_timer"),
                    "recent_alerts": list(state["alerts"].values())[-5:]}
        if args.command == "prepare":
            if args.kind == "reminders" and (args.task_id or args.payload_file):
                raise CaseError("Local reminders cover all timed tasks in this case. Omit the task and payload.")
            return _proposal(case, manifest, tasks, args.kind, args.task_id, args.payload_file,
                             brief=doc.get("briefs", {}).get(args.task_id),
                             decision=_decision_binding(register, decision_id) if register and decision_id else None)
        result: dict[str, Any]
        if args.command == "claim":
            result = _claim(case, manifest, doc, state, args.approval_ref, root, register)
        elif args.command == "resolve":
            action = state["actions"].get(args.approval_ref)
            if not action or action["status"] != "unconfirmed" or not (args.receipt_file or args.receipt.strip()):
                raise CaseError("Identify one outstanding handoff and supply the provider receipt or failure evidence.")
            receipt = _match_receipt(case, state, action, args) if args.receipt_file else args.receipt.strip()
            basis = "matched_host_record" if args.receipt_file else "host_reported"
            action.update(status=args.outcome, receipt=receipt, resolved_at=utc_now(), receipt_basis=basis)
            if args.outcome == "not_executed":
                state.setdefault("invalidated", {})[action["task_id"]] = [
                    r["id"] for r in _read_jsonl(_local(case / "user-inputs.jsonl", case)) if r.get("kind") == "approval"
                ]
            result = {"status": args.outcome, "task_id": action["task_id"], "receipt_basis": basis}
        elif args.command == "pause":
            state.pop("enabled", None)
            state["revoked"] = [r["id"] for r in _read_jsonl(_local(case / "user-inputs.jsonl", case))
                                if r.get("kind") == "approval"]
            result = {"status": "paused"}
        else:
            binding = getattr(args, "binding", None)
            if binding is not None:
                if not state.get("enabled"):
                    return {"status": "paused", "alerts": []}
                if binding != stable_hash([state["enabled"], _proposal(case, manifest, tasks, "reminders")]):
                    raise CaseError("This reminder command was superseded. Use the latest approved command.")
                state["last_timer"] = utc_now()
            result = _tick(case, manifest, tasks, state, items)
            if not result["alerts"] and not binding:
                return result
        if args.command == "resolve":
            result["continuation"] = task_continuation(doc, manifest)
        atomic_write_json(board, doc)
        return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path)
    sub = parser.add_subparsers(dest="command", required=True)
    for key in ("agenda", "brief", "prepare", "claim", "resolve", "tick", "watch", "pause", "schedule-spec"):
        cmd = sub.add_parser(key)
        cmd.add_argument("--case-dir", type=Path, required=True)
        if key == "agenda":
            cmd.add_argument("--limit", type=int)
            cmd.add_argument("--offset", type=int, default=0)
        if key == "tick":
            cmd.add_argument("--binding")
            cmd.add_argument("--signal-only", action="store_true")
        if key == "brief":
            cmd.add_argument("--decision-id", help="Keep this task and its subsequent actions tied to an accepted decision.")
            cmd.add_argument("--role", choices=tuple(ROLES), required=True)
            cmd.add_argument("--task-id", required=True)
            cmd.add_argument("--payload-file", type=Path, required=True)
        if key == "prepare":
            cmd.add_argument("--decision-id", help="Bind this operation to an accepted decision in the case scope.")
            cmd.add_argument("--kind", choices=("email", "calendar", "reminders", "compute", "local-tool"), required=True)
            cmd.add_argument("--task-id", default="")
            cmd.add_argument("--payload-file", type=Path)
        if key in {"claim", "resolve"}:
            cmd.add_argument("--approval-ref", required=True)
        if key == "resolve":
            cmd.add_argument("--outcome", choices=("confirmed", "not_executed"), required=True)
            proof = cmd.add_mutually_exclusive_group(required=True)
            proof.add_argument("--receipt", default="")
            proof.add_argument("--receipt-file", type=Path)
    args = parser.parse_args()
    try:
        root = configured_workspace()
        if args.workspace is not None:
            if not args.workspace.is_absolute() or (root is not None and args.workspace.resolve() != root):
                raise CaseError("Use the same absolute authorized workspace for this task.")
            root = args.workspace.resolve()
            os.environ["FINDET_WORKSPACE"] = str(root)
        if root is None:
            raise CaseError("Set FINDET_WORKSPACE to the authorized private workspace.")
        while True:
            result = run(args, root)
            if getattr(args, "signal_only", False):
                if result["alerts"]:
                    print(" ".join(dict.fromkeys(result["alerts"])))
                return 0
            if args.command != "watch" or result.get("status") == "paused":
                print(json.dumps(result, ensure_ascii=True))
                return 0
            if result["alerts"]:
                print("\a" + " ".join(result["alerts"]), flush=True)
            time.sleep(60)
    except KeyboardInterrupt:
        return 0
    except (CaseError, FinDataError, OSError, ValueError, KeyError, TypeError, sqlite3.Error) as exc:
        if getattr(args, "signal_only", False):
            print("FinDet could not check reminders. Review the private case.", file=sys.stderr)
            return 2
        print(json.dumps({"error": str(exc)}, ensure_ascii=True), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
