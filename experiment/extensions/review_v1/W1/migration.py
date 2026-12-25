"""Reconstruct W1's paired octagon transitions from the two frozen CSVs."""
import argparse
import csv
import hashlib
import json
import os
import shlex
from collections import Counter
from pathlib import Path

SCRIPT = Path(__file__).resolve()
ROOT = SCRIPT.parents[3]
HOLDOUT = ROOT / "out/holdout"
EXPECTED = {
    "0000->0000": 192, "0001->0000": 48, "0001->0001": 48,
    "0011->0000": 24, "0011->0001": 48, "0011->0011": 216,
}


def index(path):
    records = {}
    with path.open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream):
            if row["domain"] != "octagon" or row["k"] not in ("1", "2"):
                continue
            key = row["seed"], int(row["a"]), int(row["b"]), int(row["k"])
            if row["status"] != "ok" or key in records:
                raise ValueError(f"{path.name}: duplicate or failed row {key}")
            records[key] = row
    return records


def reconstruct(analysis, quartets):
    seeds = sorted({key[0] for key in quartets})
    if len(seeds) != 48 or len(analysis) != 1920 or len(quartets) != 1152:
        raise ValueError("expected 48 seeds, 960 versions and 576 quartets per depth")
    pairs = []
    for seed in seeds:
        for a in range(1, 4):
            for b in range(1, 5):
                pair = dict(seed=seed, a=a, b=b)
                for k in (1, 2):
                    key = seed, a, b, k
                    q = quartets[key]
                    rows = [analysis[seed, x, y, k] for x, y in ((0, 0), (a, 0), (0, b), (a, b))]
                    if any(r["n_runs"] != "2" or r["fn"] != "0" or r["fp"] not in ("0", "1")
                           or r["family"] != q["family"] for r in rows):
                        raise ValueError(f"invalid analysis evidence for {key}")
                    pattern = "".join(r["fp"] for r in rows)
                    if pattern != q["pattern"]:
                        raise ValueError(f"quartet does not match P/A/B/AB for {key}")
                    pair[f"k{k}"] = pattern
                pairs.append(pair)
    return pairs


def summarize(pairs):
    edges = Counter(f"{r['k1']}->{r['k2']}" for r in pairs)
    if edges != EXPECTED:
        raise ValueError(f"unexpected migration counts {edges}")
    new = [r for r in pairs if not r["k1"].startswith("000") and r["k2"].startswith("000")]
    if Counter((r["a"], r["b"]) for r in new) != {(1, 3): 24, (2, 3): 24, (3, 3): 24}:
        raise ValueError("unexpected composition of newly eligible quartets")
    result = dict(status="passed", domain="octagon", pairs=len(pairs), edges=edges,
                  newly_eligible_B3=len(new), new_0001_B3=sum(r["k2"] == "0001" for r in new))
    for k in ("k1", "k2"):
        counts = Counter(r[k] for r in pairs)
        result[k] = dict(patterns=counts, eligible=counts["0000"] + counts["0001"],
                         hits=counts["0001"], ab_fp=sum(r[k][-1] == "1" for r in pairs))
    return result


def report(stats):
    lines = ["# W1 留出集的告警模式迁移", "",
             f"八边形域下按 (seed, a, b) 配对 {stats['pairs']} 组。四位依次表示 P、A、B、AB。",
             "每个版本都完成两轮分析，状态正常且未漏报监测点。", "",
             "| k | AB 误报 | 合格组 | 组合独有误报 | 条件率 |", "|---|---:|---:|---:|---:|"]
    for k in (1, 2):
        s = stats[f"k{k}"]
        lines.append(f"| {k} | {s['ab_fp']} | {s['eligible']} | {s['hits']} | {s['hits']/s['eligible']:.2%} |")
    lines.extend(["", "| k=1 | k=2 | 组合数 |", "|---|---|---:|"])
    for edge, count in sorted(stats["edges"].items()):
        left, right = edge.split("->")
        lines.append(f"| {left} | {right} | {count} |")
    lines.extend(["", f"原 0001 中有 {stats['edges']['0001->0000']} 组的 AB 误报消失。"
                  f"新增合格的 {stats['newly_eligible_B3']} 组均含 B3，"
                  f"其中 {stats['new_0001_B3']} 组由 0011 转入 0001，只有 B 单项的误报消失。", ""])
    return "\n".join(lines)


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def digests(paths):
    return {os.path.relpath(p, ROOT): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path, help="new output directory")
    out = parser.parse_args().out.resolve()
    analysis, quartets = HOLDOUT / "analysis.csv", HOLDOUT / "quartets.csv"
    pairs = reconstruct(index(analysis), index(quartets))
    stats = summarize(pairs)
    try:
        out.mkdir(parents=True, exist_ok=False)
    except FileExistsError:
        parser.error(f"refusing to overwrite {out}")
    with (out / "edges.csv").open("x", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=["seed", "a", "b", "k1", "k2"], lineterminator="\n")
        writer.writeheader()
        writer.writerows(pairs)
    write_json(out / "checks.json", stats)
    (out / "summary.md").write_text(report(stats), encoding="utf-8")
    command = ["python3", "-B", str(SCRIPT.relative_to(ROOT)), "--out", os.path.relpath(out, ROOT)]
    (out / "commands.log").write_text(shlex.join(command) + "\n", encoding="utf-8")
    write_json(out / "manifest.json", dict(status="passed", inputs=digests([SCRIPT, analysis, quartets]),
                                           outputs=digests(out.iterdir())))
    print(json.dumps(stats, sort_keys=True))


if __name__ == "__main__":
    main()
