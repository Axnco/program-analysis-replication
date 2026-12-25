"""Run the fixed anonymous ranking packet on the configured chat endpoint.

Only the system prompt and one JSON request are submitted. No retries; an
interrupted request remains a failure even if a later process resumes the run.
"""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone
import hashlib
from importlib.metadata import version
import json
import os
from pathlib import Path
import re
import sys
import time
from urllib.parse import urlsplit
from zipfile import ZipFile

import httpx
import tiktoken

from build import ROOT,PLAN,sha
from model_config import load_config
sys.path.insert(0,str(PLAN/"llm"))
from validate import validate


def require(ok,msg):
    if not ok:
        raise ValueError(msg)


def checksum(data):
    return hashlib.sha256(data).hexdigest()


def timestamp():
    return datetime.now(timezone.utc).isoformat()


def endpoint(cfg):
    base=cfg.base_url.rstrip("/")
    info=urlsplit(base)
    require(info.scheme=="https" and not info.query and not info.fragment,"Require HTTPS with no query or fragment")
    if base.endswith("/chat/completions"):
        return base
    return base+("/chat/completions" if base.endswith("/v1") else "/v1/chat/completions")


def write_once(path,obj):
    with path.open('x',encoding="utf-8") as f:
        json.dump(obj,f,ensure_ascii=False,indent=2,allow_nan=False)
        f.write("\n")
        f.flush()
        os.fsync(f.fileno())


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def inputs(packet):
    enc=tiktoken.get_encoding("o200k_base")
    result={}
    with ZipFile(packet) as z:
        index=json.loads(z.read("packet.json"))
        raw=z.read("prompt.txt")
        require(checksum(raw)==index["prompt_sha256"]==sha(PLAN/"llm/prompt.txt"),"Changed prompt")
        prompt=raw.decode()
        for stage,count in (("dev",16),("holdout",288)):
            items=[]
            for entry in index[stage]:
                data=z.read(entry["file"])
                g,arm=entry["group"],entry["arm"]
                require(re.fullmatch("[0-9a-f]{12}",g) and arm in ("code","state") and
                        checksum(data)==entry["request_sha256"] and
                        entry["file"]==f"{stage}/{g}_{arm}.json","Invalid packet")
                text=data.decode()
                req=json.loads(text)
                require(("single_states" in req)==(arm=="state") and "seed" not in req,"Invalid view")
                est=len(enc.encode(prompt))+len(enc.encode(text))+11
                items.append(dict(group=g,arm=arm,request_sha256=entry["request_sha256"],estimate=est,text=text))
            require(len(items)==len({(r["group"],r["arm"]) for r in items})==count,"Unexpected request count")
            result[stage]=items
    return prompt,result


def config(cfg,packet,items):
    return dict(backend="chat_api",snapshot=cfg.model_name,version_scope="gateway model ID only",
                endpoint_sha256=checksum(endpoint(cfg).encode()),packet_sha256=sha(packet),
                prompt_sha256=sha(PLAN/"llm/prompt.txt"),script_sha256=sha(Path(__file__)),
                config_reader_sha256=sha(ROOT/"model_config.py"),context=None,tokenizer="o200k_base estimated, +11 message overhead",
                runtime=f"httpx {httpx.__version__}, tiktoken {version('tiktoken')}, Python {sys.version.split()[0]}",
                sampling="temperature=0; no tools; independent requests; stream=false",
                max_input_tokens=3500,max_output_tokens=256,max_attempts=1,max_cost=None,
                billing="No monetary cap requested by user. Provider prices unavailable; costs unknown.",
                totals={s:dict(count=len(rows),estimated_input=sum(x["estimate"] for x in rows),
                              max_estimate=max(x["estimate"] for x in rows)) for s,rows in items.items()})


