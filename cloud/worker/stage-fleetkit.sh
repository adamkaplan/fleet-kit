#!/usr/bin/env bash
# Build-time staging of the fleetkit package into the worker image's build context (the context is cloud/).
#   stage-fleetkit.sh -- <build command...>     e.g.  stage-fleetkit.sh -- az acr build ... -f worker/Dockerfile .
# Copies the repository's fleetkit/ to cloud/.stage/fleetkit (untracked, git-ignored), runs the build command from cloud/, and removes
# the staged copy on exit (trap), so no second copy of the source tree is ever in git. It fails BEFORE the build when fleetkit/ is missing:
# the Dockerfile's COPY of the staged directory cannot succeed without it. It runs no docker itself and publishes nothing.
set -euo pipefail
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
CLOUD=$(dirname "$HERE"); STAGE="$CLOUD/.stage"
[ "${1:-}" = "--" ] && [ $# -ge 2 ] || { echo "usage: stage-fleetkit.sh -- <build command...>" >&2; exit 3; }
shift
[ -d "$CLOUD/../fleetkit" ] || { echo "stage-fleetkit: fleetkit/ is missing next to cloud/: not building" >&2; exit 3; }
trap 'rm -rf "$STAGE"' EXIT
rm -rf "$STAGE"; mkdir -p "$STAGE"
cp -R "$CLOUD/../fleetkit" "$STAGE/fleetkit"
find "$STAGE/fleetkit" -name __pycache__ -type d -prune -exec rm -rf {} +
cd "$CLOUD" && "$@"
