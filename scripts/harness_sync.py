#!/usr/bin/env python3
"""harness-sync: keep the skills, MCP servers and global prompt of a few computers the same
through one WebDAV folder. Standard library only (python3 3.9 or newer); see SKILL.md."""

import argparse
import base64
import datetime
import hashlib
import io
import json
import os
import re
import shutil
import socket
import ssl
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path, PurePosixPath

VERSION = "0.1.1"
HOME = Path.home()
HERE = HOME / ".config" / "harness-sync"
CONFIG = HERE / "config.json"
STATE = HERE / "state.json"
BASE = HERE / "base.tar.gz"
BACKUPS = HERE / "backups"
ARCHIVE = "library.tar.gz"
MCP_FILE = "mcp.json"
NEVER = {".DS_Store", ".git", "__pycache__", ".magpie-library"}
DEFAULTS = {
    "library": "~/.config/harness-sync/skills",
    "agents": {"claude": "~/.claude/skills", "codex": "~/.codex/skills"},
    "skip_skills": [],
    "union_files": ["CHANGELOG.md"],
    "mcp_ignore": ["node_repl", "computer-use"],
    "prompt": {},
}


class Stop(Exception):
    """A failure to report in one line, not as a traceback."""


# ---------------------------------------------------------------- paths and config

def expand(path):
    return Path(os.path.expanduser(str(path)))


def tilde(path):
    path, home = str(path), str(HOME)
    if path == home or path.startswith(home + "/"):
        return "~" + path[len(home):]
    return path


def untilde(text):
    if isinstance(text, str) and text.startswith("~/"):
        return str(HOME) + text[1:]
    return text


def private_write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = path.with_name(path.name + ".hs-tmp")
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def load_config():
    if not CONFIG.exists():
        raise Stop(f"there is no {tilde(CONFIG)} yet: see 'First time on a computer' in SKILL.md")
    try:
        cfg = {**DEFAULTS, **json.loads(CONFIG.read_text())}
    except ValueError as err:
        raise Stop(f"{tilde(CONFIG)} is not valid JSON: {err}")
    if CONFIG.stat().st_mode & 0o077:
        CONFIG.chmod(0o600)
    for key, env in (("dav", "HARNESS_SYNC_DAV"), ("user", "HARNESS_SYNC_USER"),
                     ("password", "HARNESS_SYNC_PASSWORD")):
        if os.environ.get(env):
            cfg[key] = os.environ[env]
    if not cfg.get("dav"):
        raise Stop(f"{tilde(CONFIG)} names no WebDAV folder ('dav')")
    cfg["dav"] = cfg["dav"].rstrip("/") + "/"
    cfg["library"] = expand(cfg["library"])
    return cfg


def load_state():
    if not STATE.exists():
        return None
    try:
        return json.loads(STATE.read_text())
    except ValueError:
        raise Stop(f"{tilde(STATE)} is damaged; delete it and BASE, then sync with --join")


# ---------------------------------------------------------------- WebDAV

