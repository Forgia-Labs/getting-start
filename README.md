# Forgia getting started: example repository

A small, runnable companion to the Forgia documentation. It holds two examples:

- `examples/01-task-list` shows what a Forgia planning run produces: an
  architecture, a bounded context, a Feature Design (FD) and a Software Design
  Document (SDD), all for a tiny command-line task list.
- `examples/02-paired-contract` takes a tiny "notes" feature through paired
  contracts (JSON for tools, Markdown for people), attempt records, finalization and
  the archive.

Forgia plans, validates and hands off. **It does not execute SDDs**: implementation
is handed to an external environment of your choice. This repository contains no
implementation of the task list or of the notes store.

## Requirements

- **Example 01: Forgia v0.8.0 or later.** The native authoring tools it uses do not
  exist in earlier releases.
- **Example 02: Forgia v0.9.0 or later.** Paired contracts, attempt records and the
  archive do not exist in v0.8.0.
- `FORGIA_VERSION` names the Forgia release that CI installs, and is the lowest
  version the full smoke test accepts. `scripts/smoke-test.sh 01` accepts v0.8.0 or
  later. The environment variable `FORGIA_VERSION` replaces either minimum.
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

A binary you build yourself must report a version number (`forgia version`).
With Forgia v0.8.x, run example 01 only:

```bash
scripts/smoke-test.sh 01
```

The smoke test needs no network and no model. It creates temporary projects (never
inside this checkout) in a temporary directory that it prints and leaves in place.
For example 01 it sends the checked-in recorded files to Forgia's real authoring
server over MCP. It then:

- checks the server accepts them unchanged and validates them (`forgia_vault_validate`);
- reads every artifact back through the server (`architecture_get`, `context_get`,
  `fd_get`, `sdd_get`) and checks the returned content equals what was sent, and that
  each returned revision equals the sha256 of the bytes written to disk;
- runs `forgia validate` and `forgia status` on the resulting project.

For example 02 it runs the steps of `examples/02-paired-contract/scenario.json`:

- the authoring server creates the FD pair and, after approval, the SDD pair;
- the CLI and the ordinary server approve, mark ready, open an attempt, report,
  review, accept, finalize and close; two early requests must be refused with the
  expected rule;
- `forgia archive pack --all --prune` moves the feature into the archive, `r-1`
  pins both items and `forgia archive resolve --release r-1` finds them;
- a new server process reads the archived files with `archive_get` and checks they
  are the bytes that were in the vault before archiving.

It prints `SMOKE TEST PASSED` and exits 0 on success. The recorded files are the
input of the replay, so the test does not claim that a model or Forgia would produce
them independently. On an older Forgia (initialize or `tools/list` fails, or the
authoring tools are missing) it fails with "requires Forgia v0.8.0+ (authoring tools
missing)", or for example 02 with "requires Forgia v0.9.0+". Any other failure prints its own error and the server's stderr.

## Legend

Everything in this repository is one of three kinds.

1. **Rerunnable command**: deterministic, same result every time. `scripts/smoke-test.sh`
   and `scripts/mcp_replay.py` are of this kind.
2. **Checked-in recorded files**: files under `examples/*/recorded/`. They were
   authored for these examples, not captured from a planning-model run, and Forgia
   accepts them. They are the input of the smoke test. Every approval, test result,
   review and acceptance in them is synthetic. Server-stamped dates differ when you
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
| `examples/02-paired-contract/BRIEF.md` | The input of example 02: a tiny generic "notes" brief (needs Forgia v0.9.0+) |
| `examples/02-paired-contract/recorded/` | Recorded inputs only: FD and SDD contracts, report, review, decision, finalization and release name |
| `examples/02-paired-contract/scenario.json` | The ordered tool calls and commands of example 02, with what each must return or refuse |
| `scripts/mcp_replay.py` | Stdlib-only client that replays both examples: JSON-RPC to the servers and, for example 02, CLI commands |
| `scripts/smoke-test.sh` | The clean-checkout check |
| `FORGIA_VERSION` | The Forgia release CI installs |

## Redo the agent path yourself

This is the agent-generated path (kind 3), shown for example 01. Output will differ from the recorded files.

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
- Optional, external: a BMAD workflow guide, kept in its own repository and not
  needed by these examples: https://github.com/Forgia-Labs/getting-start-agent-workflow

## License

MIT, see `LICENSE`.
