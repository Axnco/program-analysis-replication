"""Reconstruct E1 from sealed predictions, source files and raw CLI logs."""
import argparse
from collections import Counter
import csv
import io
from itertools import product
import json

from predict import (HERE, DELTAS, AS, BS, KEY, batch, check, digest, read_table, unseal)
from scan import (HOLDOUT, ORIGINAL, DOMAIN, K, ar, dataset, dependencies, validate_case)


def lines(out, name):
    with (out / name).open() as f:
        yield from map(json.loads, f)


def index(rows, columns=KEY):
    result = {}
    for r in rows:
        key = tuple(r[c] for c in columns)
        check(key not in result, f"duplicate key {key}")
        result[key] = r
    return result


def confirm_concrete(out, seeds):
    versions = index(lines(out, "versions.jsonl"))
    executions = index(lines(out, "executions.jsonl"), ("file",))
    check(set(versions) == set(product(seeds, DELTAS, (0, *AS), (0, *BS)))
          and len(executions) == 576, "incomplete source matrix")
    counts = Counter()
    baseline = {}
    for (s, d, a, b), v in sorted(versions.items()):
        name = v["file"]
        check(name == f"programs/d{d}/{s}/A{a}B{b}.fdulang" and digest(out / name) == v["sha256"]
              and v["split"] == "holdout" and v["family"] == "F8" and v["unblinded"] and v["verified"],
              name)
        e = executions[name,]
        saved = [r["fdulang"] for r in e["runs"]]
        check(all(r["source"] == name for r in [e["check"], *saved]), name)
        item, log, results = validate_case(seeds[s], v, (out / name).read_text(), e["check"], saved)
        check(item == v and log == e and baseline.setdefault((s, d), results) == results, name)
        counts.update(k or status for status, k in results)
        if d == 2:
            check((out / name).read_bytes() == (ORIGINAL / s / f"A{a}B{b}.fdulang").read_bytes(), name)
    return versions, dict(counts)


def original(filename, seeds):
    rows = [dict(r, a=int(r["a"]), b=int(r["b"])) for r in read_table(HOLDOUT / filename)
            if r["seed"] in seeds and r["domain"] == DOMAIN and r["k"] == str(K)
            and int(r["b"]) in (0, *BS)]
    return index(rows, ("seed", "a", "b"))


def trace_fields(t, clean, v):
    matched = t["status"] == clean["status"] == "ok" and " ".join(t["reported"]) == clean["reported"]
    result = dict(trace_status=t["status"], trace_match=int(matched), guard_low=None,
                  guard_high=None, guard_contexts=None, branch_alert=None, branch_match=None)
    if t["status"] != "ok":
        return result
    events = list(map(json.loads, t["stderr"].splitlines()))
    guards = [e for e in events if e["function"] == "probe" and e["event"] == "guard"]
    calls = {tuple(e["calls"]) for e in events if e["event"] == "entry" and e["function"] == "probe"}
    check(guards and len(guards) == len(calls) and {tuple(g["calls"]) for g in guards} == calls,
          f'guard coverage {v["file"]}')
    lo = min(g["relation"][0] for g in guards)
    hi = max(g["relation"][1] for g in guards)
    alert = int(any(not g["true_bottom"] for g in guards))
    consistent = all(g["true_bottom"] == (g["relation"][1] <= v["c"] + v["delta"]) for g in guards)
    result.update(guard_low=lo, guard_high=hi, guard_contexts=len(guards), branch_alert=alert,
                  branch_match=int(consistent and alert == clean["fp"]))
    return result


