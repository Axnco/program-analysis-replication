"""Generate the full crossing, verify every saved file with two independent interpreters.

Only a fully checked batch gets a published versions.jsonl and a 'passed' status.
This module does not invoke static analysis.
"""
from concurrent.futures import ThreadPoolExecutor
from collections import Counter
import csv
import hashlib
import itertools
import json
from pathlib import Path
import re
import subprocess
import sys

from build import PLAN, ROOT, write_json, sha
import generator
import oracle

DESIGN = json.loads((PLAN / "design.json").read_text())
INPUT = DESIGN["input"]
LIMITS = DESIGN["analysis"]
INSIDE = tuple(range(INPUT["lo"], INPUT["hi"] + 1))
INPUTS = INSIDE + tuple(INPUT["outside_smoke"])
LABELS = {"q_pos", "q_neg"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def seeds():
    if not __debug__:
        raise RuntimeError("Do not disable Python validation with -O")
    subprocess.run([sys.executable, str(PLAN / "check_design.py")], capture_output=True, check=True)
    with (PLAN / "seed_plan.csv").open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def structure_hash(text):
    """Secondary, conservative lexical near-duplicate screen for fixed-shape generated ASTs."""
    words = set("fn let if else halt abort return input main while".split())
    names, symbols = {}, []
    body = re.sub(r"//[^\n]*|/\*.*?\*/", " ", text, flags=re.S)
    for token in re.findall(r"[A-Za-z_]\w*|\d+|<=|>=|!=|==|\S",body):
        if token.isdigit():
            token = "#"
        elif token.isidentifier() and token not in words:
            token = names.setdefault(token, "i"+str(len(names)))
        symbols.append(token)
    return hashlib.sha256(" ".join(symbols).encode()).hexdigest()


def execute_json(binary, base, name, cmd, s=None):
    args = [str(binary),cmd,name,"--json"]
    if s is not None:
        args += ["--max-steps",str(LIMITS["max_steps"]),"--max-depth",str(LIMITS["max_depth"])]
    p = subprocess.run(args, cwd=base, input="" if s is None else str(s)+"\n",
                       capture_output=True, text=True, timeout=LIMITS["timeout_seconds"])
    if p.returncode not in ((0,1) if cmd=="run" else (0,)):
        raise RuntimeError((name,cmd,s,p.returncode,p.stdout[:500],p.stderr[:500]))
    data = json.loads(p.stdout)
    valid = {"check":{0:"checked"}, "run":{0:"normal",1:"abort"}}
    require(data.get("status")==valid[cmd][p.returncode], (name, s, data))
    return data


def bind_sites(sites, actual):
    require(set(sites)==LABELS and len(actual)==2, "expected exactly two target statements")
    ids = {(d["function"],d["location"]["offset"]):d["id"] for d in actual}
    require(len(ids)==len(set(ids.values()))==2, "non-unique physical site")
    result = {}
    for label, s in sites.items():
        key = (s["function"],s["offset"])
        require(key in ids, ("unknown site",key))
        result[label] = dict(s, id=ids[key])
    require(len({v["id"] for v in result.values()})==2,"non-unique logical site")
    return result


def evaluate(binary, base, row, record):
    file = base / record["file"]
    payload = file.read_bytes()
    require(hashlib.sha256(payload).hexdigest()==record["sha256"],"changed after generation")
    source = payload.decode("utf-8")
    generator.check_structure(row,record["a"],record["b"],source)
    labels = generator.site_map(source)
    checked = execute_json(binary,base,record["file"],"check")
    sites = bind_sites(labels,checked["abort_sites"])
    by_id = {v["id"]:name for name,v in sites.items()}
    interpret = oracle.prepare(row,source,labels)
    runs,observations = [],[]
    for s in INPUTS:
        ref = interpret(s)
        cli = execute_json(binary,base,record["file"],"run",s)
        require(cli["abort_sites"]==checked["abort_sites"],"site mapping changed during execution")
        logical = by_id[cli["abort_id"]] if cli["status"]=="abort" else None
        observed = (cli["status"],logical)
        require(observed==(ref["status"],ref["logical_id"]), (record["file"],s,ref,cli))
        require(logical!="q_neg", ("unexpected negative site",record["file"],s))
        if s==INPUT["positive_witness"]:
            require(logical=="q_pos", ("missing positive witness",record["file"],s))
        if s not in INSIDE:
            require(observed==("normal",None), ("bad guard",record["file"],s))
        observations.append(observed)
        runs.append({"s":s, "logical_id":logical, "reference":ref, "fdulang":cli})
    require(sha(file)==record["sha256"],"changed during verification")
    return dict(record,sites=sites,verified=True),checked,runs,observations


def generate(base, rows):
    records = []
    structure,by_content = {},set()
    for row in rows:
        seed,split=row["planned_id"],row["split"]
        folder = base / "programs" / seed
        folder.mkdir(parents=True,exist_ok=True)
        for a,b in itertools.product(range(4),range(5)):
            source = generator.render(row,a,b,order="AB")
            require(source == generator.render(row,a,b,order="BA"),(seed,a,b,"order disagreement"))
            generator.check_structure(row,a,b,source)
            file = folder / f"A{a}B{b}.fdulang"
            file.write_text(source,encoding="utf-8")
            digest, skeleton = sha(file), structure_hash(source)
            require(digest not in by_content,(seed,a,b,"duplicate source"))
            require(structure.setdefault(skeleton,split)==split,(seed,a,b,"cross-split duplicate"))
            by_content.add(digest)
            records.append((row,{"seed":seed,"split":split,"family":row["family"],
                                 "expression":row["expression"],"layout":row["layout"],"c":int(row["c"]),
                                 "a":a,"b":b,"file":file.relative_to(base).as_posix(),
                                 "sha256":digest,"shape_sha256":skeleton}))
    require(len(records)==1920,"incomplete crossing")
    return records


def jsonline(stream,row):
    print(json.dumps(row,ensure_ascii=False,separators=(",",":")),file=stream)


def verify(binary,base,jobs=5):
    base = Path(base).resolve()
    binary = Path(binary).resolve()
    status_file = base / "validation.json"
    if status_file.exists() and json.loads(status_file.read_text()).get("status")=="passed":
        raise FileExistsError(f"Already validated at {base}. Use a new output directory for a fresh run.")
    base.mkdir(parents=True,exist_ok=True)
    sources = [PLAN/"design.json", PLAN/"seed_plan.csv", PLAN/"check_design.py",
               ROOT/"generator.py",ROOT/"oracle.py",ROOT/"dataset.py"]
    info = {"binary_sha256":sha(binary),"status":"pending","inputs":list(INPUTS),
            "dependencies":{p.name:sha(p) for p in sources}}
    write_json(status_file,info)
    rows = seeds()
    records = generate(base,rows)
    baseline = {}
    outcomes = Counter()
    print(f"{len(records)} distinct files generated. Checking {len(INPUTS)} inputs per file...",flush=True)

    def worker(item):
        row,record = item
        try:
            return evaluate(binary,base,row,record)
        except Exception as e:
            raise RuntimeError(f'{record["file"]}: {e}') from e

    with (base/"executions.jsonl").open("w",encoding="utf-8") as events, \
            (base/"versions.partial").open("w",encoding="utf-8") as versions, \
            ThreadPoolExecutor(max_workers=jobs) as pool:
        for idx,(record,check,runs,results) in enumerate(pool.map(worker,records),1):
            seed = record["seed"]
            if record["a"]==record["b"]==0:
                baseline[seed]=results
            require(baseline[seed]==results,(record["file"],"behavior changed relative to original"))
            for status,label in results:
                outcomes[label or status]+=1
            jsonline(events,{"file":record["file"],"sha256":record["sha256"],"check":check,"runs":runs})
            jsonline(versions,record)
            if idx%240==0:
                print(f"Verified {idx}/{len(records)}",flush=True)
    require(len(baseline)==96 and sum(outcomes.values())==24960,"missing executions")
    require(info["dependencies"]=={p.name:sha(p) for p in sources} and sha(binary)==info["binary_sha256"],
            "dependencies changed during verification")
    (base/"versions.partial").replace(base/"versions.jsonl")
    info.update(status="passed",seeds=len(rows),versions=len(records),
                splits=dict(Counter(r["split"] for _,r in records)),
                source_count=len({r["sha256"] for _,r in records}),
                structure_count=len({r["shape_sha256"] for _,r in records}),
                cross_split_shape_collisions=0, quartets=len(rows)*12,
                input_checks=sum(outcomes.values()),outcomes=dict(outcomes),
                q_pos_witnesses=len(records),q_neg_reached=outcomes["q_neg"],
                versions_sha256=sha(base/"versions.jsonl"), executions_sha256=sha(base/"executions.jsonl"))
    write_json(status_file,info)
    print("Validation passed:",dict(outcomes))


if __name__=="__main__":
    verify(ROOT/"out/build/fdulang",ROOT/"out/dataset")
