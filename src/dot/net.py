"""The network: GitHub, and downloads."""

import functools
import http.client
import json
import shutil
import ssl
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import truststore

from dot.errors import DotError

GITHUB = "https://github.com"
GITHUB_API = "https://api.github.com"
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


def _open(url: str, *, method: str = "GET", follow: bool = True):
    request = urllib.request.Request(url, method=method, headers={"User-Agent": "dot"})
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


def latest_tag(repo: str) -> str:
    """The latest release's tag, from where github.com/.../releases/latest redirects: no API request, so no limit."""
    with _open(f"{GITHUB}/{repo}/releases/latest", method="HEAD", follow=False) as response:
        location = response.headers.get("Location", "")
    if "/releases/tag/" not in location:
        raise DotError(f"{repo} has no releases on GitHub")
    return urllib.parse.unquote(location.rsplit("/releases/tag/", 1)[1])


def release_assets(repo: str, tag: str) -> list[dict] | None:
    """The files of a release, or None if there's no release with that tag."""
    url = f"{GITHUB_API}/repos/{repo}/releases/tags/{urllib.parse.quote(tag, safe='')}"
    try:
        with _open(url) as response:
            return json.load(response)["assets"]
    except HttpError as e:
        if e.code == 404:
            return None
        raise
    except (OSError, http.client.HTTPException, ValueError) as e:
        raise DotError(f"can't read the release {tag} of {repo}: {e}") from None


def download(url: str, to: Path) -> None:
    with _open(url) as response, open(to, "wb") as out:
        shutil.copyfileobj(response, out)