def analyze_logs(out, versions, seeds):
    baseline = original("analysis.csv", seeds)
    check(len(baseline) == 72, "baseline versions")
    clean = index(lines(out, "raw.jsonl"), (*KEY, "round"))
    trace = index(lines(out, "trace.jsonl"))
    check(set(clean) == {(*k, n) for k in versions for n in (1, 2)} and trace.keys() == versions.keys(),
          "missing analysis records")
    rows = []
    for key, v in versions.items():
        s, d, a, b = key
        pair = [clean[*key, n] for n in (1, 2)]
        for raw in [*pair, trace[key]]:
            check(raw["sha256"] == v["sha256"] and raw["file"] == v["file"], key)
            if raw["status"] == "ok":
                x = raw["raw"]
                check(raw["reported"] == sorted(x["may_abort"]) and x["source"] == v["file"]
                      and ar.inventory(x["abort_sites"]) == {(i["id"], i["function"], i["offset"])
                                                            for i in v["sites"].values()}
                      and all(x["config"][k] == val for k, val in ar.config(DOMAIN, K).items()), key)
        result = ar.reduce_runs(v, DOMAIN, K, pair)
        result.update(delta=d, file=v["file"], **trace_fields(trace[key], result, v),
                      same_source=None, same_reported=None)
        if d == 2:
            old = baseline[s, a, b]
            result.update(same_source=int(old["sha256"] == v["sha256"]),
                          same_reported=int(old["status"] == result["status"] == "ok"
                                            and old["reported"] == result["reported"]))
        rows.append(result)
    return rows


def quartet(p, block):
    names = ("P", "A", "B", "AB")
    bad = [f'{n}={v["status"]}' for n, v in zip(names, block) if v["status"] != "ok"]
    missed = [n for n, v in zip(names, block) if v["fn"] == 1]
    if missed:
        bad.append("missed_positive=" + ",".join(missed))
    status = "ok" if not bad else "missed_positive" if missed else "invalid"
    bits = "" if bad else "".join(str(v["fp"]) for v in block)
    eligible = bits in ("0000", "0001")
    ab = block[-1]
    fields = {k: ab[k] for k in ("guard_low", "guard_high", "guard_contexts", "branch_alert", "branch_match")}
    bounds = (ab["guard_low"], ab["guard_high"])
    return dict(p, **fields, pattern=bits, q_pos=int(not missed) if all(v["status"] == "ok" for v in block)
                else None, status=status, eligible=int(eligible),
                reason="|".join(bad) if bad else "" if eligible else "P/A/B alert",
                observed=ab["fp"], hit=int(bits == "0001") if eligible else None,
                trace_match=int(all(v["trace_match"] for v in block)),
                same_bounds=int(bounds == (p["low"], p["high"])) if None not in bounds else None,
                same_alert=int(ab["fp"] == p["alert"]) if ab["fp"] is not None else None,
                same_pattern=None)


def compare(predictions, rows, seeds):
    versions = index(rows)
    baseline = original("quartets.csv", seeds)
    predicted = index(predictions)
    check(set(predicted) == set(product(seeds, DELTAS, AS, BS)) and len(baseline) == 36, "quartet keys")
    result = []
    for key, p in sorted(predicted.items()):
        s, d, a, b = key
        block = [versions[s, d, i, j] for i, j in ((0, 0), (a, 0), (0, b), (a, b))]
        r = quartet(p, block)
        if d == 2:
            old = baseline[s, a, b]
            r["same_pattern"] = int(old["status"] == r["status"] == "ok" and old["pattern"] == r["pattern"])
        result.append(r)
    return result


def aggregate(rows):
    for d in DELTAS:
        for b in BS:
            group = [r for r in rows if (r["delta"], r["b"]) == (d, b)]
            eligible = [r for r in group if r["eligible"]]
            hits = sum(r["hit"] for r in eligible)
            yield dict(delta=d, b=b, planned=len(group), eligible=len(eligible),
                       predicted=sum(r["alert"] for r in group), hits=hits,
                       rate=hits/len(eligible) if eligible else None,
                       same_bounds=sum(r["same_bounds"] == 1 for r in group),
                       same_alert=sum(r["same_alert"] == 1 for r in group))