class _PasswordStaysHome(urllib.request.HTTPRedirectHandler):
    """OpenList can hand a download to the storage behind it: the password isn't sent there."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None and urllib.parse.urlsplit(newurl).netloc != urllib.parse.urlsplit(req.full_url).netloc:
            new.remove_header("Authorization")
        return new


class Dav:
    def __init__(self, cfg):
        self.root = cfg["dav"]
        self.host = urllib.parse.urlsplit(self.root).netloc
        self.auth = None
        if cfg.get("user"):
            pair = f"{cfg['user']}:{cfg.get('password', '')}".encode()
            self.auth = "Basic " + base64.b64encode(pair).decode()
        self.opener = urllib.request.build_opener(_PasswordStaysHome)

    def _call(self, method, name, data=None, headers=None):
        req = urllib.request.Request(self.root + urllib.parse.quote(name), data=data, method=method)
        if self.auth:
            req.add_header("Authorization", self.auth)
        for key, value in (headers or {}).items():
            req.add_header(key, value)
        for attempt in range(3):  # a dropped connection is tried again; every request here is safe to repeat
            try:
                with self.opener.open(req, timeout=60) as resp:
                    return resp.status, resp.read(), resp.headers
            except urllib.error.HTTPError as err:
                return err.code, b"", err.headers
            except (urllib.error.URLError, socket.timeout, ssl.SSLError, ConnectionError) as err:
                reason = getattr(err, "reason", err)
                time.sleep(1 + attempt)
        raise Stop(f"can't reach the WebDAV server {self.host} (tried 3 times): {reason}")

    def _fail(self, status, what):
        if status == 401:
            raise Stop(f"the WebDAV server {self.host} refused the user name or password (401)")
        raise Stop(f"WebDAV {what}: HTTP {status}")

    def get(self, name):
        status, body, headers = self._call("GET", name)
        if status == 404:
            return None, None
        if status != 200:
            self._fail(status, f"reading {name}")
        return body, headers.get("ETag")

    def etag(self, name):
        status, _, headers = self._call("HEAD", name)
        if status == 404:
            return None
        if status != 200:
            self._fail(status, f"checking {name}")
        return headers.get("ETag")

    def ensure_folder(self):
        status, _, _ = self._call("PROPFIND", "", headers={"Depth": "0"})
        if status == 404:
            status, _, _ = self._call("MKCOL", "")
            if status not in (201, 405):
                self._fail(status, "making the folder")
        elif status not in (200, 207):
            self._fail(status, "opening the folder")

    def put(self, name, data, etag):
        # Some servers (OpenList among them) ignore If-Match: look again just before writing.
        if self.etag(name) != etag:
            raise Stop("another computer synced while this one was syncing; run sync again")
        headers = {"Content-Type": "application/octet-stream"}
        if etag:
            headers["If-Match"] = etag
        status, _, _ = self._call("PUT", name, data, headers)
        if status == 412:
            raise Stop("another computer synced at the same moment; run sync again")
        if status not in (200, 201, 204):
            self._fail(status, f"writing {name}")


# ---------------------------------------------------------------- the library

def keep(name):
    return name not in NEVER and not name.endswith((".pyc", ".conflict", ".hs-tmp"))


def scan(lib, skip):
    """Every regular file of every skill folder in the library: path -> (bytes, mode)."""
    files, odd = {}, []
    if not lib.is_dir():
        return files, odd
    for skill in sorted(lib.iterdir()):
        if skill.name.startswith(".") or skill.name in skip or not keep(skill.name) or not skill.is_dir():
            continue
        if skill.is_symlink():
            odd.append(skill.name)
            continue
        for root, dirs, names in os.walk(skill):
            dirs[:] = sorted(d for d in dirs if keep(d))
            for name in sorted(names) + [d for d in dirs if Path(root, d).is_symlink()]:
                path = Path(root, name)
                rel = path.relative_to(lib).as_posix()
                if path.is_symlink():
                    if keep(name):
                        odd.append(rel)
                elif keep(name) and path.is_file():
                    files[rel] = (path.read_bytes(), 0o755 if path.stat().st_mode & 0o111 else 0o644)
    return files, odd


def pack(files):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for rel in sorted(files):
            data, mode = files[rel]
            info = tarfile.TarInfo(rel)
            info.size, info.mode, info.mtime = len(data), mode, 0
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def unpack(blob, skip, what):
    files = {}
    if not blob:
        return files
    try:
        with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as tar:
            for member in tar:
                parts = PurePosixPath(member.name).parts
                if (not member.isfile() or member.name.startswith("/") or ".." in parts or len(parts) < 2
                        or parts[0] in skip or not all(keep(p) for p in parts)):
                    continue
                files[member.name] = (tar.extractfile(member).read(), 0o755 if member.mode & 0o111 else 0o644)
    except (tarfile.TarError, OSError, EOFError) as err:
        raise Stop(f"{what} can't be read ({err}); nothing was changed")
    return files


def digest(value):
    return hashlib.sha256(value[0]).hexdigest() + oct(value[1]) if value else ""


def merge(rel, base, mine, theirs, union):
    """Three-way text merge with git merge-file; None when it can't be done cleanly."""
    for text in (base[0], mine[0], theirs[0]):
        if b"\0" in text:
            return None
        try:
            text.decode("utf-8")
        except UnicodeDecodeError:
            return None
    git = shutil.which("git")
    if not git:
        return None
    with tempfile.TemporaryDirectory() as tmp:
        paths = []  # the folder's copy first: with --union its new lines come first, roughly in time order
        for label, text in (("theirs", theirs[0]), ("base", base[0]), ("mine", mine[0])):
            paths.append(os.path.join(tmp, label))
            with open(paths[-1], "wb") as f:
                f.write(text)
        union_flag = ["--union"] if PurePosixPath(rel).name in union else []
        done = subprocess.run([git, "merge-file", "-p", *union_flag, *paths], capture_output=True)
    if done.returncode != 0:
        return None
    return done.stdout, (0o755 if (mine[1] | theirs[1]) & 0o111 else 0o644)


