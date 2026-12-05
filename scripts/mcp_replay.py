#!/usr/bin/env python3
"""Replay the recorded Forgia authoring flow over MCP (stdlib only).

Usage: python3 -I scripts/mcp_replay.py --project-root DIR --recorded DIR

Starts `$FORGIA_BIN mcp serve --authoring --project-root DIR`, speaks JSON-RPC
over stdio and writes the recorded example into DIR/.forgia. The recorded files
are the INPUT of this replay. After all writes, every artifact is read back
through the server and checked (see verify_readback). No model, no network.
Exits 0 only if every step behaves exactly as expected.
"""
import argparse
import hashlib
import json
import os
import queue
import subprocess
import sys
import threading

READ_TIMEOUT = 30  # seconds to wait for each server response
VERSION_HINT = "requires Forgia v0.8.0+ (authoring tools missing)"

EXPECTED_TOOLS = sorted(
    [
        "forgia_vault_init",
        "forgia_vault_authoring_context",
        "forgia_vault_architecture_get",
        "forgia_vault_architecture_write",
        "forgia_vault_context_get",
        "forgia_vault_context_write",
        "forgia_vault_fd_create",
        "forgia_vault_fd_get",
        "forgia_vault_fd_list",
        "forgia_vault_fd_update",
        "forgia_vault_sdd_create",
        "forgia_vault_sdd_get",
        "forgia_vault_sdd_list",
        "forgia_vault_sdd_update",
        "forgia_vault_validate",
    ]
)
ARCH_FILES = [
    "system-context.yaml",
    "containers.yaml",
    "technology-decisions.yaml",
    "quality-attributes.yaml",
    "constraints.yaml",
    "glossary.yaml",
]
CONTEXT = "tasks"
FD_ID = "FD-001"
FD_TITLE = "Task list"
FD_AUTHOR = "example-author"
FD_REVIEWER = "example-reviewer (synthetic)"
SDD_TITLE = "Task commands"


class Fail(Exception):
    pass


class VersionFail(Fail):
    """initialize or tools/list failed, or the authoring tools are missing."""


def check(cond, msg):
    if not cond:
        raise Fail(msg)


class Client:
    def __init__(self, forgia, root, stderr_path=None):
        self.stderr_path = stderr_path
        self.stderr_fh = open(stderr_path, "w") if stderr_path else subprocess.DEVNULL
        self.proc = subprocess.Popen(
            [forgia, "mcp", "serve", "--authoring", "--project-root", root],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=self.stderr_fh,
            text=True,
        )
        self.lines = queue.Queue()
        threading.Thread(target=self._pump, daemon=True).start()
        self.next_id = 0

    def _pump(self):
        for line in self.proc.stdout:
            self.lines.put(line)
        self.lines.put(None)  # EOF

    def readline(self, what):
        try:
            line = self.lines.get(timeout=READ_TIMEOUT)
        except queue.Empty:
            raise Fail("timeout: no response from the server within %ds during %s" % (READ_TIMEOUT, what))
        if line is None:
            code = self.proc.poll()
            raise Fail("server closed stdout during %s (exit status %s)" % (what, code))
        return line

    def stderr_tail(self, n=20):
        if not self.stderr_path:
            return ""
        try:
            self.stderr_fh.flush()
            with open(self.stderr_path, encoding="utf-8", errors="replace") as fh:
                return "".join(fh.readlines()[-n:])
        except OSError:
            return ""

    def send(self, obj):
        self.proc.stdin.write(json.dumps(obj) + "\n")
        self.proc.stdin.flush()

    def rpc(self, method, params=None):
        self.next_id += 1
        self.send({"jsonrpc": "2.0", "id": self.next_id, "method": method, "params": params or {}})
        line = self.readline(method)
        try:
            msg = json.loads(line)
        except ValueError:
            raise Fail("%s: server sent a non-JSON line: %r" % (method, line[:200]))
        check(isinstance(msg, dict) and msg.get("id") == self.next_id,
              "%s: unexpected response %r" % (method, line[:200]))
        return msg

    def tool(self, name, args, expect_error=None):
        msg = self.rpc("tools/call", {"name": name, "arguments": args})
        check("result" in msg, "%s: protocol error %s" % (name, msg.get("error")))
        result = msg["result"]
        payload = json.loads(result["content"][0]["text"])
        if expect_error is not None:
            check(result.get("isError"), "%s: expected error '%s' but the call succeeded" % (name, expect_error))
            code = payload.get("error", {}).get("code")
            check(code == expect_error, "%s: expected error '%s', got '%s'" % (name, expect_error, code))
            return payload
        check(not result.get("isError"), "%s failed: %s" % (name, payload))
        return payload

    def close(self):
        try:
            self.proc.stdin.close()
            self.proc.wait(timeout=10)
        except Exception:
            self.proc.kill()
        if self.stderr_path:
            self.stderr_fh.close()


