#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
# Load helpers only, never the entry point that installs system packages.
source <(sed '/^main() {/,$d' ../install.sh)

check() (
  local low_memory=$1 total=$2 available=$3 expected=$4
  unset COMPOSE_PARALLEL_LIMIT
  select_profile <(printf 'MemTotal: %s kB\nMemAvailable: %s kB\n' "$total" "$available")
  [[ $low_memory == "$expected" ]]
  if ((expected)); then
    [[ $COMPOSE_PARALLEL_LIMIT == 1 ]]
  else
    [[ -z ${COMPOSE_PARALLEL_LIMIT:-} ]]
  fi
)

check 0 1048576 700000 1
check 0 2097152 1600000 1
check 0 4194304 900000 1
check 0 4194304 3000000 0
check 1 4194304 3000000 1
