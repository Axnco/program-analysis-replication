"""Build a de-identified packet or run an already available local HF checkpoint.

No data downloads, network endpoint, API key, paid provider or implicit device
sharding. One request per forward generation. Any scored error is terminal.
This file can run by itself beside the exported packet.
"""
import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import random
import sys
import time
from zipfile import ZipFile, ZIP_DEFLATED


def digest(path):
    h=sha256()
    with path.open("rb") as f:
        for block in iter(lambda:f.read(4*1024*1024),b""):
            h.update(block)
    return h.hexdigest()


def check(ok,msg):
    if not ok:
        raise ValueError(msg)


def make_packet(root,dest):
    """No private mappings, seed or family labels, traces, costs or AB outcomes."""
    from ranking import arm_requests,read_orders
    meta,_,_=read_orders(root,"holdout")
    check(meta["model_arms_permitted"],"Insufficient candidates")
    files={"offline_model.py":Path(__file__),"prompt.txt":root/"llm_dev/prompt.txt"}
    index={}
    for stage,folder in (("dev",root/"llm_dev"),("holdout",root/"blind_pool")):
        manifest=json.loads((folder/"manifest.json").read_text())
        check(digest(files["prompt.txt"])==manifest["prompt_sha256"],"Prompt mismatch")
        index[stage]=[]
        for pair in manifest["pairs"]:
            if len(pair["id_to_a_b"])<2:
                continue
            for arm,req in arm_requests(folder,pair).items():
                spec=pair["requests"][arm]
                path=f'{stage}/{pair["group"]}_{arm}.json'
                check(set(req)==({"domain","k","source","target_predicate","calls","assignments","candidates"}
                      | ({"single_states"} if arm=="state" else set())), "Unexpected field")
                check(path not in files and pair["seed"] not in json.dumps(req),"Identifier leak")
                files[path]=folder/spec["file"]
                index[stage].append(dict(group=pair["group"],arm=arm,request_sha256=spec["sha256"],file=path))
        random.Random(2251 if stage=="dev" else 2252).shuffle(index[stage])
    check(len(index["dev"])==16 and len(index["holdout"])<=288,"Request count")
    index["prompt_sha256"]=digest(files["prompt.txt"])
    with ZipFile(dest,"x",compression=ZIP_DEFLATED) as z:
        for file,path in sorted(files.items()):
            z.write(path,file)
        z.writestr("packet.json",json.dumps(index,separators=(",",":")))
    print("Prepared",len(index["dev"]),len(index["holdout"]),digest(dest))


def packet(folder,stage):
    cfg=json.loads((folder/"packet.json").read_text())
    check(cfg["prompt_sha256"]==digest(folder/"prompt.txt"),"Stale prompt")
    keys=set()
    for row in cfg[stage]:
        key=row["group"],row["arm"]
        file=folder/row["file"]
        check(key not in keys and row["arm"] in ("code","state") and
              file.resolve().parent==(folder/stage).resolve() and
              digest(file)==row["request_sha256"],"Unexpected payload")
        keys.add(key)
    check(len(keys)==2*len({group for group,_ in keys}),"Missing pairs")
    return cfg[stage]


def identity(checkpoint):
    """Fingerprint local weights as well as tokenizer and model metadata."""
    names=sorted(p for p in checkpoint.iterdir() if p.is_file() and
                 p.suffix in (".json",".model",".txt",".jinja",".safetensors",".tiktoken"))
    check(any(p.suffix==".safetensors" for p in names),"Local safetensors checkpoint required")
    items={p.name:digest(p) for p in names}
    return sha256(json.dumps(items,sort_keys=True).encode()).hexdigest()


