#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source "$ROOT/scripts/lib.sh"

usage() {
  cat <<'USAGE'
Usage:
  query_pair_coverage.sh --pairs PATH --runs RUN_DIR [RUN_DIR ...]

Query direct pair coverage in completed prod/prod-incremental runs.
Input TSV must have iid1 and iid2 columns; additional columns are preserved.
Paths are absolute or relative to the caller's working directory.
Runs are labelled RR001, RR002, ... in the supplied order.
Output TSV goes to stdout; diagnostics go to stderr.
USAGE
}

PAIRS=""
RUNS=()
while [[ $# -gt 0 ]]; do
  case "$1" in
    --pairs)
      [[ -n "${2:-}" && "$2" != --* ]] || die "--pairs requires a path"
      [[ -z "$PAIRS" ]] || die "--pairs may only be specified once"
      PAIRS="$2"; shift 2 ;;
    --runs)
      shift
      [[ $# -gt 0 && "$1" != --* ]] || die "--runs requires at least one run directory"
      while [[ $# -gt 0 && "$1" != --* ]]; do
        RUNS+=("$1"); shift
      done ;;
    -h|--help)
      usage; exit 0 ;;
    *)
      die "Unknown argument: $1" ;;
  esac
done

[[ -n "$PAIRS" && -f "$PAIRS" ]] || die "Missing --pairs TSV: $PAIRS"
[[ ${#RUNS[@]} -gt 0 ]] || die "--runs requires at least one run directory"
PAIRS_ABS="$(realpath -e -- "$PAIRS")"

# local.env may use $(pwd) for repo-relative configuration. Resolve it from
# the repo root, but keep the caller's working directory for query paths.
CALLER="$PWD"
cd "$ROOT"
load_config
SIF_IMAGE="$(abs_path "$SIF_IMAGE")"
cd "$CALLER"
require_cmd apptainer

BIND_ARGS=(
  --bind "$ROOT:/work/repo:ro"
  --bind "$(dirname "$PAIRS_ABS"):/work/query-input:ro"
)
ARGS=(--pairs "/work/query-input/$(basename "$PAIRS_ABS")" --runs)

for idx in "${!RUNS[@]}"; do
  [[ -d "${RUNS[$idx]}" ]] || die "Run directory does not exist: ${RUNS[$idx]}"
  RUN_ABS="$(realpath -e -- "${RUNS[$idx]}")"
  RUN_CONT="/work/history/run${idx}"
  BIND_ARGS+=(--bind "$RUN_ABS:$RUN_CONT:ro")
  ARGS+=("$RUN_CONT")
  printf 'RR%03d: %s\n' "$((idx + 1))" "$RUN_ABS" >&2
done

apptainer exec --cleanenv \
  "${BIND_ARGS[@]}" \
  --pwd /work \
  "$SIF_IMAGE" \
  python3 /work/repo/scripts/query_pair_coverage.py "${ARGS[@]}"
