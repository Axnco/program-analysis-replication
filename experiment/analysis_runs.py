"""Course reference checks and the frozen, development-only RQ1/RQ2 experiment."""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
import csv
from itertools import combinations, product
import json
from pathlib import Path
import random
from statistics import mean, median
import subprocess
import time

from build import PLAN, sha, write_json

SPEC = json.loads((PLAN / "design.json").read_text(encoding="utf-8"))
OPTIONS = SPEC["analysis"]
LAB = (PLAN / SPEC["regression_manifest"]).resolve()
CONFIGS = tuple(product(OPTIONS["domains"], OPTIONS["k"]))
AS = range(len(SPEC["call_transforms"]) + 1)
BS = range(len(SPEC["assignment_transforms"]) + 1)
STATS = ("contexts", "iterations", "joins", "summary_updates", "widenings")
SHUFFLE = 20261221


def require(ok, message):
    if not ok:
        raise ValueError(message)


def jsonline(f, obj):
    print(json.dumps(obj, ensure_ascii=False, separators=(",", ":")), file=f)


def table(path, rows):
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def start(out, binary, **extra):
    out.mkdir(parents=True, exist_ok=True)
    require(not any(out.iterdir()), f"Use an empty output directory: {out}")
    report = dict(status="pending", binary_sha256=sha(binary),
                  design_sha256=sha(PLAN/"design.json"), **extra)
    write_json(out / "summary.json", report)
    return report


def invoke(binary, folder, args, stdin=""):
    before = time.perf_counter()
    try:
        p = subprocess.run([str(binary), *args, "--json"], cwd=folder, input=stdin,
                           text=True, capture_output=True, timeout=OPTIONS["timeout_seconds"])
    except subprocess.TimeoutExpired:
        return dict(status="timeout", wall_ms=(time.perf_counter()-before)*1000, exit_code=None)
    elapsed = (time.perf_counter() - before) * 1000
    try:
        data = json.loads(p.stdout)
    except ValueError:
        data = None
    status = data.get("status", "bad_json") if isinstance(data, dict) else "bad_json"
    record = dict(status=status, wall_ms=elapsed, exit_code=p.returncode, raw=data)
    if status == "bad_json":
        record["stdout"] = p.stdout
    if p.stderr:
        record["stderr"] = p.stderr
    return record


def config(domain, k):
    return dict(domain=domain, mode="inter", k=k, widen_delay=OPTIONS["widen_delay"],
                max_contexts=OPTIONS["max_contexts"], max_iterations=OPTIONS["max_iterations"])


def inventory(sites):
    result = {(s["id"], s["function"], s["location"]["offset"]) for s in sites}
    require(len(result) == len(sites), "duplicate abort locations")
    return result


def analyze(binary, base, file, domain, k, expected_sites):
    cfg = config(domain, k)
    args = ["analyze", file]
    for name, value in cfg.items():
        args.extend(["--"+name.replace("_", "-"), str(value)])
    result = invoke(binary, base, args)
    result.update(file=file, domain=domain, k=k)
    if result["status"] == "success" and result["exit_code"] == 0:
        raw = result["raw"]
        try:
            require(all(raw["config"][key] == value for key, value in cfg.items()), "config")
            require(inventory(raw["abort_sites"]) == expected_sites, "sites")
            reported = raw["may_abort"]
            require(isinstance(reported, list) and len(reported) == len(set(reported)) and
                    set(reported) <= {s[0] for s in expected_sites}, "may_abort")
            require(all(type(raw["stats"][name]) is int for name in STATS), "stats")
            result.update(status="ok", reported=sorted(reported))
        except (KeyError, TypeError, ValueError) as exc:
            result.update(status="invalid_output", error=str(exc))
    elif result["status"] in ("success", "ok"):
        result["status"] = "unexpected_exit"
    return result


