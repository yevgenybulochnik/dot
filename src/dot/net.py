"""The network: GitHub, and downloads checked against their published checksums."""

import functools
import hashlib
import http.client
import json
import os
import shutil
import ssl
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import truststore

from dot.errors import DotError
from dot.system import try_run

GITHUB = "https://github.com"
GITHUB_API = "https://api.github.com"
PYPI = "https://pypi.org"
GO = "https://go.dev"
TIMEOUT = 30


class HttpError(DotError):
    def __init__(self, message: str, code: int):
        super().__init__(message)
        self.code = code


class _KeepRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


@functools.cache
def _opener(follow: bool) -> urllib.request.OpenerDirector:
    # The system's certificates, so dot works where a company adds its own.
    https = urllib.request.HTTPSHandler(context=truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT))
    return urllib.request.build_opener(https, *([] if follow else [_KeepRedirect()]))


def _open(url: str, *, method: str = "GET", token: str | None = None, follow: bool = True):
    request = urllib.request.Request(url, method=method, headers={"User-Agent": "dot"})
    if token:
        request.add_unredirected_header("Authorization", f"Bearer {token}")  # never sent on to another host
    host = urllib.parse.urlsplit(url).hostname
    try:
        return _opener(follow).open(request, timeout=TIMEOUT)
    except urllib.error.HTTPError as e:
        if not follow and 300 <= e.code < 400:
            return e
        e.close()
        raise HttpError(f"{host} answered {e.code} {e.reason} for {url}", e.code) from None
    except urllib.error.URLError as e:
        raise DotError(f"can't reach {host}: {e.reason}") from None
    except (OSError, http.client.HTTPException) as e:
        raise DotError(f"can't reach {host}: {e}") from None


@functools.cache
def github_token() -> str | None:
    """Optional: GitHub allows more API requests with one."""
    for var in ("GH_TOKEN", "GITHUB_TOKEN"):
        if token := os.environ.get(var):
            return token
    if shutil.which("gh"):
        worked, out, _ = try_run(["gh", "auth", "token"], timeout=5)
        return out.strip() or None if worked else None
    return None


def release_page(repo: str, tag: str | None) -> str:
    return f"{GITHUB}/{repo}/releases" + (f"/tag/{tag}" if tag else "")


def latest_tag(repo: str) -> str:
    """The latest release's tag, from where github.com/.../releases/latest redirects: no API request, so no limit."""
    with _open(f"{GITHUB}/{repo}/releases/latest", method="HEAD", follow=False) as response:
        location = response.headers.get("Location", "")
    if "/releases/tag/" not in location:
        raise DotError(f"{repo} has no releases on GitHub")
    return urllib.parse.unquote(location.rsplit("/releases/tag/", 1)[1])


def _get_json(url: str, token: str | None = None):
    try:
        with _open(url, token=token) as response:
            return json.load(response)
    except (OSError, http.client.HTTPException, ValueError) as e:
        raise DotError(f"can't read the answer from {url}: {e}") from None


def release_assets(repo: str, tag: str) -> list[dict] | None:
    """The files of a release, or None if there's no release with that tag."""
    release = _ask_github(f"/repos/{repo}/releases/tags/{urllib.parse.quote(tag, safe='')}")
    return release["assets"] if release else None


def release_tags(repo: str) -> list[tuple[str, str]]:
    """The tags of its last 100 releases, newest first, and the day each came out. Pre-releases are left out."""
    if not (found := _ask_github(f"/repos/{repo}/releases?per_page=100")):
        raise DotError(f"{repo} has no releases on GitHub")
    return [(r["tag_name"], (r["published_at"] or "")[:10]) for r in found if not r["draft"] and not r["prerelease"]]


def _ask_github(path: str):
    """The answer from GitHub's API, or None if it doesn't have that."""
    try:
        return _get_json(f"{GITHUB_API}{path}", token=github_token())
    except HttpError as e:
        if e.code == 404:
            return None
        if e.code == 401:
            raise DotError("GitHub refused your token: check GITHUB_TOKEN, or run gh auth login") from None
        if e.code in (403, 429):
            raise DotError("GitHub's request limit is used up: run gh auth login or set GITHUB_TOKEN") from None
        raise


def pypi_latest(package: str) -> str:
    return _pypi(package)["info"]["version"]


def pypi_releases(package: str) -> dict[str, list[dict]]:
    """Every version there has been, in no order, and its files."""
    return _pypi(package)["releases"]


def _pypi(package: str) -> dict:
    try:
        return _get_json(f"{PYPI}/pypi/{package}/json")
    except HttpError as e:
        if e.code == 404:
            raise DotError(f"PyPI has no package {package}") from None
        raise


def go_releases(every_version: bool = False) -> list[dict]:
    """Go's releases, newest first: the supported ones, or every version there has been."""
    return _get_json(f"{GO}/dl/?mode=json{'&include=all' if every_version else ''}")


def download(url: str, to: Path, sha256: str | None, size: int | None) -> None:
    digest, received = hashlib.sha256(), 0
    try:
        with _open(url) as response, open(to, "wb") as out:
            while chunk := response.read(1 << 16):
                out.write(chunk)
                digest.update(chunk)
                received += len(chunk)
    except http.client.HTTPException as e:
        raise DotError(f"the download stopped early: {e}") from None
    if size is not None and received != size:
        raise DotError(f"the download stopped early: got {received} of {size} bytes")
    if sha256 and digest.hexdigest() != sha256:
        raise DotError("the download doesn't match its published checksum, so it wasn't installed")
