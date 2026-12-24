"""Download FinDet's published release files over HTTPS. Sends nothing about the user or their records."""

from __future__ import annotations

from typing import Any
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

UpdateTransportError = URLError

RELEASES = "https://github.com/eyeinthesky6/findet/releases"


def _allowed(url: str) -> bool:
    parts = urlsplit(url)
    host = parts.hostname or ""
    return parts.scheme == "https" and parts.netloc == host and (host == "github.com" or host.endswith(".githubusercontent.com"))


class _GitHubOnly(HTTPRedirectHandler):
    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> Request | None:
        if not _allowed(newurl):
            raise URLError("The download was redirected away from GitHub.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download(path: str, limit: int, timeout: float = 8) -> bytes:
    """Read one release file, such as 'latest/download/findet-release.json'."""
    url = f"{RELEASES}/{path}"
    if not _allowed(url):
        raise URLError("Only FinDet's own release address is allowed.")
    request = Request(url, headers={"User-Agent": "FinDet-updater"})
    with build_opener(_GitHubOnly()).open(request, timeout=timeout) as response:  # nosec B310 - HTTPS and host checked above
        raw: bytes = response.read(limit + 1)
    if len(raw) > limit:
        raise URLError("The release file is larger than expected.")
    return raw