def run_regression(binary: Path, out: Path):
    """Check course IDs, all positive witnesses and the six complete predictions."""
    binary, out = Path(binary).resolve(), Path(out).resolve()
    cases = json.loads(LAB.read_text())["cases"]
    expected_sha = sha(LAB)
    require(len(cases) == len({c["id"] for c in cases}) == 46, "Incomplete lab manifest")
    report = start(out, binary, manifest_sha256=expected_sha, cases=len(cases),
                   witnesses=0, runs=0, mismatches=0, failed=0, fn=0, configs=[])
    with (out / "witnesses.jsonl").open("w", encoding="utf-8") as log:
        for case in cases:
            require(sha(LAB.parent / case["source"]) == case["source_sha256"], case["source"])
            for site in case["aborts"]:
                if not site["reachable"]:
                    continue
                data = invoke(binary, LAB.parent, ["run", case["source"], "--max-steps",
                              str(OPTIONS["max_steps"]), "--max-depth", str(OPTIONS["max_depth"])],
                              site["witness_input"])
                passed = (data["status"] == "abort" and data["exit_code"] == 1 and
                          data["raw"].get("abort_id") == site["id"])
                jsonline(log, dict(data, case=case["id"], target=site["id"],
                                   witness=site["witness_input"], passed=passed))
                report["witnesses"] += 1
                report["failed"] += int(not passed)
    require(report["witnesses"] == 23, "Unexpected reachable-site count")
    with (out / "raw.jsonl").open("w", encoding="utf-8") as log:
        for domain, k in product(OPTIONS["domains"], range(3)):
            path = LAB.parent / "expected" / f"{domain}-inter-k{k}.json"
            expected = json.loads(path.read_text())
            predictions = {c["id"]: c for c in expected["cases"]}
            require(expected["manifest_sha256"] == expected_sha and
                    all(expected["config"][n] == v for n,v in config(domain,k).items()) and
                    set(predictions) == {case["id"] for case in cases}, path)
            scores = dict(domain=domain, k=k, TP=0, FP=0, TN=0, FN=0,
                          mismatches=0, failed=0, reference_sha256=sha(path))
            for case in cases:
                pred = predictions[case["id"]]
                require(pred["source_sha256"] == case["source_sha256"], case["source"])
                data = analyze(binary, LAB.parent, case["source"], domain, k, inventory(case["aborts"]))
                matched = data.get("reported") == sorted(pred["may_abort"])
                jsonline(log, dict(data, case=case["id"], sha256=case["source_sha256"],
                                   expected=pred["may_abort"], matched=matched))
                report["runs"] += 1
                if data["status"] != "ok":
                    scores["failed"] += 1
                    continue
                scores["mismatches"] += int(not matched)
                for site in case["aborts"]:
                    found = site["id"] in data["reported"]
                    key = ("T" if found == site["reachable"] else "F") + ("P" if found else "N")
                    scores[key] += 1
            report["configs"].append(scores)
            report["failed"] += scores["failed"]
            report["fn"] += scores["FN"]
            report["mismatches"] += scores["mismatches"]
    require(sha(binary) == report["binary_sha256"], "Binary changed during regression")
    report["status"] = "failed" if any(report[n] for n in ("failed", "fn", "mismatches")) else "passed"
    write_json(out / "summary.json", report)
    if report["status"] != "passed":
        raise RuntimeError(f"Check regression failures in {out}")
    return report


def development_versions(dataset, binary_sha):
    """Validate the full manifest, then expose only development paths to workers."""
    validation = json.loads((dataset / "validation.json").read_text())
    manifest = dataset / "versions.jsonl"
    require(validation["status"] == "passed" and validation["binary_sha256"] == binary_sha and
            validation["versions_sha256"] == sha(manifest), "Unverified manifest or binary")
    for name in ("design.json", "seed_plan.csv"):
        require(validation["dependencies"][name] == sha(PLAN/name), f"Changed {name}")
    with (PLAN/"seed_plan.csv").open(newline="", encoding="utf-8") as f:
        plan = {s["planned_id"]:s for s in csv.DictReader(f)}
    expected = set(product(plan, AS, BS))
    seen_hashes, dev = set(), []
    for line in manifest.read_text(encoding="utf-8").splitlines():
        item = json.loads(line)
        seed, a, b = item["seed"], item["a"], item["b"]
        key = seed, a, b
        require(key in expected, f"Unexpected or duplicate {key}")
        expected.remove(key)
        require(item["verified"] is True and
                all(item[n] == plan[seed][n] for n in ("family", "split")) and
                (item["family"] in SPEC["development_families"]) == (item["split"] == "dev"),
                f"Unverified data or split mismatch {key}")
        require(item["file"] == f"programs/{seed}/A{a}B{b}.fdulang" and
                (dataset/item["file"]).resolve().is_relative_to(dataset/"programs"/seed),
                f"Invalid source path {key}")
        require(item["sha256"] not in seen_hashes and sha(dataset/item["file"]) == item["sha256"],
                f"Duplicate or changed source {key}")
        seen_hashes.add(item["sha256"])
        require(set(item["sites"]) == {"q_neg", "q_pos"} and
                len({s["id"] for s in item["sites"].values()}) == 2, f"Invalid site map {key}")
        if item["split"] == "dev":
            dev.append(item)
    require(not expected and len(dev) == 960, "Incomplete dataset")
    return dev


def run_once(binary, dataset, item, domain, k):
    require(item["split"] == "dev" and item["family"] in SPEC["development_families"],
            "Only development versions may be analyzed")
    sites = {(s["id"], s["function"], s["offset"]) for s in item["sites"].values()}
    result = analyze(binary, dataset, item["file"], domain, k, sites)
    result.update({n:item[n] for n in ("seed","family","a","b","sha256")})
    return result


