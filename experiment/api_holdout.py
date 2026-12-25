"""Use the unchanged API transport for formal trials after inspecting dev usage."""
from concurrent.futures import ThreadPoolExecutor
import argparse
from pathlib import Path
import json
import time
import httpx
from api_model import (generate, inputs, config, endpoint, load_config, timestamp, sha,
                       read, require, check_result, write_once, ROOT)
from api_usage import summary


def inspect_dev(root,packet,prompt,items):
    folder=root/"model"
    cfg=load_config()
    prior=read(folder/"config.json")
    prior.pop("date")
    require(prior==config(cfg,packet,items),"Configuration changed")
    dev=folder/"dev.jsonl"
    require(sha(dev)==read(folder/"dev.complete")["sha256"],"Incomplete pilot")
    rows=[json.loads(line) for line in dev.read_text().splitlines()]
    require(len(rows)==16 and all(row["request_sha256"]==item["request_sha256"] and
            row["config_sha256"]==sha(folder/"config.json") for row,item in zip(rows,items["dev"])),
            "Pilot requests do not match")
    result=summary(items["dev"],rows,check_result)
    require(result["counts"].get("valid",0)>0,"No valid pilot responses")
    return dict(pilot=result,dev_sha256=sha(dev),config_sha256=sha(folder/"config.json"),
                transport_sha256=sha(ROOT/"api_model.py"),accounting_sha256=sha(ROOT/"api_usage.py"),
                runner_sha256=sha(Path(__file__)),freeze_sha256=sha(ROOT/"freeze.py"),
                evaluate_sha256=sha(ROOT/"evaluate.py"),rank_sha256=sha(root/"rank_holdout/manifest.json"),
                counting="visible=completion_tokens minus explicit reasoning_tokens. Also score combined cap.",
                max_input=3500,max_visible=256,retries=0,workers=8)


def main(submit):
    folder=ROOT/"out/model"
    root=folder.parent
    require(not (root/"lock.json").exists() and not (root/"holdout").exists(),"Blind phase closed")
    packet=ROOT/"output/blind-requests.zip"
    require(sha(packet)==read(root/"preflight.json")["packet_sha256"],"Wrong packet")
    prompt,items=inputs(packet)
    spec=inspect_dev(root,packet,prompt,items)
    print("Development",spec["pilot"],flush=True)
    path=folder/"accounting.json"
    if path.exists():
        prior=read(path)
        prior.pop("registered")
        require(prior==spec,"Changed study")
    else:
        write_once(path,dict(spec,registered=timestamp()))
    if not submit:
        return
    cfg=load_config()
    log=folder/"holdout.jsonl"
    require(not log.exists(),"Finished already")
    work=folder/"holdout"
    work.mkdir(exist_ok=True)
    data=items["holdout"]
    result=[]
    with httpx.Client(headers={"Authorization":"Bearer "+cfg.api_key},timeout=httpx.Timeout(65,connect=12),
                      follow_redirects=False,trust_env=False) as client:
        def worker(item):
            return generate(item,client,endpoint(cfg),cfg.model_name,prompt,spec["config_sha256"],work)
        with ThreadPoolExecutor(max_workers=spec["workers"]) as pool:
            for start in range(0,len(data),32):
                for row in pool.map(worker,data[start:start+32]):
                    result.append(row)
                    if len(result)%16==0:
                        print("Holdout",summary(data,result,check_result),flush=True)
                last=result[-32:]
                require(not any(r["status"] in (401,403) or r["error"]=="unexpected_model" for r in last),
                        "Service identity or authentication problem")
                require(not all(r["status"]!=200 for r in last),"Service unavailable")
                if any(r["status"]==429 for r in last):
                    time.sleep(40)
    with log.open("x",encoding="utf-8") as f:
        for row in result:
            print(json.dumps(row,ensure_ascii=False,allow_nan=False),file=f)
    write_once(folder/"holdout.complete",dict(summary(data,result,check_result),sha256=sha(log)))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--submit",action="store_true")
    main(parser.parse_args().submit)
