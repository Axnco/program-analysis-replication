"""Generate the locked-test candidate pool without running combined versions.

This stage is offline. Only prompt.txt and one anonymous request at a time
belong on the model side. Keep singles.jsonl and manifest.json private.
"""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import csv
import hashlib
import itertools
import json
from pathlib import Path
import random
import re
from statistics import median

from analysis_runs import SPEC, analyze, config, jsonline, require
from build import CODE, PLAN, ROOT, SOURCES, sha, write_json
from generator import check_structure, site_map
from llm_inputs import SLOTS, eligible, make_pair, state


ROUNDS = (2251, 2252, 2253)
FAMILIES = ("F5", "F6", "F7", "F8")
SHUFFLE = 20261221


def check_binaries(folder):
    hashes = {}
    for name in ("fdulang", "trace"):
        meta = json.loads((folder / (name + ".json")).read_text())
        hashes[name] = sha(folder / name)
        require(hashes[name] == meta["binary_sha256"], "Binary hash mismatch")
        require(set(meta["sources"]) == set(SOURCES), "Incomplete build inputs")
        for unit, digest in meta["sources"].items():
            path = CODE / "src" / unit
            if name == "trace" and unit == "interprocedural.cpp":
                path = folder / "solver_trace.cpp"
                header = (ROOT / "trace.hpp").read_text().replace("#pragma once", "")
                require(header in path.read_text(), "Changed instrumentation")
            require(sha(path) == digest, f"Changed build input {path}")
        for header, digest in meta["headers"].items():
            require(sha(CODE / header) == digest, f"Changed build input {header}")
    require(hashes["trace"] != hashes["fdulang"], "Missing instrumentation")
    return hashes


def check_slot(item):
    seed, a, b = item["seed"], item["a"], item["b"]
    require(type(a) is int and type(b) is int and (a, b) in SLOTS and
            item["split"] == "holdout" and item["family"] in FAMILIES and
            item["verified"] is True and seed.startswith(item["family"] + "_") and
            re.fullmatch(r"F[5-8]_(points|ranges)_(z_plus_c|z_minus_c|c_minus_z)_[25]", seed) and
            item["file"] == f"programs/{seed}/A{a}B{b}.fdulang",
            "Only verified holdout P/A/B singles are accepted")


def load_inputs(dataset, binary_sha):
    verification = json.loads((dataset / "validation.json").read_text())
    versions = dataset / "versions.jsonl"
    require(verification["status"] == "passed" and
            verification["binary_sha256"] == binary_sha and
            verification["versions_sha256"] == sha(versions), "Invalid dataset or binary")
    for parent, names in ((PLAN, ("design.json", "seed_plan.csv", "check_design.py")),
                          (ROOT, ("generator.py", "oracle.py", "dataset.py"))):
        for name in names:
            require(sha(parent / name) == verification["dependencies"][name], f"Changed {name}")
    require(tuple(SPEC["holdout_families"]) == FAMILIES and
            tuple(SPEC["llm"]["shuffle_seeds"]) == ROUNDS and
            SPEC["analysis"]["primary"] == {"domain": "octagon", "k": 1} and
            SPEC["analysis"]["mode"] == "inter" and SPEC["analysis"]["clean_runs"] == 2,
            "Unexpected design")
    with (PLAN / "seed_plan.csv").open(newline="", encoding="utf-8") as f:
        plan = {r["planned_id"]: r for r in csv.DictReader(f) if r["split"] == "holdout"}
    design = itertools.product(FAMILIES, SPEC["layouts"], SPEC["expressions"], SPEC["constants"])
    require(len(plan) == 48 and set(plan) == {"_".join(map(str, p)) for p in design},
            "Incomplete holdout plan")
    # This is the concrete verification inventory, not an analyzer result.
    # Filter by whitelisted coordinates before opening any program.
    items = {}
    sources = {seed: {} for seed in plan}
    with versions.open(encoding="utf-8") as f:
        for line in f:
            r = json.loads(line)
            seed, a, b = r["seed"], r["a"], r["b"]
            if seed not in plan or (a, b) not in SLOTS:
                continue
            check_slot(r)
            path = dataset / r["file"]
            require((seed, a, b) not in items and path.resolve() == path and
                    sha(path) == r["sha256"] and all(str(r[n]) == plan[seed][n] for n in
                    ("split", "family", "layout", "expression", "c")), f"Bad source {path}")
            text = path.read_text(encoding="utf-8")
            check_structure(plan[seed], a, b, text)
            expected = site_map(text)
            for label, pos in expected.items():
                pos["id"] = "A1" if label == "q_neg" else "A2"
            require(expected == r["sites"], f"Invalid logical sites {path}")
            items[seed, a, b] = r
            sources[seed][a, b] = text
    require(len(items) == 384 and all(set(p) == SLOTS for p in sources.values()),
            "Missing holdout singles")
    return items, sources