def generate(item,client,url,model,prompt,params_hash,folder):
    start=time.perf_counter()
    key=item["group"]+"_"+item["arm"]
    result=folder/(key+".json")
    mark=folder/(key+".start")
    if result.exists():
        return read(result)
    row={k:item[k] for k in ("group","arm","request_sha256")}
    row.update(config_sha256=params_hash,input_tokens=item["estimate"],estimated_input=item["estimate"],
               output_tokens=0,usage_reported=False,attempts=0,cost=None,wall_ms=0.,prepare_ms=0.,
               text="",error=None,status=None,started=timestamp())
    if item["estimate"]>3500:
        row["error"]="overlength"
    elif mark.exists():
        row.update(error="interrupted",attempts=1)
    else:
        body=dict(model=model,temperature=0,max_tokens=256,stream=False,
                  messages=[dict(role="system",content=prompt),dict(role="user",content=item["text"])])
        row.update(attempts=1,prepare_ms=(time.perf_counter()-start)*1000)
        write_once(mark,dict(when=row["started"],request_sha256=row["request_sha256"]))
        t=time.perf_counter()
        try:
            res=client.post(url,json=body)
            row.update(status=res.status_code,body_sha256=checksum(res.content))
            if res.status_code!=200:
                row["error"]=f"http_{res.status_code}"
                row["hints"]=[s for s in ("temperature","max_tokens","rate limit","unsupported","quota","model","stream") if s in res.text.lower()]
            else:
                obj=res.json()
                msg=obj["choices"][0]
                answer=msg["message"].get("content")
                row.update(text=answer if isinstance(answer,str) else "",model=obj.get("model"),
                           finish_reason=msg.get("finish_reason"),fingerprint=obj.get("system_fingerprint"))
                usage=obj.get("usage") or {}
                n,m=usage.get("prompt_tokens"),usage.get("completion_tokens")
                if type(n)==type(m)==int and n>0 and m>=0:
                    row.update(input_tokens=n,output_tokens=m,usage_reported=True,
                               reasoning_tokens=(usage.get("completion_tokens_details") or {}).get("reasoning_tokens"))
                    if n>3500 or m>256:
                        row.update(error="overlength")
                else:
                    row.update(error="missing_usage")
                if row["model"]!=model:
                    row.update(error="unexpected_model")
                elif row["finish_reason"]!="stop":
                    row.update(error="incomplete")
        except (httpx.HTTPError,KeyError,IndexError,TypeError,ValueError,AttributeError) as exc:
            row["error"]=type(exc).__name__
        row["wall_ms"]=(time.perf_counter()-t)*1000
    row["response_sha256"]=checksum(row["text"].encode())
    write_once(result,row)
    return row


def check_result(item,row):
    if row["error"]:
        return row["error"]
    try:
        validate(json.loads(item["text"]),row["text"])
        return "valid"
    except (ValueError,RecursionError):
        return "invalid_response"


def summarize(inputs,results):
    counts=Counter(check_result(item,row) for item,row in zip(inputs,results))
    return dict(rows=len(results),counts=dict(counts),usage_records=sum(r["usage_reported"] for r in results),
                input_tokens=sum(r["input_tokens"] for r in results if r["usage_reported"]),
                output_tokens=sum(r["output_tokens"] for r in results if r["usage_reported"]),
                max_input=max((r["input_tokens"] for r in results if r["usage_reported"]),default=None),
                max_output=max((r["output_tokens"] for r in results if r["usage_reported"]),default=None))


def run(stage,jobs,limit):
    cfg=load_config()
    root=ROOT/"out"
    packet=ROOT/"output/blind-requests.zip"
    require(sha(packet)==read(root/"preflight.json")["packet_sha256"],"Wrong request packet")
    prompt,items=inputs(packet)
    spec=config(cfg,packet,items)
    if stage=="check":
        print(spec["totals"])
        return
    require(1<=jobs<=8 and not (root/"lock.json").exists() and not (root/"holdout").exists(),"Blind ranking closed or invalid concurrency")
    folder=root/"model"
    folder.mkdir(exist_ok=True)
    config_path=folder/"config.json"
    if not config_path.exists():
        require(stage=="dev","Run dev first")
        write_once(config_path,dict(spec,date=timestamp()))
    prior=read(config_path)
    prior.pop("date")
    require(spec==prior,"Model, endpoint, packet or runner changed")
    if stage=="holdout":
        status=read(folder/"dev.complete")
        require(status["sha256"]==sha(folder/"dev.jsonl") and status["counts"].get("valid",0)>0,"Inspect development trials first")
    log=folder/(stage+".jsonl")
    require(not log.exists(),"Batch already completed")
    work=folder/stage
    work.mkdir(exist_ok=True)
    rows=items[stage][:limit]
    params_hash=sha(config_path)
    results=[]
    with httpx.Client(headers={"Authorization":"Bearer "+cfg.api_key},timeout=httpx.Timeout(65,connect=12),
                      follow_redirects=False,trust_env=False) as client:
        def worker(item):
            return generate(item,client,endpoint(cfg),cfg.model_name,prompt,params_hash,work)
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            for offset in range(0,len(rows),jobs):
                new=list(pool.map(worker,rows[offset:offset+jobs]))
                results.extend(new)
                if len(results)%16==0 or len(results)==len(rows):
                    print(stage,summarize(rows,results),flush=True)
                if any(r["status"] in (401,403) or r["error"]=="unexpected_model" for r in new):
                    raise RuntimeError("Authentication or model identity failure")
                if len(results)>=4 and all(r["error"] and r["status"]!=200 for r in results[-4:]):
                    raise RuntimeError("Repeated service failures. No retries.")
    if len(rows)==len(items[stage]):
        with log.open("x",encoding="utf-8") as f:
            for row in results:
                print(json.dumps(row,ensure_ascii=False,allow_nan=False),file=f)
        write_once(folder/(stage+".complete"),dict(summarize(rows,results),sha256=sha(log)))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage",choices=("check","dev","holdout"))
    parser.add_argument("--jobs",type=int,default=2)
    parser.add_argument("--limit",type=int)
    args=parser.parse_args()
    run(args.stage,args.jobs,args.limit)
