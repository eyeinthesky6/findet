#!/usr/bin/env python3
"""Publish one bounded batch from the hosted FinDet feedback inbox."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, build_opener

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from feedback_transport import _NoRedirect, destination_for_feedback  # noqa: E402
from finmath import FinDataError  # noqa: E402
from maker_feedback_github import DeliveryError, GitHubIssues, issue_contents  # noqa: E402

MAX_NEW_ISSUES = 5


class HostedInbox:
    def __init__(self, endpoint: str, key: str) -> None:
        if not isinstance(key, str) or not 32 <= len(key) <= 120 or any(ch.isspace() for ch in key):
            raise DeliveryError("Set the FinDet feedback maintainer key.")
        self.endpoint = destination_for_feedback(endpoint)
        origin = urlsplit(self.endpoint)
        self.maintenance = f"{origin.scheme}://{origin.netloc}/v1/maintainer/"
        self._key = key

    def request(self, route: str, payload: dict[str, Any] | None = None, *, intake: bool = False) -> dict[str, Any]:
        headers = {"Content-Type": "application/json", "User-Agent": "FinDet-feedback-publisher/1.0"}
        if not intake:
            headers["Authorization"] = f"Bearer {self._key}"
        url = self.endpoint if intake else self.maintenance + route
        request = Request(url, data=json.dumps(payload).encode("utf-8") if payload is not None else None, headers=headers)
        try:
            with build_opener(_NoRedirect()).open(request, timeout=12) as response:  # nosec B310 - fixed routes on a validated HTTPS host
                raw = response.read(64 * 1024 + 1)
        except HTTPError as exc:
            status = exc.code
            exc.close()
            raise DeliveryError(f"The hosted FinDet inbox returned HTTP {status}.") from None
        except (URLError, OSError):
            raise DeliveryError("The hosted FinDet inbox did not respond.") from None
        if len(raw) <= 64 * 1024:
            try:
                result = json.loads(raw)
                if isinstance(result, dict):
                    return result
            except ValueError:
                pass
        raise DeliveryError("The hosted FinDet inbox returned an unreadable response.")

    def save(self, group: dict[str, Any], state: str, issue_url: str | None) -> None:
        result = self.request("result", {"group_key": group["group_key"], "marker": group["marker"],
                                         "state": state, "issue_url": issue_url})
        if result.get("accepted") is not True:
            raise DeliveryError("The hosted FinDet inbox did not acknowledge the issue receipt.")


def publish(inbox: HostedInbox, github: GitHubIssues) -> dict[str, Any]:
    links = []
    for group in inbox.request("confirming")["groups"]:
        url = github.find(group["marker"], group["attempted_at"])
        if url:
            inbox.save(group, "linked", url)
            links.append(url)
    for _ in range(MAX_NEW_ISSUES):
        group = inbox.request("claim", {})["group"]
        if group is None:
            break
        try:
            url = github.create(issue_contents(group["marker"], group["fields"]))
        except DeliveryError as exc:
            # A failed acknowledgement could have followed a successful POST. Leave that claim
            # in confirmation for the next run. Only a definite rejection can be sent again.
            if exc.rejected:
                inbox.save(group, "retry", None)
            return {"issues_linked": links, "pending_reason": str(exc)}
        inbox.save(group, "linked", url)
        links.append(url)
    return {"issues_linked": links}


def main() -> int:
    try:
        inbox = HostedInbox(os.environ.get("FINDET_FEEDBACK_ENDPOINT", ""), os.environ.get("FINDET_FEEDBACK_MAINTAINER_KEY", ""))
        output = publish(inbox, GitHubIssues.configured())
        print(json.dumps(output))
        return 1 if output.get("pending_reason") else 0
    except (DeliveryError, FinDataError):
        print("FinDet feedback could not be published. Check the configured receiver and delivery permissions.", file=sys.stderr)
        return 1
    except (KeyError, TypeError, ValueError):
        print("FinDet feedback could not be published. The receiver returned an unexpected response.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
