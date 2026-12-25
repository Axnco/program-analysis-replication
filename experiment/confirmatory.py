"""Locked F5–F8 replication of the development RQ1–RQ3 measurements.

Only run() dispatches the real analyzer. Matrix and diagnostic helpers take
a measurement callback so they can be exercised on synthetic records offline.
"""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
import csv
from itertools import product
import json
from pathlib import Path
import random

import analysis_runs as ar
from analysis_runs import jsonline, require, table
from blind_pool import FAMILIES, check_binaries
from build import CODE, PLAN, ROOT, SOURCES, sha, write_json
import diagnostics as diag
from generator import check_structure, site_map
from llm_inputs import read_singles


def _binaries(build):
    hashes = check_binaries(build)
    # Diagnostic variants replace only these translation units.
    replacements = {
        "singleton": {"interprocedural.cpp": "solver_trace.cpp",
                      "labs/lab2_octagon.cpp": "octagon_singleton.cpp"},
        "helper_affine": {"interprocedural.cpp": "solver_affine.cpp"},
    }
    for name, changes in replacements.items():
        meta = json.loads((build / (name + ".json")).read_text())
        hashes[name] = sha(build / name)
        require(hashes[name] == meta["binary_sha256"] and set(meta["sources"]) == set(SOURCES),
                f"Invalid diagnostic build {name}")
        for unit, digest in meta["sources"].items():
            path = build / changes[unit] if unit in changes else CODE / "src" / unit
            require(sha(path) == digest, f"Changed build input {path}")
        for header, digest in meta["headers"].items():
            require(sha(CODE / header) == digest, f"Changed build input {header}")
    require(len(set(hashes.values())) == 4, "Expected four distinct analyzers")
    return hashes


def _holdout_versions(dataset, binary_sha):
    # This existing gate validates both partitions, file hashes, site IDs,
    # the complete seed × A × B product and the concrete verification digest.
    ar.development_versions(dataset, binary_sha)
    with (PLAN / "seed_plan.csv").open(newline="", encoding="utf-8") as f:
        plan = {r["planned_id"]: r for r in csv.DictReader(f) if r["split"] == "holdout"}
    design = product(FAMILIES, ar.SPEC["layouts"], ar.SPEC["expressions"], ar.SPEC["constants"])
    require(tuple(ar.SPEC["holdout_families"]) == FAMILIES == ("F5", "F6", "F7", "F8") and
            len(plan) == 48 and set(plan) == {"_".join(map(str, p)) for p in design},
            "Incomplete holdout plan")
    expected = set(product(plan, ar.AS, ar.BS))
    versions = []
    with (dataset / "versions.jsonl").open(encoding="utf-8") as f:
        for line in f:
            item = json.loads(line)
            if item["split"] == "dev":
                continue
            seed, a, b = item["seed"], item["a"], item["b"]
            key = seed, a, b
            require(key in expected and item["verified"] is True and item["family"] in FAMILIES and
                    seed.startswith(item["family"] + "_") and
                    all(str(item[n]) == plan[seed][n] for n in
                        ("split", "family", "layout", "expression", "c")), f"Wrong partition {key}")
            expected.remove(key)
            path = dataset / item["file"]
            require(path.resolve() == path and sha(path) == item["sha256"], f"Changed source {key}")
            source = path.read_text(encoding="utf-8")
            check_structure(plan[seed], a, b, source)
            require(item["sites"] == {name: dict(site, id="A1" if name == "q_neg" else "A2")
                                      for name, site in site_map(source).items()}, f"Wrong sites {key}")
            versions.append(item)
    require(not expected and len(versions) == 960, "Incomplete holdout matrix")
    return versions


def _matrix(out, versions, measure, workers, report):
    tasks = list(product(range(len(versions)), ar.CONFIGS))
    observed = defaultdict(list)

    def launch(task):
        i, (domain, k) = task
        return measure("fdulang", versions[i], domain, k)

    with (out / "raw.jsonl").open("w", encoding="utf-8") as log:
        for repeat in range(5):
            if repeat == 2:
                # Three extra observations only for disagreements. Never use
                # a majority vote to turn an unstable result into a clean one.
                tasks = [key for key, runs in observed.items()
                         if len({tuple(r["reported"]) for r in runs if r["status"] == "ok"}) > 1]
                if not tasks:
                    break
            seed = ar.SHUFFLE + repeat
            report["shuffle_seeds"].append(seed)
            random.Random(seed).shuffle(tasks)
            for pos, (task, row) in enumerate(zip(tasks, workers.map(launch, tasks)), 1):
                observed[task].append(row)
                jsonline(log, dict(row, round=repeat + 1, order=pos))
            report["runs"] += len(tasks)
            if repeat >= 2:
                report["extra_runs"] += len(tasks)
            log.flush()
            print(f"Holdout round {repeat+1}: {len(tasks)} runs", flush=True)
    rows = [ar.reduce_runs(versions[i], d, k, runs)
            for (i, (d, k)), runs in sorted(observed.items())]
    require(len(rows) == len(versions) * len(ar.CONFIGS) and
            report["runs"] - report["extra_runs"] == 2 * len(rows), "Missing baseline runs")
    return rows