# ---------------------------------------------------------------- MCP servers

def find_bin(name):
    """The native installers put claude and codex in ~/.local/bin, which a non-interactive shell's PATH
    often lacks and where an older npm copy on the PATH can't compete: that one first."""
    native = HOME / ".local" / "bin" / name
    return str(native) if native.exists() else shutil.which(name)


def codex_toml():
    return Path(os.environ.get("CODEX_HOME") or HOME / ".codex") / "config.toml"


def canon(d):
    """One shape for a server, whichever agent it came from; this computer's home folder becomes ~."""
    kind = d.get("type") or ("stdio" if d.get("command") else "http")
    if kind == "streamable_http":
        kind = "http"
    out = {"type": kind}
    if kind == "stdio":
        out["command"] = tilde(d.get("command") or "")
        if d.get("args"):
            out["args"] = [tilde(a) if isinstance(a, str) and a.startswith(str(HOME) + "/") else a
                           for a in d["args"]]
        if d.get("env"):
            out["env"] = dict(sorted(d["env"].items()))
    else:
        out["url"] = d.get("url") or ""
        headers = d.get("headers") or d.get("http_headers")
        if headers:
            out["headers"] = dict(sorted(headers.items()))
    return out


def native(d):
    d = json.loads(json.dumps(d))
    if "command" in d:
        d["command"] = untilde(d["command"])
    if "args" in d:
        d["args"] = [untilde(a) for a in d["args"]]
    return d


def read_claude_json():
    path = HOME / ".claude.json"
    for attempt in range(3):
        try:
            return json.loads(path.read_text())
        except FileNotFoundError:
            return {}
        except ValueError:  # caught mid-write by a running Claude Code
            time.sleep(0.5)
    raise Stop(f"{tilde(path)} can't be read as JSON right now; run it again")


def codex_servers():
    exe, toml = find_bin("codex"), codex_toml()
    if not exe or not toml.exists():
        return {}
    pattern = r'^\[mcp_servers\.("?)([^\]".]+)\1\]\s*$'
    names = {m.group(2) for m in re.finditer(pattern, toml.read_text(), re.M)}
    done = subprocess.run([exe, "mcp", "list", "--json"], capture_output=True, text=True)
    if done.returncode:
        raise Stop("'codex mcp list --json' failed: " + (done.stderr or done.stdout).strip()[-200:])
    found = {}
    for server in json.loads(done.stdout or "[]"):
        name, transport = server.get("name"), server.get("transport") or {}
        if name not in names:
            continue  # a plugin's server, not one of config.toml's
        if transport.get("type") == "stdio":
            found[name] = canon({"type": "stdio", "command": transport.get("command"),
                                 "args": transport.get("args"), "env": transport.get("env")})
        elif transport.get("type") in ("streamable_http", "http"):
            found[name] = canon({"type": "http", "url": transport.get("url"),
                                 "headers": transport.get("http_headers")})
    return found


def read_mcp(cfg):
    """What each agent this computer syncs has now: agent -> {name: definition}."""
    ignore, actual = set(cfg["mcp_ignore"]), {}
    if "claude" in cfg["agents"] and find_bin("claude"):
        servers = read_claude_json().get("mcpServers") or {}
        actual["claude"] = {n: canon(d) for n, d in servers.items() if n not in ignore}
    if "codex" in cfg["agents"] and find_bin("codex"):
        actual["codex"] = {n: d for n, d in codex_servers().items() if n not in ignore}
    return actual


