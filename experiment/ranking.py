"""Offline permutation freeze. Never loads held-out joint observations."""
import argparse
import csv
import hashlib
import json
import random
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median
import time

from analysis_runs import SPEC, jsonline, require, table
from build import ROOT, PLAN, sha, write_json
from llm_inputs import eligible, read_singles

LLM = SPEC["llm"]
ROUNDS = tuple(LLM["shuffle_seeds"])
METHODS = ("diversity", "history", "mechanism")
DEV = "dev"
TEST = "holdout"


def plan_for(split):
    require(split in (DEV, TEST), "Bad split")
    with (PLAN/"seed_plan.csv").open() as f:
        plan = {r["planned_id"]:r["family"] for r in csv.DictReader(f) if r["split"]==split}
    families = SPEC["development_families" if split==DEV else "holdout_families"]
    require(Counter(plan.values())==Counter({k:12 for k in families}),"Seed plan mismatch")
    return plan


def permutation(order, expected):
    return len(order)==len(expected) and len(set(order))==len(expected) and set(order)==set(expected)


def seed_random(seed, salt):
    return random.Random(hashlib.sha256(f"{salt}:{seed}".encode()).digest())


def orders(seed, candidates, rounds):
    rng = seed_random(seed, LLM["random_seed"])
    for _ in range(rounds):
        order = sorted(candidates)
        rng.shuffle(order)
        yield order


def arm_requests(folder, p):
    arms = {}
    for arm in ("code","state"):
        spec = p["requests"][arm]
        path = folder/spec["file"]
        require(path.resolve().parent==(folder/"requests").resolve()
                and sha(path)==spec["sha256"],"Request integrity")
        arms[arm] = json.loads(path.read_text())
    with_state = dict(arms["state"])
    require(with_state.pop("single_states",None) and with_state==arms["code"],"Paired condition differs")
    return arms


def read_pool(root, plan, singles):
    folder = root/"blind_pool"
    doc = json.loads((folder/"manifest.json").read_text())
    pairs = {}
    groups = set()
    require(sha(folder/"prompt.txt")==sha(PLAN/"llm/prompt.txt"), "Changed prompt")
    for p in doc["pairs"]:
        s, r = p["seed"], p["round"]
        require(s in plan and r in ROUNDS and (s,r) not in pairs and p["group"] not in groups,
                "Bad seed / shuffle / duplicate group")
        groups.add(p["group"])
        mapping = {i:tuple(ab) for i,ab in p["id_to_a_b"].items()}
        want = eligible(singles[s])
        require(permutation(list(mapping.values()),want), "Request differs from eligible pool")
        if len(mapping)>1:
            requests = arm_requests(folder,p)
            ids = [candidate["id"] for candidate in requests["code"]["candidates"]]
            require(permutation(ids,list(mapping)),"Mismatched aliases")
            mapping = {i:mapping[i] for i in ids}
        pairs[s,r] = (p["group"],mapping)
    require(len(pairs)==len(plan)*len(ROUNDS),"Missing requests")
    return pairs


def calibrate(root):
    # Freeze BEFORE test outcomes. Serial replay uses the sum of per-file
    # median wall clocks, including process startup. Never claim a speedup.
    times = defaultdict(dict)
    with (root/"dev/analysis.csv").open() as f:
        for r in csv.DictReader(f):
            if r["domain"]=="octagon" and r["k"]=="1":
                key = int(r["a"]),int(r["b"])
                require(r["status"]=="ok" and key not in times[r["seed"]], "Bad calibration row")
                times[r["seed"]][key] = float(r["wall_ms"])
    require(set(times)==set(plan_for(DEV)) and all(len(x)==20 for x in times.values()), "Calibration incomplete")
    return dict(limit_ms=median(sum(v for (a,b),v in x.items() if a and b) for x in times.values()),
                full20_ms=median(sum(x.values()) for x in times.values()),
                measure="sum of two-round per-file medians, concurrent workers, descriptive only")


def sources(root, split):
    paths = {"config":PLAN/"design.json","seeds":PLAN/"seed_plan.csv",
             "rules":ROOT/"baselines.py","ranking":Path(__file__),
             "singles":root/("diagnostics/singles.jsonl" if split==DEV else "blind_pool/singles.jsonl"),
             "dev_quartets":root/"dev/quartets.csv", "calibration":root/"dev/analysis.csv",
             "protocol":PLAN/"llm/实验协议.md","versions":root/"dataset/versions.jsonl"}
    if split==TEST:
        paths["manifest"] = root/"blind_pool/manifest.json"
        paths["prompt"] = root/"blind_pool/prompt.txt"
    return {k:sha(v) for k,v in paths.items()}


