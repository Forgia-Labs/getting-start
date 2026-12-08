#!/usr/bin/env python3
"""Replay the recorded Forgia examples over MCP and the CLI (stdlib only).

Usage:
  python3 -I scripts/mcp_replay.py --project-root DIR --recorded DIR
  python3 -I scripts/mcp_replay.py --project-root DIR --recorded DIR \\
      --scenario FILE --work-dir DIR

Without --scenario (example 01): starts
`$FORGIA_BIN mcp serve --authoring --project-root DIR`, speaks JSON-RPC over
stdio and writes the recorded example into DIR/.forgia. After all writes, every
artifact is read back through the server and checked (see verify_readback).

With --scenario (example 02): runs the ordered steps of the scenario file, each
an MCP tool call or a CLI command, with payloads taken from --recorded (see
run_scenario). Filled-in payloads are written to --work-dir, never next to the
recorded files.

The recorded files are the INPUT of the replay. No model, no network.
Exits 0 only if every step behaves exactly as expected.
"""
import argparse
import base64
import hashlib
import json
import os
import queue
import re
import subprocess
import sys
import threading

READ_TIMEOUT = 30  # seconds to wait for each server response
VERSION_HINT = "requires Forgia v0.8.0+ (authoring tools missing)"

# Authoring tool catalogs by Forgia release. A server must offer one of the
# catalogs a replay accepts, exactly: a missing or an unknown tool fails.
TOOLS_V08 = sorted(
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
ADDED_V09 = [
    "forgia_vault_contract_create",
    "forgia_vault_contract_get",
    "forgia_vault_contract_update",
    "forgia_vault_contract_validate",
    "forgia_vault_lifecycle_get",
]
CATALOGS = {"v0.8": TOOLS_V08, "v0.9": sorted(TOOLS_V08 + ADDED_V09)}
# Example 01 uses only the 15 tools of v0.8. Forgia v0.9 adds five tools and the
# 15 tool names are unchanged, so both complete catalogs are accepted.
TASK_LIST_CATALOGS = ["v0.8", "v0.9"]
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
    def __init__(self, forgia, root, stderr_path=None, serve_args=None):
        self.stderr_path = stderr_path
        self.stderr_fh = open(stderr_path, "w") if stderr_path else None  # None: inherit
        if serve_args is None:
            serve_args = ["--authoring", "--project-root", root]
        self.proc = subprocess.Popen(
            [forgia, "mcp", "serve"] + serve_args,
            cwd=root,  # the ordinary server takes its project from the working directory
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


def handshake(c):
    """initialize, then return the sorted tool names of the server."""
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
    return names


def check_catalog(names, accepted):
    """The server's tool set must equal one of the accepted catalogs."""
    for label in accepted:
        if names == CATALOGS[label]:
            return label
    # Report against the largest accepted catalog.
    want = CATALOGS[accepted[-1]]
    missing = sorted(set(want) - set(names))
    extra = sorted(set(names) - set(want))
    raise VersionFail("tool set differs: missing=%s unexpected=%s" % (missing, extra))


def run(c, recorded):
    rec = os.path.join(recorded, ".forgia")

    label = check_catalog(handshake(c), TASK_LIST_CATALOGS)
    note = "" if label == "v0.8" else " (plus the %d added in %s, not used here)" % (len(ADDED_V09), label)
    print("ok tools/list: exactly %d authoring tools%s" % (len(TOOLS_V08), note))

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


# --- scenario replay (example 02) ---------------------------------------------

PLACEHOLDER = re.compile(r"<([a-z0-9_]+)>")
SELECTOR = re.compile(r"^(\w+)\[(\w+)=([^\]]+)\]$")


def fill(value, variables):
    """Replace <name> placeholders in strings, lists and objects."""
    if isinstance(value, str):
        def one(m):
            check(m.group(1) in variables, "unknown placeholder <%s>" % m.group(1))
            return variables[m.group(1)]
        return PLACEHOLDER.sub(one, value)
    if isinstance(value, list):
        return [fill(v, variables) for v in value]
    if isinstance(value, dict):
        return {k: fill(v, variables) for k, v in value.items()}
    return value


def lookup(result, path):
    """`a.b` or `items[identity=fd:X].item_revision` inside a result object."""
    cur = result
    parts = re.findall(r"[^.\[]+(?:\[[^\]]*\])?", path)
    for part in parts:
        m = SELECTOR.match(part)
        if m:
            name, key, want = m.groups()
            found = [e for e in cur.get(name) or [] if e.get(key) == want]
            check(len(found) == 1, "result has %d entries for %s" % (len(found), part))
            cur = found[0]
        else:
            check(isinstance(cur, dict) and part in cur, "result has no key %r" % path)
            cur = cur[part]
    return cur


def error_rules(error):
    return [d.get("rule") for d in error.get("details") or []]


def check_error(what, step, error):
    check(error.get("code") == step["error"],
          "%s: expected error '%s', got '%s': %s" % (what, step["error"], error.get("code"), error))
    if "rule" in step:
        check(step["rule"] in error_rules(error),
              "%s: expected rule '%s', got %s" % (what, step["rule"], error_rules(error)))


class Scenario:
    def __init__(self, forgia, root, recorded, scenario_path, work_dir):
        self.forgia = forgia
        self.root = root
        self.recorded = recorded
        self.work_dir = work_dir
        self.spec = json.loads(read(scenario_path))
        self.variables = {}
        if "vars" in self.spec:
            self.variables.update(json.loads(read(os.path.join(recorded, self.spec["vars"]))))
        self.servers = {}
        self.pids = []
        self.digests = {}
        self.payloads = 0

    def server(self, name):
        """Start a server process on first use; `authoring` or ordinary mode."""
        if name not in self.servers:
            serve_args = None if name == "authoring" else ["--role", "coordinator"]
            stderr = os.path.join(self.work_dir, "server-%s.stderr" % name)
            c = Client(self.forgia, self.root, stderr, serve_args)
            self.servers[name] = c
            names = handshake(c)
            if name == "authoring":
                accepted = [self.spec["authoring_catalog"]]
                check_catalog(names, accepted)
                print("ok tools/list: exactly %d authoring tools" % len(names))
            check(c.proc.pid not in self.pids, "server %s reuses an earlier process" % name)
            self.pids.append(c.proc.pid)
        return self.servers[name]

    def close_servers(self):
        for c in self.servers.values():
            c.close()
            check(c.proc.poll() is not None, "a server process did not exit")
        self.servers = {}

    def stderr_tail(self):
        return "".join(c.stderr_tail() for c in self.servers.values())

    def payload(self, name):
        """A recorded payload with its placeholders filled in."""
        text = read(os.path.join(self.recorded, name))
        return fill(json.loads(text), self.variables)

    def run(self):
        for number, step in enumerate(self.spec["steps"], 1):
            if "tool" in step:
                what = "step %d %s %s" % (number, step["server"], step["tool"])
                result = self.run_tool(what, step)
            elif "command" in step:
                what = "step %d forgia %s" % (number, " ".join(step["command"][:3]))
                result = self.run_command(what, step)
            elif "snapshot" in step:
                for rel in step["snapshot"]:
                    self.digests[rel] = sha256_file(os.path.join(self.root, ".forgia", rel))
                print("ok step %d snapshot of %d files before archiving" % (number, len(step["snapshot"])))
                continue
            elif "pruned" in step:
                for rel in step["pruned"]:
                    check(not os.path.exists(os.path.join(self.root, ".forgia", rel)),
                          "step %d: %s is still in the active vault after prune" % (number, rel))
                print("ok step %d pruned from the active vault" % number)
                continue
            elif step.get("close_servers"):
                self.close_servers()
                print("ok step %d all servers closed" % number)
                continue
            else:
                raise Fail("step %d: unknown kind %s" % (number, sorted(step)))

            if "error" in step:
                print("ok %s -> %s %s" % (what, step["error"], step.get("rule", "")))
                continue
            for key in step.get("keys", []):
                check(key in result, "%s: result has no key %r" % (what, key))
            for path, want in step.get("equals", {}).items():
                got, want = lookup(result, path), fill(want, self.variables)
                check(got == want, "%s: %s is %r, expected %r" % (what, path, got, want))
            for var, path in step.get("capture", {}).items():
                self.variables[var] = lookup(result, path)
            if "digest_of" in step:
                self.check_digest(what, step, result)
            print("ok %s" % what)

    def run_tool(self, what, step):
        args = fill(step.get("args", {}), self.variables)
        if "payload" in step:
            args[step["payload"]["arg"]] = self.payload(step["payload"]["file"])
        c = self.server(step["server"])
        name = "forgia_vault_" + step["tool"]
        if "error" in step:
            reply = c.tool(name, args, expect_error=step["error"])
            check_error(what, step, reply["error"])
            return reply
        return c.tool(name, args)

    def run_command(self, what, step):
        variables = dict(self.variables)
        if "payload" in step:
            self.payloads += 1
            path = os.path.join(self.work_dir, "%02d-%s" % (self.payloads, step["payload"]["file"]))
            with open(path, "x", encoding="utf-8") as fh:
                json.dump(self.payload(step["payload"]["file"]), fh)
            variables["payload"] = path
        argv = [self.forgia] + fill(step["command"], variables) + ["--json"]
        proc = subprocess.run(argv, cwd=self.root, capture_output=True, text=True, timeout=READ_TIMEOUT)
        detail = "exit %d, stdout %s, stderr %s" % (proc.returncode, proc.stdout[:800], proc.stderr[-800:])
        try:
            reply = json.loads(proc.stdout)
        except ValueError:
            raise Fail("%s: no JSON output (%s)" % (what, detail))
        if "error" in step:
            check(proc.returncode != 0 and reply.get("ok") is False, "%s: expected a refusal (%s)" % (what, detail))
            check_error(what, step, reply["error"])
            return reply
        check(proc.returncode == 0 and reply.get("ok") is True, "%s failed (%s)" % (what, detail))
        return reply["result"]

    def check_digest(self, what, step, result):
        """The archived bytes equal the file that was in the vault before pruning."""
        rel = step["digest_of"]
        check(rel in self.digests, "%s: no snapshot of %s" % (what, rel))
        check(result.get("digest_verified") is True, "%s: the server did not verify the digest" % what)
        check(result.get("truncated") is False and result.get("offset") == 0, "%s: partial read" % what)
        content = result["content"]
        data = base64.b64decode(content) if result.get("encoding") == "base64" else content.encode("utf-8")
        got = hashlib.sha256(data).hexdigest()
        check(got == self.digests[rel], "%s: content digest %s differs from the file before archiving" % (what, got))
        check(result.get("sha256") == got, "%s: reported sha256 differs from the content" % what)
        check(result.get("size") == len(data), "%s: reported size differs from the content" % what)


def run_scenario(forgia, root, a):
    work_dir = os.path.abspath(a.work_dir)
    s = None
    try:
        s = Scenario(forgia, root, os.path.abspath(a.recorded), a.scenario, work_dir)
        s.run()
        s.close_servers()
    except (Fail, KeyError, TypeError, ValueError, OSError, subprocess.TimeoutExpired) as e:
        print("FAIL: %s" % e, file=sys.stderr)
        if s is not None:
            if isinstance(e, VersionFail):
                print("hint: requires Forgia %s+" % s.spec["min_version"], file=sys.stderr)
            tail = s.stderr_tail()
            if tail:
                print("--- server stderr (last lines) ---\n%s--- end server stderr ---" % tail, file=sys.stderr)
        return 1
    finally:
        # Also on an exception not listed above: never leave a server running.
        if s is not None:
            for c in s.servers.values():
                c.close()
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--project-root", required=True)
    ap.add_argument("--recorded", required=True)
    ap.add_argument("--stderr-file", help="capture server stderr here; its tail is printed on failure")
    ap.add_argument("--scenario", help="run the steps of this scenario file")
    ap.add_argument("--work-dir", help="existing directory for filled-in payloads and server logs")
    a = ap.parse_args()
    forgia = os.environ.get("FORGIA_BIN", "forgia")
    root = os.path.abspath(a.project_root)
    if a.scenario:
        if not a.work_dir:
            ap.error("--scenario requires --work-dir")
        if os.sep in forgia:
            forgia = os.path.abspath(forgia)
        return run_scenario(forgia, root, a)
    if os.sep in forgia:
        forgia = os.path.abspath(forgia)  # the server runs in the project directory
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
