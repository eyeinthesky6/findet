"""Scoped handoff over case records and the decision inbox. Recovery is opt-in."""
from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any

from case_manager import _is_within_roots, _read_jsonl, project_tasks, read_json, task_continuation, task_projection, task_timing, unmet_task_dependencies
from finance_decisions import FinanceDecisions
import finance_review
from workspace_memory import changed_journals, review_events
from incidents import active_finding
from finmath import FinDataError, sha256_file, workspace_write_path
from state_store import FinDetStateStore, stable_hash


def identity(row: dict[str, Any]) -> tuple[Any, ...]:
    scope = row.get("scope") or {}
    if not row.get("company_id") or not scope.get("entity_id") or not row.get("store"):
        return ("unbound", row.get("path", row.get("case")))
    return ("company", row["company_id"], row["store"],
            *(scope.get(key) for key in ("entity_id", "currency", "jurisdiction", "registration_id")))


def review_inputs(manifest: dict[str, Any], task_id: str, ids: list[str]) -> str:
    """Include unassigned records until their relevance has been reviewed."""
    return stable_hash(sorted(
        (row["evidence_id"], row["sha256"], row.get("role"), row.get("period"), row.get("source_owner"),
         row.get("coverage_gaps"), row.get("supersedes_credit_evidence"), row.get("retrieval"))
        for row in manifest.get("evidence", [])
        if not row.get("task_ids") or task_id in row["task_ids"] or row["evidence_id"] in ids
        or set(row.get("supersedes_credit_evidence", [])) & set(ids)
    ))


def message_intact(case: Path, link: dict[str, Any]) -> bool:
    if "message_path" not in link:
        return "message_sha256" not in link  # Older briefs had no separate message.
    path = case / link["message_path"]
    return (workspace_write_path(path, within=case / "working") == path and path.is_file()
            and path.stat().st_nlink == 1 and sha256_file(path) == link.get("message_sha256"))


def brief_status(case: Path, manifest: dict[str, Any], tid: str, link: dict[str, Any],
                 versions: dict[str, str]) -> str:
    if (binding := link.get("decision")) and versions.get(binding["decision_id"]) != binding["decision_version"]:
        return "recheck_decision"
    target = case / link["path"]
    if (workspace_write_path(target, within=case / "working") != target or not target.is_file()
            or target.stat().st_nlink != 1 or sha256_file(target) != link["sha256"] or not message_intact(case, link)):
        return "missing_or_changed"
    if link.get("review_inputs") != review_inputs(manifest, tid, link["evidence_ids"]):
        return "refresh_brief"
    return "draft_recheck_sources"


def _read(path: Path, root: Path) -> dict[str, Any]:
    if workspace_write_path(path, within=root) != path or not path.is_file() or path.stat().st_nlink != 1:
        raise FinDataError("Recover the original local case files before continuing.")
    document = read_json(path)
    if not isinstance(document, dict):
        raise FinDataError("Recover the original local case files before continuing.")
    return document


def _priority(row: dict[str, Any]) -> tuple[int, float, int]:
    due = row.get("needed_by")
    when = datetime.fromisoformat(due) if due else None
    return (0 if row["step"] in {"check_provider_without_retry", "refresh_evidence"}
            else 2 if row["step"] == "review_leads" and not row.get("material") else 1,
            (when.replace(tzinfo=timezone.utc) if when and not when.tzinfo else when).timestamp()
            if when else float("inf"), int(row.get("state") == "waiting_for_info"))


def _freshness(manifest: dict[str, Any], root: Path, cache: dict[Path, str]) -> list[str]:
    alerts = []
    for item in manifest.get("evidence", []):
        if item.get("superseded_by"):
            continue  # Its later version is in the same list and is checked instead.
        path = Path(item["resolved_path"])
        try:
            if (not _is_within_roots(path, manifest.get("authorized_roots", [str(root)]))
                    or path.resolve() != path or not path.is_file()
                    or path.stat().st_nlink != 1):
                alerts.append(item["evidence_id"])
                continue
            if path not in cache:
                cache[path] = sha256_file(path)
            if cache[path] != item["sha256"]:
                alerts.append(item["evidence_id"])
        except OSError:
            alerts.append(item["evidence_id"])
    return alerts


