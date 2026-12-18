#!/usr/bin/env bash
#
# mono_metrics.sh - ritz1's monomorphisation pressure metric.
#
# Compiles a fixed corpus with ritz1 and records, per case, the
# emitted function count by monomorphised prefix (the text before the first
# '$') and the IR byte size.  Compile wall time is reported on stderr and
# never compared: the figures the baseline holds are clock-free.
#
#   mono_metrics.sh                 check this tree against the baseline
#   mono_metrics.sh --report        measure and report, write nothing
#   mono_metrics.sh --update        write the baseline deliberately
#                                   (with --only, that case's row alone)
#   mono_metrics.sh --compare FILE  check a saved measurement, compile nothing
#
# A count may fall freely; it may not rise.  An accepted rise, or a
# deliberate tighten, is recorded with --update.  Exit: 0 within the
# baseline, 1 a regression, 2 the tool could not run.

set -u -o pipefail

SCRIPT_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
RITZ_DIR=$(cd -- "$SCRIPT_DIR/../.." && pwd)          # projects/ritz
REPO_ROOT=$(cd -- "$RITZ_DIR/../.." && pwd)           # the workspace root
REPO_ROOT_PHYS=$(cd -- "$REPO_ROOT" && pwd -P)        # the same, symlinks resolved

DEFAULT_COMPILER="$RITZ_DIR/ritz1/build/ritz1"
DEFAULT_BASELINE="$SCRIPT_DIR/mono_baseline.tsv"
DEFAULT_FIXTURE="$SCRIPT_DIR/mono_fixture.ritz"

# An emitter's spelling change must not force a baseline update, so IR bytes
# get 5%; which functions the monomorphiser emits is the metric, so counts
# are exact.  Both are applied per case.
IR_TOLERANCE_PCT=5
FN_ALLOWANCE=0
COMPILE_TIMEOUT_S=120

usage() {
    cat >&2 <<'EOF'
usage: mono_metrics.sh [--check|--report|--update|--compare FILE]
                       [--compiler PATH] [--baseline FILE]
                       [--fixture FILE] [--only CASE]
EOF
}

mode=check
compiler=$DEFAULT_COMPILER
baseline=$DEFAULT_BASELINE
fixture=$DEFAULT_FIXTURE
compare_file=
only=

while [ $# -gt 0 ]; do
    case "$1" in
        --check)   mode=check ;;
        --report)  mode=report ;;
        --update)  mode=update ;;
        --compare)
            shift
            [ $# -gt 0 ] || { usage; exit 2; }
            compare_file=$1
            mode=compare
            ;;
        --compiler)
            shift; [ $# -gt 0 ] || { usage; exit 2; }; compiler=$1 ;;
        --baseline)
            shift; [ $# -gt 0 ] || { usage; exit 2; }; baseline=$1 ;;
        --fixture)
            shift; [ $# -gt 0 ] || { usage; exit 2; }; fixture=$1 ;;
        --only)
            shift; [ $# -gt 0 ] || { usage; exit 2; }; only=$1 ;;
        -h|--help) usage; exit 0 ;;
        *) echo "mono_metrics: unknown argument: $1" >&2; usage; exit 2 ;;
    esac
    shift
done