def read(path):
    with open(path, encoding="utf-8", newline="") as fh:
        return fh.read()


def body_of(text):
    """Markdown body without the frontmatter block."""
    if text.startswith("---\n"):
        end = text.find("\n---\n", 4)
        check(end != -1, "unterminated frontmatter in recorded file")
        return text[end + 5 :].lstrip("\n")
    return text


def find_one(directory, prefix):
    names = sorted(n for n in os.listdir(directory) if n.startswith(prefix) and n.endswith(".md"))
    check(len(names) == 1, "expected exactly one %s*.md in %s, found %s" % (prefix, directory, names))
    return os.path.join(directory, names[0])


def run(c, recorded):
    rec = os.path.join(recorded, ".forgia")

    try:
        init = c.rpc(
            "initialize",
            {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "mcp_replay", "version": "1"}},
        )
        check("result" in init, "initialize failed: %s" % init)
    except Fail as e:
        raise VersionFail("initialize failed: %s" % e)
    c.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
    print("ok initialize (%s)" % init["result"].get("serverInfo", {}).get("version", "?"))

    try:
        names = sorted(t["name"] for t in c.rpc("tools/list")["result"]["tools"])
    except (Fail, KeyError, TypeError) as e:
        raise VersionFail("tools/list failed: %s" % e)
    if names != EXPECTED_TOOLS:
        missing = sorted(set(EXPECTED_TOOLS) - set(names))
        extra = sorted(set(names) - set(EXPECTED_TOOLS))
        raise VersionFail("tool set differs: missing=%s unexpected=%s" % (missing, extra))
    print("ok tools/list: exactly 15 authoring tools")

    r = c.tool("forgia_vault_init", {"project_name": "Tasks", "document_language": "en"})
    check(r.get("created") is True and r.get("ready") is True, "vault_init: unexpected result %s" % r)
    print("ok forgia_vault_init")

    ctx = c.tool("forgia_vault_authoring_context", {"kind": "architecture"})
    check(ctx.get("documents"), "authoring_context returned no documents")
    paths = [d["path"] for d in ctx["documents"]]
    check(".forgia/constitution.md" in paths, "authoring_context: constitution missing")
    print("ok forgia_vault_authoring_context(architecture): %d documents" % len(paths))

    sent = {}  # artifact path -> exact content sent to the server
    got = c.tool("forgia_vault_architecture_get", {})
    revs = {a["path"]: a["revision"] for a in got["artifacts"]}
    for name in ARCH_FILES:
        check("architecture/" + name in revs, "architecture_get: slot %s missing" % name)
        content = read(os.path.join(rec, "architecture", name))
        sent["architecture/" + name] = content
        w = c.tool(
            "forgia_vault_architecture_write",
            {
                "path": "architecture/" + name,
                "content": content,
                "expected_revision": revs["architecture/" + name],
                "mode": "initialize",
            },
        )
        check(w["path"] == "architecture/" + name, "architecture_write: wrong path %s" % w)
    print("ok architecture_write x6")

    cur = c.tool("forgia_vault_context_get", {"name": CONTEXT})
    slot = cur["artifacts"][0]
    check(slot["revision"] == "absent", "context %s should be absent before writing" % CONTEXT)
    ctx_content = read(os.path.join(rec, "contexts", CONTEXT + ".yaml"))
    sent["contexts/%s.yaml" % CONTEXT] = ctx_content
    c.tool(
        "forgia_vault_context_write",
        {
            "name": CONTEXT,
            "content": ctx_content,
            "expected_revision": "absent",
            "mode": "initialize",
        },
    )
    print("ok context_write")

    fd_body = body_of(read(find_one(os.path.join(rec, "fd"), FD_ID)))
    fd = c.tool("forgia_vault_fd_create", {"id": FD_ID, "title": FD_TITLE, "author": FD_AUTHOR, "body": fd_body})
    check(fd["id"] == FD_ID, "fd_create: unexpected id %s" % fd["id"])
    # SYNTHETIC approval: nobody reviewed this FD. It only unlocks sdd_create in the example.
    upd = c.tool(
        "forgia_vault_fd_update",
        {
            "id": FD_ID,
            "expected_revision": fd["revision"],
            "status": "approved",
            "reviewed": True,
            "reviewer": FD_REVIEWER,
        },
    )
    check(upd["revision"] != fd["revision"], "fd_update did not change the FD")
    print("ok fd_create + fd_update (synthetic approval)")

    sdd_body = body_of(read(find_one(os.path.join(rec, "sdd", FD_ID), "SDD-001")))
    sdd = c.tool("forgia_vault_sdd_create", {"fd": FD_ID, "title": SDD_TITLE, "body": sdd_body})
    check(sdd["id"] == "SDD-001", "sdd_create: unexpected id %s" % sdd["id"])
    print("ok sdd_create -> %s" % sdd["path"])

    v = c.tool("forgia_vault_validate", {"fd": FD_ID})
    files = v.get("files") or []
    check(files and all(f.get("valid") is True for f in files), "vault_validate: not valid: %s" % v)
    print("ok forgia_vault_validate: valid")

    # A stale expected_revision must conflict and change nothing.
    before = c.tool("forgia_vault_architecture_get", {})
    stale = "0" * 64
    c.tool(
        "forgia_vault_architecture_write",
        {
            "path": "architecture/glossary.yaml",
            "content": "terms: []\n",
            "expected_revision": stale,
            "mode": "update",
        },
        expect_error="conflict",
    )
    after = c.tool("forgia_vault_architecture_get", {})
    check(before == after, "stale write changed the architecture")
    print("ok stale expected_revision -> conflict, nothing changed")

    verify_readback(c, recorded, sent, fd_body, sdd_body)
    return sdd["path"]