def reminder_proposal(case: Path, manifest: dict[str, Any]) -> dict[str, Any]:
    return {"case": str(case), "case_id": manifest["case_id"], "company_id": manifest.get("company_id"),
            "review_scope": manifest.get("case_meta", {}).get("review_scope"), "operation": "reminders",
            "interval_seconds": 60, "destination": "local case and terminal only"}


def reminder_policy(case: Path, manifest: dict[str, Any], state: dict[str, Any],
                    inputs: list[dict[str, Any]]) -> dict[str, Any]:
    approval = state.get("enabled")
    if not approval:
        return {"status": "disabled"}
    entry = next((e for e in inputs if e.get("id") == approval and e.get("kind") == "approval"
                  and e.get("source") == "user"), None)
    try:
        if not entry or json.loads(entry["text"]) != reminder_proposal(case, manifest):
            return {"status": "recheck_approval"}
    except (KeyError, TypeError, ValueError):
        return {"status": "recheck_approval"}
    return {"status": "local_enabled", "last_timer": state.get("last_timer"),
            "host": "tick_observed" if state.get("last_timer") else "unconfirmed"}


def reminder_status(task: dict[str, Any], now: datetime, policy: dict[str, Any],
                    state: dict[str, Any], ready: bool) -> str:
    timing = task_timing(task, now)
    if timing != "due":
        return timing
    if policy["status"] != "local_enabled":
        return "due_" + str(policy["status"])
    key = stable_hash([task["id"], task["due_at"], ready])
    return "local_alert_raised" if key in state.get("alerts", {}) else "due_on_next_tick"