def generate(root, split):
    from baselines import features, fit_history, rank
    root = Path(root).resolve()
    plan = plan_for(split)
    out = root/("rank_"+split)
    prereq = sources(root,split)
    load = "diagnostics" if split==DEV else "blind_pool"
    records = read_singles(root/load/"singles.jsonl",plan)
    lookup = read_pool(root,plan,records) if split==TEST else {}
    histories = {omit:fit_history(root/"dev/quartets.csv",exclude_family=omit)
                 for omit in (set(plan.values()) if split==DEV else [None])}
    out.mkdir()
    groups = []
    indicators = []
    with (out/"rankings.jsonl").open("x") as f, (out/"random.jsonl").open("x") as random_out:
        for s,family in plan.items():
            singles = records[s]
            candidates = eligible(singles)
            groups.append(dict(seed=s,family=family,m=len(candidates),primary=int(len(candidates)>2)))
            for a,b in candidates:
                indicators.append(dict(seed=s,a=a,b=b,**features(s,a,b,singles)))
            # Equal independent streams for all requested budgets; evaluate
            # the same 1,000 permutations once per seed, not once per shuffle.
            jsonline(random_out,dict(seed=s,orders=list(orders(s,candidates,LLM["random_permutations"]))))
            for r in ROUNDS:
                if split==TEST:
                    group,mapping = lookup[s,r]
                else:
                    order = list(candidates)
                    seed_random(s,r).shuffle(order)
                    mapping = {str(i):p for i,p in enumerate(order)}
                    group = f"{s}-{r}"
                pairs = list(mapping.values())
                t0 = time.perf_counter_ns()
                result = rank(s,list(pairs),singles,histories[family if split==DEV else None]) if pairs else {m:[] for m in METHODS}
                elapsed = (time.perf_counter_ns()-t0)/1e6
                require(set(result)==set(METHODS) and all(permutation(v,pairs) for v in result.values()),
                        "Incomplete baseline ranking")
                jsonline(f,dict(seed=s, round=r,group=group,candidates=pairs,orders=result,
                                all_baselines_wall_ms=elapsed))
    table(out/"pool.csv",groups)
    if indicators:
        table(out/"features.csv",indicators)
    require(sources(root,split)==prereq,"Changed input")
    blocks = sum(g["primary"] for g in groups)
    summary=dict(split=split,stage="non_model_orders_only",seeds=len(plan),
                 primary_seeds=blocks,eligible=sum(g["m"] for g in groups),
                 sizes=dict(Counter(g["m"] for g in groups)),shuffle_seeds=ROUNDS,
                 methods=METHODS, random_orders_per_seed=LLM["random_permutations"],
                 model_arms_permitted=blocks>=LLM["minimum_informative_blocks"],
                 history="leave-one-family-out" if split==DEV else "development only",
                 wall=calibrate(root),inputs=prereq,
                 files={p.name:sha(p) for p in sorted(out.iterdir())})
    write_json(out/"manifest.json",summary)
    return summary


def read_orders(root,split):
    out = root/("rank_"+split)
    meta = json.loads((out/"manifest.json").read_text())
    require(meta["split"]==split and sources(root,split)==meta["inputs"],"Inputs changed after rank")
    for name,digest in meta["files"].items():
        require(sha(out/name)==digest,"Modified ranking file")
    plan = plan_for(split)
    fixed = defaultdict(dict)
    for line in (out/"rankings.jsonl").read_text().splitlines():
        row=json.loads(line)
        s,r=row["seed"],row["round"]
        require(s in plan and r in ROUNDS and r not in fixed[s],"Unexpected rank row")
        pairs=list(map(tuple,row["candidates"]))
        if fixed[s]:
            first=next(iter(fixed[s].values()))
            require(permutation(pairs,first["candidates"]),"Pool differs across shuffles")
        row["candidates"]=pairs
        row["orders"]={m:list(map(tuple,v)) for m,v in row["orders"].items()}
        require(set(row["orders"])==set(METHODS) and all(permutation(v,pairs) for v in row["orders"].values()),
                "Invalid baseline rank")
        fixed[s][r]=row
    require(set(fixed)==set(plan) and all(len(v)==len(ROUNDS) for v in fixed.values()),"Missing rankings")
    random_rows={}
    for line in (out/"random.jsonl").read_text().splitlines():
        raw=json.loads(line)
        s=raw["seed"]
        require(s in plan and s not in random_rows,"Unexpected random block")
        random_rows[s]=[list(map(tuple,order)) for order in raw["orders"]]
        require(random_rows[s]==list(orders(s,fixed[s][ROUNDS[0]]["candidates"],LLM["random_permutations"])),
                "Random stream mismatch")
    require(set(random_rows)==set(plan),"Missing random pool")
    return meta,fixed,random_rows


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("split",choices=[DEV,TEST])
    parser.add_argument("--root",type=Path,default=ROOT/"out")
    args=parser.parse_args()
    result=generate(args.root,args.split)
    read_orders(args.root,args.split)
    print(json.dumps({k:result[k] for k in ("split","eligible","primary_seeds","sizes","wall")},indent=2))