def summarize(rows, obs, outcomes):
    counts = dict(programs=len(rows), concrete=sum(outcomes.values()), outcomes=outcomes,
                  domain_checks=len(rows)*len(dataset.INSIDE), outside_checks=len(rows)*4,
                  witnesses=len(rows), clean_runs=sum(r["n_runs"] for r in rows),
                  trace_runs=len(rows), quartets=len(obs), eligible=sum(r["eligible"] for r in obs),
                  patterns=dict(Counter(r["pattern"] for r in obs)), 
                  same_bounds=sum(r["same_bounds"] == 1 for r in obs),
                  same_alert=sum(r["same_alert"] == 1 for r in obs),
                  trace_match=sum(r["trace_match"] for r in rows),
                  delta2_sources=sum(r["same_source"] == 1 for r in rows),
                  delta2_alarms=sum(r["same_reported"] == 1 for r in rows),
                  delta2_patterns=sum(r["same_pattern"] == 1 for r in obs))
    failures = dict(failed=sum(r["status"] == "failed" for r in rows),
                    unstable=sum(r["status"] == "unstable" for r in rows),
                    missed_positive=sum(r["fn"] == 1 for r in rows),
                    trace_failed=sum(r["trace_status"] != "ok" for r in rows),
                    trace_mismatch_or_missing=len(rows)-counts["trace_match"],
                    branch_mismatch_or_missing=sum(r["branch_match"] != 1 for r in rows),
                    bounds_mismatch_or_missing=len(obs)-counts["same_bounds"],
                    alert_mismatch_or_missing=len(obs)-counts["same_alert"],
                    ineligible=len(obs)-counts["eligible"],
                    delta2_source=72-counts["delta2_sources"], delta2_alarm=72-counts["delta2_alarms"],
                    delta2_pattern=36-counts["delta2_patterns"])
    return counts, failures


def summary(info, group):
    c = info["counts"]
    lines = [
        "# E1　F8 点值布局的误差阈值扫描",
        "",
        "探索性分析。原留出集已揭盲。八个阈值复用同一批 6 个种子，δ=2 复现原结果。"
        "每个 δ 内四个版本共用检查条件 D > c + δ。跨阈值改变性质，不能把 288 组视为独立样本。",
        "",
        "过程间八边形域，k=1。取 A 单项在 probe 赋值 y 前各上下文的最大 z 区间宽度 w。"
        "预测 B1 半径为 w，B4 为 2w。半径严格大于 δ 时预测 AB 告警。"
        "先保存预测表与摘要，再生成并分析新程序。",
        "",
        "| δ | B1 预测 | B1 实测 / 合格 | B4 预测 | B4 实测 / 合格 | 合计 0001 / 合格 |",
        "|---:|---:|---:|---:|---:|---:|"]
    for d in DELTAS:
        x, y = [r for r in group if r["delta"] == d]
        lines.append(f'| {d} | {x["predicted"]} | {x["hits"]}/{x["eligible"]} | {y["predicted"]} | '
                     f'{y["hits"]}/{y["eligible"]} | {x["hits"]+y["hits"]}/{x["eligible"]+y["eligible"]} |')
    lines += ["", f'共 {c["eligible"]}/288 组合格。预测上下界符合 {c["same_bounds"]}/288，'
              f'AB 告警符合 {c["same_alert"]}/288。运行状态为 {info["status"]}。']
    if info["status"] == "passed":
        lines += ["", "A1、A2 的 w=3，B1 在 δ=3 时首次清除误报，B4 在 δ=6 时首次清除误报。"
                  "两处各 12 组均在上界等于阈值时排除错误分支。A3 的 w=0，全程无组合独有误报。"
                  "这一结果仅支持当前 6 个种子和配置上的边界预测。"]
    lines += ["", "## 核验记录", "",
              f'- 576 份程序各执行 13 个输入。{c["domain_checks"]} 次域内执行满足 D=c，'
              f'{c["outside_checks"]} 次域外执行由入口保护终止，每个程序均见证 Q+。',
              f'- 两轮原版分析共 {c["clean_runs"]} 次，插桩与原版告警一致 {c["trace_match"]}/576。'
              '两轮均有效且稳定、四个版本均报告 Q+、前三位为 000 才计入分母。',
              f'- δ=2 源码一致 {c["delta2_sources"]}/72，告警一致 {c["delta2_alarms"]}/72，'
              f'四位模式一致 {c["delta2_patterns"]}/36。',
              '- 按 (seed, delta, a, b) 连接 predictions.csv 与 observed.csv。'
              'analysis.csv 为程序级结果，by_delta.csv 为分组结果，exceptions.csv 保留未通过项。'
              '原始记录见 executions.jsonl、raw.jsonl 和 trace.jsonl。',
              "", "## 复算与重跑", "", "在experiment 目录内，使用 fdulang-paper 环境。"
              "第一条命令只读复算。重新执行时请选用尚不存在的批次名。", "", "```sh",
              *info["commands"], "```", ""]
    return "\n".join(lines)


