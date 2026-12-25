"""Join valid offline or API responses to anonymous IDs and commit method choices before analysis."""
import argparse
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import sys

from analysis_runs import require
from build import PLAN, ROOT, sha
from ranking import read_orders, read_pool, plan_for, TEST, LLM, arm_requests
from llm_inputs import read_singles

sys.path.insert(0,str(PLAN/"llm"))
from validate import validate, unique_keys


def number(x):
    return type(x) in (float,int) and math.isfinite(x) and x>=0


def response(request, meta, arm, row, *, api=False):
    """A malformed response is a scored failure. Missing audit information blocks locking."""
    spec=meta["requests"][arm]
    require(row["group"]==meta["group"] and row["arm"]==arm and row["request_sha256"]==spec["sha256"]
            and row["attempts"] in (0,1) and number(row["prepare_ms"]) and number(row["wall_ms"])
            and (row["cost"] is None if api else number(row["cost"])) and type(row["text"]) is str, "Invalid response provenance")
    for n in ("input_tokens","output_tokens"):
        require(type(row[n]) is int and row[n]>=0,"Missing token count")
    failure=row["error"]
    require(failure is None or isinstance(failure,str) and failure,"Invalid failure status")
    if row["input_tokens"]>LLM["max_input_tokens"]:
        require(row["attempts"]==0,"Overlength input was submitted")
        failure="overlength"
    else:
        require(row["attempts"]==1 and row["input_tokens"]>0,"Missing attempt")
    if row["output_tokens"]>LLM["max_output_tokens"]:
        failure="overlength"
    order=None
    if not failure:
        try:
            ids=validate(request,row["text"])
            order=[meta["id_to_a_b"][i] for i in ids]
        except (ValueError,RecursionError):
            failure="invalid_response"
    return dict(group=meta["group"],arm=arm,order=order,failure=failure,
                prepare_ms=row["prepare_ms"],wall_ms=row["wall_ms"],cost=row["cost"])


def read_batch(root, stage):
    src=root/("llm_dev" if stage=="dev" else "blind_pool")
    folder=root/"model"
    spec=json.loads((folder/"config.json").read_text(),object_pairs_hook=unique_keys)
    for name in ("snapshot","tokenizer","runtime","date","sampling"):
        require(isinstance(spec[name],str) and spec[name].strip(), "Incomplete configuration")
    api=spec.get("backend")=="chat_api"
    if api:
        from api_usage import normalized
        require(spec["max_cost"] is None and spec["context"] is None and
                json.loads((folder/(stage+".complete")).read_text())["sha256"]==sha(folder/(stage+".jsonl")),
                "Invalid provider record")
    else:
        require(number(spec["max_cost"]) and spec["context"]>=3756,"Offline parameters")
    require(spec["max_attempts"]==1 and
            spec["max_input_tokens"]==3500 and spec["max_output_tokens"]==256 and
            spec["prompt_sha256"]==sha(src/"prompt.txt"),
            "Unexpected model protocol")
    batch={}
    for line in (folder/(stage+".jsonl")).read_text().splitlines():
        row=json.loads(line,object_pairs_hook=unique_keys)
        key=row["group"],row["arm"]
        require(key not in batch and row["config_sha256"]==sha(folder/"config.json"),
                "Duplicate attempt or model mismatch")
        batch[key]=row
    result=[]
    for meta in json.loads((src/"manifest.json").read_text())["pairs"]:
        m=len(meta["id_to_a_b"])
        if m==0:
            continue
        if m==1:
            result.extend(dict(group=meta["group"],arm=arm,order=list(meta["id_to_a_b"].values()),
                               failure=None,prepare_ms=0.,wall_ms=0.,cost=0.) for arm in ("code","state"))
            continue
        for arm,req in arm_requests(src,meta).items():
            key=meta["group"],arm
            require(key in batch, f"No outcome or failure record for {key}")
            entry=batch.pop(key)
            if api:
                if entry["usage_reported"]:
                    require(entry["model"]==spec["snapshot"], "API model changed")
                checked=response(req,meta,arm,normalized(entry),api=True)
                checked["combined_cap_order"]=response(req,meta,arm,entry,api=True)["order"]
                result.append(checked)
            else:
                result.append(response(req,meta,arm,entry))
    require(not batch,"Extra responses")
    return result


