"""Replay sealed rankings by seed. Held-out labels can only be opened after locking."""
import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path
from statistics import mean, median
from analysis_runs import require, table, grouped
from build import ROOT, sha, write_json
from ranking import DEV, TEST, METHODS, ROUNDS, read_orders, plan_for, LLM

BUDGETS = sorted([LLM["primary_budget"],*LLM["secondary_budgets"]])
METRICS = ("hits","distinct_b","found","recall","first","failed","timed_hits")


def average(seq):
    vals = [n for n in seq if n is not None]
    return mean(vals) if vals else None


def expected_hits(m,h,b):
    return h*min(b,m)/m if m else None


def outcomes(order, positive, budget, cost=None, overhead=None, limit=None):
    # None is a missing/invalid model permutation. A failed call spends its
    # opportunity and cannot be retried. Unknown timing remains NA.
    failed=order is None
    order=order or []
    front=order[:budget]
    hit=[p for p in front if p in positive]
    first=next((i for i,p in enumerate(order,1) if p in positive),None)
    timed=None
    if overhead is not None:
        elapsed=overhead
        timed=0
        for p in front:
            elapsed+=cost[p]
            if elapsed>limit:
                break
            timed+=int(p in positive)
    return dict(hits=len(hit),distinct_b=len({b for a,b in hit}),
                found=int(bool(hit)),recall=len(hit)/len(positive) if positive else None,
                first=first,failed=int(failed),timed_hits=timed)


def aggregate(records, keys):
    for row,items in grouped(records,keys):
        yield dict(row,n=len(items),**{key:average(r[key] for r in items) for key in METRICS})


def macro(rows, omitted=None):
    families=list(aggregate([r for r in rows if r["primary"] and r["family"]!=omitted],
                            ("method","budget","family")))
    return list(aggregate(families,("method","budget")))


def load_truth(path,expected):
    labels=defaultdict(dict)
    with (path/"quartets.csv").open() as file:
        for r in csv.DictReader(file):
            if r["domain"]!="octagon" or r["k"]!="1":
                continue
            s=r["seed"]
            pair=int(r["a"]),int(r["b"])
            require(s in expected and r["family"]==expected[s] and pair not in labels[s],"Unexpected truth")
            require(r["status"]!="ok" or len(r["pattern"])==4,"Invalid quartet")
            labels[s][pair]=r["pattern"] if r["status"]=="ok" else None
    costs=defaultdict(dict)
    with (path/"analysis.csv").open() as file:
        for r in csv.DictReader(file):
            if r["domain"]=="octagon" and r["k"]=="1":
                s=r["seed"]
                p=int(r["a"]),int(r["b"])
                require(s in expected and p not in costs[s],"Duplicate cost")
                costs[s][p]=float(r["wall_ms"])
    for s in expected:
        require(len(costs[s])==20 and len(labels[s])==12,"Missing full crossing")
    return labels,costs


