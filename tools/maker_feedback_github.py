"""Publish grouped product feedback using a maintainer-only GitHub credential."""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timedelta
from http import HTTPStatus
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, build_opener

from finmath import FinDataError
from feedback_transport import _FAILURE, _WHERE, PUBLIC_ISSUE_REPOSITORY, PUBLIC_ISSUES_URL, _NoRedirect, validate_report

API_URL = f"https://api.github.com/repos/{PUBLIC_ISSUE_REPOSITORY}/issues"
CREDENTIAL_VARIABLE = "FINDET_FEEDBACK_GITHUB_TOKEN"


class DeliveryError(Exception):
    def __init__(self, message: str, *, rejected: bool = False) -> None:
        super().__init__(message)
        self.rejected = rejected


def issue_contents(marker: str, fields: dict[str, str]) -> dict[str, str]:
    """Only the checked product categories and a place in FinDet's own code can reach the public issue."""
    fields = dict(fields)
    where, failure = fields.pop("where", ""), fields.pop("failure", "")
    if not _WHERE.fullmatch(where) or not _FAILURE.fullmatch(failure) or fields.get("reason") == "worked" or set(fields) != {"area", "change", "reason", "release"} or not re.fullmatch(r"[a-f0-9]{32}", marker):
        raise DeliveryError("The feedback issue payload failed validation.")
    try:
        validate_report({**fields, "role": "unspecified", "report_id": marker, "policy_version": 2}, accept_private_reports=True)
    except FinDataError:
        raise DeliveryError("The feedback issue payload failed validation.") from None
    area, change, reason = (fields[key].replace("_", " ") for key in ("area", "change", "reason"))
    place = f"- Place `{where}` {failure}\n" if where else ""
    return {
        "title": f"[FinDet feedback] {area} · {reason} · {fields['release']}",
        "body": (
            "A FinDet copy reported this. The report holds only these fixed choices.\n\n"
            f"- Release `{fields['release']}`\n"
            f"- Area {area}\n- Change {change}\n- Reason {reason}\n{place}\n"
            f"<!-- findet-feedback-delivery:{marker} -->"
        ),
    }


class GitHubIssues:
    def __init__(self, token: str) -> None:
        if not token or any(character.isspace() for character in token):
            raise DeliveryError(f"Set {CREDENTIAL_VARIABLE} on the maintainer service to enable issue delivery.")
        self._token = token

    @classmethod
    def configured(cls) -> GitHubIssues:
        return cls(os.environ.get(CREDENTIAL_VARIABLE, "").strip())

    def _request(self, query: str = "", payload: dict[str, str] | None = None) -> Any:
        request = Request(API_URL + query, method="POST" if payload is not None else "GET",
                          data=json.dumps(payload).encode("utf-8") if payload is not None else None, headers={
                              "Accept": "application/vnd.github+json",
                              "Authorization": f"Bearer {self._token}",
                              "Content-Type": "application/json",
                              "User-Agent": "FinDet-feedback",
                              "X-GitHub-Api-Version": "2022-11-28",
                          })
        try:
            with build_opener(_NoRedirect()).open(request, timeout=12) as response:  # nosec B310 - fixed GitHub HTTPS endpoint
                expected = HTTPStatus.CREATED if payload is not None else HTTPStatus.OK
                if response.status != expected:
                    raise DeliveryError("GitHub returned an unexpected status.")
                raw = response.read(4 * 1024 * 1024 + 1)
        except HTTPError as exc:
            code = exc.code
            exc.close()
            raise DeliveryError(f"GitHub returned HTTP {code}.", rejected=code in {401, 403, 404, 410, 422, 429}) from None
        except (URLError, OSError):
            raise DeliveryError("GitHub did not return a confirmation.") from None
        if len(raw) <= 4 * 1024 * 1024:
            try:
                return json.loads(raw)
            except ValueError:
                pass
        raise DeliveryError("GitHub returned an unreadable response.")

    @staticmethod
    def _receipt(issue: Any) -> str:
        number = issue.get("number") if isinstance(issue, dict) else None
        if type(number) is not int or number < 1 or issue.get("html_url") != f"{PUBLIC_ISSUES_URL}/{number}":
            raise DeliveryError("GitHub did not confirm an issue in the FinDet repository.")
        return f"{PUBLIC_ISSUES_URL}/{number}"

    def create(self, payload: dict[str, str]) -> str:
        return self._receipt(self._request(payload=payload))

    def find(self, delivery_marker: str, attempted_at: str) -> str | None:
        """Check the live issue list, including closed issues, after an uncertain create."""
        since = datetime.fromisoformat(attempted_at) - timedelta(minutes=5)
        marker = f"<!-- findet-feedback-delivery:{delivery_marker} -->"
        for page in range(1, 6):
            query = urlencode({"state": "all", "sort": "created", "direction": "desc", "since": since.isoformat(),
                               "per_page": 100, "page": page})
            issues = self._request("?" + query)
            if not isinstance(issues, list):
                raise DeliveryError("GitHub returned an unreadable issue list.")
            matches = [issue for issue in issues if isinstance(issue, dict) and "pull_request" not in issue
                       and isinstance(issue.get("body"), str) and marker in issue["body"].splitlines()]
            if matches:
                return self._receipt(matches[-1])
            if len(issues) < 100:
                return None
        return None
