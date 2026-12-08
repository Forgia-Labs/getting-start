#!/usr/bin/env bash
# Clean-checkout smoke test: replays the recorded examples against a real
# Forgia binary. No network, no model. Never writes into the checkout.
#
# usage: scripts/smoke-test.sh        both examples (example 02 needs v0.9.0+)
#        scripts/smoke-test.sh 01     example 01 only (v0.8.0+)
#
# FORGIA_BIN selects the binary (default: forgia on PATH). The minimum version is
# read from the FORGIA_VERSION file for the full run and is v0.8.0 for `01`. The
# environment variable FORGIA_VERSION replaces either one.
# The temporary work directory is created under TMPDIR and left in place.
set -euo pipefail

ONLY="${1:-all}"
case "$ONLY" in
  all|01) ;;
  *) echo "usage: $0 [01]" >&2; exit 2 ;;
esac

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RECORDED="$ROOT/examples/01-task-list/recorded"
PAIRED="$ROOT/examples/02-paired-contract"
if [ "$ONLY" = 01 ]; then
  DEFAULT_MIN=v0.8.0   # example 01 is a v0.8 example, whatever release the file names
else
  DEFAULT_MIN="$(tr -d '[:space:]' < "$ROOT/FORGIA_VERSION")"
fi
MIN_VERSION="${FORGIA_VERSION:-$DEFAULT_MIN}"

FORGIA_BIN="${FORGIA_BIN:-$(command -v forgia || true)}"
if [ -z "$FORGIA_BIN" ] || [ ! -x "$FORGIA_BIN" ]; then
  echo "FAIL: forgia not found. Set FORGIA_BIN or put forgia on PATH (requires Forgia $MIN_VERSION or later)." >&2
  exit 1
fi
FORGIA_BIN="$(cd "$(dirname "$FORGIA_BIN")" && pwd)/$(basename "$FORGIA_BIN")"
export FORGIA_BIN
PYTHON="$(command -v python3)" || { echo "FAIL: python3 not found" >&2; exit 1; }

echo "== forgia version"
VERSION_OUT="$("$FORGIA_BIN" version)"
printf '%s\n' "$VERSION_OUT"

# at_least HAVE WANT: compares the first X.Y.Z of each; fails if either has none.
at_least() {
  local re='([0-9]+)\.([0-9]+)\.([0-9]+)' i
  local -a have want
  [[ $1 =~ $re ]] || return 1
  have=("${BASH_REMATCH[@]:1}")
  [[ $2 =~ $re ]] || return 1
  want=("${BASH_REMATCH[@]:1}")
  for i in 0 1 2; do
    if ((10#${have[i]} > 10#${want[i]})); then return 0; fi
    if ((10#${have[i]} < 10#${want[i]})); then return 1; fi
  done
  return 0
}
at_least "$VERSION_OUT" "$MIN_VERSION" || {
  echo "FAIL: this smoke test requires Forgia $MIN_VERSION or later, found: $VERSION_OUT" >&2
  if [ "$ONLY" = all ] && at_least "$VERSION_OUT" v0.8.0; then
    echo "hint: example 01 alone accepts Forgia v0.8.0 or later: scripts/smoke-test.sh 01" >&2
  fi
  exit 1
}

TMP="$(mktemp -d "${TMPDIR:-/tmp}/forgia-smoke.XXXXXX")"
echo "work directory (left in place): $TMP"
PROJECT="$TMP/project"
FAKE_HOME="$TMP/home"
mkdir -p "$PROJECT" "$FAKE_HOME"

echo "== example 01: MCP replay and read-back"
REPLAY_OUT="$TMP/replay.out"
if ! HOME="$FAKE_HOME" XDG_CONFIG_HOME="$FAKE_HOME/.config" \
  "$PYTHON" -I "$ROOT/scripts/mcp_replay.py" --project-root "$PROJECT" --recorded "$RECORDED" \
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

echo "== example 01: CLI checks in the temp project"
cli validate "$SDD_PATH"
cli validate FD-001
STATUS_OUT="$(cli status 2>"$TMP/status.err")"   # a missing 'bd' tool may warn on stderr; ignored
printf '%s\n' "$STATUS_OUT"
printf '%s\n' "$STATUS_OUT" | grep -q 'FD-001' || { echo "FAIL: forgia status does not list FD-001" >&2; exit 1; }
printf '%s\n' "$STATUS_OUT" | grep -q 'SDD-001' || { echo "FAIL: forgia status does not list SDD-001" >&2; exit 1; }
cli skill show fd-new >"$TMP/skill-show.out"
echo "ok skill show fd-new"

if [ "$ONLY" = all ]; then
  echo "== example 02: paired contract, records and archive"
  PAIRED_PROJECT="$TMP/project-02"
  PAIRED_WORK="$TMP/work-02"
  mkdir -p "$PAIRED_PROJECT" "$PAIRED_WORK"
  if ! HOME="$FAKE_HOME" XDG_CONFIG_HOME="$FAKE_HOME/.config" \
    "$PYTHON" -I -u "$ROOT/scripts/mcp_replay.py" --project-root "$PAIRED_PROJECT" \
    --recorded "$PAIRED/recorded" --scenario "$PAIRED/scenario.json" --work-dir "$PAIRED_WORK"; then
    echo "FAIL: example 02 replay failed (details above)" >&2
    exit 1
  fi
else
  echo "== example 02 not run (requested example 01 only)"
fi

echo "== hygiene: credential patterns"
PATTERN="sk-an""t-|ghp""_[A-Za-z0-9]|AK""IA[0-9A-Z]{8}|BEGIN [A-Z ]*PRIVATE"" KEY|api_key[[:space:]]*=[[:space:]]*\"[^\"<]"
found=0
grep -rEIl --exclude-dir=.git -e "$PATTERN" "$ROOT" >"$TMP/hygiene.out" || found=$?
if [ "$found" -eq 0 ]; then
  cat "$TMP/hygiene.out" >&2
  echo "FAIL: credential-like pattern found" >&2
  exit 1
fi
[ "$found" -eq 1 ] || { echo "FAIL: the credential check could not read the tree (grep exit $found)" >&2; exit 1; }
echo "ok no credential patterns"

echo "SMOKE TEST PASSED"
