"""E1 stage 1. Only read the seed plan and A-only z intervals. Never open AB results."""
import argparse
import csv
from datetime import datetime, timezone
import hashlib
from itertools import product
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PLAN = ROOT.parent / "实验方案"
SINGLES = ROOT / "out/blind_pool/singles.jsonl"
SEEDS = PLAN / "seed_plan.csv"
DELTAS = range(8)
AS, BS = (1, 2, 3), (1, 4)
KEY = ("seed", "delta", "a", "b")


def check(ok, message):
    if not ok:
        raise ValueError(message)


def batch(name):
    check(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]*", name), "invalid batch name")
    return ROOT / "runs/review_v1/E1" / name


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def now():
    return datetime.now(timezone.utc).isoformat()


def read_table(path):
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def select():
    rows = [s for s in read_table(SEEDS) if s["family"] == "F8" and s["layout"] == "points"]
    expected = set(product(("z_plus_c", "z_minus_c", "c_minus_z"), ("2", "5")))
    seeds = {s["planned_id"]: s for s in rows}
    check(len(seeds) == len(rows) == 6 and all(s["split"] == "holdout" for s in rows)
          and {(s["expression"], s["c"]) for s in rows} == expected, "unexpected seed matrix")
    return seeds


def intervals(seeds):
    result = {}
    with SINGLES.open() as f:
        for r in map(json.loads, f):
            if r["seed"] not in seeds or r["a"] not in AS or r["b"] != 0 or r["k"] != 1:
                continue
            key = r["seed"], r["a"]
            parts = [dict(calls=e["calls"], z=e["vars"]["z"]) for e in r["events"]
                     if e["function"] == "probe" and e["event"] == "assign_y"]
            check(parts and key not in result and len({tuple(x["calls"]) for x in parts}) == len(parts)
                  and all(x["z"][0] <= x["z"][1] for x in parts), f"invalid A trace {key}")
            result[key] = parts
    check(set(result) == set(product(seeds, AS)), "missing A-only trace")
    return result


def predict(seeds, traces):
    for s, d, a, b in product(seeds, DELTAS, AS, BS):
        c = int(seeds[s]["c"])
        width = max(t["z"][1] - t["z"][0] for t in traces[s, a])
        radius = width * (1 if b == 1 else 2)
        yield dict(seed=s, delta=d, a=a, b=b, c=c, threshold=c+d, width=width, radius=radius,
                   low=c-radius, high=c+radius, alert=int(radius > d))


def inputs():
    return {"seed_plan.csv": digest(SEEDS), "singles.jsonl": digest(SINGLES),
            "predict.py": digest(HERE / "predict.py")}


def seal(out):
    out.mkdir(parents=True, exist_ok=False)
    before = inputs()
    seeds = select()
    traces = intervals(seeds)
    with (out / "a_intervals.jsonl").open("x") as f:
        for (s, a), events in sorted(traces.items()):
            print(json.dumps(dict(seed=s, a=a, b=0, k=1, events=events)), file=f)
    rows = list(predict(seeds, traces))
    with (out / "predictions.csv").open("x", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    check(before == inputs(), "prediction inputs changed")
    lock = dict(sealed_utc=now(), inputs=before, rows=len(rows),
                predictions_sha256=digest(out / "predictions.csv"),
                intervals_sha256=digest(out / "a_intervals.jsonl"))
    (out / "prediction_seal.json").write_text(json.dumps(lock, indent=2) + "\n")
    print(lock)
    print("Predicted 0001 by delta", [sum(x["alert"] for x in rows if x["delta"] == d) for d in DELTAS])


def unseal(out):
    lock = json.loads((out / "prediction_seal.json").read_text())
    check(lock["inputs"] == inputs() and lock["rows"] == 288
          and lock["predictions_sha256"] == digest(out / "predictions.csv")
          and lock["intervals_sha256"] == digest(out / "a_intervals.jsonl"), "prediction seal mismatch")
    seeds = select()
    rows = [{k: v if k == "seed" else int(v) for k, v in r.items()}
            for r in read_table(out / "predictions.csv")]
    check(rows == list(predict(seeds, intervals(seeds))), "prediction replay failed")
    return seeds, rows, lock


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("batch")
    seal(batch(parser.parse_args().batch))
