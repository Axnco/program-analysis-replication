"""Post hoc trace verification for the frozen R1 AB programs.

This script analyzes 24 AB programs at three call-string lengths with the existing
instrumented ``out/build/trace`` binary.  It compares each run with both
sealed raw AB rounds, preserves the JSON stderr event stream, and records
probe contexts and guard intervals.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import platform
import subprocess
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path


HERE = Path(__file__).resolve().parent
EXPERIMENT = next(p for p in (HERE, *HERE.parents) if (p / "build.py").is_file())
RUNS = EXPERIMENT / "runs" / "review_v1" / "R1"
DATASET = RUNS / "relations_001"
TRACE = EXPERIMENT / "out" / "build" / "trace"


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def require(ok: bool, message: object) -> None:
    if not ok:
        raise RuntimeError(message)


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def load_jsonl(path: Path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def config_from_raw(row: dict) -> dict:
    raw = row.get("raw_config") or row["raw"]["config"]
    return {k: raw[k] for k in
            ("domain", "mode", "widen_delay", "max_contexts", "max_iterations", "k")}


def run_trace(item: dict, source: Path) -> dict:
    config = config_from_raw(item)
    args = [str(TRACE), "analyze", item["file"], "--json"]
    for key, value in config.items():
        args.extend(["--" + key.replace("_", "-"), str(value)])
    proc = subprocess.run(args, cwd=DATASET, text=True, capture_output=True,
                          timeout=600, check=False)
    require(proc.returncode == 0, (item["file"], proc.returncode, proc.stderr))
    try:
        raw = json.loads(proc.stdout)
    except ValueError as exc:
        raise RuntimeError((item["file"], proc.returncode, proc.stdout, proc.stderr)) from exc
    events = []
    for line in proc.stderr.splitlines():
        try:
            events.append(json.loads(line))
        except ValueError as exc:
            raise RuntimeError((item["file"], "non-json trace stderr", line)) from exc
    require(raw.get("status") == "success" and raw.get("source") == item["file"]
            and sha(source) == item["sha256"], (item["file"], "unsuccessful or wrong input"))
    return {"raw": raw, "stderr": proc.stderr, "events": events}


def interval(value):
    if not isinstance(value, list) or len(value) != 2:
        return None
    return [int(value[0]), int(value[1])]


def trace_fields(events: list[dict], raw: dict, expected: dict) -> tuple[list[dict], list[dict], dict]:
    entries = [e for e in events if e.get("event") == "entry" and e.get("function") == "probe"]
    guards = [e for e in events if e.get("event") == "guard" and e.get("function") == "probe"]
    require(entries, (expected["file"], "missing probe entry events"))
    require(guards, (expected["file"], "missing probe guard events"))
    entry_calls = {tuple(e.get("calls", [])) for e in entries}
    guard_calls = {tuple(e.get("calls", [])) for e in guards}
    require(guard_calls <= entry_calls, (expected["file"], entry_calls, guard_calls))
    require(len(entry_calls) == len(entries), (expected["file"], "duplicate entry"))
    require(all(type(g.get("true_bottom")) is bool for g in guards),
            (expected["file"], "missing branch outcome"))
    qpos = expected["q_pos"]
    qneg = [x for x in expected["reported"] if x != qpos]
    require(qpos in raw.get("may_abort", []), (expected["file"], "Q+ lost"))
    nonbottom = [g for g in guards if g.get("true_bottom") is False]
    alert = int(bool(nonbottom))
    qneg_alert = int(bool(qneg))
    require(alert == qneg_alert,
            (expected["file"], "guard/Q- mismatch", alert, qneg_alert, expected["reported"]))
    guard_rows = []
    for g in guards:
        vars_ = g.get("vars", {})
        guard_rows.append({
            "calls": ",".join(map(str, g.get("calls", []))),
            "node": g.get("node"),
            "x_low": interval(vars_.get("x"))[0] if interval(vars_.get("x")) else None,
            "x_high": interval(vars_.get("x"))[1] if interval(vars_.get("x")) else None,
            "r_low": interval(vars_.get("r"))[0] if interval(vars_.get("r")) else None,
            "r_high": interval(vars_.get("r"))[1] if interval(vars_.get("r")) else None,
            "relation_low": interval(g.get("relation"))[0] if interval(g.get("relation")) else None,
            "relation_high": interval(g.get("relation"))[1] if interval(g.get("relation")) else None,
            "true_bottom": g.get("true_bottom"),
        })
    xvals = [v for g in guards for v in (interval(g.get("vars", {}).get("x")) or [])]
    rvals = [v for g in guards for v in (interval(g.get("vars", {}).get("r")) or [])]
    summary = {
        "probe_contexts": len(entries), "guard_contexts": len(guards),
        "x_low": min(xvals) if xvals else None, "x_high": max(xvals) if xvals else None,
        "r_low": min(rvals) if rvals else None, "r_high": max(rvals) if rvals else None,
        "true_bottom": sum(g.get("true_bottom") is True for g in guards),
        "nonbottom_guards": sum(g.get("true_bottom") is False for g in guards),
        "guard_alert": alert, "q_neg_alert": qneg_alert,
    }
    return entries, guard_rows, summary


def write_csv(path: Path, rows: list[dict]) -> None:
    require(rows, "empty CSV")
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def check_rounds(pair: list[dict], source: str, k: int) -> None:
    require(sorted(r["round"] for r in pair) == [1, 2], (source, k, "round ids"))
    for row in pair:
        raw = row["raw"]
        require(row["status"] == "ok" and row["exit_code"] == 0 and raw["status"] == "success"
                and row["file"] == raw["source"] == source and row["q_pos"] == 1
                and raw["config"]["domain"] == "octagon" and raw["config"]["k"] == k,
                (source, k, "invalid reference"))
        require(raw["may_abort"] == row["reported"] == pair[0]["reported"]
                and all(raw[key] == pair[0]["raw"][key] for key in ("config", "abort_sites")),
                (source, k, "inconsistent reference"))


def run(out: Path) -> dict:
    require(TRACE.is_file(), TRACE)
    require(DATASET.is_dir(), DATASET)
    require(not out.exists() or not any(out.iterdir()), f"use empty output directory: {out}")
    out.mkdir(parents=True, exist_ok=True)
    manifest = load_json(DATASET / "manifest.json")
    raw_rows = load_jsonl(DATASET / "raw_ab.jsonl")
    selected = [r for r in manifest if r["variant"] == "AB"]
    require(len(selected) == 24, len(selected))
    raw_by_key = defaultdict(list)
    for row in raw_rows:
        if row.get("variant") == "AB" and row.get("domain") == "octagon" and row.get("k") in (1, 2, 3):
            raw_by_key[(row["case"], row["property"], row["panel"], row["variant"], row["k"])].append(row)
    require(len(raw_by_key) == 72 and all(len(v) == 2 for v in raw_by_key.values()),
            {k: len(v) for k, v in raw_by_key.items() if len(v) != 2})
    trace_rows, guard_rows = [], []
    for manifest_row in selected:
        key4 = (manifest_row["case"], manifest_row["property"], manifest_row["panel"], "AB")
        source = DATASET / manifest_row["file"]
        require(source.is_file() and sha(source) == manifest_row["sha256"], manifest_row["file"])
        for k in (1, 2, 3):
            raw_pair = raw_by_key[key4 + (k,)]
            check_rounds(raw_pair, manifest_row["file"], k)
            first = raw_pair[0]
            qpos = next(s["id"] for s in first["raw"]["abort_sites"] if s["function"] == "main")
            expected_sites = {(s["id"], s["function"], s["location"]["offset"])
                              for s in first["raw"]["abort_sites"]}
            item = dict(manifest_row, k=k, q_pos=qpos, reported=first["reported"],
                        expected_sites=expected_sites, raw_reports=[r["reported"] for r in raw_pair],
                        raw_config=first["raw"]["config"])
            trace = run_trace(item, source)
            actual_sites = {(s["id"], s["function"], s["location"]["offset"])
                            for s in trace["raw"].get("abort_sites", [])}
            require(actual_sites == expected_sites, (item["file"], k, expected_sites, actual_sites))
            require(trace["raw"]["config"] == first["raw"]["config"]
                    and trace["raw"]["abort_sites"] == first["raw"]["abort_sites"],
                    (item["file"], k, "trace config or sites changed"))
            require(trace["raw"].get("may_abort") == first["reported"],
                    (item["file"], k, first["reported"], trace["raw"].get("may_abort")))
            entries, guards, fields = trace_fields(trace["events"], trace["raw"], item)
            base = {"case": item["case"], "property": item["property"], "panel": item["panel"],
                    "variant": "AB", "domain": "octagon", "k": k, "file": item["file"],
                    "source_sha256": manifest_row["sha256"], "trace_sha256": sha(TRACE),
                    "raw_round_reports": item["raw_reports"], "reported": first["reported"],
                    "q_pos": qpos, "q_neg": [x for x in first["reported"] if x != qpos],
                    "sites": sorted([list(x) for x in expected_sites]), "fields": fields,
                    "entries": entries, "stderr": trace["stderr"], "raw": trace["raw"]}
            trace_rows.append(base)
            for g in guards:
                guard_rows.append({"case": item["case"], "property": item["property"],
                                   "panel": item["panel"], "variant": "AB", "domain": "octagon",
                                   "k": k, "file": item["file"], **g})
    write_jsonl = lambda p, rows: p.write_text("".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n" for r in rows), encoding="utf-8")
    write_jsonl(out / "traces.jsonl", trace_rows)
    write_csv(out / "guards.csv", guard_rows)
    focus = {}
    for key in (("curl", "p3", "dedup"), ("stb", "p1", "dedup"), ("stb", "p2", "dedup"),
                ("curl", "p3", "wrapper"), ("stb", "p1", "wrapper"), ("stb", "p2", "wrapper")):
        focus["/".join(key)] = [{"k": k, **next(r["fields"] for r in trace_rows
                         if (r["case"], r["property"], r["panel"]) == key and r["k"] == k)}
                                for k in ((1, 2) if key[2] == "dedup" else (2, 3))]
    summary = {
        "status": "passed", "created_utc": now(), "batch": "relations_001", "output": str(out),
        "script": str(Path(__file__).resolve()), "script_sha256": sha(Path(__file__)),
        "trace_binary": str(TRACE), "trace_binary_sha256": sha(TRACE), "python": platform.python_version(),
        "source_manifest": str(DATASET / "manifest.json"), "raw_ab": str(DATASET / "raw_ab.jsonl"),
        "programs": 24, "analyses": len(trace_rows), "rounds_compared": 2,
        "guards": len(guard_rows), "qpos_retained": all(r["q_pos"] in r["reported"] for r in trace_rows),
        "nonbottom_guards": sum(r["fields"]["nonbottom_guards"] for r in trace_rows),
        "focus": focus,
        "reproduce": "conda run -n fdulang-paper python -B extensions/review_v1/R1/trace_ab.py --out runs/review_v1/R1/trace_$(date +%Y%m%d_%H%M%S)",
    }
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True, help="fresh diagnostic directory")
    args = parser.parse_args()
    print(json.dumps(run(args.out.resolve()), ensure_ascii=False, indent=2))