def scrub(text, definition):
    for secret in list((definition.get("headers") or {}).values()) + list((definition.get("env") or {}).values()):
        if isinstance(secret, str) and len(secret) > 3:
            text = text.replace(secret, "<hidden>")
    return text


def claude_set(name, definition):
    exe = find_bin("claude")
    subprocess.run([exe, "mcp", "remove", name, "--scope", "user"], capture_output=True)
    done = subprocess.run([exe, "mcp", "add-json", name, json.dumps(native(definition)), "--scope", "user"],
                          capture_output=True, text=True)
    return scrub((done.stderr or done.stdout).strip()[-200:], definition) if done.returncode else None


def toml_key(key):
    return key if re.fullmatch(r"[A-Za-z0-9_-]+", key) else json.dumps(key)


def codex_set(name, definition):
    exe, d = find_bin("codex"), native(definition)
    subprocess.run([exe, "mcp", "remove", name], capture_output=True)
    if d["type"] == "stdio":
        cmd = [exe, "mcp", "add", name]
        for key, value in (d.get("env") or {}).items():
            cmd += ["--env", f"{key}={value}"]
        cmd += ["--", d["command"], *d.get("args", [])]
    elif d["type"] == "http":
        cmd = [exe, "mcp", "add", name, "--url", d["url"]]
    else:
        return f"Codex takes no {d['type']} servers"
    done = subprocess.run(cmd, capture_output=True, text=True)
    if done.returncode:
        return scrub((done.stderr or done.stdout).strip()[-200:], definition)
    if d.get("headers"):  # codex mcp add has no option for headers: write that table here
        toml = codex_toml()
        header = f"[mcp_servers.{toml_key(name)}.http_headers]"
        kept, inside = [], False
        for line in toml.read_text().splitlines():
            if line.strip().startswith("["):
                inside = line.strip() == header
            if not inside:
                kept.append(line)
        while kept and not kept[-1].strip():
            kept.pop()
        block = [header] + [f"{toml_key(k)} = {json.dumps(v)}" for k, v in d["headers"].items()]
        toml.write_text("\n".join(kept + [""] + block) + "\n")
    return None


