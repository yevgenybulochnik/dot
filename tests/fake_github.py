"""A small GitHub on localhost: releases/latest, the releases API and downloads. It's also PyPI and go.dev."""

import hashlib
import io
import json
import subprocess
import tarfile
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote

from dot import system


def program(says: str, code: int = 0) -> bytes:
    """A program that prints its version, or completions when asked for them."""
    return f'#!/bin/sh\n[ "$1" = completion ] && echo "completions for $2" || echo "{says}"\nexit {code}\n'.encode()


def tar(files: dict[str, bytes], mode: int = 0o755) -> bytes:
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as archive:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(data), mode
            archive.addfile(info, io.BytesIO(data))
    return out.getvalue()


def zipped(files: dict[str, bytes]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return out.getvalue()


class FakeGitHub:
    def __init__(self):
        self.releases: dict[tuple[str, str], dict[str, bytes]] = {}  # (repo, tag) -> file name -> contents
        self.latest: dict[str, str] = {}
        self.pre_releases: set[str] = set()  # tags
        self.pypi: dict[str, str] = {}  # package -> latest version
        self.pypi_files: dict[str, dict[str, list[dict]]] = {}  # package -> version -> its files
        self.go: dict[str, bytes] = {}  # version -> its Linux build, newest first
        self.digests = True
        self.corrupt = False  # serve files that don't match their checksum
        self.moved = False  # redirect API requests, as GitHub does for a renamed repo
        self.fail: int | None = None  # answer the API with this code
        self.requests: list[tuple[str, str | None]] = []  # (path, Authorization)
        github = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                github.requests.append((self.path, self.headers.get("Authorization")))
                code, headers, body = github.answer(unquote(self.path))
                self.send_response(code)
                for name, value in {**headers, "Content-Length": str(len(body))}.items():
                    self.send_header(name, value)
                self.end_headers()
                if self.command == "GET":
                    self.wfile.write(body)

            do_HEAD = do_GET

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True).start()

    def release(self, repo: str, tag: str, files: dict[str, bytes]) -> None:
        self.releases[repo, tag] = files
        self.latest[repo] = tag

    def answer(self, path: str) -> tuple[int, dict[str, str], bytes]:
        parts = path.strip("/").split("/")
        if parts[0] == "pypi":
            if parts[1] not in self.pypi:
                return 404, {}, b""
            package = {"info": {"version": self.pypi[parts[1]]}, "releases": self.pypi_files.get(parts[1], {})}
            return 200, {}, json.dumps(package).encode()
        if parts[0] == "dl" and parts[1].startswith("?"):
            newest = list(self.go.items())[: None if "include=all" in parts[1] else 1]
            return 200, {}, json.dumps([self._go_release(*release) for release in newest]).encode()
        if parts[0] == "dl":
            return 200, {}, self.go[parts[1].removesuffix(".tgz")]
        if parts[0] == "api" and self.moved:
            return 301, {"Location": path.replace("/api/", "/moved/")}, b""
        if parts[0] in ("api", "moved"):
            repo, tag = "/".join(parts[2:4]), "/".join(parts[6:])
            if self.fail:
                return self.fail, {}, b"{}"
            if parts[4].startswith("releases?"):
                tags = [tag for name, tag in self.releases if name == repo]
                found = [
                    {
                        "tag_name": tag,
                        "draft": False,
                        "prerelease": tag in self.pre_releases,
                        "published_at": f"2026-01-{day:02}T12:00:00Z",
                    }
                    for day, tag in enumerate(tags, 1)
                ]
                return (200, {}, json.dumps(found[::-1][:100]).encode()) if tags else (404, {}, b"{}")
            if (repo, tag) not in self.releases:
                return 404, {}, b"{}"
            assets = [
                {
                    "name": name,
                    "browser_download_url": f"{self.url}/get/{repo}/{tag}/{name}",
                    "size": len(data),
                    "digest": f"sha256:{hashlib.sha256(data).hexdigest()}" if self.digests else None,
                }
                for name, data in self.releases[repo, tag].items()
            ]
            return 200, {}, json.dumps({"assets": assets}).encode()
        if parts[0] == "get":  # like GitHub, which redirects downloads to its storage
            return 302, {"Location": path.replace("/get/", "/storage/")}, b""
        if parts[0] == "storage":
            data = self.releases["/".join(parts[1:3]), "/".join(parts[3:-1])][parts[-1]]
            return 200, {}, data[:-1] + b"?" if self.corrupt else data
        repo = "/".join(parts[:2])
        if repo not in self.latest:
            return 404, {}, b""
        return 302, {"Location": f"{self.url}/{repo}/releases/tag/{self.latest[repo]}"}, b""

    @staticmethod
    def _go_release(version: str, data: bytes) -> dict:
        file = {"os": "linux", "arch": "amd64", "kind": "archive", "filename": f"{version}.tgz", "size": len(data)}
        source = {"os": "", "arch": "", "kind": "source", "filename": "src", "sha256": "", "size": 0}
        return {
            "version": version,
            "stable": "rc" not in version,
            "files": [source, file | {"sha256": hashlib.sha256(data).hexdigest()}],
        }

    def asked(self, start: str) -> int:
        return sum(path.startswith(start) for path, _ in self.requests)