def sha256_file(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def verify_readback(c, recorded, sent, fd_body, sdd_body):
    """Read every artifact back through the server and compare with what was sent.

    The recorded files are the replay input, so comparing them with themselves
    proves nothing. This checks that the server stores and returns exactly what
    it was given, and that each revision it reports is the sha256 of the bytes
    it wrote to disk in the temp project.
    """
    project = c.project_root
    n = 0

    def disk_hash(rel):
        return sha256_file(os.path.join(project, ".forgia", rel))

    # Architecture and context: content returned must equal content sent, exactly.
    arch = {a["path"]: a for a in c.tool("forgia_vault_architecture_get", {})["artifacts"]}
    for path in sorted(p for p in sent if p.startswith("architecture/")):
        a = arch.get(path)
        check(a is not None, "readback: %s missing from architecture_get" % path)
        check(a["content"] == sent[path], "readback: %s returned content differs from what was sent" % path)
        check(a["revision"] == disk_hash(path), "readback: %s revision is not sha256 of the file on disk" % path)
        n += 1
    ctx = c.tool("forgia_vault_context_get", {"name": CONTEXT})["artifacts"][0]
    cpath = "contexts/%s.yaml" % CONTEXT
    check(ctx["content"] == sent[cpath], "readback: %s returned content differs from what was sent" % cpath)
    check(ctx["revision"] == disk_hash(cpath), "readback: %s revision is not sha256 of the file on disk" % cpath)
    n += 1

    # FD: the body is returned exactly as sent. The frontmatter holds the fields we
    # sent plus `created`, which the server stamps (server-owned, ignored here
    # except that it must be present). `status`, `reviewed` and `reviewer` are
    # set by our fd_update call, not stamped by the server on its own.
    fd = c.tool("forgia_vault_fd_get", {"id": FD_ID})
    check(fd["body"] == fd_body, "readback: FD body differs from what was sent")
    fm = fd["frontmatter"]
    expect = {"id": FD_ID, "title": FD_TITLE, "author": FD_AUTHOR, "status": "approved",
              "reviewed": True, "reviewer": FD_REVIEWER}
    for k, v in expect.items():
        check(fm.get(k) == v, "readback: FD frontmatter %s is %r, sent %r" % (k, fm.get(k), v))
    check(fm.get("created"), "readback: FD has no server-stamped created field")
    check(fd["revision"] == disk_hash("fd/%s.md" % FD_ID), "readback: FD revision is not sha256 of the file on disk")
    n += 1

    # SDD: same rule. Server-owned: `created`, and `status: planned` (set by sdd_create).
    sdd = c.tool("forgia_vault_sdd_get", {"fd": FD_ID, "id": "SDD-001"})
    check(sdd["body"] == sdd_body, "readback: SDD body differs from what was sent")
    fm = sdd["frontmatter"]
    for k, v in {"id": "SDD-001", "fd": FD_ID, "title": SDD_TITLE, "status": "planned"}.items():
        check(fm.get(k) == v, "readback: SDD frontmatter %s is %r, expected %r" % (k, fm.get(k), v))
    check(fm.get("created"), "readback: SDD has no server-stamped created field")
    check(sdd["revision"] == disk_hash("sdd/%s/SDD-001.md" % FD_ID), "readback: SDD revision is not sha256 of the file on disk")
    n += 1

    # The frontmatter the server rendered for FD and SDD is not our input, so the
    # checked-in files can be compared with it (created line normalised).
    for rel in ("fd/%s.md" % FD_ID, "sdd/%s/SDD-001.md" % FD_ID):
        rec_txt = read(os.path.join(recorded, ".forgia", rel))
        disk_txt = read(os.path.join(project, ".forgia", rel))
        norm = lambda t: "\n".join("created: <n>" if l.startswith("created: ") else l for l in t.split("\n"))
        check(norm(rec_txt) == norm(disk_txt),
              "readback: %s differs from the checked-in file (created line ignored)" % rel)
    print("ok read-back: %d artifacts returned as sent; revisions equal sha256 of files on disk" % n)
    print("ok server-rendered FD/SDD files equal the checked-in files (created line ignored)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--project-root", required=True)
    ap.add_argument("--recorded", required=True)
    ap.add_argument("--stderr-file", help="capture server stderr here; its tail is printed on failure")
    a = ap.parse_args()
    forgia = os.environ.get("FORGIA_BIN", "forgia")
    root = os.path.abspath(a.project_root)
    try:
        c = Client(forgia, root, a.stderr_file)
    except OSError as e:
        print("FAIL: cannot start %s: %s" % (forgia, e), file=sys.stderr)
        return 1
    c.project_root = root
    try:
        sdd_path = run(c, os.path.abspath(a.recorded))
    except (Fail, KeyError, ValueError, OSError) as e:
        print("FAIL: %s" % e, file=sys.stderr)
        if isinstance(e, VersionFail):
            print("hint: %s" % VERSION_HINT, file=sys.stderr)
        tail = c.stderr_tail()
        if tail:
            print("--- server stderr (last lines) ---\n%s--- end server stderr ---" % tail, file=sys.stderr)
        return 1
    finally:
        c.close()
    print("SDD_PATH=%s" % sdd_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