def launch(binary, dataset, item):
    # The dispatch guard is deliberately independent of manifest filtering.
    check_slot(item)
    path = dataset / item["file"]
    require(path.resolve() == path and sha(path) == item["sha256"], "Changed single")
    sites = {(s["id"], s["function"], s["offset"]) for s in item["sites"].values()}
    r = analyze(binary, dataset, item["file"], "octagon", 1, sites)
    require(r["status"] == "ok", r)
    return r


def collapse(item, program, first, second, trace):
    check_slot(item)
    require(first["reported"] == second["reported"] == trace["reported"],
            f"Unstable prediction or instrumentation mismatch {item['file']}")
    fp = int(item["sites"]["q_neg"]["id"] in first["reported"])
    fn = int(item["sites"]["q_pos"]["id"] not in first["reported"])
    events = [json.loads(line) for line in trace["stderr"].splitlines()]
    guards = [e for e in events if e["event"] == "guard"]
    owner = item["sites"]["q_neg"]["function"]
    require(guards and all(e["function"] == owner and "relation" in e and
            type(e["true_bottom"]) is bool for e in guards) and
            any(not e["true_bottom"] for e in guards) == bool(fp), "Guard trace mismatch")
    summary = state(program, events)
    expected = 1 if item["a"] in (1, 2) else 2
    require(summary["entry_contexts"] == expected and
            len(guards) == (1 if owner == "check" else expected), "Context mismatch")
    for guard in summary["at_check"]:
        needed = ("z", "y", "relation", "t") if item["family"] == "F7" else ("z", "y", "relation")
        for field in needed:
            lo, hi = guard[field]
            require(type(lo) is int and type(hi) is int and lo <= hi, "Invalid interval")
    times = [first["wall_ms"], second["wall_ms"]]
    return dict(seed=item["seed"], a=item["a"], b=item["b"], k=1, fp=fp, fn=fn,
                events=events, wall_ms=median(times), clean_wall_ms=times,
                trace_wall_ms=trace["wall_ms"])


def process(build, dataset, items, sources, jobs):
    runs = []
    with ThreadPoolExecutor(max_workers=jobs) as workers:
        for i, name in enumerate(("fdulang", "fdulang", "trace")):
            order = sorted(items)
            random.Random(SHUFFLE + i).shuffle(order)
            futures = {key: workers.submit(launch, build / name, dataset, items[key])
                       for key in order}
            runs.append({key: f.result() for key, f in futures.items()})
            print(f"{name} pass {i + 1}: {len(order)} verified singles", flush=True)
    records = {seed: {} for seed in sources}
    for key, item in items.items():
        seed, a, b = key
        records[seed][a, b] = collapse(item, sources[seed][a, b], *(r[key] for r in runs))
    return records