def snapshot(root, with_model):
    # Record code, parameters, fixed sources, ranking artifacts and exact tool binaries.
    ranking,_,_=read_orders(root,TEST)
    pool=root/"blind_pool"
    manifest=json.loads((pool/"manifest.json").read_text())
    require(manifest["status"]=="passed" and manifest["singles_sha256"]==sha(pool/"singles.jsonl")
            and manifest["versions_sha256"]==sha(root/"dataset/versions.jsonl")
            and manifest["validation_sha256"]==sha(root/"dataset/validation.json")
            and manifest["candidate_count"]==ranking["eligible"]
            and manifest["llm_inputs_sha256"]==sha(ROOT/"llm_inputs.py")
            and manifest["generator_sha256"]==sha(ROOT/"blind_pool.py"),"Stale pool")
    plan=plan_for(TEST)
    read_pool(root,plan,read_singles(pool/"singles.jsonl",plan))
    for name,h in manifest["binary_sha256"].items():
        require(sha(root/"build"/name)==h,"Binary changed")
    files={"rankings":root/"rank_holdout/manifest.json","requests":pool/"manifest.json",
           "protocol":PLAN/"llm/实验协议.md","validator":PLAN/"llm/validate.py",
           "design":PLAN/"design.json","seed_plan":PLAN/"seed_plan.csv"}
    for name in ("generator.py","analysis_runs.py","trace.hpp","diagnostics.py","interventions.py",
                 "blind_pool.py","llm_inputs.py","baselines.py","ranking.py","evaluate.py",
                 "freeze.py","confirmatory.py"):
        files[name]=ROOT/name
    for name in ("fdulang","trace","helper_affine","singleton"):
        files["build/"+name]=root/"build"/name
    models=[]
    if with_model:
        require(ranking["model_arms_permitted"],"Insufficient pool under predeclared rule")
        for name in ("config.json","dev.jsonl","holdout.jsonl"):
            files["model/"+name]=root/"model"/name
        files["smoke_manifest"]=root/"llm_dev/manifest.json"
        dev=read_batch(root,"dev")
        models=read_batch(root,"holdout")
        cfg=json.loads((root/"model/config.json").read_text())
        require(len(dev)==16,"Smoke count")
        if cfg.get("backend")=="chat_api":
            audit=root/"model/accounting.json"
            registered=json.loads(audit.read_text())
            files["model/accounting.json"]=audit
            for key,path in [("runner","api_holdout.py"),("transport","api_model.py"),("accounting","api_usage.py"),
                             ("freeze","freeze.py"),("evaluate","evaluate.py")]:
                files[path]=ROOT/path
                require(registered[key+"_sha256"]==sha(files[path]),"Changed API setup")
            require(registered["dev_sha256"]==sha(files["model/dev.jsonl"]) and
                    registered["config_sha256"]==sha(files["model/config.json"]) and
                    registered["rank_sha256"]==sha(files["rankings"]) and
                    cfg["script_sha256"]==sha(ROOT/"api_model.py") and len(models)==288,"Unexpected API batch")
        else:
            require(cfg["script_sha256"]==sha(ROOT/"offline_model.py"), "Runner changed")
            files["offline_model.py"]=ROOT/"offline_model.py"
            require(sum(r["cost"] for r in dev+models)<=cfg["max_cost"],"Model budget")
    return dict(files={k:sha(v) for k,v in files.items()},models=models,with_model=with_model)


def seal(root,with_model,reason):
    root=Path(root).resolve()
    require(reason.strip(),"Document model inclusion or exclusion")
    require(not any((root/n).exists() for n in ("holdout","holdout_diagnostics","scores_holdout",
                                                "lock.json","lock.sha256")), "Results or a lock already exist")
    if not with_model:
        require(not (root/"model/holdout.jsonl").exists(), "Cannot exclude completed model responses")
    value=snapshot(root,with_model)
    value.update(reason=reason,created_utc=datetime.now(timezone.utc).isoformat())
    with (root/"lock.json").open("x") as f:
        json.dump(value,f,ensure_ascii=False,indent=2)
    with (root/"lock.sha256").open("x") as f:
        print(sha(root/"lock.json"),file=f)
    return verify_lock(root)


def verify_lock(root):
    root=Path(root).resolve()
    require((root/"lock.json").is_file() and (root/"lock.sha256").is_file(),
            "No sealed method selection. Holdout AB stays closed.")
    require(sha(root/"lock.json")== (root/"lock.sha256").read_text().strip(),"Changed lock file")
    saved=json.loads((root/"lock.json").read_text())
    current=snapshot(root,saved["with_model"])
    require(all(saved[k]==v for k,v in current.items()),"Locked methods, inputs or binaries changed")
    return saved


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("selection", choices=("with-model","baselines-only","verify"))
    cli.add_argument("--reason",default="")
    cli.add_argument("--root",type=Path,default=ROOT/"out")
    args=cli.parse_args()
    lock=verify_lock(args.root) if args.selection=="verify" else seal(args.root,args.selection=="with-model",args.reason)
    print("Sealed at",lock["created_utc"],"model rankings",len(lock["models"]))