def reduce_runs(item, domain, k, runs):
    """Unstable or failed samples cannot masquerade as clean executions."""
    states = {tuple(r["reported"]) for r in runs if r["status"] == "ok"}
    valid = all(r["status"] == "ok" for r in runs)
    status = "unstable" if len(states) > 1 else "ok" if valid else "failed"
    alarms = runs[0].get("reported", [])
    row = {n:item[n] for n in ("seed","family","a","b")}
    row.update(domain=domain, k=k, status=status,
               fp=int(item["sites"]["q_neg"]["id"] in alarms) if status == "ok" else None,
               fn=int(item["sites"]["q_pos"]["id"] not in alarms) if status == "ok" else None,
               reported=" ".join(alarms) if status == "ok" else None, n_runs=len(runs),
               sha256=item["sha256"], wall_ms=median(r["wall_ms"] for r in runs))
    for name in STATS:
        row[name] = median(r["raw"]["stats"][name] for r in runs) if status == "ok" else None
    return row


def compare(index, versions, domain, k):
    """Index maps (seed, a, b, domain, k) to one collapsed analysis row."""
    edges, quartets = [], []
    for seed, family in versions:
        def cell(a,b):
            return index[seed,a,b,domain,k]
        for a,b in product(AS, BS):
            if not (a or b):
                continue
            rows = [cell(0,0)]
            if a and b:
                rows.extend((cell(a,0),cell(0,b)))
            rows.append(cell(a,b))
            state = next((r["status"] for r in rows if r["status"] != "ok"), "ok")
            bits = "".join(str(r["fp"]) for r in rows) if state == "ok" else ""
            if state == "ok" and any(r["fn"] for r in rows):
                state = "missed_positive"
            record = dict(seed=seed, family=family, a=a, b=b, domain=domain, k=k,
                          status=state, pattern=bits)
            (quartets if a and b else edges).append(record)
    return edges, quartets


def rate(num, den):
    return num / den if den else None


def summarize(rows, bits):
    patterns = Counter(r["pattern"] for r in rows if r["status"] == "ok")
    counts = {f"n{x:0{bits}b}":patterns[f"{x:0{bits}b}"] for x in range(1 << bits)}
    valid = sum(patterns.values())
    missed = sum(r["status"] == "missed_positive" for r in rows)
    result = dict(total=len(rows), valid=valid, missed_positive=missed,
                  missing=len(rows)-valid-missed, **counts)
    if bits == 4:
        conditional = patterns["0000"] + patterns["0001"]
        original_clear = sum(n for pattern,n in patterns.items() if pattern.startswith("0"))
        all_patterns = Counter(r["pattern"] for r in rows if r["pattern"])
        result.update(eligible=conditional, rate=rate(patterns["0001"],conditional),
                      p0=original_clear, rate_p0=rate(patterns["0001"],original_clear),
                      rate_including_fn=rate(all_patterns["0001"],
                                            all_patterns["0000"]+all_patterns["0001"]))
    return result


def grouped(rows, fields):
    buckets = defaultdict(list)
    for row in rows:
        buckets[tuple(row[n] for n in fields)].append(row)
    for coords, group in sorted(buckets.items()):
        yield dict(zip(fields, coords)), group


def paired_configs(quartets):
    """Restrict comparison to the same clean P,A,B blocks on both sides."""
    by_config = {cfg:{} for cfg in CONFIGS}
    for r in quartets:
        if r["status"] == "ok" and r["pattern"] in ("0000", "0001"):
            index = by_config[r["domain"], r["k"]]
            index[r["seed"],r["a"],r["b"]] = int(r["pattern"][-1])
    for left, right in combinations(CONFIGS, 2):
        a, b = by_config[left], by_config[right]
        common = a.keys() & b.keys()
        left_only = sum(a[x] > b[x] for x in common)
        right_only = sum(a[x] < b[x] for x in common)
        yield dict(domain_l=left[0], k_l=left[1], domain_r=right[0], k_r=right[1],
                   common=len(common), hits_l=sum(a[x] for x in common),
                   hits_r=sum(b[x] for x in common), left_only=left_only, right_only=right_only,
                   delta_r_minus_l=rate(right_only-left_only,len(common)))