# A relative argument is relative to the caller's directory.
abspath() {
    case "$1" in
        /*) printf '%s\n' "$1" ;;
        *)  printf '%s\n' "$PWD/$1" ;;
    esac
}
compiler=$(abspath "$compiler")
baseline=$(abspath "$baseline")
fixture=$(abspath "$fixture")
[ -z "$compare_file" ] || compare_file=$(abspath "$compare_file")

# The fixed corpus.  Case name, source, and the RITZ_PATH the module needs.
case_name=()
case_src=()
case_path=()
add_case() {
    case_name+=("$1")
    case_src+=("$2")
    case_path+=("$3")
}

add_case fixture "$fixture" "$RITZ_DIR"
add_case buddhafinger \
    "$REPO_ROOT/projects/buddhafinger/test/test_save.ritz" \
    "$RITZ_DIR:$REPO_ROOT/projects/buddhafinger/src"
for name in test_vec_methods test_option test_btree test_deque test_hashmap \
            test_indexmap test_sort test_string_methods test_span test_buf; do
    add_case "$name" "$REPO_ROOT/projects/ritz/ritzlib/tests/$name.ritz" "$RITZ_DIR"
done

# The emitted monomorphised functions of one module, as `prefix=count` pairs
# sorted by prefix, or `-` when it emits none.
mono_prefixes() {
    awk '
        /^define[ \t]/ {
            i = index($0, "@")
            if (i == 0) next
            name = substr($0, i + 1)
            j = match(name, /[ \t(]/)
            if (j > 0) name = substr(name, 1, j - 1)
            # A private name carries the hash of its defining file
            # (Arena__0xf92a...$Node_drop); that hash is not pressure.
            gsub(/__0x[0-9a-f]+/, "", name)
            gsub(/__[0-9a-f]{8}/, "", name)
            k = index(name, "$")
            if (k > 1) count[substr(name, 1, k - 1)]++
        }
        END { for (p in count) printf "%s %d\n", p, count[p] }
    ' "$1" | LC_ALL=C sort | awk '
        { if (n++) printf ","; printf "%s=%s", $1, $2 }
        END { if (n == 0) printf "-" }
    '
}

# The size of one module's IR with the checkout's own path taken out of it.
# Debug metadata names a file relative to its checkout root; where ritz1 finds
# no root (no .git, no rz.toml) it names it absolutely, and a private name
# carries a hash of that name (`Arena__0xf92a...`) whose hex width varies with
# it.  A byte count must not depend on where the tree is checked out.
ir_bytes() {
    LC_ALL=C awk -v root="$REPO_ROOT/" -v phys="$REPO_ROOT_PHYS/" '
        function strip(line, prefix,    i, n, kept) {
            n = length(prefix)
            kept = ""
            while ((i = index(line, prefix)) > 0) {
                kept = kept substr(line, 1, i - 1)
                line = substr(line, i + n)
            }
            return kept line
        }
        {
            line = strip(strip($0, root), phys)
            gsub(/__0x[0-9a-f]+/, "__0x", line)
            total += length(line) + 1
        }
        END { print total + 0 }
    ' "$1"
}

measure() {
    [ -x "$compiler" ] || {
        echo "mono_metrics: no compiler at $compiler (run make -C projects/ritz ritz1-bootstrap)" >&2
        return 2
    }
    printf '# case\tir_bytes\tprefixes\n'
    local total_ms=0
    local matched=0
    local i name src ritz_path work out cache log t0 t1 ms bytes prefixes
    for i in "${!case_name[@]}"; do
        name=${case_name[$i]}
        [ -z "$only" ] || [ "$name" = "$only" ] || continue
        matched=1
        src=${case_src[$i]}
        ritz_path=${case_path[$i]}
        [ -f "$src" ] || {
            echo "mono_metrics: case '$name': no source at $src" >&2
            return 2
        }
        work="$scratch/$name"
        mkdir -p "$work"
        out="$work/out.ll"
        cache="$work/cache"
        log="$work/err"
        t0=$(date +%s%N)
        if ! ( cd "$REPO_ROOT" && \
               RITZ_PATH="$ritz_path" RITZ_CACHE_DIR="$cache" \
               timeout "$COMPILE_TIMEOUT_S" "$compiler" "$src" -o "$out" ) 2>"$log"; then
            echo "mono_metrics: case '$name' did not compile:" >&2
            sed 's/^/  /' "$log" >&2
            return 2
        fi
        t1=$(date +%s%N)
        ms=$(( (t1 - t0) / 1000000 ))
        bytes=$(ir_bytes "$out")
        prefixes=$(mono_prefixes "$out")
        printf '%s\t%s\t%s\n' "$name" "$bytes" "$prefixes"
        printf 'mono_metrics: time %s %s ms\n' "$name" "$ms" >&2
        total_ms=$((total_ms + ms))
    done
    if [ -n "$only" ] && [ "$matched" -eq 0 ]; then
        echo "mono_metrics: no case named '$only'" >&2
        return 2
    fi
    printf 'mono_metrics: total compile time %s ms\n' "$total_ms" >&2
}

# One `case<TAB>prefix<TAB>count` line per pair in a `prefix=count,...` list.
split_prefixes() {
    local prefix_case=$1 list=$2
    [ "$list" = "-" ] && return 0
    [ -n "$list" ] || return 0
    local IFS=,
    local pair
    for pair in $list; do
        printf '%s\t%s\t%s\n' "$prefix_case" "${pair%%=*}" "${pair#*=}"
    done
}

compare() {
    local measured=$1
    [ -f "$baseline" ] || {
        echo "mono_metrics: no baseline at $baseline (run --update)" >&2
        return 2
    }
    [ -f "$measured" ] || {
        echo "mono_metrics: no measurement at $measured" >&2
        return 2
    }

    local -A base_bytes=() base_tol=() base_allow=() base_count=()
    local -A meas_bytes=() meas_count=() meas_seen=()
    local order=()
    local c bytes tol allow prefixes prefix_case prefix count

    while IFS=$'\t' read -r c bytes tol allow prefixes; do
        case "$c" in ''|'#'*) continue ;; esac
        [ -n "${base_bytes[$c]+x}" ] || order+=("$c")
        base_bytes[$c]=$bytes
        base_tol[$c]=$tol
        base_allow[$c]=$allow
        while IFS=$'\t' read -r prefix_case prefix count; do
            [ -n "$prefix_case" ] || continue
            base_count["$prefix_case"$'\t'"$prefix"]=$count
        done < <(split_prefixes "$c" "$prefixes")
    done <"$baseline"

    while IFS=$'\t' read -r c bytes prefixes; do
        case "$c" in ''|'#'*) continue ;; esac
        meas_bytes[$c]=$bytes
        meas_seen[$c]=1
        while IFS=$'\t' read -r prefix_case prefix count; do
            [ -n "$prefix_case" ] || continue
            meas_count["$prefix_case"$'\t'"$prefix"]=$count
        done < <(split_prefixes "$c" "$prefixes")
    done <"$measured"

    local failures=0
    local key kc base allowed
    for c in "${order[@]}"; do
        if [ -z "${meas_seen[$c]+x}" ]; then
            [ -n "$only" ] && continue
            echo "mono_metrics: REGRESSION $c: case is missing from the measurement" >&2
            failures=$((failures + 1))
            continue
        fi
        if [ $((meas_bytes[$c] * 100)) -gt $((base_bytes[$c] * (100 + base_tol[$c]))) ]; then
            echo "mono_metrics: REGRESSION $c: IR bytes ${base_bytes[$c]} -> ${meas_bytes[$c]} (allowed +${base_tol[$c]}%)" >&2
            failures=$((failures + 1))
        fi
        for key in "${!meas_count[@]}"; do
            kc=${key%%$'\t'*}
            [ "$kc" = "$c" ] || continue
            prefix=${key#*$'\t'}
            base=${base_count[$key]:-0}
            allowed=$((${base_allow[$c]:-0}))
            if [ "${meas_count[$key]}" -gt $((base + allowed)) ]; then
                echo "mono_metrics: REGRESSION $c: prefix $prefix $base -> ${meas_count[$key]} (allowed +$allowed)" >&2
                failures=$((failures + 1))
            fi
        done
    done

    for c in "${!meas_seen[@]}"; do
        if [ -z "${base_bytes[$c]+x}" ]; then
            echo "mono_metrics: REGRESSION $c: case is not in the baseline (run --update)" >&2
            failures=$((failures + 1))
        fi
    done

    if [ "$failures" -ne 0 ]; then
        return 1
    fi
    echo "mono_metrics: baseline reproduced (${#meas_seen[@]} case(s))" >&2
}

# A measured row as a baseline row, with the default tolerances.
baseline_row() {
    printf '%s\t%s\t%s\t%s\t%s\n' \
        "$1" "$2" "$IR_TOLERANCE_PCT" "$FN_ALLOWANCE" "$3"
}

# With --only the measurement holds one case: the baseline's other rows are
# kept verbatim and that case's row is replaced where it stands, or appended.
write_baseline() {
    local measured=$1
    local tmp
    local -A fresh=()
    local c bytes prefixes line
    while IFS=$'\t' read -r c bytes prefixes; do
        case "$c" in ''|'#'*) continue ;; esac
        fresh[$c]=$(baseline_row "$c" "$bytes" "$prefixes")
    done <"$measured"
    tmp=$(mktemp "${baseline}.XXXXXX") || return 2
    {
        printf '# ritz1 monomorphisation pressure baseline (AGAST #5382).\n'
        printf '# Emitted functions whose name carries a $, counted by the text before the first $.\n'
        printf '# IR bytes may grow by ir_tol_pct; a function count may not grow by more than fn_allowance.\n'
        printf '# Compile wall time is reported by mono_metrics.sh and never compared.\n'
        printf '# case\tir_bytes\tir_tol_pct\tfn_allowance\tprefixes\n'
        if [ -n "$only" ] && [ -f "$baseline" ]; then
            while IFS= read -r line; do
                case "$line" in ''|'#'*) continue ;; esac
                c=${line%%$'\t'*}
                if [ -n "${fresh[$c]+x}" ]; then
                    printf '%s\n' "${fresh[$c]}"
                    unset 'fresh[$c]'
                else
                    printf '%s\n' "$line"
                fi
            done <"$baseline"
        fi
        while IFS=$'\t' read -r c bytes prefixes; do
            case "$c" in ''|'#'*) continue ;; esac
            if [ -n "${fresh[$c]+x}" ]; then
                printf '%s\n' "${fresh[$c]}"
            fi
        done <"$measured"
    } >"$tmp" || { rm -f "$tmp"; return 2; }
    mv -f "$tmp" "$baseline" || { rm -f "$tmp"; return 2; }
    echo "mono_metrics: wrote baseline $baseline" >&2
}

if [ "$mode" = compare ]; then
    compare "$compare_file"
    exit $?
fi

scratch=$(mktemp -d "${TMPDIR:-/tmp}/mono-metrics.XXXXXX") || exit 2
trap 'rm -rf "$scratch"' EXIT INT TERM

measured="$scratch/measured.tsv"
measure >"$measured"
rc=$?
[ "$rc" -eq 0 ] || exit "$rc"
cat "$measured"

case "$mode" in
    check)
        compare "$measured"
        exit $?
        ;;
    update)
        write_baseline "$measured" || exit 2
        ;;
    report)
        ;;
esac
exit 0
