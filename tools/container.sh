#!/bin/bash
# Runs a command with the tools of tools/container, which are the same on every computer, and builds these first if they are not there:
#   tools/container.sh make -C os all          tools/container.sh tools/test.sh menu gap          tools/container.sh bash
# The command sees this folder and nothing else of the computer, has no internet, and is the same user. What tools/test.sh takes from the
# environment gets through, except for the maker's files.   CPUS=N: at most so many processors
set -euo pipefail
cd "$(dirname "$0")/.."
image=nocturne-ci-tools:$(cat tools/container/{Dockerfile,packages} | sha256sum | cut -c1-12)
case ${1-} in --name) echo "$image"; exit ;; "") sed -n '2,5s/^# *//p' "$0"; exit 2 ;; esac
docker image inspect "$image" >/dev/null 2>&1 || docker build -t "$image" tools/container >&2
how=(--rm --init --name "nocturne-ci-$$" --tmpfs /tmp:exec --network none --security-opt no-new-privileges --cap-drop ALL --user "$(id -u):$(id -g)" -v "$PWD:/nocturne" -w /nocturne -e HOME=/tmp)
[ -z "${CPUS-}" ] || how+=(--cpus "$CPUS")
[ ! -t 0 ] || how+=(-it)
for v in JOBS TESTS SEED ROUNDS NOISE LOGS ONLY SOURCE_DATE_EPOCH; do [ -z "${!v-}" ] || how+=(-e "$v"); done
exec docker run "${how[@]}" "$image" "$@"