def table_bytes(rows, columns=None):
    stream = io.StringIO(newline="")
    w = csv.DictWriter(stream, fieldnames=columns or list(rows[0]))
    w.writeheader()
    w.writerows(rows)
    return stream.getvalue().encode()


def report(out, verify):
    seeds, predictions, seal = unseal(out)
    start = json.loads((out / "start.json").read_text())
    finish = json.loads((out / "finish.json").read_text())
    check(seal["sealed_utc"] < start["started_utc"] < finish["finished_utc"]
          and start["seal_sha256"] == digest(out / "prediction_seal.json")
          and all(digest(out / n) == h for n, h in finish["hashes"].items()), "changed raw logs")
    check(start["dependencies"] == dependencies(), "changed experiment dependencies")
    versions, outcomes = confirm_concrete(out, seeds)
    rows = analyze_logs(out, versions, seeds)
    obs = compare(predictions, rows, seeds)
    group = list(aggregate(obs))
    problems = [r for r in obs if not r["eligible"] or r["same_bounds"] != 1 or r["same_alert"] != 1
                or not r["trace_match"] or r["same_pattern"] == 0 or r["branch_match"] != 1]
    counts, failures = summarize(rows, obs, outcomes)
    status = "review" if any(failures.values()) else "passed"
    cmd = "python -B extensions/review_v1/E1/"
    commands = [cmd + f"report.py {out.name} --verify", cmd + "predict.py NEW_BATCH",
                cmd + "scan.py NEW_BATCH --jobs 4", cmd + "report.py NEW_BATCH"]
    info = dict(status=status, scope="E1 exploratory, previously unblinded", batch=out.name,
                counts=counts, failures=failures, commands=commands, prediction=seal, **start,
                finished_utc=finish["finished_utc"], raw_sha256=finish["hashes"],
                finish_sha256=digest(out / "finish.json"), report_sha256=digest(HERE / "report.py"),
                baselines={p: digest(HOLDOUT / p) for p in ("analysis.csv", "quartets.csv")})
    files = {"summary.md": summary(info, group).encode(), "analysis.csv": table_bytes(rows),
             "observed.csv": table_bytes(obs), "by_delta.csv": table_bytes(group),
             "exceptions.csv": table_bytes(problems, list(obs[0]))}
    import hashlib
    info["tables_sha256"] = {n: hashlib.sha256(v).hexdigest() for n, v in files.items()}
    files["manifest.json"] = (json.dumps(info, indent=2, ensure_ascii=False) + "\n").encode()
    if verify:
        for name, payload in files.items():
            check((out / name).read_bytes() == payload, f"replay mismatch {name}")
    else:
        check(not any((out / n).exists() for n in files), "report already exists, use --verify")
        for name, payload in files.items():
            with (out / name).open("xb") as f:
                f.write(payload)
    print("Verified" if verify else "Generated", status, counts, failures)
    if status != "passed":
        raise SystemExit(1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("batch")
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    report(batch(args.batch), args.verify)