def evaluate(root, split):
    root=Path(root).resolve()
    model={}
    require(split in (DEV,TEST),"Unexpected evaluation split")
    if split==TEST:
        from freeze import verify_lock
        lock=verify_lock(root)
        run=json.loads((root/"holdout/summary.json").read_text())
        require(run["split"]==TEST and run["lock_sha256"]==sha(root/"lock.json")
                and run["blind_mismatches"]==0 and run["blind_singles"]==384
                and run["runs"]-run["extra_runs"]==19200, "Unverified or inconsistent holdout results")
        if lock["models"]:
            for row in lock["models"]:
                key=row["group"],row["arm"]
                model[key]=row
    meta,ranked,randoms=read_orders(root,split)
    plan=plan_for(split)
    truth,costs=load_truth(root/split,plan)
    budget_ms=meta["wall"]["limit_ms"]
    overhead=defaultdict(float)
    trace=defaultdict(float)
    if split==TEST:
        for line in (root/"blind_pool/singles.jsonl").read_text().splitlines():
            row=json.loads(line)
            overhead[row["seed"]]+=row["wall_ms"]
            trace[row["seed"]]+=row["trace_wall_ms"]
    scores=[]
    pool=[]
    oracle=defaultdict(list)
    random_gap=[]
    for s,family in plan.items():
        pairs=ranked[s][ROUNDS[0]]["candidates"]
        eligible=set(pairs)
        labels=truth[s]
        for p,pattern in labels.items():
            if pattern is not None:
                require((p in eligible)==pattern.startswith("000"), f"Eligibility mismatch {s}, {p}")
        positive={p for p in eligible if labels[p]=="0001"}
        m,h=len(pairs),len(positive)
        primary=int(m>LLM["primary_budget"])
        cost=costs[s]
        pool.append(dict(seed=s,family=family,m=m,h=h,primary=primary,
                         invalid=sum(labels[p] is None for p in pairs),
                         all12_ms=sum(t for (a,b),t in cost.items() if a*b),
                         pool_ms=sum(cost[p] for p in pairs),
                         preprocessing_ms=overhead[s] if split==TEST else None,
                         trace_ms=trace[s] if split==TEST else None))
        if not m:
            continue
        for budget in BUDGETS:
            if primary:
                oracle[family,budget].append(min(h,budget))
            samples=defaultdict(list)
            def record(name,order,extra=0.,states=False):
                ms=overhead[s]+extra+(trace[s] if states else 0) if split==TEST else None
                samples[name].append(outcomes(order,positive,budget,cost,ms,budget_ms))
            for r in ROUNDS:
                row=ranked[s][r]
                for name in METHODS:
                    # Conservative shared charge for computing the three rankings.
                    record(name,row["orders"][name],row["all_baselines_wall_ms"],name=="mechanism")
                if model:
                    for arm in ("code","state"):
                        entry=model[row["group"],arm]
                        order=entry["order"]
                        if order is not None:
                            order=list(map(tuple,order))
                        extra=entry["wall_ms"]+entry["prepare_ms"]
                        record(arm,order,extra,arm=="state")
                        if "combined_cap_order" in entry:
                            strict=entry["combined_cap_order"]
                            record(arm+"_combined_cap",None if strict is None else list(map(tuple,strict)),extra,arm=="state")
                        record(arm+"_fallback",order if order is not None else row["orders"]["mechanism"],
                               extra+(row["all_baselines_wall_ms"] if order is None else 0),
                               arm=="state" or order is None)
                        if order is not None:
                            record(arm+"_valid",order,extra,arm=="state")
            for order in randoms[s]:
                record("random",order)
            exp=expected_hits(m,h,budget)
            for name,items in samples.items():
                scores.append(dict(seed=s,family=family,method=name,budget=budget,primary=primary,
                                   m=m,h=h,n_orders=len(items),random_expectation=exp,
                                   **{key:average(r[key] for r in items) for key in METRICS}))
                if name=="random":
                    random_gap.append(abs(scores[-1]["hits"]-exp))
    out=root/("scores_"+split)
    out.mkdir()
    table(out/"blocks.csv",pool)
    macro_rows=macro(scores)
    if scores:
        table(out/"scores.csv",scores)
    if macro_rows:
        table(out/"families.csv",list(aggregate([r for r in scores if r["primary"]],
                                                  ("method","budget","family"))))
        table(out/"macro.csv",macro_rows)
        table(out/"leave_one_out.csv",[dict(omitted=f,**r) for f in sorted(set(plan.values()))
                                       for r in macro(scores,f)])
    primary=[r for r in pool if r["primary"]]
    hit_families=sorted({r["family"] for r in primary if r["h"]})
    ceiling={b:average(mean(data) for (f,budget),data in oracle.items() if budget==b) for b in BUDGETS}
    exact={b:average(mean(expected_hits(r["m"],r["h"],b) for r in data)
                     for _,data in grouped(primary,("family",))) for b in BUDGETS}
    results={r["method"]:r["hits"] for r in macro_rows if r["budget"]==2}
    summary=dict(split=split,rank_sha256=sha(root/("rank_"+split)/"manifest.json"),
                 truth_sha256=sha(root/split/"quartets.csv"),seeds=len(plan),informative=len(primary),
                 zero_hit_seeds=sum(r["h"]==0 for r in primary),eligible=sum(r["m"] for r in pool),
                 positives=sum(r["h"] for r in pool),invalid_in_pool=sum(r["invalid"] for r in pool),
                 hit_families=hit_families,descriptive_only=(split==DEV or len(primary)<12 or len(hit_families)<2),
                 random_max_absolute_gap=max(random_gap,default=None),random_exact_macro=exact,
                 ceiling_macro=ceiling,hits_at_2=results,
                 state_minus_code=results["state"]-results["code"] if "state" in results else None,
                 state_minus_mechanism=results["state"]-results["mechanism"] if "state" in results else None,
                 wall_limit_ms=budget_ms,median_full12_ms=median(r["all12_ms"] for r in pool),
                 median_filtered_ms=median(r["pool_ms"] for r in pool))
    write_json(out/"summary.json",summary)
    return summary


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("split",choices=(DEV,TEST))
    p.add_argument("--root",type=Path,default=ROOT/"out")
    args=p.parse_args()
    print(json.dumps(evaluate(args.root,args.split),indent=2))
