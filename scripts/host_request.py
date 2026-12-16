"""Opt-in intake for a dedicated, user-authorized single-case work queue."""
from __future__ import annotations

import argparse
import json
import sys
from typing import Any

import case_manager as cases
from finmath import FinDataError, configured_workspace, workspace_write_path
from state_store import stable_hash


def capture(case_id: str, event: dict[str, Any], profile: str = "") -> dict[str, str]:
    root = configured_workspace()
    if not root or not isinstance(event, dict):
        raise FinDataError("Set the authorized workspace and supply one request.")
    if profile:
        extra = event.get("extra")
        if (event.get("hook_event_name") != "pre_llm_call" or event.get("profile") != profile
                or not isinstance(extra, dict) or extra.get("platform") != "cli"
                or extra.get("parent_session_id") or extra.get("kanban_task_id")):
            return {"status": "out_of_scope"}
        text, session, turn = extra.get("user_message"), event.get("session_id"), extra.get("turn_id")
    else:
        if set(event) != {"request_id", "request"}:
            raise FinDataError("Pass only request_id and request.")
        text, session, turn = event["request"], "local", event["request_id"]
    if not isinstance(text, str) or not all(isinstance(v, str) and v.strip() and len(v) <= 8192 for v in (session, turn, text)):
        raise FinDataError("A bounded plain-text question and stable host turn ID are required.")
    case = root / "findet-cases" / cases._validate_case_id(case_id)
    if workspace_write_path(case, within=root) != case:
        raise FinDataError("Use the original private case directory.")
    cases._ensure_case_exists(case)
    with cases.dir_lock(case):
        manifest = cases.read_json(case / "evidence-manifest.json")
        if manifest.get("case_id") != case_id:
            raise FinDataError("Case identity changed.")
        key = "host-" + stable_hash([profile, session, turn])
        row = cases.record_user_input(case, kind="request", text=text, source="host", request_key=key)
    return {"status": "recorded", "request_ref": row["id"]}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case-id", required=True, help="An existing, explicitly chosen case in FINDET_WORKSPACE.")
    parser.add_argument("--hermes-profile", help="Dedicated CLI work queue. Accept Hermes pre_llm_call events for this profile only.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        data = sys.stdin.buffer.read(1024 * 1024 + 1)
        if len(data) > 1024 * 1024:
            raise FinDataError("Oversized event. Send a single question instead.")
        if args.hermes_profile is not None and not args.hermes_profile.strip():
            raise FinDataError("Choose a dedicated profile.")
        result = capture(args.case_id, json.loads(data), args.hermes_profile or "")
        # Never inject context or alter the prompt. Never echo the event, credentials or chat.
        print(json.dumps(result))
        return 0
    except (ValueError, TypeError, OSError, cases.CaseError, FinDataError):
        print('{"status":"not_recorded","error":"Check case scope, event format and turn ID."}')
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
