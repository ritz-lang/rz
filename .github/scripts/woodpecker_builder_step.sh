#!/usr/bin/env bash
# One package of the builder matrix on huburght's Woodpecker (AGAST #4846).
# .woodpecker/builder.yml runs it once per package, from the root of the
# checkout Woodpecker cloned:
#
#   woodpecker_builder_step.sh [--build-only] <package-rel-path>
#
# Woodpecker's kubernetes backend runs the step as a pod whose image IS the
# builder image of the commit (ghcr.io/ritz-lang/rz-builder:<commit>), so
# there is no `docker run` here: this is run_builder_package.sh's container
# half. The image's entrypoint (`rz-builder`, AGAST #4823) builds and tests
# the package with the image's ritz1_selfhosted, the checkout standing in
# for the image's sources (RZ_ROOT, AGAST #4847), and writes its logs and
# summary.json to a directory outside the checkout. check_builder_summary.py
# then fails a run that reported zero tests, as on GitHub.
#
# The entrypoint refuses a path that leaves the workspace or has no
# ritz.toml (exit 2) and echoes its build and test logs as it runs.
#
# A failed run also files an AGAST task tagged with the package's epic
# (report_builder_failure.py --file, AGAST #5194/#5235). The matrix is a
# post-merge, non-gating run, so that task is how a failure in the skeleton
# packages is tracked; AGAST_TOKEN is the pipeline's secret (Aaron adds it
# in Woodpecker), and without it the report is printed instead.
#
# Exit: 0 built (and, unless --build-only, at least one test passed);
# 1 the entrypoint's own failure, a missing summary.json, or zero tests
# passed; 2 bad arguments.
set -euo pipefail

usage() {
    echo "usage: woodpecker_builder_step.sh [--build-only] <package-rel-path>" >&2
    exit 2
}
build_only=0
mode=()
if [[ ${1:-} == --build-only ]]; then
    build_only=1
    mode=(--build-only)
    shift
fi
[[ $# -eq 1 ]] || usage
pkg=$1

# A pipeline that started too late was GitHub's (AGAST #4846). main.yml's
# builder-watch gives Woodpecker FALLBACK_SECONDS from the pipeline's creation
# to start it and then runs the matrix on GitHub; without a token it can't
# cancel the pipeline, which stays pending until an agent appears. Such a
# pipeline skips every package here, in seconds, instead of queueing ~15 min
# of duplicate work per dead push in front of the live ones. SLACK_SECONDS
# covers the watch's poll interval and clock skew: a pipeline starting near
# the deadline runs on both, never on neither. FALLBACK_SECONDS is
# woodpecker_fleet.py's (test_woodpecker_builder.py pins the two equal).
# CI_PIPELINE_CREATED / _STARTED are the server's Unix times; missing or
# not numbers, the package runs.
FALLBACK_SECONDS=600
SLACK_SECONDS=300
created=${CI_PIPELINE_CREATED:-}
started=${CI_PIPELINE_STARTED:-}
if [[ $created =~ ^[0-9]+$ && $started =~ ^[0-9]+$ && $started -gt 0 ]]; then
    late=$((started - created))
    if [[ $late -gt $((FALLBACK_SECONDS + SLACK_SECONDS)) ]]; then
        echo "woodpecker_builder_step: $pkg skipped: this pipeline started $((late / 60)) min" \
            "after it was created, past main.yml's ${FALLBACK_SECONDS}s fallback, so GitHub's" \
            "hosted builder-matrix ran this commit (see builder-watch on GitHub)"
        exit 0
    fi
fi

out=$(mktemp -d)
trap 'rm -rf "$out"' EXIT
run_log="$out/run.log"
rc=0
RZ_ROOT=$PWD RZ_OUT=$out/out rz-builder "${mode[@]}" "$pkg" 2>&1 | tee "$run_log" || rc=$?

summary=$out/out/summary.json

# AGAST #5194/#5235: a failed run is non-blocking and is filed as an AGAST
# task tagged with its epic (--file; without AGAST_TOKEN in the pod's env,
# the reporter prints it and says so). Reporting never changes the step's
# verdict; the captured run log names the first failing test for the dedup
# key.
report_failure() {
    python3 "$(dirname "$0")/report_builder_failure.py" --file \
        "$summary" "$pkg" "${1:-0}" "$run_log" || true
}

if [[ ! -f $summary ]]; then
    echo "run_builder_package: $pkg: summary.json is missing after the run (exit $rc)" >&2
    report_failure "$rc"
    exit 1
fi
check=0
python3 "$(dirname "$0")/check_builder_summary.py" "$summary" "$pkg" "$build_only" || check=$?
if [[ $rc -ne 0 ]]; then
    echo "run_builder_package: $pkg: rz-builder exited $rc" >&2
    report_failure "$rc"
    exit 1
fi
if [[ $check -ne 0 ]]; then
    report_failure "$rc"
fi
exit "$check"
