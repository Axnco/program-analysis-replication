#!/usr/bin/env bash
# Offline replay. All generated files go to a temporary directory.
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"

usage() {
    cat <<'HELP'
Usage: ./run_reproduce.sh [--replay]
  Default   Check Python 3.9+, C++17 and the bundled source, then replay.
  --replay  Replay archived results with Python alone.
  --help    Display this message.
Set PYTHON or CXX to select a Python interpreter or C++ compiler.
No network access, model credentials or third-party Python packages are needed.
HELP
}

if (( $# > 1 )); then usage >&2; exit 2; fi
case "${1:-}" in
    -h|--help) usage; exit 0 ;;
    ""|--replay) ;;
    *) usage >&2; exit 2 ;;
esac

fail() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }
python="${PYTHON:-python3}"
command -v "$python" >/dev/null || fail "Python interpreter not found: $python"
"$python" -B -c 'import sys; sys.exit(sys.version_info < (3, 9))' || fail "Python 3.9+ required"
if [[ $# == 0 ]]; then
    compiler="${CXX:-c++}"
    command -v "$compiler" >/dev/null || fail "Missing $compiler. Use --replay for Python-only checks."
    [[ -f code/src/main.cpp && -f code/include/fdulang/analysis.hpp ]] || fail "Missing FDULang sources in code/"
    "$compiler" -std=c++17 -Icode/include -Icode/src -fsyntax-only code/src/main.cpp
    echo "C++17 syntax check passed for the FDULang entry point."
fi

cd experiment
for file in results_audit.py width_check.py out/dataset/validation.json \
            out/{dev,holdout}/raw.jsonl out/model/holdout.jsonl out/audit/{metrics.json,rounds.csv}; do
    [[ -f "$file" ]] || fail "Missing experiment/$file"
done

echo "Replaying semantic checks, analyzer logs and archived model responses..."
"$python" -B - <<'PY'
import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile

import width_check

archive = Path("out/audit")

def read_csv(path):
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))

def compare(actual, expected, filename):
    if actual != expected:
        raise SystemExit(f"Replay differs from {archive / filename}")

with tempfile.TemporaryDirectory() as work:
    subprocess.run([sys.executable, "-B", "results_audit.py", "--save", work],
                   check=True, stdout=subprocess.DEVNULL)
    metrics = json.loads((Path(work) / "metrics.json").read_text())
    compare(metrics, json.loads((archive / "metrics.json").read_text()), "metrics.json")
    compare(read_csv(Path(work) / "rounds.csv"), read_csv(archive / "rounds.csv"), "rounds.csv")

print(f"Semantic executions: {sum(metrics['semantics'].values()):,}")
for split in ("dev", "holdout"):
    # Use the same computations as --stage compare without rewriting out/audit.
    predictions = list(width_check.expect(split))
    results = list(width_check.verify(split, predictions))
    for suffix, rows in (("width", predictions), ("width_result", results)):
        filename = f"{split}_{suffix}.csv"
        compare([{k: str(v) for k, v in row.items()} for row in rows],
                read_csv(archive / filename), filename)
    data = metrics[split]
    print(f"{split}: {data['runs']:,} analyzer runs, "
          f"0001 / eligible = {data['patterns']['0001']}/{data['eligible']}, "
          f"{len(results)} width checks")
print(f"Archived ranking requests: {metrics['ranking']['formal']['requests']}")
print("PASS: metrics, paired rankings and width checks match the archived reference files.")
PY