def _blind_mismatches(rows, singles):
    seen, errors = set(), []
    for row in rows:
        if row["domain"] != "octagon" or row["k"] != 1 or (row["a"] and row["b"]):
            continue
        seed, slot = row["seed"], (row["a"], row["b"])
        require((seed, slot) not in seen, "Duplicate baseline single")
        seen.add((seed, slot))
        prior = singles[seed][slot]
        if row["status"] != "ok" or any(row[n] != prior[n] for n in ("fp", "fn")):
            errors.append([seed, *slot])
    require(seen == {(s, slot) for s in singles for slot in singles[s]}, "Missing baseline singles")
    return errors


def _diagnostic(measure, variant, item, k):
    result = measure(variant, item, "octagon", k)
    require(result["status"] == "ok", result)
    events = [json.loads(line) for line in result.pop("stderr", "").splitlines()]
    guards = [e for e in events if e["event"] == "guard"]
    owner = item["sites"]["q_neg"]["function"]
    fp = int(item["sites"]["q_neg"]["id"] in result["reported"])
    fn = int(item["sites"]["q_pos"]["id"] not in result["reported"])
    # F5 moves both assertions into check(). There is exactly one relational
    # guard per reachable context, including for the F7 temporary t.
    require(guards and all(e["function"] == owner and "relation" in e and
                           type(e["true_bottom"]) is bool for e in guards) and
            any(not e["true_bottom"] for e in guards) == bool(fp),
            f"Guard mismatch at {item['file']}, k={k}")
    obs = dict(seed=item["seed"], a=item["a"], b=item["b"], k=k, fp=fp, fn=fn, events=events)
    return obs, result


def _diagnostics(out, versions, rows, measure, workers):
    # recoveries() consumes string-valued flags, as in the development CSV.
    index = {(r["seed"], r["a"], r["b"], r["k"]):
             dict(fp=str(r["fp"]), fn=str(r["fn"]), reported=r["reported"])
             for r in rows if r["domain"] == "octagon" and r["k"] in diag.DEPTHS and r["status"] == "ok"}
    require(len(index) == 2 * len(versions), "Incomplete diagnostic baseline")

    def launch(task):
        variant, item, k = task
        obs, result = _diagnostic(measure, variant, item, k)
        ref = index[item["seed"], item["a"], item["b"], k]
        before = int(ref["fp"])
        if variant == "trace":
            require(result["reported"] == ref["reported"].split() and
                    obs["fp"] == before and obs["fn"] == int(ref["fn"]),
                    f"Instrumentation mismatch {item['file']}, k={k}")
            return obs
        effect = dict(variant=variant, group="AB" if item["a"] else "A0", family=item["family"],
                      seed=item["seed"], a=item["a"], b=item["b"], k=k, before=before, after=obs["fp"],
                      restored=int(before and not obs["fp"] and not obs["fn"]),
                      introduced=int(not before and obs["fp"]), fn=obs["fn"])
        return effect, dict(obs, variant=variant, measurement=result)

    counts = {}
    for name, depths, combined in (("singles", [1], False), ("singles_k2", [2], False),
                                   ("combined", diag.DEPTHS, True)):
        tasks = [("trace", r, k) for r, k in product(versions, depths)
                 if bool(r["a"] and r["b"]) == combined]
        with (out / (name + ".jsonl")).open("w", encoding="utf-8") as log:
            for obs in workers.map(launch, tasks):
                jsonline(log, obs)
        counts[name] = len(tasks)
    effects = []
    tasks = [(variant, r, k) for variant, r, k in product(diag.VARIANTS, versions, diag.DEPTHS)
             if r["b"] == diag.VARIANTS[variant]]
    with (out / "interventions.jsonl").open("w", encoding="utf-8") as log:
        for effect, obs in workers.map(launch, tasks):
            effects.append(effect)
            jsonline(log, obs)
    matrix = diag.recoveries(effects, index)
    table(out / "effects.csv", effects)
    table(out / "recovery.csv", matrix)
    return dict(trace_files=counts, trace_runs=sum(counts.values()), trace_mismatches=0,
                intervention_runs=len(effects),
                effects=[dict(key, runs=len(group), **{m: sum(o[m] for o in group)
                              for m in ("before", "after", "restored", "introduced", "fn")})
                         for key, group in ar.grouped(effects, ("variant", "group", "k"))],
                recovery=[dict(key, total=len(group), counts=dict(Counter(x["recovery"] for x in group)),
                               on_0001=dict(Counter(x["recovery"] for x in group if x["pattern_k1"] == "0001")))
                          for key, group in ar.grouped(matrix, ("variant", "group"))])