def requests(seed, base, rows, programs, prompt):
    require(base in ROUNDS and set(rows) == set(programs) == SLOTS, "Unexpected request inputs")
    group = hashlib.sha256(f"holdout:{base}:{seed}".encode()).hexdigest()[:12]
    pair = dict(seed=seed, round=base, group=group, status="empty", id_to_a_b={}, requests={})
    files = {}
    pool = eligible(rows)
    if not pool:
        return pair, files
    code, full, mapping = make_pair(seed, rows, programs, base=base)
    require(set(pool) == set(mapping.values()) and len(mapping) == len(pool),
            "Candidate mapping mismatch")
    pair["id_to_a_b"] = mapping
    if len(pool) == 1:
        pair["status"] = "singleton"
        return pair, files
    pair["status"] = "ready"
    for arm, data in (("code", code), ("state", full)):
        raw = json.dumps(data, separators=(",", ":"), allow_nan=False).encode()
        path = f"requests/{group}_{arm}.json"
        files[path] = raw
        pair["requests"][arm] = dict(file=path, sha256=hashlib.sha256(raw).hexdigest(),
                                     bytes_with_prompt=len(raw) + len(prompt),
                                     chars_with_prompt=len(raw) + len(prompt.decode()))
    return pair, files


def run_blind_pool(root=ROOT / "out", jobs=5):
    root = Path(root).resolve()
    dataset, build, out = (root / n for n in ("dataset", "build", "blind_pool"))
    require(jobs > 0 and (not out.exists() or not any(out.iterdir())),
            "Use a positive job count and a fresh blind_pool directory")
    binaries = check_binaries(build)
    items, sources = load_inputs(dataset, binaries["fdulang"])
    records = process(build, dataset, items, sources, jobs)
    require(check_binaries(build) == binaries, "Binary changed during run")
    prompt = (PLAN / "llm" / "prompt.txt").read_bytes()
    pairs, files = [], {}
    for seed in sources:
        for base in ROUNDS:
            pair, payloads = requests(seed, base, records[seed], sources[seed], prompt)
            pairs.append(pair)
            files.update(payloads)
    counts = Counter(p["status"] for p in pairs)
    require(len({p["group"] for p in pairs}) == 144 and len(files) == 2 * counts["ready"],
            "Missing or colliding anonymous requests")
    (out / "requests").mkdir(parents=True)
    (out / "prompt.txt").write_bytes(prompt)
    with (out / "singles.jsonl").open("w", encoding="utf-8") as log:
        for seed, rows in records.items():
            for key in sorted(SLOTS):
                jsonline(log, rows[key])
    for path, raw in files.items():
        (out / path).write_bytes(raw)
    manifest = dict(status="passed", stage="holdout_singles", rounds=ROUNDS,
                    config=config("octagon", 1), binary_sha256=binaries,
                    design_sha256=sha(PLAN / "design.json"),
                    validation_sha256=sha(dataset / "validation.json"),
                    versions_sha256=sha(dataset / "versions.jsonl"),
                    singles_sha256=sha(out / "singles.jsonl"), prompt_sha256=sha(out / "prompt.txt"),
                    generator_sha256=sha(Path(__file__)), llm_inputs_sha256=sha(ROOT / "llm_inputs.py"),
                    shuffle_seeds=[SHUFFLE + i for i in range(3)],
                    tokenizer_check_required=True, input_token_cap=SPEC["llm"]["max_input_tokens"],
                    output_token_cap=SPEC["llm"]["max_output_tokens"],
                    singles=len(items), clean_runs=2 * len(items), trace_runs=len(items),
                    candidate_count=sum(len(eligible(rows)) for rows in records.values()),
                    request_count=len(files), pair_counts=dict(counts), pairs=pairs)
    write_json(out / "manifest.json", manifest)
    print("Pairs:", dict(counts), "requests:", len(files), "unique candidates:", manifest["candidate_count"])
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT / "out")
    parser.add_argument("--jobs", type=int, default=5)
    args = parser.parse_args()
    run_blind_pool(args.root, args.jobs)