# A tool to install from it

DEMO = """
[tool.demo]
repo = "me/demo"
asset = "demo-*-{os}-{arch}.tar.gz"
arch = { x86_64 = "amd64" }
man = ["man/*.1"]
completions = { zsh = { cmd = "demo completion zsh" }, bash = "demo.bash" }
"""


def demo(version: str) -> dict[str, bytes]:
    files = {"demo": program(f"demo {version}"), "man/demo.1": b"page", "man/README": b"", "demo.bash": b"complete"}
    build = tar({f"demo-{version}/{name}": data for name, data in files.items()})
    return {f"demo-{version}-linux-amd64.tar.gz": build, f"demo-{version}-darwin-amd64.tar.gz": b"", "SHA256SUMS": b""}


def run(home, command: str = "demo") -> str:
    worked, out, error = system.try_run([home / ".local/bin" / command, "--version"], 5)
    return out.strip() if worked else error


def row(dot, name: str, *args: str) -> str:
    return next(line for line in dot("status", name, *args).splitlines() if line.startswith(name))


class Repo:
    """A repository on disk that stands in for one on GitHub."""

    def __init__(self, folder):
        self.folder = folder
        folder.mkdir(parents=True)
        self.git("init", "--quiet", "-b", "main")

    def git(self, *args: str) -> str:
        who = ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
        return subprocess.run(
            ["git", "-C", self.folder, *who, *args], check=True, capture_output=True, text=True
        ).stdout

    def commit(self, text: str, tag: str | None = None) -> str:
        (self.folder / "file").write_text(text)
        self.git("add", ".")
        self.git("commit", "--quiet", "-m", text)
        if tag:
            self.git("tag", tag)
        return self.git("rev-parse", "HEAD")[:7]


NVM = '[tool.nvm]\nmethod = "git"\nrepo = "me/nvm"\nsetup = \'echo "$PWD" > set-up\'\nelsewhere = ["~/.nvm"]\n'


UV = """#!/bin/sh
# Stands in for uv: a file per tool in ~/uv-tools, holding its version, and in ~/uv-with for its extra packages.
# The files of the ones from a git repository are in ~/uv-files.
tools=$HOME/uv-tools with=$HOME/uv-with bin=$HOME/.local/bin
mkdir -p "$tools" "$with" "$bin"
echo "$*" >> "$HOME/uv-log"
case "$2" in
list)
    for f in "$tools"/*; do
        [ -f "$f" ] || continue
        name=$(basename "$f") more=
        [ "$3" = --show-with ] && [ -s "$with/$name" ] && more=" [with: $(cat "$with/$name")]"
        echo "$name v$(cat "$f")$more" && echo "- command"
    done ;;
dir) [ "$3" = --bin ] && echo "$bin" || echo "$HOME/uv-files" ;;
install)
    packages= last= url=
    for arg; do
        [ "$last" = --with ] && packages="$packages${packages:+, }$(echo "$arg" | sed 's/,/, /g')"
        last=$arg
    done
    case "$last" in
    *" @ git+"*)
        name=${last%% @ *} from=${last#* @ git+} version=0.1.0
        name=${name%%[*} url=${from%@*} ;;
    *==*) name=${last%%==*} version=${last#*==} ;;
    *@latest) name=${last%@latest} version=1.5 ;;
    esac
    [ "$version" = 99 ] && echo "error: there is no version of $name==99" >&2 && exit 1
    rm -rf "$HOME/uv-files/$name"
    if [ "$url" ]; then
        files=$HOME/uv-files/$name/lib/python3.14/site-packages
        git clone --quiet "$url" "$files" && git -C "$files" checkout --quiet "${from##*@}" || exit 1
        mkdir "$files/$name-$version.dist-info"
        printf '{"url": "%s", "vcs_info": {"commit_id": "%s"}}' "$url" "$(git -C "$files" rev-parse HEAD)" \\
            > "$files/$name-$version.dist-info/direct_url.json"
    fi
    echo "$version" > "$tools/$name" && echo "$packages" | grep . > "$with/$name"
    printf '#!/bin/sh\\necho %s %s\\n' "$name" "$version" > "$bin/$name" && chmod +x "$bin/$name" ;;
uninstall) rm -r "$tools/$3" "$bin/$3" && rm -rf "$HOME/uv-files/$3" ;;
esac
exit 0
"""
