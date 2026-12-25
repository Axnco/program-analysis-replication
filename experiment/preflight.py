"""Audit sealed non-model inputs without a holdout label, inference or subprocess."""
import argparse
from collections import Counter
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
from zipfile import ZipFile

from analysis_runs import require
from build import PLAN, ROOT, sha, write_json
from freeze import snapshot
from ranking import read_orders, plan_for, TEST, DEV, ROUNDS, LLM
from llm_inputs import eligible, read_singles
from baselines import rank,fit_history


def inspect_packet(root,path):
    stats={}
    with ZipFile(path) as z:
        expected={"packet.json","offline_model.py","prompt.txt"}
        protocol=json.loads(z.read("packet.json"))
        require(sha256(z.read("prompt.txt")).hexdigest()==sha(PLAN/"llm/prompt.txt")==protocol["prompt_sha256"],
                "Packet prompt changed")
        require(sha256(z.read("offline_model.py")).hexdigest()==sha(ROOT/"offline_model.py"),"Runner changed")
        for stage,folder in (("dev","llm_dev"),("holdout","blind_pool")):
            manifest=json.loads((root/folder/"manifest.json").read_text())
            pairs={p["group"]:p for p in manifest["pairs"]}
            want={(gid,arm) for gid,p in pairs.items() for arm in p["requests"]}
            for entry in protocol[stage]:
                g,arm=entry["group"],entry["arm"]
                require((g,arm) in want and arm in ("code","state"),"Missing or duplicated request")
                want.remove((g,arm))
                loc=f"{stage}/{g}_{arm}.json"
                expected.add(loc)
                spec=pairs[g]["requests"][arm]
                data=z.read(loc)
                require(entry["file"]==loc and data==(root/folder/spec["file"]).read_bytes() and
                        sha256(data).hexdigest()==entry["request_sha256"]==spec["sha256"],"Incomplete request")
                require(not re.search(rb'F[1-8]_(?:points|ranges)|/Users/|holdout|\.fdulang|true_bottom|'
                                      rb'sha256|intervention|q_neg|q_pos|reported|may_abort',data),"Hidden label")
            require(not want,"Missing requests")
            stats[stage]=len(protocol[stage])
        require(len(z.namelist())==len(expected) and set(z.namelist())==expected,"Extra files")
    return stats


def audit(root,packet):
    evidence=snapshot(root,False)
    meta,fixed,randoms=read_orders(root,TEST)
    plan=plan_for(TEST)
    singles=read_singles(root/"blind_pool/singles.jsonl",plan)
    history=fit_history(root/"dev/quartets.csv")
    for s in plan:
        for group in fixed[s].values():
            pairs=group["candidates"]
            require(set(eligible(singles[s]))==set(pairs),"Ineligible pair")
            require(group["orders"]==rank(s,pairs,singles[s],history),"Ranking failed to reproduce")
    report=json.loads((root/"scores_dev/summary.json").read_text())
    dev,_,_=read_orders(root,DEV)
    require(report["rank_sha256"]==sha(root/"rank_dev/manifest.json") and
            report["truth_sha256"]==sha(root/"dev/quartets.csv") and
            report["eligible"]==dev["eligible"],"Inconsistent dev replay")
    rows=[row for block in singles.values() for row in block.values()]
    return dict(checked_at=datetime.now(timezone.utc).isoformat(),status="passed",
                stage="non_model_orders_only",holdout_ab_accessed=False,
                holdout_seeds=len(plan),holdout_singles=len(rows),
                single_fp=sum(r["fp"] for r in rows),single_fn=sum(r["fn"] for r in rows),
                primary_seeds=meta["primary_seeds"],candidate_count=meta["eligible"],
                pool_sizes=meta["sizes"],paired_shuffles=len(plan)*len(ROUNDS),
                random_permutations=sum(len(r) for r in randoms.values()),
                model_requests=inspect_packet(root,packet),packet_sha256=sha(packet),
                locked_input_digests=evidence["files"])


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,default=ROOT/"out")
    p.add_argument("--packet",type=Path,default=ROOT/"output/blind-requests.zip")
    p.add_argument("--save",type=Path)
    args=p.parse_args()
    result=audit(args.root,args.packet)
    if args.save:
        require(not args.save.exists(),"Already saved")
        write_json(args.save,result)
    print(json.dumps({k:v for k,v in result.items() if k!="locked_input_digests"},indent=2))
