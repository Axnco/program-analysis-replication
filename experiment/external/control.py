"""Post hoc FFmpeg control. Separate identical wrappers at the same call depth."""
import argparse
import csv
import json
import subprocess
from pathlib import Path
from kernels import (ROOT, PROBE, indent, port, analyze, inventory, invoke, jsonline, require,
                     sha, start, table, write_json)


def private(src):
    old = "fn shared(a, b, c) { return probe(a, b, c); }"
    require(src.count(old)==1 and src.count("shared(")==3, "Changed shared wrapper")
    before, after = src.split(old)
    before = before.replace("shared(", "left(",1).replace("shared(", "right(",1)
    return before+old.replace("shared","left")+"\n"+old.replace("shared","right")+after


def run(root):
    kernels=root/"kernels"
    build=root/"build"
    out=root/"control"
    original=build/"fdulang"
    tracer=build/"trace"
    main=json.loads((kernels/"summary.json").read_text())
    require(main["status"]=="passed" and sha(original)==main["binary_sha256"] and
            sha(kernels/"grid")==main["build"]["grid_sha256"],"Run kernels.py first")
    report=start(out,original,trace_sha256=sha(tracer),script_sha256=sha(__file__))
    baseline={(r["variant"]):r for r in csv.DictReader((kernels/"grid.csv").open()) if r["project"]=="ffmpeg"}
    rows=[]
    with (out/"traces.jsonl").open("w") as log:
        for v in ("P","A","B","AB","D","DB"):
            parent=v.replace("D","A")
            src=kernels/f"ffmpeg_{parent}.fdulang"
            require(sha(src)==baseline[parent]["sha256"] and src.read_text()==port("ffmpeg",parent),v)
            if v!=parent:
                src=out/f"ffmpeg_{v}.fdulang"
                test=src.with_suffix(".test.fdulang")
                src.write_text(private(port("ffmpeg",parent)))
                test.write_text(private(port("ffmpeg",parent,True)))
                require(test.read_text().replace(indent(PROBE,"    "),"")==src.read_text(),v)
                result=json.loads(subprocess.check_output([str(kernels/"grid"),"0",str(test)],timeout=600))
                require(all(result[k]==int(baseline[parent][k]) for k in result),result)
                report[v]=dict(result,sha256=sha(src),test_sha256=sha(test))
            inv=inventory(invoke(original,src.parent,["check",src.name])["raw"]["abort_sites"])
            require(len(inv)==6,inv)
            for k in range(5):
                base,trace=[analyze(tool,src.parent,src.name,"octagon",k,inv)
                            for tool in (original,tracer)]
                require(base["status"]==trace["status"]=="ok" and base["reported"]==trace["reported"],(v,k))
                events=[json.loads(line) for line in trace.pop("stderr").splitlines()]
                entries=[e["calls"] for e in events if e["function"]=="probe" and e["event"]=="entry"]
                require("A6" in base["reported"] and entries, (v,k))
                rows.append(dict(variant=v,k=k,probe_contexts=len(entries),reported=" ".join(base["reported"]),
                                 fp=len(base["reported"])-1))
                jsonline(log,dict(variant=v,k=k,base=base,trace=trace,events=events))
    table(out/"contexts.csv",rows)
    report.update(status="passed",differential_checks=sum(report[v]["checks"] for v in ("D","DB")),
                  paired_analyses=len(rows),trace_mismatches=0)
    write_json(out/"summary.json",report)
    print(rows[::5])


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,default=ROOT/"out")
    run(p.parse_args().root.resolve())
