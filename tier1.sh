#!/usr/bin/env bash
# Fast tier-1 checks (no network). Each step prints PASS <name>, SKIP <name>: <reason> or FAIL <name>.
# Exit status is non-zero iff any step FAILs. FLEET_TIER1_ROOT overrides the tree root (default: this directory).
set -u

STEPS="public-names closure size-ceilings lean rust forbidden-tokens"

usage() {
  cat <<USAGE
usage: tier1.sh [--strict] [--only <name>] [--help]
  --strict       turn every SKIP into FAIL (for CI)
  --only <name>  run one step: ${STEPS// /, }
  --help         print this usage
USAGE
}

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="${FLEET_TIER1_ROOT:-$HERE}"
STRICT=0
ONLY=""
while [ $# -gt 0 ]; do
  case "$1" in
    --help|-h) usage; exit 0 ;;
    --strict) STRICT=1 ;;
    --only) shift; [ $# -gt 0 ] || { usage >&2; exit 2; }; ONLY="$1" ;;
    *) usage >&2; exit 2 ;;
  esac
  shift
done

FAILS=0
pass() { echo "PASS $1"; }
fail() { echo "FAIL $1"; FAILS=$((FAILS + 1)); }
skip() {
  if [ "$STRICT" = 1 ]; then echo "FAIL $1: $2 (strict)"; FAILS=$((FAILS + 1)); else echo "SKIP $1: $2"; fi
}
run() { # run <name> <command...>
  local name="$1"; shift
  if "$@" >/dev/null 2>&1; then pass "$name"; else fail "$name"; fi
}
wanted() { [ -z "$ONLY" ] || [ "$ONLY" = "$1" ]; }

step_public_names() { run public-names bash -c 'cd "$1" && bin/check-public-names' _ "$ROOT"; }
step_closure() { run closure bash -c 'cd "$1" && python3 tools/derive-closure --check' _ "$ROOT"; }
step_size_ceilings() {
  if ! git -C "$ROOT" rev-parse --verify -q origin/main >/dev/null 2>&1; then
    skip size-ceilings "no origin/main ref to size against"; return
  fi
  run size-ceilings bash -c 'cd "$1" && python3 bin/size_ceilings.py check --tip origin/main --head "$(git rev-parse HEAD)"' _ "$ROOT"
}
step_lean() {
  if ! command -v lake >/dev/null 2>&1; then skip lean "lake is not on PATH"; return; fi
  if [ ! -f "$ROOT/fsm/lakefile.toml" ]; then skip lean "fsm/lakefile.toml does not exist"; return; fi
  run lean bash -c 'cd "$1/fsm" && lake build' _ "$ROOT"
}
step_rust() {
  if ! command -v cargo >/dev/null 2>&1; then skip rust "cargo is not on PATH"; return; fi
  local manifest=""
  for m in "$ROOT/Cargo.toml" "$ROOT"/crates/*/Cargo.toml "$ROOT"/apps/*/Cargo.toml; do
    [ -f "$m" ] && { manifest="$m"; break; }
  done
  if [ -z "$manifest" ]; then skip rust "no Cargo.toml at the root or under crates/ or apps/"; return; fi
  run rust cargo test --offline --manifest-path "$manifest"
}
step_forbidden_tokens() {
  if [ ! -d "$ROOT/fsm" ]; then fail forbidden-tokens; return; fi
  grep -rEwq --include='*.lean' 'sorry|admit|native_decide|axiom' "$ROOT/fsm"
  case $? in
    0) fail forbidden-tokens ;;  # a forbidden token was found
    1) pass forbidden-tokens ;;  # scanned, none found
    *) fail forbidden-tokens ;;  # grep could not run: never a pass
  esac
}

if [ -n "$ONLY" ] && [[ " $STEPS " != *" $ONLY "* ]]; then
  echo "unknown step: $ONLY" >&2; usage >&2; exit 2
fi
wanted public-names && step_public_names
wanted closure && step_closure
wanted size-ceilings && step_size_ceilings
wanted lean && step_lean
wanted rust && step_rust
wanted forbidden-tokens && step_forbidden_tokens
[ "$FAILS" -eq 0 ]
