# Forgia getting started: example repository

A small, runnable companion to the Forgia documentation. It holds one example,
`examples/01-task-list`, that shows what a Forgia planning run produces: an
architecture, a bounded context, a Feature Design (FD) and a Software Design
Document (SDD), all for a tiny command-line task list.

Forgia plans, validates and hands off. **It does not execute SDDs**: implementation
is handed to an external environment of your choice. This repository contains no
implementation of the task list.

## Requirements

- **Forgia v0.8.0 or later** (the version pinned in `FORGIA_VERSION`). The native
  authoring tools used here do not exist in earlier releases. Until v0.8.0 is
  published, you must build Forgia from source and point `FORGIA_BIN` at the binary.
- Python 3 (standard library only) and bash.
- Linux or macOS. Windows is not supported by Forgia's authoring tools.

## Quick start

```bash
git clone https://github.com/Forgia-Labs/getting-start
cd getting-start
scripts/smoke-test.sh
```

If `forgia` is not on your `PATH`, or you built it yourself:

```bash
FORGIA_BIN=/path/to/forgia scripts/smoke-test.sh
```

The smoke test needs no network and no model. It creates a temporary project (never
inside this checkout) and sends the checked-in recorded files to Forgia's real
authoring server over MCP. It then:

- checks the server accepts them unchanged and validates them (`forgia_vault_validate`);
- reads every artifact back through the server (`architecture_get`, `context_get`,
  `fd_get`, `sdd_get`) and checks the returned content equals what was sent, and that
  each returned revision equals the sha256 of the bytes written to disk;
- runs `forgia validate` and `forgia status` on the resulting project.

It prints `SMOKE TEST PASSED` and exits 0 on success. The recorded files are the
input of the replay, so the test does not claim that a model or Forgia would produce
them independently. On an older Forgia (initialize or `tools/list` fails, or the
authoring tools are missing) it fails with "requires Forgia v0.8.0+ (authoring tools
missing)". Any other failure prints its own error and the server's stderr.

## Legend

Everything in this repository is one of three kinds.

1. **Rerunnable command**: deterministic, same result every time. `scripts/smoke-test.sh`
   and `scripts/mcp_replay.py` are of this kind.
2. **Checked-in recorded files**: files under `examples/01-task-list/recorded/`. They
   were authored for this example, not captured from a planning-model run, and they
   pass Forgia validation. They are the input of the smoke test. The FD approval in
   them is a synthetic example approval, and the `created:` dates differ when you
   replay.
3. **Agent-generated step**: a planning method run by a model through a harness you
   configure. It needs a configured planning profile, and its output varies from run
   to run. It is documented below and is never run by the smoke test.

## What is in here

| Path | Purpose |
|------|---------|
| `examples/01-task-list/BRIEF.md` | The input: a tiny generic project brief with placeholder data |
| `examples/01-task-list/recorded/.forgia/` | Recorded example files, validated by the smoke test (6 architecture files, 1 context, FD-001, SDD-001) |
| `examples/01-task-list/planning-profile.example.toml` | Example planning profile with placeholder values |
| `scripts/mcp_replay.py` | Stdlib-only JSON-RPC client that replays the recorded files through the authoring server and reads them back |
| `scripts/smoke-test.sh` | The clean-checkout check |
| `FORGIA_VERSION` | The Forgia release this example is pinned to |

## Redo the agent path yourself

This is the agent-generated path (kind 3). Output will differ from the recorded files.

1. Add a planning profile to your **user** config (`~/.config/forgia/config.toml`, or
   `$XDG_CONFIG_HOME/forgia/config.toml`), using
   `examples/01-task-list/planning-profile.example.toml` as the template. Replace the
   placeholders. Profiles in a project file are ignored by design.
2. Create a scratch project and initialize it:

   ```bash
   mkdir /tmp/task-list && cd /tmp/task-list
   forgia init
   ```

3. Run the planning methods in order. Each one starts your configured harness:

   ```bash
   forgia skill arch-init --profile architect -- "$(cat /path/to/getting-start/examples/01-task-list/BRIEF.md)"
   forgia skill fd-new    --profile architect -- "Task list"
   forgia skill fd-review --profile architect -- FD-001
   forgia skill fd-sdd    --profile architect -- FD-001
   ```

   Completion of `fd-review` is not an approval. Review the FD yourself before you
   rely on it. Check each method's arguments with `forgia skill show <method>`.
4. Validate what was produced:

   ```bash
   forgia validate FD-001
   forgia status
   ```

5. Hand the SDD to the environment that will implement it. Forgia does not do that step.

## Documentation

- Getting started: https://forgia-labs.github.io/forgia/docs/getting-started
- CLI reference: https://forgia-labs.github.io/forgia/docs/cli
- MCP: https://forgia-labs.github.io/forgia/docs/mcp
- Examples: https://forgia-labs.github.io/forgia/docs/examples

## License

MIT, see `LICENSE`.
