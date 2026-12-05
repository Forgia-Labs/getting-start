#!/usr/bin/env bash
# Clean-checkout smoke test: replays the recorded authoring flow against a real
# Forgia binary. No network, no model. Never writes into the checkout.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RECORDED="$ROOT/examples/01-task-list/recorded"

FORGIA_BIN="${FORGIA_BIN:-$(command -v forgia || true)}"
if [ -z "$FORGIA_BIN" ] || [ ! -x "$FORGIA_BIN" ]; then
  echo "FAIL: forgia not found. Set FORGIA_BIN or put forgia on PATH (requires Forgia $(cat "$ROOT/FORGIA_VERSION") or later)." >&2
  exit 1
fi
export FORGIA_BIN
command -v python3 >/dev/null 2>&1 || { echo "FAIL: python3 not found" >&2; exit 1; }

echo "== forgia version"
"$FORGIA_BIN" version

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
PROJECT="$TMP/project"
FAKE_HOME="$TMP/home"
mkdir -p "$PROJECT" "$FAKE_HOME"

echo "== MCP replay and read-back"
REPLAY_OUT="$TMP/replay.out"
if ! python3 -I "$ROOT/scripts/mcp_replay.py" --project-root "$PROJECT" --recorded "$RECORDED" \
  --stderr-file "$TMP/server.stderr" | tee "$REPLAY_OUT"; then
  echo "FAIL: MCP replay failed (details above)" >&2
  exit 1
fi
SDD_PATH="$(sed -n 's/^SDD_PATH=//p' "$REPLAY_OUT")"
[ -n "$SDD_PATH" ] || { echo "FAIL: replay did not report the SDD path" >&2; exit 1; }

# Run Forgia CLI in the temp project with an isolated, empty HOME and config.
cli() {
  (cd "$PROJECT" && env HOME="$FAKE_HOME" XDG_CONFIG_HOME="$FAKE_HOME/.config" "$FORGIA_BIN" "$@")
}

echo "== CLI checks in the temp project"
cli validate "$SDD_PATH"
cli validate FD-001
STATUS_OUT="$(cli status 2>"$TMP/status.err")"   # a missing 'bd' tool may warn on stderr; ignored
printf '%s\n' "$STATUS_OUT"
printf '%s\n' "$STATUS_OUT" | grep -q 'FD-001' || { echo "FAIL: forgia status does not list FD-001" >&2; exit 1; }
printf '%s\n' "$STATUS_OUT" | grep -q 'SDD-001' || { echo "FAIL: forgia status does not list SDD-001" >&2; exit 1; }
cli skill show fd-new >/dev/null
echo "ok skill show fd-new"

echo "== hygiene: credential patterns"
PATTERN="sk-an""t-|ghp""_[A-Za-z0-9]|AK""IA[0-9A-Z]{8}|BEGIN [A-Z ]*PRIVATE"" KEY|api_key[[:space:]]*=[[:space:]]*\"[^\"<]"
if grep -rEI --exclude-dir=.git -e "$PATTERN" "$ROOT" >/dev/null; then
  grep -rEIl --exclude-dir=.git -e "$PATTERN" "$ROOT" >&2
  echo "FAIL: credential-like pattern found" >&2
  exit 1
fi
echo "ok no credential patterns"

echo "SMOKE TEST PASSED"
