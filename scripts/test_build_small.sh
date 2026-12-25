#!/usr/bin/env bash
# Simulate Docker to test resource limits and fail-fast behavior without a VPS.
set -euo pipefail
cd "$(dirname "$0")"
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
export log=$tmp/calls

docker() {
  case "$1" in
    info) echo "${limits:-true true}" ;;
    run)
      [[ " $* " == *' --rm --init -i --cpus=0.65 --memory=384m --memory-swap=384m '* ]] || return 1
      cat >> "$log"
      if [[ $* == *golang:* ]]; then
        [[ " $* " == *' GOFLAGS=-p=1 '* && " $* " == *' GOMAXPROCS=1 '* ]] || return 1
        [[ -z ${simulate_oom:-} ]] || return 137
        mkdir "$staging/compiled/amd64" "$staging/compiled/arm64"
      fi ;;
    build)
      echo "$*" >> "$log"
      if [[ $* == *' -f - '* ]]; then cat >> "$log"; fi ;;
    *) return 1 ;;
  esac
}
export -f docker
export staging=$tmp/ok
mkdir "$staging"
bash build-small.sh "$staging" test
[[ -d $staging/amd64 && -d $staging/arm64 ]]
for service in frontend backend monitoring; do
  grep -q "nodemonitor-$service:test " "$log"
done
grep -q 'npm run build' "$log"
grep -q './cmd/agent ./cmd/helper' "$log"

staging=$tmp/oom
mkdir "$staging"
: > "$log"
status=0
simulate_oom=1 bash build-small.sh "$staging" test || status=$?
[[ $status == 137 && ! -d $staging/amd64 ]]
if grep -q 'nodemonitor-monitoring' "$log"; then exit 1; fi

staging=$tmp/unsupported
mkdir "$staging"
: > "$log"
if limits='false true' bash build-small.sh "$staging" test; then exit 1; fi
[[ ! -s $log ]]