def mcp_bytes(doc):
    return (json.dumps(doc, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode()


# ---------------------------------------------------------------- planning

class Plan:
    def __init__(self):
        self.notes = []       # (group, text), shown to the user
        self.write = {}       # path -> (bytes, mode), or None to delete here
        self.beside = {}      # path -> the folder's copy, put here as <path>.conflict
        self.out = {}         # the library the folder holds after this sync
        self.base = {}        # what this computer remembers as agreed
        self.conflicts = {}   # path -> digest of the folder's copy
        self.mcp_doc = {"servers": {}}
        self.mcp_base = {}
        self.mcp_todo = []    # (agent, name, definition)
        self.mcp_old = {}     # agent -> {name: definition replaced here}

    def note(self, group, text):
        self.notes.append((group, text))


def plan_files(plan, lib, base, local, remote, old_conflicts, prune, joining, union, keep_here=False):
    plan.out = dict(remote)
    for rel in sorted(base.keys() | local.keys() | remote.keys()):
        b, mine, theirs = base.get(rel), local.get(rel), remote.get(rel)
        if rel in old_conflicts:
            if (lib / (rel + ".conflict")).exists():
                plan.conflicts[rel] = digest(theirs)
                if b is not None:
                    plan.base[rel] = b
                if theirs is not None and digest(theirs) != old_conflicts[rel]:
                    plan.beside[rel] = theirs
                plan.note("conflict, still open", rel)
                continue
            b = theirs  # merged by hand here: this computer's copy goes up
        if mine == theirs:
            if mine is not None:
                plan.base[rel] = mine
        elif joining and mine is not None and theirs is not None:
            if keep_here:
                plan.out[rel], plan.base[rel] = mine, mine
                plan.note("to the folder (joining, this computer's copy)", rel)
            else:
                plan.write[rel], plan.base[rel] = theirs, theirs
                plan.note("from the folder (joining)", rel)
        elif mine == b:  # changed in the folder only
            if theirs is None:
                if prune:
                    plan.write[rel] = None
                    plan.note("deleted here", rel)
                else:
                    plan.base[rel] = mine
                    plan.note("deleted in the folder, kept here (--prune deletes it)", rel)
            else:
                plan.write[rel], plan.base[rel] = theirs, theirs
                plan.note("from the folder", rel)
        elif theirs == b:  # changed here only
            if mine is None:
                if prune:
                    plan.out.pop(rel, None)
                    plan.note("deleted in the folder", rel)
                else:
                    plan.base[rel] = theirs
                    plan.note("deleted here, kept in the folder (--prune deletes it)", rel)
            else:
                plan.out[rel], plan.base[rel] = mine, mine
                plan.note("to the folder", rel)
        elif theirs is None:
            plan.out[rel], plan.base[rel] = mine, mine
            plan.note("edited here, deleted in the folder: sent back", rel)
        elif mine is None:
            plan.write[rel], plan.base[rel] = theirs, theirs
            plan.note("deleted here, edited in the folder: put back", rel)
        else:
            merged = merge(rel, b, mine, theirs, union) if b is not None else None
            if merged is not None:
                plan.write[rel] = plan.out[rel] = plan.base[rel] = merged
                plan.note("merged", rel)
            else:
                plan.beside[rel], plan.conflicts[rel] = theirs, digest(theirs)
                if b is not None:
                    plan.base[rel] = b
                plan.note("conflict", rel)
    for rel in list(plan.write) + list(plan.beside):
        top = lib / PurePosixPath(rel).parts[0]
        if top.is_symlink():
            plan.write.pop(rel, None)
            plan.beside.pop(rel, None)
            plan.note("left alone: the skill folder here is a link", rel)


def plan_mcp(plan, cfg, actual, remote_doc, base, joining):
    servers = (remote_doc or {}).get("servers") or {}
    ignore = set(cfg["mcp_ignore"])
    names = sorted(set(servers) | {n for defs in actual.values() for n in defs})
    for name in names:
        if name in ignore:  # not this computer's to sync; another computer's entry rides along
            if name in servers:
                plan.mcp_doc["servers"][name] = servers[name]
            continue
        entry = servers.get(name) or {}
        theirs = entry.get("def")
        mine = next((defs[name] for defs in actual.values() if name in defs), None)
        had = set(entry.get("agents") or [])
        agents = sorted(had | {a for a, defs in actual.items() if name in defs})
        conflict = False
        if theirs is None or mine is None or mine == theirs:
            final = theirs if theirs is not None else mine
            if theirs is None:
                plan.note("MCP to the folder", name)
        elif joining or mine == base.get(name):
            final = theirs
        elif theirs == base.get(name):
            final = mine
            plan.note("MCP to the folder", name)
        else:
            final, conflict = theirs, True
            plan.note("MCP conflict: each side keeps its own", name)
        if theirs is not None and set(agents) != had:
            plan.note("MCP to the folder", f"{name}: also for {', '.join(sorted(set(agents) - had))}")
        plan.mcp_doc["servers"][name] = {"def": final, "agents": agents}
        plan.mcp_base[name] = base.get(name) if conflict else final
        here = mine if conflict else final
        for agent in agents:
            if agent not in actual or actual[agent].get(name) == here:
                continue
            if conflict and name in actual[agent]:
                continue
            plan.mcp_todo.append((agent, name, here))
            if name in actual[agent]:
                plan.mcp_old.setdefault(agent, {})[name] = actual[agent][name]
            plan.note("MCP " + ("changed" if name in actual[agent] else "added"), f"{name} → {agent}")


def plan_links(cfg, extra=()):
    """Links to add and to remove. A skill no agent here has yet goes to every agent;
    one some agent already has stays as this computer chose."""
    lib, skip = cfg["library"], set(cfg["skip_skills"])
    names = {p.name for p in lib.iterdir() if p.is_dir() and not p.name.startswith(".")} if lib.is_dir() else set()
    names = sorted((names | set(extra)) - skip)
    folders = {a: expand(d) for a, d in cfg["agents"].items() if expand(d).is_dir()}
    roots = {str(lib), os.path.realpath(lib)}
    add, remove = [], []
    for agent, folder in folders.items():
        for entry in sorted(folder.iterdir()):
            if not entry.is_symlink():
                continue
            target = os.readlink(entry)
            target = os.path.normpath(target if os.path.isabs(target) else os.path.join(folder, target))
            if any(target.startswith(r + os.sep) for r in roots) and not os.path.exists(target) \
                    and PurePosixPath(target).name not in extra:
                remove.append((agent, entry))
    for name in names:
        if any((f / name).exists() or (f / name).is_symlink() for f in folders.values()):
            continue
        add += [(agent, folder / name, lib / name) for agent, folder in folders.items()]
    return add, remove


def plan_prompt(cfg):
    p, todo = cfg.get("prompt") or {}, []
    if not p.get("core"):
        return todo
    core = cfg["library"] / p["core"]
    if p.get("claude"):
        path, line = expand(p["claude"]), "@" + tilde(core)
        lines = [x.strip() for x in path.read_text().splitlines()] if path.is_file() else []
        if line not in lines:
            todo.append(("import", path, core))
    if p.get("codex"):
        path = expand(p["codex"])
        if not (path.is_symlink() and os.path.realpath(path) == os.path.realpath(core)):
            todo.append(("link", path, core))
    return todo


# ---------------------------------------------------------------- doing it

def backup(path, backup_dir, rel):
    dest = backup_dir / rel
    dest.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if path.is_symlink():
        dest.with_name(dest.name + ".link").write_text(os.readlink(path) + "\n")
    elif path.exists():
        shutil.copy2(path, dest)


def put_here(lib, rel, value, backup_dir):
    path = lib / rel
    if path.exists() or path.is_symlink():
        backup(path, backup_dir, "library/" + rel)
    if value is None:
        if path.exists() or path.is_symlink():
            path.unlink()
        parent = path.parent
        while parent != lib and parent.is_dir() and not any(parent.iterdir()):
            parent.rmdir()
            parent = parent.parent
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".hs-tmp")
    tmp.write_bytes(value[0])
    tmp.chmod(value[1])
    os.replace(tmp, path)


def apply_links_and_prompt(cfg, plan, backup_dir, apply, extra=()):
    add, remove = plan_links(cfg, extra)
    for agent, entry in remove:
        plan.note("link removed (its skill is gone)", f"{agent}: {entry.name}")
        if apply:
            entry.unlink()
    for agent, entry, target in add:
        plan.note("link added", f"{agent}: {entry.name}")
        if apply:
            entry.symlink_to(target)
    for kind, path, core in plan_prompt(cfg):
        if not core.is_file() and apply:
            plan.note("prompt left alone: the core file is missing", tilde(core))
            continue
        plan.note("prompt", f"{tilde(path)} → " + ("@" + tilde(core) if kind == "import" else "link to " + tilde(core)))
        if not apply:
            continue
        if path.exists() or path.is_symlink():
            backup(path, backup_dir, "prompt/" + path.name)
            path.unlink()
        path.parent.mkdir(parents=True, exist_ok=True)
        if kind == "import":
            path.write_text("@" + tilde(core) + "\n")
        else:
            path.symlink_to(core)


def show(plan, mode, backup_dir):
    if not plan.notes:
        print("Nothing to sync: this computer and the folder agree.")
        return
    order, groups = [], {}
    for group, text in plan.notes:
        if group not in groups:
            order.append(group)
            groups[group] = []
        groups[group].append(text)
    for group in order:
        items = groups[group]
        print(f"{group} ({len(items)})")
        for text in items[:30]:
            print(f"  {text}")
        if len(items) > 30:
            print(f"  … and {len(items) - 30} more")
    if mode == "status":
        print("Nothing was written: this is what sync would do.")
    elif backup_dir.exists():
        print(f"What was replaced here is kept in {tilde(backup_dir)}")
    if plan.conflicts:
        print(f"{len(plan.conflicts)} conflict(s): each file stays as it is here, with the folder's copy beside it "
              "as <file>.conflict. Merge by hand, delete the .conflict file, then sync again.")


def run(mode, prune=False, join=False, keep_here=False):
    cfg = load_config()
    lib = cfg["library"]
    skip = set(cfg["skip_skills"])
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    backup_dir = BACKUPS / stamp
    plan = Plan()
    if mode == "link":
        apply_links_and_prompt(cfg, plan, backup_dir, apply=True)
        show(plan, mode, backup_dir)
        return 0

    dav = Dav(cfg)
    blob, etag = dav.get(ARCHIVE)
    mcp_blob, mcp_etag = dav.get(MCP_FILE)
    state = load_state()
    first = state is None
    joining = first and (blob is not None or mcp_blob is not None)
    if joining and mode == "sync" and not join:
        mode = "refuse"
    remote = unpack(blob, skip, "the library in the folder")
    try:
        remote_doc = json.loads(mcp_blob) if mcp_blob else {"servers": {}}
    except ValueError:
        raise Stop(f"{MCP_FILE} in the folder is not valid JSON; nothing was changed")
    base = {} if first else unpack(BASE.read_bytes() if BASE.exists() else b"", skip, "this computer's last sync")
    local, odd = scan(lib, skip)
    for rel in odd:
        plan.note("left out: links are not synced", rel)
    plan_files(plan, lib, base, local, remote, (state or {}).get("conflicts") or {}, prune, joining,
               set(cfg["union_files"]), keep_here)
    actual = read_mcp(cfg)
    plan_mcp(plan, cfg, actual, remote_doc, {} if first else (state.get("mcp") or {}), joining)

    new_skills = {PurePosixPath(r).parts[0] for r, v in plan.write.items() if v is not None}
    if mode != "sync":
        apply_links_and_prompt(cfg, plan, backup_dir, apply=False, extra=new_skills)
        show(plan, "status", backup_dir)
        if mode == "refuse":
            raise Stop("this computer hasn't synced before and the folder already holds a library. "
                       "Read the list above, then run 'sync --join': where they differ, the folder's copy wins "
                       "and the copy here is kept in backups. If the copies here are the newer ones, "
                       "'sync --join --keep-here' sends them up instead.")
        if joining:
            print("This computer hasn't synced before: 'sync --join' does the above "
                  "('--keep-here' sends this computer's copies up where they differ).")
        return 0

    lib.mkdir(parents=True, exist_ok=True)
    for rel, value in sorted(plan.write.items()):
        put_here(lib, rel, value, backup_dir)
    for rel, value in sorted(plan.beside.items()):
        put_here(lib, rel + ".conflict", value, backup_dir)
    new_doc = plan.mcp_doc
    if plan.out != remote or new_doc != remote_doc:
        dav.ensure_folder()
    if plan.out != remote:
        dav.put(ARCHIVE, pack(plan.out), etag)
    if new_doc != remote_doc:
        dav.put(MCP_FILE, mcp_bytes(new_doc), mcp_etag)
    if plan.mcp_old:
        private_write(backup_dir / "mcp-replaced.json", mcp_bytes(plan.mcp_old))
    for agent, name, definition in plan.mcp_todo:
        error = (claude_set if agent == "claude" else codex_set)(name, definition)
        if error:
            plan.note("MCP failed", f"{name} → {agent}: {error}")
    apply_links_and_prompt(cfg, plan, backup_dir, apply=True)
    private_write(BASE, pack(plan.base))
    private_write(STATE, json.dumps({
        "version": 1,
        "synced": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "computer": socket.gethostname(),
        "mcp": plan.mcp_base,
        "conflicts": plan.conflicts,
    }, indent=1, ensure_ascii=False).encode())
    show(plan, mode, backup_dir)
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="harness-sync", description=__doc__.splitlines()[0])
    parser.add_argument("--version", action="version", version=VERSION)
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name, text in (("status", "what sync would do; writes nothing"),
                       ("sync", "pull, merge, push, then fix links and prompt pointers")):
        cmd = sub.add_parser(name, help=text)
        cmd.add_argument("--prune", action="store_true", help="carry deletions too")
        cmd.add_argument("--join", action="store_true",
                         help="first sync on this computer: where they differ, the folder's copy wins")
        cmd.add_argument("--keep-here", action="store_true",
                         help="with --join: where they differ, this computer's copy goes up instead")
    sub.add_parser("link", help="only fix links and prompt pointers here; no network")
    args = parser.parse_args(argv)
    try:
        return run(args.cmd, getattr(args, "prune", False), getattr(args, "join", False),
                   getattr(args, "keep_here", False))
    except Stop as err:
        sys.stdout.flush()
        print(f"harness-sync: {err}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