def export_tables(out, rows):
    table(out/"analysis.csv", rows)
    versions = sorted({(r["seed"],r["family"]) for r in rows})
    index = {(r["seed"],r["a"],r["b"],r["domain"],r["k"]):r for r in rows}
    singles, quartets = [], []
    for d,k in CONFIGS:
        one,two = compare(index,versions,d,k)
        singles.extend(one)
        quartets.extend(two)
    table(out/"singles.csv", singles)
    table(out/"quartets.csv", quartets)
    for name, records, bits, fields in [
        ("rq1", singles, 2, ("domain","k","a","b")),
        ("rq2_pairs", quartets, 4, ("domain","k","a","b")),
        ("rq2_families", quartets, 4, ("domain","k","family"))]:
        table(out/(name+".csv"), [dict(group, **summarize(items,bits))
                                  for group,items in grouped(records, fields)])
    table(out/"paired_configs.csv", list(paired_configs(quartets)))
    configs, leave_one = [], []
    for cfg,group in grouped(quartets, ("domain","k")):
        rates = {key["family"]:summarize(block,4)["rate"]
                 for key,block in grouped(group,("family",))}
        defined = [v for v in rates.values() if v is not None]
        configs.append(dict(cfg, **summarize(group,4), defined_families=len(defined),
                            macro_rate=mean(defined) if defined else None))
        for held in rates:
            other = [v for f,v in rates.items() if f != held and v is not None]
            leave_one.append(dict(cfg, omitted=held, defined_families=len(other),
                                  macro_rate=mean(other) if other else None))
    table(out/"rq2_configs.csv", configs)
    table(out/"leave_one_out.csv", leave_one)
    primary = next(r for r in configs if all(r[n]==v for n,v in OPTIONS["primary"].items()))
    return dict(quartets=len(quartets), singles=len(singles), primary=primary)


def run_analysis(binary: Path, dataset: Path, out: Path, jobs: int = 4):
    binary, dataset, out = (Path(p).resolve() for p in (binary, dataset, out))
    require(jobs > 0, "Positive worker count required")
    digest = sha(binary)
    dev = development_versions(dataset, digest)
    report = start(out,binary,split="dev", versions=len(dev), seeds=len({v["seed"] for v in dev}),
                   jobs=jobs, runs=0, extra_runs=0, shuffle_seeds=[],
                   versions_sha256=sha(dataset/"versions.jsonl"), analysis=OPTIONS)
    # Each verified file has a unique digest. The matrix is executed only once
    # per round and shared results are joined afterwards, never re-executed per quartet.
    tasks = list(product(range(len(dev)), CONFIGS))
    observed = defaultdict(list)

    def worker(task):
        i, (domain,k) = task
        return run_once(binary,dataset,dev[i],domain,k)

    with (out/"raw.jsonl").open("w",encoding="utf-8") as log, ThreadPoolExecutor(max_workers=jobs) as pool:
        for repeat in range(OPTIONS["clean_runs"] + 3):
            if repeat == OPTIONS["clean_runs"]:
                tasks = [task for task, runs in observed.items()
                         if len({tuple(r["reported"]) for r in runs if r["status"]=="ok"}) > 1]
                if not tasks:
                    break
            seed = SHUFFLE + repeat
            report["shuffle_seeds"].append(seed)
            random.Random(seed).shuffle(tasks)
            for pos, (task, result) in enumerate(zip(tasks,pool.map(worker,tasks)),1):
                observed[task].append(result)
                jsonline(log, dict(result, round=repeat+1, order=pos))
            report["runs"] += len(tasks)
            if repeat >= OPTIONS["clean_runs"]:
                report["extra_runs"] += len(tasks)
            log.flush()
            print(f"dev analysis round {repeat+1}: {len(tasks)} runs",flush=True)
    require(digest == sha(binary) and report["versions_sha256"] == sha(dataset/"versions.jsonl"),
            "Binary or manifest changed")
    require(all(sha(dataset/r["file"]) == r["sha256"] for r in dev), "Changed input source")
    rows = [reduce_runs(dev[i],domain,k,runs)
            for (i,(domain,k)),runs in sorted(observed.items())]
    require(len(rows) == len(dev)*len(CONFIGS), "Incomplete matrix")
    report.update(failed=sum(r["status"]=="failed" for r in rows),
                  unstable=sum(r["status"]=="unstable" for r in rows),
                  fn=sum(r["fn"]==1 for r in rows), **export_tables(out,rows))
    report["status"] = "review" if (report["failed"] or report["unstable"] or report["fn"]) else "passed"
    write_json(out/"summary.json", report)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["regression","dev"])
    parser.add_argument("binary", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--dataset", type=Path)
    parser.add_argument("--jobs", type=int, default=4)
    parsed = parser.parse_args()
    if parsed.mode == "regression":
        stats = run_regression(parsed.binary, parsed.out)
    else:
        if not parsed.dataset:
            parser.error("dev requires --dataset")
        stats = run_analysis(parsed.binary, parsed.dataset, parsed.out, parsed.jobs)
    print(json.dumps(stats,indent=2))
    if stats["status"] != "passed":
        raise SystemExit(1)
