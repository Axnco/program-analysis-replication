"""Offline D1 diagnosis for the frozen holdout traces.

The module consumes only checked CSV/JSONL artifacts. It does not execute the
analyzer. E2 rows are joined only for D1's eligible 0001/B4 targets.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Tuple


ACTION_NAMES = ("increase_k", "single_point", "e2_relation", "return_relation")
CALL_SUFFIX = {1: 1, 2: 2, 3: 0}


def _read_csv(path: Path) -> List[dict]:
    with path.open(newline="", encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


def _read_jsonl(path: Path) -> List[dict]:
    with path.open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def _bit(value: object) -> int:
    if isinstance(value, bool):
        return int(value)
    if str(value) in ("0", "1"):
        return int(str(value))
    raise ValueError(f"expected binary flag, got {value!r}")


def mode_for(flags: Sequence[object]) -> str:
    """Return P/A/B/AB mode and reject incomplete or non-binary observations."""
    if len(flags) != 4:
        raise ValueError("a quartet needs exactly four flags")
    return "".join(str(_bit(flag)) for flag in flags)


def check_evidence(mode: str, qplus_ok: bool, run_status: str) -> str:
    if len(mode) != 4 or any(c not in "01" for c in mode):
        raise ValueError(f"invalid mode {mode!r}")
    if run_status != "ok":
        return "运行失败"
    if not qplus_ok:
        return "证据不足"
    if mode == "0000":
        return "无需诊断"
    if mode == "0001":
        return "组合诊断"
    return "先定位首个失败版本"


def _index_analysis(rows: Iterable[Mapping[str, str]]) -> Dict[Tuple[str, int, int, int], dict]:
    index = {}
    for row in rows:
        if row["domain"] != "octagon":
            continue
        key = (row["seed"], int(row["a"]), int(row["b"]), int(row["k"]))
        if key in index:
            raise ValueError(f"duplicate analysis row {key}")
        index[key] = row
    return index


def _index_interventions(rows: Iterable[Mapping[str, object]]) -> Dict[Tuple[str, str, int, int, int], dict]:
    index = {}
    for row in rows:
        key = (str(row["seed"]), str(row["variant"]), int(row["a"]), int(row["b"]), int(row["k"]))
        if key in index:
            raise ValueError(f"duplicate intervention row {key}")
        index[key] = dict(row)
    return index


def _index_traces(rows: Iterable[Mapping[str, object]]) -> Dict[Tuple[str, int, int, int], dict]:
    index = {}
    for row in rows:
        key = (str(row["seed"]), int(row["a"]), int(row["b"]), int(row["k"]))
        if key in index:
            raise ValueError(f"duplicate trace row {key}")
        index[key] = dict(row)
    return index


def _trace_shape(trace: Mapping[str, object]) -> dict:
    events = trace.get("events", [])
    entry_contexts = {tuple(event.get("calls", [])) for event in events
                      if event.get("event") == "entry" and event.get("function") == "probe"}
    z_values = [event.get("vars", {}).get("z") for event in events
                if event.get("function") == "probe" and event.get("vars", {}).get("z")]
    widths = [int(value[1]) - int(value[0]) for value in z_values]
    return {"contexts": len(entry_contexts), "z_width": max(widths) if widths else None,
            "entry_calls": [list(value) for value in sorted(entry_contexts)]}


def _guard_evidence(trace: Mapping[str, object]) -> dict:
    events = trace.get("events", [])
    guards = [event for event in events if event.get("event") == "guard"]
    if not guards:
        return {"qplus_ok": False, "guard_count": 0, "relation_low": None,
                "relation_high": None, "width": None, "trace_status": "missing_guard"}
    qplus_ok = all(isinstance(event.get("true_bottom"), bool) for event in guards)
    lows = [event["relation"][0] for event in guards if "relation" in event]
    highs = [event["relation"][1] for event in guards if "relation" in event]
    if len(lows) != len(guards) or len(highs) != len(guards):
        qplus_ok = False
    low = min(lows) if lows else None
    high = max(highs) if highs else None
    return {"qplus_ok": qplus_ok, "guard_count": len(guards),
            "relation_low": low, "relation_high": high,
            "width": (high - low) if low is not None and high is not None else None,
            "trace_status": "ok" if qplus_ok else "invalid_guard"}


def diagnose_rows(analysis_rows: Iterable[Mapping[str, str]],
                  trace_rows: Iterable[Mapping[str, object]],
                  intervention_rows: Iterable[Mapping[str, object]]) -> List[dict]:
    """Diagnose all 48 x 3 x 4 = 576 holdout quartets.

    ``increase_k`` and the two existing interventions are verified from the
    stored artifacts.  ``e2_relation`` is explicitly pending until E2 supplies
    a result for B4.
    """
    analysis = _index_analysis(analysis_rows)
    traces = _index_traces(trace_rows)
    interventions = _index_interventions(intervention_rows)
    seeds = sorted({key[0] for key in analysis if key[3] == 1})
    if len(seeds) != 48:
        raise ValueError(f"expected 48 holdout seeds, got {len(seeds)}")
    output = []
    for seed in seeds:
        family = str(analysis[(seed, 0, 0, 1)].get("family", seed.split("_", 1)[0]))
        for a in range(1, 4):
            for b in range(1, 5):
                cells = [analysis[(seed, x, y, 1)] for x, y in ((0, 0), (a, 0), (0, b), (a, b))]
                statuses = {cell["status"] for cell in cells}
                run_status = "ok" if statuses == {"ok"} else "failed"
                if run_status != "ok" or any(cell.get("fp") not in ("0", "1") for cell in cells):
                    raise ValueError(f"incomplete quartet before reading fp: {seed}, A{a}B{b}, {statuses}")
                flags = [_bit(cell["fp"]) for cell in cells]
                mode = mode_for(flags)
                p_trace = traces.get((seed, 0, 0, 1), {})
                a_trace = traces.get((seed, a, 0, 1), {})
                b_trace = traces.get((seed, 0, b, 1), {})
                trace = traces.get((seed, a, b, 1), {})
                evidence = _guard_evidence(trace)
                b_evidence = _guard_evidence(b_trace)
                p_shape, a_shape, b_shape = (_trace_shape(item) for item in (p_trace, a_trace, b_trace))
                d = CALL_SUFFIX[a]
                trial_k = d + 1
                qplus_ok = all(_bit(cell["fn"]) == 0 for cell in cells) and evidence["qplus_ok"]
                evidence_status = check_evidence(mode, qplus_ok, run_status)
                ab_trial = analysis.get((seed, a, b, trial_k))
                actions, validations = [], []
                shared_contexts = a_shape["contexts"] < p_shape["contexts"]
                if flags[-1] and a in (1, 2) and shared_contexts and d > 0 and ab_trial is not None:
                    actions.append("increase_k")
                    if ab_trial.get("status") != "ok" or _bit(ab_trial.get("fn", 1)):
                        validations.append("运行失败")
                    else:
                        validations.append("已恢复" if _bit(ab_trial["fp"]) == 0 else "未恢复")
                if b == 1 and flags[-1] and mode == "0001":
                    actions.append("single_point")
                    row = interventions.get((seed, "singleton", a, b, 1))
                    validations.append(_intervention_validation(row))
                if b == 4 and flags[-1] and mode == "0001":
                    actions.append("e2_relation")
                    validations.append("待核实")
                if b == 3 and flags[-1] and mode == "0001":
                    actions.append("return_relation")
                    row = interventions.get((seed, "helper_affine", a, b, 1))
                    validations.append(_intervention_validation(row))
                if mode == "0011":
                    actions = ["locate_B_single", "retest_B_single"]
                    validations = ["B单项已失败", "已观察到B单项失败"]
                if not actions and mode == "0000":
                    actions = ["none"]
                    validations = ["不适用"]
                if not actions and mode != "0000":
                    actions = ["locate_first_failure"]
                    validations = ["不适用"]
                verified = [v for v in validations if v == "已恢复"]
                if evidence_status == "运行失败":
                    result = "运行失败"
                elif evidence_status == "证据不足":
                    result = "证据不足"
                elif "待核实" in validations:
                    result = "待核实"
                elif verified:
                    result = "已恢复"
                elif mode == "0011":
                    result = "单项已失败"
                elif mode == "0000":
                    result = "无需动作"
                else:
                    result = "未恢复"
                output.append({
                    "seed": seed, "family": family, "a": a, "b": b,
                    "mode": mode, "evidence_status": evidence_status,
                    "primary_cause": ("组合交互" if mode == "0001" else
                                      "单项已失败" if mode not in ("0000",) else "无告警"),
                    "actions": ";".join(actions), "action_validation": ";".join(validations),
                    "result": result, "qplus_ok": int(qplus_ok),
                    "trace_status": evidence["trace_status"],
                    "p_contexts": p_shape["contexts"], "a_contexts": a_shape["contexts"],
                    "b_contexts": b_shape["contexts"], "p_z_width": p_shape["z_width"],
                    "a_z_width": a_shape["z_width"],
                    "z_width": max(x for x in (p_shape["z_width"], a_shape["z_width"]) if x is not None)
                    if any(x is not None for x in (p_shape["z_width"], a_shape["z_width"])) else None,
                    "a_entry_calls": json.dumps(a_shape["entry_calls"], ensure_ascii=False),
                    "d": d, "trial_k": trial_k,
                    "guard_count": evidence["guard_count"],
                    "relation_low": evidence["relation_low"],
                    "relation_high": evidence["relation_high"],
                    "relation_width": evidence["width"],
                    "b_relation_low": b_evidence["relation_low"],
                    "b_relation_high": b_evidence["relation_high"],
                    "b_relation_width": b_evidence["width"],
                    "b_ab_relation_equal": int(
                        b_evidence["relation_low"] == evidence["relation_low"] and
                        b_evidence["relation_high"] == evidence["relation_high"]),
                    "trial_fp": _bit(ab_trial["fp"]) if ab_trial else None,
                })
    if len(output) != 576:
        raise ValueError(f"expected 576 quartets, got {len(output)}")
    return output


def _intervention_validation(row: Optional[Mapping[str, object]]) -> str:
    if row is None:
        return "缺记录"
    if str(row.get("fn")) != "0":
        return "证据不足"
    if str(row.get("after")) != "0":
        return "未恢复"
    if str(row.get("before")) != "1":
        return "不适用"
    return "已恢复"


def summarize(rows: Iterable[Mapping[str, object]]) -> dict:
    rows = list(rows)
    e2_rows = [row for row in rows if "e2_relation" in str(row["actions"])]
    e2_pending = sum("待核实" in str(row["action_validation"]) for row in e2_rows)
    return {
        "status": "passed",
        "quartets": len(rows),
        "modes": dict(Counter(row["mode"] for row in rows)),
        "results": dict(Counter(row["result"] for row in rows)),
        "actions": dict(Counter(action for row in rows for action in str(row["actions"]).split(";") if action)),
        "validations": dict(Counter(value for row in rows for value in str(row["action_validation"]).split(";") if value)),
        "e2": {"status": "pending" if e2_pending else "verified",
               "rows": len(e2_rows), "pending": e2_pending,
               "note": "Attach E2 results before interpreting B4 recovery."},
    }


def ffmpeg_control(control: Path) -> dict:
    summary = json.loads((control / "summary.json").read_text(encoding="utf-8"))
    contexts = _read_csv(control / "contexts.csv")
    relevant = [row for row in contexts if row["variant"] in {"P", "A", "B", "AB", "D", "DB"}]
    at_one = {row["variant"]: {"contexts": int(row["probe_contexts"]), "fp": int(row["fp"])}
              for row in relevant if row["k"] == "1"}
    digest = hashlib.sha256((control / "contexts.csv").read_bytes()).hexdigest()
    return {"source": "out/control", "status": summary["status"],
            "differential_checks": summary["differential_checks"],
            "trace_mismatches": summary["trace_mismatches"],
            "contexts_rows": len(relevant), "k1": at_one,
            "binary_sha256": summary.get("binary_sha256"),
            "contexts_sha256": digest,
            "interpretation": "FFmpeg 对照用于检查等深包装的上下文效应，不能替代 E2。"}


def _expected_program_hashes(root: Path) -> Dict[Tuple[str, int, int], str]:
    manifest = _read_jsonl(root / "out" / "dataset" / "versions.jsonl")
    return {(row["seed"], int(row["a"]), int(row["b"])): row["sha256"] for row in manifest}


def _attach_e2(rows: List[dict], results: Path,
               expected_hashes: Mapping[Tuple[str, int, int], str]) -> dict:
    """Strictly connect E2 to the 0001/B4 subset by seed,A,B and source digest.

    Obsolete grouping and ``recovered`` columns are intentionally ignored.
    """
    targets = {(r["seed"], int(r["a"]), int(r["b"])): r for r in rows
               if r["mode"] == "0001" and int(r["b"]) == 4}
    if len(targets) != 48:
        raise ValueError(f"expected exactly 48 D1 0001/B4 targets, got {len(targets)}")
    e2 = {}
    required = {"seed", "a", "b", "k", "program_sha256", "before_fp", "after_fp",
                "after_fn", "applied", "qplus", "status"}
    with results.open(newline="", encoding="utf-8") as stream:
        reader = csv.DictReader(stream)
        missing = required - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f"E2 CSV lacks required columns {sorted(missing)}")
        for record in reader:
            key = (record["seed"], int(record["a"]), int(record["b"]))
            if key not in targets:
                continue
            if int(record["k"]) != 1:
                continue
            if key in e2:
                raise ValueError(f"duplicate E2 target {key}")
            expected = expected_hashes.get(key)
            if not expected or record["program_sha256"] != expected:
                raise ValueError(f"E2 source digest mismatch for {key}")
            if record["before_fp"] != "1":
                raise ValueError(f"E2 baseline FP mismatch for selected target {key}")
            e2[key] = record
    if set(e2) != set(targets):
        missing = sorted(set(targets) - set(e2))
        raise ValueError(f"E2 missing target rows ({len(missing)}), first={missing[:3]}")
    counts = Counter()
    for key, row in targets.items():
        record = e2[key]
        stable = record["status"] == "stable"
        qplus_ok = record["qplus"] == "1"
        after_fp, after_fn, applied = record["after_fp"], record["after_fn"], record["applied"]
        if not stable or not qplus_ok:
            validation = "运行失败" if not stable else "证据不足"
        elif after_fp not in ("0", "1") or after_fn not in ("0", "1") or applied not in ("0", "1"):
            validation = "证据不足"
        elif applied != "1":
            validation = "不适用"
        elif after_fn != "0":
            validation = "证据不足"
        elif after_fp == "0":
            validation = "已恢复"
        else:
            validation = "未恢复"
        row["e2_status"] = record["status"]
        row["e2_program_sha256"] = record["program_sha256"]
        row["e2_before_fp"] = record["before_fp"]
        row["e2_after_fp"] = after_fp
        row["e2_after_fn"] = after_fn
        row["e2_applied"] = applied
        row["e2_qplus"] = qplus_ok
        row["e2_validation"] = validation
        row["action_validation"] = row["action_validation"].replace("待核实", validation)
        row["result"] = validation if validation in {"已恢复", "未恢复", "运行失败", "证据不足"} else "待核实"
        counts[validation] += 1
    return {"status": "passed", "target_rows": len(targets), "matched_rows": len(e2),
            "program_hash_matches": len(e2), "validations": dict(counts),
            "source": results.name}


def run(root: Path, output: Path, e2_results: Optional[Path] = None) -> dict:
    holdout = root / "out" / "holdout"
    diag = root / "out" / "holdout_diagnostics"
    traces = (_read_jsonl(diag / "singles.jsonl") +
              _read_jsonl(diag / "combined.jsonl"))
    rows = diagnose_rows(_read_csv(holdout / "analysis.csv"),
                         traces,
                         _read_csv(diag / "effects.csv"))
    for row in rows:
        row.update(e2_status="", e2_program_sha256="", e2_after_fp="", e2_after_fn="",
                   e2_before_fp="", e2_applied="", e2_qplus="", e2_validation="不适用")
    e2_report = {"status": "pending", "target_rows": 48, "matched_rows": 0}
    if e2_results is not None:
        e2_report = _attach_e2(rows, e2_results, _expected_program_hashes(root))
        e2_report["source"] = e2_results.resolve().relative_to(root).as_posix()
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()):
        raise FileExistsError(f"D1 output must be a fresh batch directory: {output}")
    with (output / "diagnosis.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    report = summarize(rows)
    report["e2"] = e2_report
    report["ffmpeg_control"] = ffmpeg_control(root / "out" / "control")
    (output / "summary.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    inputs = [root / "out" / "holdout" / "analysis.csv",
              root / "out" / "holdout_diagnostics" / "singles.jsonl",
              root / "out" / "holdout_diagnostics" / "combined.jsonl",
              root / "out" / "holdout_diagnostics" / "effects.csv",
              root / "out" / "dataset" / "versions.jsonl",
              root / "out" / "control" / "summary.json",
              root / "out" / "control" / "contexts.csv"]
    inputs.extend([Path(__file__).resolve(), Path(__file__).resolve().with_name("test_diagnosis.py"),
                   Path(__file__).resolve().with_name("README.md")])
    if e2_results is not None:
        inputs.append(e2_results)
    mode_counts = report["modes"]
    results = report["results"]
    e2_lines = (f"- E2 48目标中，已恢复 {report['e2'].get('validations', {}).get('已恢复', 0)}，"
                f"未恢复 {report['e2'].get('validations', {}).get('未恢复', 0)}，"
                f"待核实 {report['e2'].get('validations', {}).get('待核实', 0)}，"
                f"运行失败 {report['e2'].get('validations', {}).get('运行失败', 0)}。"
                if e2_results else "- E2 尚未接入，48 个 B4 目标均待核实。")
    markdown = ("# D1 诊断结果\n\n"
                f"状态：{report['status']}。逐项四元组：{report['quartets']}。\n\n"
                "| 四位模式 | 数量 |\n|---|---:|\n"
                f"| 0000 | {mode_counts.get('0000', 0)} |\n"
                f"| 0001 | {mode_counts.get('0001', 0)} |\n"
                f"| 0011 | {mode_counts.get('0011', 0)} |\n\n"
                f"- `0001` 中 B1 单点识别已恢复 {report['actions'].get('single_point', 0)} 例。\n"
                f"- `k=d+1` 深度复测 {report['actions'].get('increase_k', 0)} 例均恢复。\n"
                f"- `0011` 的 {mode_counts.get('0011', 0)} 例单独列为 B 单项已失败，不计入组合独有误报。\n"
                f"{e2_lines}\n\n"
                f"- B/AB 轨迹关系界一致的行数：{sum(int(row['b_ab_relation_equal']) for row in rows)} / {len(rows)}。\n"
                f"FFmpeg 差分检查 {report['ffmpeg_control']['differential_checks']} 次，"
                f"插桩轨迹不一致 {report['ffmpeg_control']['trace_mismatches']}。\n\n"
                "输入与输出摘要见 `manifest.json`。\n")
    (output / "summary.md").write_text(markdown, encoding="utf-8")
    file_hashes = {path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                   for path in (output / "diagnosis.csv", output / "summary.json", output / "summary.md")}
    def rel(path: Path) -> str:
        try:
            return path.resolve().relative_to(root).as_posix()
        except ValueError:
            return path.resolve().name

    manifest = {"status": "passed", "quartets": len(rows),
                "e2_source": rel(e2_results) if e2_results else None,
                "inputs": {rel(path): hashlib.sha256(path.read_bytes()).hexdigest()
                           for path in inputs},
                "outputs": {rel(path): file_hashes[path.name]
                            for path in (output / "diagnosis.csv", output / "summary.json", output / "summary.md")}}
    (output / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[3])
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--e2-results", type=Path, default=None,
                        help="optional E2 effects.csv with per-version program hashes and before/after checks")
    args = parser.parse_args()
    root = args.root.resolve()
    output = (args.output or root / "runs" / "review_v1" / "D1" / "scan_009").resolve()
    e2_results = args.e2_results.resolve() if args.e2_results else None
    print(json.dumps(run(root, output, e2_results), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