def run(root, jobs=4):
    from freeze import verify_lock
    root = Path(root).resolve()
    lock = verify_lock(root)
    lock_sha = sha(root / "lock.json")
    dataset, build, out, diagnostics = (root / d for d in
                                       ("dataset", "build", "holdout", "holdout_diagnostics"))
    for directory in (out, diagnostics):
        require(not directory.is_symlink() and (not directory.exists() or not any(directory.iterdir())),
                f"Use an empty output directory: {directory}")
    require(jobs > 0 and ar.OPTIONS["clean_runs"] == 2 and len(ar.CONFIGS) == 10 and
            ar.OPTIONS["primary"] == {"domain": "octagon", "k": 1} and
            ar.SPEC["mechanism"]["k"] == diag.DEPTHS == [1, 2], "Unexpected design or worker count")
    hashes = _binaries(build)
    files = {name: build / name for name in hashes}
    manifest = dataset / "versions.jsonl"
    blind = root / "blind_pool" / "singles.jsonl"
    manifest_sha, blind_sha = sha(manifest), sha(blind)
    versions = _holdout_versions(dataset, hashes["fdulang"])
    seeds = {v["seed"] for v in versions}
    singles = read_singles(blind, seeds)
    report = ar.start(out, files["fdulang"], split="holdout", versions=len(versions), seeds=len(seeds),
                      jobs=jobs, runs=0, extra_runs=0, shuffle_seeds=[], versions_sha256=manifest_sha,
                      blind_singles_sha256=blind_sha, lock_sha256=lock_sha, analysis=ar.OPTIONS)

    def measure(variant, item, domain, k):
        path = dataset / item["file"]
        require(item["split"] == "holdout" and item["family"] in FAMILIES and
                item["seed"] in seeds and item["verified"] is True and
                path.resolve() == path and sha(path) == item["sha256"], "Invalid holdout dispatch")
        sites = {(s["id"], s["function"], s["offset"]) for s in item["sites"].values()}
        result = ar.analyze(files[variant], dataset, item["file"], domain, k, sites)
        result.update({n: item[n] for n in ("seed", "family", "a", "b", "sha256")})
        return result

    def unchanged():
        require(verify_lock(root) == lock and sha(root / "lock.json") == lock_sha and
                hashes == _binaries(build) and sha(manifest) == manifest_sha and sha(blind) == blind_sha and
                all(sha(dataset / r["file"]) == r["sha256"] for r in versions), "Changed inputs")

    with ThreadPoolExecutor(max_workers=jobs) as workers:
        rows = _matrix(out, versions, measure, workers, report)
        unchanged()
        errors = _blind_mismatches(rows, singles)
        report.update(failed=sum(r["status"] == "failed" for r in rows),
                      unstable=sum(r["status"] == "unstable" for r in rows),
                      fn=sum(r["fn"] == 1 for r in rows), blind_singles=sum(map(len, singles.values())),
                      blind_mismatches=len(errors), blind_mismatch_keys=errors, **ar.export_tables(out, rows))
        require(report["runs"] - report["extra_runs"] == 19200 and report["blind_singles"] == 384,
                "Incomplete baseline or blind pool")
        report["status"] = "review" if errors or report["failed"] or report["unstable"] or report["fn"] else "passed"
        write_json(out / "summary.json", report)
        require(report["status"] == "passed", f"Review baseline in {out} before diagnostics")
        diagnostics.mkdir(exist_ok=True)
        summary = dict(status="pending", split="holdout", binary_sha256=hashes, lock_sha256=lock_sha,
                       analysis_sha256=sha(out / "analysis.csv"), versions_sha256=manifest_sha)
        write_json(diagnostics / "summary.json", summary)
        summary.update(_diagnostics(diagnostics, versions, rows, measure, workers))
        summary["course"] = diag.course_checks(files, diagnostics, workers)
    summary["course_runs"] = sum(r["runs"] for r in summary["course"])
    require(summary["trace_runs"] == 1920 and summary["intervention_runs"] == 768 and
            summary["course_runs"] == 276 and summary["analysis_sha256"] == sha(out / "analysis.csv"),
            "Incomplete diagnostics or changed baseline")
    unchanged()
    summary["status"] = "review" if any(r["fn"] for r in summary["effects"] + summary["course"]) else "passed"
    write_json(diagnostics / "summary.json", summary)
    return report, summary


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--root", type=Path, default=ROOT / "out")
    cli.add_argument("--jobs", type=int, default=4)
    main, mechanisms = run(**vars(cli.parse_args()))
    print(json.dumps({"holdout": main, "holdout_diagnostics": mechanisms}, indent=2))
    if mechanisms["status"] != "passed":
        raise SystemExit(1)