def run_local(folder,results,stage,checkpoint,device):
    os.environ["HF_HUB_OFFLINE"]="1"
    os.environ["TRANSFORMERS_OFFLINE"]="1"
    os.environ["HF_HUB_DISABLE_TELEMETRY"]="1"
    import torch
    import transformers
    from transformers import AutoTokenizer, AutoModelForCausalLM
    entries=packet(folder,stage)
    prompt=(folder/"prompt.txt").read_text()
    checkpoint=checkpoint.resolve(strict=True)
    cfg_path=results/"config.json"
    log=results/(stage+".jsonl")
    check(not log.exists(),"An existing log cannot be retried or overwritten")
    if stage=="holdout":
        check((results/"dev.complete").exists() and
              digest(results/"dev.jsonl")== (results/"dev.complete").read_text(),
              "First run and inspect the development batch")
    model_id=identity(checkpoint)
    tokenizer=AutoTokenizer.from_pretrained(str(checkpoint),local_files_only=True,trust_remote_code=False)
    model=AutoModelForCausalLM.from_pretrained(str(checkpoint),local_files_only=True,
             trust_remote_code=False,use_safetensors=True,torch_dtype="auto").to(device).eval()
    context=int(getattr(model.config,"max_position_embeddings",0))
    check(context>=3756 and tokenizer.chat_template,"Unsupported prompt length or chat format")
    cfg=dict(snapshot=model_id,tokenizer=tokenizer.__class__.__name__,
             runtime=f"torch {torch.__version__}, transformers {transformers.__version__}, {device}",
             context=context,sampling="greedy / num_beams=1 / do_sample=false",
             prompt_sha256=digest(folder/"prompt.txt"),max_cost=0,max_input_tokens=3500,
             max_output_tokens=256,max_attempts=1,script_sha256=digest(Path(__file__)),
             packet_sha256=digest(folder/"packet.json"))
    results.mkdir(exist_ok=True,parents=True)
    if stage=="dev":
        with cfg_path.open("x") as f:
            json.dump(dict(cfg,date=datetime.now(timezone.utc).isoformat()),f,indent=2)
    else:
        prior=json.loads(cfg_path.read_text())
        prior.pop("date")
        check(prior==cfg,"Changed runtime, checkpoint, code, protocol or tokenizer")
    config_hash=digest(cfg_path)
    with log.open("x") as f, torch.inference_mode():
        for item in entries:
            now=time.perf_counter()
            data=(folder/item["file"]).read_text()
            messages=[dict(role="system",content=prompt),dict(role="user",content=data)]
            text=tokenizer.apply_chat_template(messages,tokenize=False,add_generation_prompt=True)
            inputs=tokenizer(text,add_special_tokens=False,return_tensors="pt").to(device)
            length=int(inputs["input_ids"].shape[1])
            row=dict(group=item["group"],arm=item["arm"],request_sha256=item["request_sha256"],
                     config_sha256=config_hash,input_tokens=length,output_tokens=0,text="",cost=0,
                     error=None,prepare_ms=(time.perf_counter()-now)*1000,attempts=0,wall_ms=0)
            if length>3500:
                row["error"]="overlength"
            else:
                row["attempts"]=1
                start=time.perf_counter()
                try:
                    ids=model.generate(**inputs,do_sample=False,num_beams=1,max_new_tokens=256,
                                       return_dict_in_generate=False)[0,length:].tolist()
                    row.update(text=tokenizer.decode(ids,skip_special_tokens=True),output_tokens=len(ids))
                except (RuntimeError,ValueError) as e:
                    row["error"]=type(e).__name__
                row["wall_ms"]=(time.perf_counter()-start)*1000
            print(json.dumps(row,ensure_ascii=False),file=f,flush=True)
    (results/(stage+".complete")).write_text(digest(log))
    print(stage,len(entries),"records saved")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="command",required=True)
    here=Path(__file__).resolve().parent
    pack=sub.add_parser("pack")
    pack.add_argument("--root",type=Path,default=here/"out")
    pack.add_argument("--dest",type=Path,default=here/"output/blind-requests.zip")
    run=sub.add_parser("run")
    run.add_argument("stage",choices=["dev","holdout"])
    run.add_argument("--checkpoint",type=Path,required=True)
    run.add_argument("--device",required=True,help="an available torch device, e.g. cuda:0")
    run.add_argument("--packet",type=Path,default=here)
    run.add_argument("--results",type=Path,default=here/"model")
    args=p.parse_args()
    if args.command=="pack":
        make_packet(args.root,args.dest)
    else:
        run_local(args.packet,args.results,args.stage,args.checkpoint,args.device)