def handoff(root: Path, directory: list[dict[str, Any]], active: dict[str, Any], offset: int,
            *, recover: bool = False, source_hashes: dict[Path, str] | None = None) -> dict[str, Any]:
    """Never use the five most recent runs as a proxy for the outstanding obligations."""
    queue: list[dict[str, Any]] = []
    reviews: dict[str, Any] = {}
    # A prior host may have saved a case while its index was unavailable.
    # Never display an incomplete decision history on a read-only restart.
    dirty = {r["path"] for r in changed_journals(root, directory)}
    constraints = []
    now = datetime.now(timezone.utc)
    active_policy: dict[str, Any] = {"status": "unavailable"}
    messages: dict[str, dict[str, Any]] = {}
    hashes: dict[Path, str] = source_hashes if source_hashes is not None else {}
    closed = None
    resolution = None
    source_versions = {}
    projected = None
    store: FinDetStateStore | None = None
    goals = []
    stale_count = 0
    drift, repaired = [], []
    objective = ""
    draft: dict[str, str] = {}
    changed = []
    by_id = {r["case_id"]: r for r in directory}
    if len(by_id) != len(directory):
        raise FinDataError("Duplicate case identifiers. Check the workspace before selecting a case.")
    if active.get("store") and active["scope"].get("entity_id"):
        folder = workspace_write_path(root / active["store"], within=root)
        if folder != root / active["store"]:
            raise FinDataError("The company store was redirected.")
        store = FinDetStateStore(folder, read_only=True)
        projected = store.projected_tasks(active["company_id"])
        resolution = store.latest_resolution(active["company_id"], directory[0]["scope"])
        inbox = store.build_decision_inbox(active["company_id"], mode="advanced", review_scope=directory[0]["scope"])
        goals = [{"goal_id": g["goal_id"], "title": g["title"][:180]} for g in inbox["active_goals"][:3]]
        for entry in inbox["items"]:
            if entry["source_kind"] == "stale_source":
                stale_count += 1
            if entry["source_kind"] == "case_task" and entry.get("case_id") in by_id:
                continue  # Reconstruct from the current board, including interrupted projections.
            step = ("resolve_conflict" if entry.get("compare_with") else
                    "verify_outcome" if entry.get("decision_status") == "accepted" else
                    "review_decision" if entry["source_kind"] == "decision" else entry["source_kind"])
            queue.append({"case_id": entry.get("case_id"), "id": entry["source_id"], "step": step,
                          "evidence_ids": [r["evidence_id"] for r in entry.get("citations", [])
                                           if isinstance(r, dict) and r.get("evidence_id")][:3],
                          **({"decision_status": entry["decision_status"], "owner_response": entry["owner_response"][:240]}
                             if entry.get("decision_status") else {}),
                          **({"compare_with": entry["compare_with"][:3]} if entry.get("compare_with") else {}),
                          "title": entry["title"][:180], "state": entry["state"], "owner": entry.get("owner"),
                          "needed_by": entry.get("due_date"), "next_action": entry["recommended_action"][:300]})
    outstanding = {e["case_id"] for e in queue}
    if resolution:
        outstanding.add(resolution["case_id"])
        if resolution["case_id"] not in by_id:
            resolution["requires_refresh"] = True
    for row in directory:
        case = root / row["path"]
        if case.resolve() != case or not case.is_relative_to(root):
            raise FinDataError("Case path changed. Reindex the workspace.")
        cid = row["case_id"]
        if not (case / "evidence-manifest.json").is_file() or not (case / "tasks.json").is_file():
            changed.append(cid)
            queue.append({"case_id": cid, "id": cid, "step": "recover_case", "state": "waiting_for_info",
                          "title": "Restore the original case manifest and taskboard before relying on this case."})
            continue
        manifest = _read(case / "evidence-manifest.json", case)
        meta = manifest["case_meta"]
        if row == active:
            objective = str((meta.get("concern") if manifest.get("statement_proposal") else meta.get("objective"))
                            or meta.get("concern") or "")[:240]
        if (cid != manifest["case_id"] or row["company_id"] != manifest.get("company_id")
                or row["scope"] != (meta.get("review_scope") or {})
                or (row["store"] and str(root / row["store"]) != manifest.get("store_dir"))):
            raise FinDataError("Case identity changed. Reindex the workspace before continuing.")
        board = _read(case / "tasks.json", case)
        if store is not None and projected is not None:
            desired = {t["task_id"]: (t["title"], t["blocker"] or t["title"], t["task"])
                       for t in task_projection(board, manifest) if t["status"] != "done"}
            if desired != projected.get(cid, {}):
                if recover:
                    project_tasks(case)
                    if store.projected_tasks(active["company_id"]).get(cid, {}) == desired:
                        repaired.append(cid)
                    else:
                        drift.append(cid)
                else:
                    drift.append(cid)
        tasks = board["tasks"]
        # A standalone investigation can have an unresolved finding before a company
        # register or task exists. Surface it without manufacturing an owner decision.
        if projected is None:
            linked = {link for t in tasks if t["status"] != "done" for link in t.get("linked_ids", [])}
            findings = _read(case / "findings.json", case)
            if findings.get("case_id") != cid:
                raise FinDataError("Finding register belongs to another case.")
            for finding in findings["findings"]:
                missing = finding.get("missing_evidence") or []
                if not missing or not active_finding(finding) or finding["id"] in linked:
                    continue
                queue.append({"case_id": cid, "step": "review_finding", "state": "waiting_for_info",
                              "id": finding["id"], "title": finding["title"][:180],
                              "blocker": " / ".join(map(str, missing))[:240], "status": finding["status"]})
        refs = {task.get("request_ref") for task in tasks}
        requests = case / "user-inputs.jsonl"
        inputs = []
        if requests.is_file() and requests.resolve() == requests and requests.stat().st_nlink == 1:
            inputs = _read_jsonl(requests)
            for entry in inputs:
                if row == active and entry.get("kind") == "constraint" and entry.get("source") == "user":
                    constraints.append({"id": entry["id"], "text": entry["text"][:240],
                                        "truncated": len(entry["text"]) > 240})
                if entry.get("kind") in {"request", "follow_up"} and entry["id"] not in refs:
                    queue.append({"case_id": cid, "step": "review_request", "state": "findet_handling",
                                  "id": entry["id"], "request_ref": entry["id"], "title": entry["text"][:180],
                                  "next_action": "Review this unanswered request. For a transaction review use --case-dir and --request-ref. Otherwise link the task by reference."})
        workflow = board.get("workflow", {})
        policy = reminder_policy(case, manifest, workflow, inputs)
        if row == active:
            active_policy = policy
        waiting = unmet_task_dependencies(tasks)
        links = {t["id"]: board["briefs"][t["id"]] for t in tasks
                 if t["status"] != "done" and t["id"] in board.get("briefs", {})}
        versions = {}
        if any(link.get("decision") for link in links.values()):
            decisions = FinanceDecisions(case, read_only=True).snapshot(live=True)
            versions = {entry["decision_id"]: stable_hash(entry) for entry in decisions
                        if entry["status"] == "accepted" and not entry.get("compare_with")}
        proposals = {tid: brief_status(case, manifest, tid, link, versions) for tid, link in links.items()}
        candidates = task_continuation(board, manifest, limit=len(tasks), proposals=proposals)
        steps = {opt["id"]: opt for opt in candidates["next"]}
        proposal = manifest.get("statement_proposal", {})
        check = row == active or candidates["open"] or cid in outstanding or proposal.get("status") == "unbound"
        stream = finance_review.events(case) if row["path"] in dirty else review_events(root, row["path"])
        check = check or bool(stream)
        stale = _freshness(manifest, root, hashes) if check else []
        if stream:
            review = finance_review.overview(case, manifest, stream, stale=bool(stale))
            reviews[cid] = review
            if review["open"] and not stale:
                leads, _, _ = finance_review.project(stream, manifest)
                assigned = {task["id"] for task in tasks}
                pending = [lead for lead in leads.values() if lead["status"] not in finance_review.CLOSED
                           and lead.get("task") not in assigned
                           and (not lead.get("selected") or lead["status"] != "unresolved")]
                if pending:
                    waiting_only = all(lead["status"] == "needs_evidence" for lead in pending)
                    queue.append({"case_id": cid, "id": "leads-" + cid, "step": "review_leads",
                                  "state": "waiting_for_info" if waiting_only else "findet_handling",
                                  "title": "Review unresolved financial leads, including omissions and overlap.",
                                  "count": len(pending), "case": str(case),
                                  "material": any(r["status"] == "material" for r in pending),
                                  "next_action": "finance_review.py show --case-dir <case>. Check evidence before relying on any lead."})
        if row == active and (note := manifest.get("statement_draft")):
            path = case / "working" / note["file"]
            if (not stale and Path(note["file"]).name == note["file"] and path.resolve() == path
                    and path.is_file() and path.stat().st_nlink == 1 and sha256_file(path) == note["sha256"]
                    and note["answer_sha256"] == proposal.get("answer_sha256")
                    and note["evidence"] == {ev["evidence_id"]: ev["sha256"] for ev in manifest["evidence"]}):
                draft = {"status": "unsent", "file": str(path)}
            else:
                draft = {"status": "review_required"}
        if check:
            source_versions[cid] = {"evidence": [(e["evidence_id"], e["sha256"]) for e in manifest.get("evidence", [])],
                                    "drafts": [link["sha256"] for link in links.values()]}
        if stale:
            changed.append(cid)
            queue.append({"case_id": cid, "step": "refresh_evidence", "id": stale[0],
                          "title": "Verify changed, unavailable or moved evidence before relying on this case.",
                          "state": "findet_handling", "affected": len(stale)})
        if proposal.get("status") == "linking":
            queue.append({"case_id": cid, "id": proposal["key"], "title": "Finish linking the checked statement.",
                          "step": "resume_binding", "state": "findet_handling"})
        if proposal.get("status") == "unbound":
            queue.append({"case_id": cid, "id": proposal["key"], "title": proposal["action"][:240],
                          "decision_status": "proposed", "request_ref": proposal.get("request_ref", "INP-001"),
                          "evidence_ids": proposal.get("sources", [])[:3],
                          "step": "confirm_company", "state": "needs_you",
                          "next_action": "Confirm identity before linking the company register. Private analysis and drafting remain available.",
                          "available": "statement_review.py --prepare-case" if not draft else draft["status"]})
        for task in tasks:
            if task["status"] == "done":
                if task.get("outcome") and (not closed or task["updated_at"] > closed["at"]):
                    closed = {"case_id": cid, "id": task["id"], "at": task["updated_at"],
                              "outcome": task["outcome"][:240]}
                continue
            opt = steps.get(task["id"])
            can_work = (not waiting[task["id"]] and task["status"] in {"pending", "in_progress"}
                        and not (opt and opt["step"].endswith("_without_retry")))
            timing = reminder_status(task, now, policy, workflow, can_work)
            if not opt and waiting[task["id"]]:
                queue.append({"case_id": cid, "state": "waiting_for_info", "id": task["id"],
                              "owner": task.get("owner"), "reminder": timing,
                              "step": "await_prerequisite", "title": task["title"][:180],
                              "waiting_for": waiting[task["id"]][:3], "needed_by": task.get("due_at")})
                continue
            state = ("waiting_for_info" if not opt else "findet_handling"
                     if task.get("handling") == "agent" or opt["step"] != "continue_task" else "needs_you")
            item = {"case_id": cid, "state": state, "owner": task.get("owner"),
                    "reminder": timing,
                    **({"request_ref": task["request_ref"]} if task.get("request_ref") else {}),
                    "evidence_ids": [ev["evidence_id"] for ev in manifest.get("evidence", [])
                                     if task["id"] in ev.get("task_ids", [])][:3],
                    **(opt or {"id": task["id"], "step": "await_evidence", "title": task["title"][:180],
                               "needed_by": task.get("due_at"), "blocker": task.get("blocker", "")[:240]})}
            if task["id"] in links:
                state = proposals[task["id"]]
                link = links[task["id"]]
                item["draft"] = ({"status": "unsent", "file": str(case / link["path"]),
                                  **({"message_file": str(case / link["message_path"])} if "message_path" in link else {})}
                                 if not stale and state == "draft_recheck_sources" else {"status": "review_required"})
                if row == active and "message_path" in link:
                    message = {"task_id": task["id"], "status": item["draft"]["status"]}
                    if item["draft"].get("message_file"):
                        message["file"] = item["draft"]["message_file"]
                    messages[task["id"]] = message
            queue.append(item)
    for item in queue:
        if item.get("case_id") and item["case_id"] not in by_id:
            item.update(step="recover_case", state="waiting_for_info", next_action="Reindex the original case before reuse.")
        if item["case_id"] in changed and item["step"] not in {"refresh_evidence", "recover_case"}:
            item["requires_refresh"] = True
        if item.get("needed_by"):
            deadline = datetime.fromisoformat(item["needed_by"])
            item["due"] = deadline.replace(tzinfo=deadline.tzinfo or timezone.utc) <= now
    queue.sort(key=_priority)
    active_message = next((messages[item["id"]] for item in queue
                           if item.get("case_id") == active["case_id"] and item.get("id") in messages), None)
    if active_message and active_message.get("file"):
        text = Path(active_message["file"]).read_text(encoding="utf8").strip()
        if len(text) <= 640:
            active_message["text"] = text
    if closed and closed["case_id"] in changed:
        closed["requires_refresh"] = True
    if resolution and resolution["case_id"] in changed:
        resolution["requires_refresh"] = True
    available = [x for x in queue if not x.get("requires_refresh") and x["state"] == "findet_handling"]
    first = next(iter(available or queue), {})
    return {"status": "continue" if available else "waiting" if queue else "clear",
            "projection": {"out_of_sync": len(drift), "cases": drift[:3], "repaired": len(repaired)},
            "revision": stable_hash([identity(active), queue, closed, resolution, source_versions, goals, drift, draft, constraints, active_policy, reviews]),
            **({"review": reviews[active["case_id"]]} if active["case_id"] in reviews else {}),
            "active_sources_changed": active["case_id"] in changed,
            "notifications": active_policy, "message": active_message or draft or None,
            "next_responsibility": {k: first[k] for k in ("case_id", "id", "owner", "needed_by", "reminder", "step", "blocker")
                                    if k in first} or None,
            "open_decisions": sum(bool(x.get("decision_status")) for x in queue),
            "awaiting_input": sum(x.get("state") == "waiting_for_info" for x in queue),
            "permissions": {"allowed": "Inspect records within confirmed access and prepare private work.",
                            "requires_approval": "External actions require a matching current approval. Never retry an uncertain action."},
            **({"recent_constraints": constraints[-3:], "constraint_count": len(constraints)} if constraints else {}),
            **({"draft": draft} if draft else {}),
            "active_goals": goals, "stale_source_count": stale_count,
            "last_decision_outcome": resolution, "objective": objective,
            "decision_context": ("Check the matching decision ID, status and owner response before describing a choice."
                                 if resolution or any(item.get("decision_status") == "accepted" for item in queue)
                                 else "No owner agreement shown. Open tasks and proposals are recommendations only."),
            "total": len(queue), "items": queue[offset:offset + 5],
            "next_offset": offset + 5 if offset + 5 < len(queue) else None,
            "next_authorized_review": available[0] if available else None, "last_completed": closed,
            "evidence_alerts": len(changed), "coverage": "Active case and outstanding work. Verify original evidence on reuse.",
            "authority": "This handoff grants no new permission. Check the user's scope before acting."}
