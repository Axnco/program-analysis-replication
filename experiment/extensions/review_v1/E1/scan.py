"""E1 stage 2. Execute only in a fresh, sealed batch. Do not alter the original experiment."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from itertools import product
import json
import platform
import random
import sys

import generator
import oracle
from predict import HERE, ROOT, PLAN, DELTAS, AS, BS, KEY, batch, check, digest, now, unseal

sys.path.append(str(ROOT))
import analysis_runs as ar
import dataset
from build import write_json

CLEAN = ROOT / "out/build/fdulang"
TRACE = ROOT / "out/build/trace"
HOLDOUT = ROOT / "out/holdout"
ORIGINAL = ROOT / "out/dataset/programs"
DOMAIN, K = "octagon", 1
SHUFFLES = (20261221, 20261222)


def dependencies():
    files = [HERE / p for p in ("generator.py", "oracle.py", "predict.py", "scan.py")]
    files += [ROOT / p for p in ("analysis_runs.py", "dataset.py", "build.py", "trace.hpp",
                               "out/build/solver_trace.cpp", "out/build/fdulang.json",
                               "out/build/trace.json", "out/holdout/summary.json")]
    return {str(p.relative_to(ROOT)): digest(p) for p in files} | {
        "design.json": digest(PLAN / "design.json"), "fdulang": digest(CLEAN), "trace": digest(TRACE)}


def prepare(out, seed, row, d, a, b):
    source = generator.render(row, a, b, delta=d)
    generator.check_structure(row, a, b, source, delta=d)  # also checks BA
    name = f"programs/d{d}/{seed}/A{a}B{b}.fdulang"
    file = out / name
    file.parent.mkdir(parents=True, exist_ok=True)
    with file.open("xb") as f:
        f.write(source.encode())
    if d == 2:
        check(file.read_bytes() == (ORIGINAL / seed / file.name).read_bytes(), name)
    return dict(seed=seed, delta=d, a=a, b=b, family=row["family"], layout=row["layout"],
                split=row["split"], unblinded=True, c=int(row["c"]), expression=row["expression"],
                file=name, sha256=digest(file))


def validate_case(row, item, source, checked, executions):
    """Also used offline with the saved check/run output."""
    d, name = item["delta"], item["file"]
    generator.check_structure(row, item["a"], item["b"], source, delta=d)
    labels = generator.site_map(source)
    check(checked["status"] == "checked", name)
    sites = dataset.bind_sites(labels, checked["abort_sites"])
    by_id = {v["id"]: k for k, v in sites.items()}
    interpret = oracle.prepare(row, source, labels, delta=d)
    check(len(executions) == len(dataset.INPUTS) == 13, name)
    runs, outcomes = [], []
    for s, cli in zip(dataset.INPUTS, executions):
        ref = interpret(s)
        check(cli["abort_sites"] == checked["abort_sites"], (name, s, "changed site map"))
        logical = by_id[cli["abort_id"]] if cli["status"] == "abort" else None
        check((cli["status"], logical) == (ref["status"], ref["logical_id"])
              and logical != "q_neg", (name, s, ref, cli))
        relation = None
        if s in dataset.INSIDE:
            y, z = (ref["checkpoint"][v] for v in ("y", "z"))
            relation = {"z_plus_c": y-z, "z_minus_c": z-y, "c_minus_z": y+z}[row["expression"]]
            check(relation == item["c"], (name, s, relation))
        else:
            check(cli["status"] == "normal" and ref["checkpoint"] is None, (name, s, "entry"))
        if s == dataset.INPUT["positive_witness"]:
            check(logical == "q_pos", (name, "missing witness"))
        outcomes.append((cli["status"], logical))
        runs.append(dict(s=s, logical_id=logical, D=relation, reference=ref, fdulang=cli))
    return dict(item, sites=sites, verified=True), dict(file=name, sha256=item["sha256"],
                                                       check=checked, runs=runs), outcomes


def concrete(out, seeds, items, pool):
    def worker(item):
        name = item["file"]
        checked = dataset.execute_json(CLEAN, out, name, "check")
        executed = [dataset.execute_json(CLEAN, out, name, "run", s) for s in dataset.INPUTS]
        check(digest(out / name) == item["sha256"], name)
        return validate_case(seeds[item["seed"]], item, (out / name).read_text(), checked, executed)

    versions, controls = [], {}
    with (out / "versions.jsonl").open("x") as vf, (out / "executions.jsonl").open("x") as ef:
        for v, record, outcomes in pool.map(worker, items):
            key = v["seed"], v["delta"]
            if v["a"] == v["b"] == 0:
                controls[key] = outcomes
            check(controls[key] == outcomes, v["file"])
            versions.append(v)
            ar.jsonline(vf, v)
            ar.jsonline(ef, record)
    print(f"Verified {len(versions)} programs × {len(dataset.INPUTS)} inputs", flush=True)
    return versions


def analyze(out, versions, pool, binary, log, rounds):
    def worker(v):
        sites = {(s["id"], s["function"], s["offset"]) for s in v["sites"].values()}
        r = ar.analyze(binary, out, v["file"], DOMAIN, K, sites)
        r.update({k: v[k] for k in (*KEY, "family", "split", "sha256")})
        return r

    with (out / log).open("x") as f:
        for n, seed in enumerate(rounds, 1):
            ordered = versions.copy()
            random.Random(seed).shuffle(ordered)
            for i, result in enumerate(pool.map(worker, ordered), 1):
                ar.jsonline(f, dict(result, round=n, order=i))
            f.flush()
            print(f"{log} round {n} = {len(ordered)}", flush=True)


def run(out, jobs):
    seeds, _, seal = unseal(out)
    check(jobs > 0, "invalid jobs")
    start = now()
    check(seal["sealed_utc"] < start, "missing prior seal")
    check({p.name for p in out.iterdir()} ==
          {"predictions.csv", "prediction_seal.json", "a_intervals.jsonl"}, "use a new batch")
    before = dependencies()
    original = json.loads((HOLDOUT / "summary.json").read_text())
    check(before["fdulang"] == original["binary_sha256"] and
          seal["inputs"]["singles.jsonl"] == original["blind_singles_sha256"], "changed baseline")
    builds = {p.name: json.loads(p.with_suffix(".json").read_text()) for p in (CLEAN, TRACE)}
    check(all(before[p] == b["binary_sha256"] for p, b in builds.items()), "binary mismatch")
    solver = ROOT / "out/build/solver_trace.cpp"
    check(digest(solver) == builds["trace"]["sources"]["interprocedural.cpp"]
          and (ROOT / "trace.hpp").read_text().replace("#pragma once", "") in solver.read_text(),
          "unexpected trace instrumentation")
    info = dict(started_utc=start, seal_sha256=digest(out / "prediction_seal.json"),
                dependencies=before, python=platform.python_version(), platform=platform.platform(),
                compilers={k: b["compiler"].splitlines()[0] for k, b in builds.items()},
                flags={k: b["flags"] for k, b in builds.items()}, jobs=jobs, inputs=dataset.INPUTS,
                params=ar.config(DOMAIN, K), shuffle_seeds=SHUFFLES, trace_seed=SHUFFLES[0],
                selection=dict(family="F8", layout="points", split="holdout", unblinded=True,
                               seeds=list(seeds), deltas=list(DELTAS), a=[0, *AS], b=[0, *BS]))
    with (out / "start.json").open("x") as f:
        json.dump(info, f, indent=2)
    items = [prepare(out, s, seeds[s], d, a, b)
             for s, d, a, b in product(seeds, DELTAS, (0, *AS), (0, *BS))]
    check(len(items) == len({i["sha256"] for i in items}) == 576, "source collision")
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        versions = concrete(out, seeds, items, pool)
        analyze(out, versions, pool, CLEAN, "raw.jsonl", SHUFFLES)
        analyze(out, versions, pool, TRACE, "trace.jsonl", SHUFFLES[:1])
    check(before == dependencies() and unseal(out)[2] == seal, "changed inputs")
    check(all(v["sha256"] == digest(out / v["file"]) for v in versions), "changed sources")
    write_json(out / "finish.json", dict(finished_utc=now(), hashes={
        f.name: digest(f) for f in sorted(out.iterdir()) if f.is_file()}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("batch")
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    run(batch(args.batch), args.jobs)
