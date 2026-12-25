"""Development-only trace parity and controlled recovery experiments for RQ3."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import csv
import json
from itertools import product
from pathlib import Path

from analysis_runs import (LAB, SPEC, analyze, development_versions, grouped, inventory,
                           jsonline, require, run_once, table)
from build import ROOT, sha, write_json

VARIANTS = {"singleton": 1, "helper_affine": 3}
DEPTHS = [1, 2]


def load_baseline(dataset, dev, binary):
    info = json.loads((dev/"summary.json").read_text())
    require(info["status"]=="passed" and info["split"]=="dev" and
            info["binary_sha256"]==sha(binary) and
            info["versions_sha256"]==sha(dataset/"versions.jsonl"), "Wrong baseline")
    versions = development_versions(dataset,info["binary_sha256"])
    with (dev/"analysis.csv").open(newline="") as f:
        index = {(r["seed"],int(r["a"]),int(r["b"]),int(r["k"])):r for r in csv.DictReader(f)
                 if r["domain"]=="octagon" and int(r["k"]) in DEPTHS}
    require(len(index)==2*len(versions), "Incomplete baseline")
    for item,k in product(versions, DEPTHS):
        row = index[item["seed"],item["a"],item["b"],k]
        require(row["sha256"]==item["sha256"] and row["status"]=="ok", row)
    return versions,index


def course_checks(binaries, out, workers):
    cases = json.loads(LAB.read_text())["cases"]
    for case in cases:
        require(sha(LAB.parent/case["source"])==case["source_sha256"],case["source"])

    def launch(task):
        variant,k,case = task
        info = analyze(binaries[variant],LAB.parent,case["source"],"octagon",k,inventory(case["aborts"]))
        require(info["status"]=="ok",info)
        positive = {s["id"] for s in case["aborts"] if s["reachable"]}
        reported = set(info["reported"])
        info.update(variant=variant,case=case["id"],tp=len(positive & reported),
                    fp=len(reported-positive),fn=len(positive-reported),missed=sorted(positive-reported))
        return info

    with (out/"course.jsonl").open("w") as log:
        rows = list(workers.map(launch,product(VARIANTS, range(3), cases)))
        for row in rows:
            jsonline(log,row)
    return [dict(keys, runs=len(group), **{name:sum(r[name] for r in group) for name in ("tp","fp","fn")})
            for keys,group in grouped(rows,("variant","k"))]


def diagnostic(binary, dataset, item, k):
    measurement = run_once(binary,dataset,item,"octagon",k)
    require(measurement["status"]=="ok",measurement)
    events = [json.loads(line) for line in measurement.pop("stderr","").splitlines()]
    guards = [event for event in events if event["event"]=="guard"]
    fp = int(item["sites"]["q_neg"]["id"] in measurement["reported"])
    fn = int(item["sites"]["q_pos"]["id"] not in measurement["reported"])
    # In the frozen development grammar the only binary relational branch is Q−.
    require(guards and all("relation" in e for e in guards)
            and any(not e["true_bottom"] for e in guards)==bool(fp),
            f"Guard trace mismatch at {item['file']}, k={k}")
    record = dict(seed=item["seed"], a=item["a"], b=item["b"], k=k, fp=fp, fn=fn, events=events)
    return record,measurement


def trace_parity(binary,dataset,versions,index,out,workers):
    def launch(task):
        item,k=task
        obs,m=diagnostic(binary,dataset,item,k)
        r=index[item["seed"],item["a"],item["b"],k]
        require(m["reported"]==r["reported"].split() and
                all(obs[key]==int(r[key]) for key in ("fp","fn")), ("trace mismatch",obs))
        return obs

    counts={}
    for name,depths,combined in [("singles",[1],False),("singles_k2",[2],False),
                                  ("combined",DEPTHS,True)]:
        tasks=[(r,k) for r,k in product(versions,depths) if bool(r["a"] and r["b"])==combined]
        with (out/f"{name}.jsonl").open("w",encoding="utf-8") as log:
            for obs in workers.map(launch,tasks):
                jsonline(log,obs)
        counts[name]=len(tasks)
        print(f"Baseline parity {name}: {len(tasks)}",flush=True)
    return counts


def interventions(binaries,dataset,versions,index,out,workers):
    def launch(task):
        variant,item,k=task
        obs,m=diagnostic(binaries[variant],dataset,item,k)
        r=index[item["seed"],item["a"],item["b"],k]
        before=int(r["fp"])
        row=dict(variant=variant,group="AB" if item["a"] else "A0",family=item["family"],
                 seed=item["seed"],a=item["a"],b=item["b"],k=k,before=before,after=obs["fp"],
                 restored=int(before and not obs["fp"] and not obs["fn"]),
                 introduced=int(not before and obs["fp"]),fn=obs["fn"])
        return row,dict(obs,variant=variant,measurement=m)

    tasks=[(v,item,k) for v,item,k in product(VARIANTS,versions,DEPTHS) if item["b"]==VARIANTS[v]]
    effects=[]
    with (out/"interventions.jsonl").open("w") as log:
        for row,obs in workers.map(launch,tasks):
            effects.append(row)
            jsonline(log,obs)
    table(out/"effects.csv",effects)
    return effects


def recoveries(effects,index):
    matrix=[]
    for key,pair in grouped(effects,("variant","group","family","seed","a","b")):
        first,second=sorted(pair,key=lambda r:r["k"])
        require((first["k"],second["k"])==(1,2),"Missing k pair")
        if first["fn"] or second["fn"]:
            label="missed_positive"
        elif not first["before"]:
            label="already_clear"
        elif not first["after"] and not second["before"]:
            label="either"
        elif not first["after"]:
            label="local_only"
        elif not second["before"]:
            label="k_only"
        elif not second["after"]:
            label="joint_only"
        else:
            label="neither"
        pat=""
        if key["a"]!=0:
            a,b=key["a"],key["b"]
            pat="".join(index[key["seed"],i,j,1]["fp"] for i,j in ((0,0),(a,0),(0,b),(a,b)))
        matrix.append(dict(key,pattern_k1=pat,base_k1=first["before"],base_k2=second["before"],
                           local_k1=first["after"],local_k2=second["after"],recovery=label))
    return matrix


def run_diagnostics(root=ROOT/"out",jobs=5):
    root=Path(root).resolve()
    dataset,dev,build,out=(root/d for d in ("dataset","dev","build","diagnostics"))
    files={name:build/name for name in ("fdulang","trace",*VARIANTS)}
    hashes={key:sha(binfile) for key,binfile in files.items()}
    for key,file in files.items():
        require(json.loads(file.with_suffix(".json").read_text())["binary_sha256"]==hashes[key],key)
    versions,index=load_baseline(dataset,dev,files["fdulang"])
    require(SPEC["mechanism"]["k"]==DEPTHS and jobs>0,"Check design")
    out.mkdir(parents=True,exist_ok=True)
    require(not any(out.iterdir()),"Use an empty diagnostics output")
    report=dict(status="pending",split="dev",binary_sha256=hashes,
                analysis_sha256=sha(dev/"analysis.csv"),versions_sha256=sha(dataset/"versions.jsonl"))
    write_json(out/"summary.json",report)
    with ThreadPoolExecutor(max_workers=jobs) as workers:
        report["trace_files"]=trace_parity(files["trace"],dataset,versions,index,out,workers)
        effects=interventions(files,dataset,versions,index,out,workers)
        report["course"]=course_checks(files,out,workers)
    matrix=recoveries(effects,index)
    table(out/"recovery.csv",matrix)
    report.update(trace_runs=sum(report["trace_files"].values()),trace_mismatches=0,
                  intervention_runs=len(effects),course_runs=sum(r["runs"] for r in report["course"]),
                  effects=[dict(key,runs=len(rows),**{m:sum(o[m] for o in rows)
                            for m in ("before","after","restored","introduced","fn")})
                           for key,rows in grouped(effects,("variant","group","k"))],
                  recovery=[dict(key,total=len(rows),counts=dict(Counter(x["recovery"] for x in rows)),
                                  on_0001=dict(Counter(x["recovery"] for x in rows if x["pattern_k1"]=="0001")))
                            for key,rows in grouped(matrix,("variant","group"))])
    require(report["trace_runs"]==1920 and len(effects)==768 and report["course_runs"]==276,
            "Incomplete runs")
    require(hashes=={k:sha(f) for k,f in files.items()} and report["analysis_sha256"]==sha(dev/"analysis.csv")
            and report["versions_sha256"]==sha(dataset/"versions.jsonl") and
            all(sha(dataset/r["file"])==r["sha256"] for r in versions), "Inputs changed")
    report["status"]="review" if any(r["fn"] for r in effects+report["course"]) else "passed"
    write_json(out/"summary.json",report)
    return report


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--root",type=Path,default=ROOT/"out")
    cli.add_argument("--jobs",type=int,default=5)
    result=run_diagnostics(**vars(cli.parse_args()))
    print(json.dumps(result,indent=2))
    if result["status"]!="passed":
        raise SystemExit(1)
