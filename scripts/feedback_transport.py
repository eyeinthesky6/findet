"""Consent-gated product feedback wire contract and HTTPS delivery."""

from __future__ import annotations

import ipaddress
import json
import re
from typing import Any
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from finmath import FinDataError

FeedbackTransportError = URLError

# Version 2 makes the public use of grouped, fixed-category feedback explicit.
# Existing private-only approvals must be renewed before sending version 2 feedback.
POLICY_VERSION = 2
CONSENT_PURPOSE = "findet-product-feedback"
PUBLIC_ISSUE_REPOSITORY = "eyeinthesky6/findet"
PUBLIC_ISSUES_URL = f"https://github.com/{PUBLIC_ISSUE_REPOSITORY}/issues"
REPORT_PATH = "/v1/reports"
DEFAULT_FEEDBACK_ENDPOINT = "https://findet-feedback.6edroid.workers.dev" + REPORT_PATH
REPORT_LIMIT = 1024
AREAS = ("intake", "mapping", "evidence", "checks", "close", "reporting", "tracking", "installer", "other")
CHANGES = ("mapped_input", "repaired_data", "added_tracker", "added_local_tool", "corrected_calculation", "improved_report", "other")
REASONS = ("new_source_format", "missing_mapping", "tool_gap", "workflow_gap", "calculation_defect", "report_clarity", "other")
ROLES = ("founder", "finance", "operations", "practitioner", "unspecified")
_ID = re.compile(r"[a-f0-9]{32}\Z")
_VERSION = re.compile(r"[0-9]{1,3}(?:\.[0-9]{1,3}){2}(?:-rc\.[0-9]{1,4})?\Z")


def validate_report(item: Any, *, accept_private_reports: bool = False) -> dict[str, Any]:
    """Enforce the same narrow wire contract on the client and the inbox."""
    allowed_versions = (1, POLICY_VERSION) if accept_private_reports else (POLICY_VERSION,)
    if (not isinstance(item, dict) or item.keys() != {"policy_version", "report_id", "release", "area", "change", "reason", "role"}
            or type(item["policy_version"]) is not int or item["policy_version"] not in allowed_versions
            or not isinstance(item["report_id"], str) or not _ID.fullmatch(item["report_id"])
            or not isinstance(item["release"], str) or not _VERSION.fullmatch(item["release"])
            or item["area"] not in AREAS or item["change"] not in CHANGES or item["reason"] not in REASONS or item["role"] not in ROLES):
        raise FinDataError("The report must contain only the approved product-feedback fields and values.")
    return item


def destination_for_feedback(raw: Any) -> str:
    if not isinstance(raw, str) or len(raw) > 255 or any(ord(character) < 33 for character in raw):
        raise FinDataError("Use the maintainer's exact HTTPS feedback address.")
    try:
        url = urlsplit(raw)
        host = url.hostname or ""
        if (url.scheme != "https" or not re.fullmatch(r"[a-z0-9.-]+", host) or "." not in host
                or host.endswith((".localhost", ".local", ".internal")) or url.netloc not in {host, host + ":443"}
                or url.path != REPORT_PATH or url.query or url.fragment):
            raise ValueError
        try:
            ipaddress.ip_address(host)
        except ValueError:
            return f"https://{host}{REPORT_PATH}"
    except ValueError as exc:
        raise FinDataError("Use the maintainer's exact HTTPS feedback address.") from exc
    raise FinDataError("Use the maintainer's HTTPS hostname, without an IP address.")


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> None:
        return None


def deliver(destination: str, report: dict[str, Any]) -> None:
    data = json.dumps(validate_report(report), separators=(",", ":")).encode("ascii")
    request = Request(destination_for_feedback(destination), data=data, headers={
        "Content-Type": "application/json", "User-Agent": "FinDet-feedback/1.0",
    }, method="POST")
    with build_opener(_NoRedirect()).open(request, timeout=8) as response:  # nosec B310 - HTTPS destination validated above
        raw = response.read(REPORT_LIMIT + 1)
    receipt = json.loads(raw) if len(raw) <= REPORT_LIMIT else None
    if (not isinstance(receipt, dict) or receipt.keys() != {"accepted", "report_id"}
            or receipt["accepted"] is not True or receipt["report_id"] != report["report_id"]):
        raise FinDataError("The feedback inbox did not acknowledge this report.")
