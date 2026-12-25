"""Pinned C kernels, FDULang ports, exhaustive cross-language checks and 2x2 trials."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import os
import subprocess
import sys
from textwrap import indent
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from build import ROOT, CODE, CXX, sha, write_json
from analysis_runs import (CONFIGS, analyze, inventory, invoke, jsonline, require, table, start)

PINS = {
    "ffmpeg": ("FFmpeg/FFmpeg", "b08d7969c550a804a59511c7b83f2dd8cc0499b8",
               "libavcodec/mathops.h", "3e312ff2b9bb6d76210cd2df11cd38ffc0af0da17753c813ada196ad0c60e8ff",
               97, 111, "mid_pred", "LGPL-2.1-or-later"),
    "stb": ("nothings/stb", "21866938dc8288aec83f31bb02e655a0d3847cd7",
            "stb_image.h", "dfc2aadda6295f67f677587773f25e5bf8c8ad427ed0db7c518525c91e72e020",
            4738, 4749, "stbi__paeth", "MIT OR Unlicense"),
    "webp": ("webmproject/libwebp", "a4d7a715337ded4451fec90ff8ce79728e04126c",
             "src/dsp/lossless.c", "39e541352ecc874b301b5b00699cc19d4bf5345a977f6f088fe2242ba4b0574b",
             42, 53, "AddSubtractComponentFull", "BSD-3-Clause")
}
# All edits to vendor code live in these manually reviewed FDULang ports.
# In FFmpeg, preserve the caller's b for checking the output contract.
BODIES = {
    "ffmpeg": """let r = b;
if (a > r) {
    if (c > r) {
        if (c > a) { r = a; } else { r = c; }
    }
} else {
    if (r > c) {
        if (c > a) { r = c; } else { r = a; }
    }
}""",
    "stb": """let thresh = c + c + c - (a + b);
let lo = b;
let hi = a;
if (a < b) { lo = a; hi = b; }
let t0 = c;
if (hi <= thresh) { t0 = lo; }
let r = t0;
if (thresh <= lo) { r = hi; }""",
    "webp": """let r = clip255(a + b - c);"""
}
CLIP = """
fn clip255(x) {
    if (x < 0) { return 0; }
    if (x > 255) { return 255; }
    return x;
}
"""
QUERIES = ("byte_lower", "byte_upper", "ordered_lower", "ordered_upper", "flat", "zero")
CONTRACT = """if (r < 0) { abort; }
if (r > 255) { abort; }
if (a <= c) {
    if (c <= b) {
        if (r < a) { abort; }
        if (r > b) { abort; }
    }
}
if (a == b) {
    if (b == c) {
        if (r != a) { abort; }
    }
}
if (r == 0) { abort; }
return 0;"""
PROBE = """let expected = 0;
input(expected);
if (r != expected) { abort; }
"""
VARIANTS = ("P","A","B","AB")


def port(name, variant, check=False):
    require(variant in VARIANTS, variant)
    repo, rev, path, _, first, last, symbol, license_id = PINS[name]
    # P partitions the complete cube at two distinct lexical call sites.
    entry = "shared" if "A" in variant else "probe"
    main = f"""// Adapted from {repo} {rev} {path} L{first}-{last} ({symbol}).
// SPDX-License-Identifier: {license_id}
// Experimental harness and FDULang translation. See external/README.md.
fn main() {{
    let a = 0; let b = 0; let c = 0;
    input(a); input(b); input(c);
    if (a < 0) {{ halt; }}
    if (a > 255) {{ halt; }}
    if (b < 0) {{ halt; }}
    if (b > 255) {{ halt; }}
    if (c < 0) {{ halt; }}
    if (c > 255) {{ halt; }}
    if (a <= b) {{
        {entry}(a, b, c);
    }} else {{
        {entry}(a, b, c);
    }}
    return 0;
}}
"""
    if "A" in variant:
        main += "\nfn shared(a, b, c) { return probe(a, b, c); }\n"
    body = BODIES[name]
    if "B" in variant:
        main += "\nfn predict(a, b, c) {\n" + indent(body,"    ") + "\n    return r;\n}\n"
        body = "let r = predict(a, b, c);"
    post = (PROBE if check else "") + CONTRACT
    return (main + "\nfn probe(a, b, c) {\n" + indent(body+"\n"+post,"    ") +
            "\n}\n" + (CLIP if name=="webp" else ""))


def prepare(out):
    provenance = {}
    lines = ['#include <stdint.h>', '#define av_const', '#define WEBP_INLINE inline',
             '_Static_assert(sizeof(int)==4 && sizeof(uint32_t)==4, "32-bit target");']
    for key, (repo, rev, path, digest, first, last, symbol, lic) in PINS.items():
        original = HERE/"upstream"/Path(path).name
        require(sha(original)==digest, f"Source changed: {original}")
        code = original.read_text().splitlines()
        excerpt = "\n".join(code[first-1:last])
        require(symbol+"(" in excerpt and excerpt.endswith("}"), key)
        provenance[key] = dict(source=f"https://github.com/{repo}/blob/{rev}/{path}#L{first}-L{last}",
                               sha256=digest, symbol=symbol, license=lic)
        lines.extend([f'// {provenance[key]["source"]}', excerpt])
    lines.append('int reference(int which, int a, int b, int c) {')
    for i, pin in enumerate(PINS.values()):
        lines.append(f'    if (which=={i}) return {pin[6]}(a,b,c);')
    lines.append('    return -1;\n}')
    write_json(out/"sources.json",provenance)
    cc = os.environ.get("CC", "cc")
    cflags = ["-std=c11","-O2"]
    cxxflags = ["-std=c++17","-O2"]
    # Keep only the original licensed sources on disk. Assemble in memory.
    subprocess.run([cc,*cflags,"-x","c","-","-c","-o",str(out/"ref.o")],
                   input="\n".join(lines)+"\n", text=True,check=True)
    units = [CODE/"src"/f"{u}.cpp" for u in ("frontend","ir","runtime")]
    subprocess.run([CXX,*cxxflags,"-I",str(CODE/"include"),"-I",str(CODE/"src"),
                    *map(str,units),str(HERE/"check_grid.cpp"),str(out/"ref.o"),"-o",str(out/"grid")],
                   check=True)
    return dict(cc=subprocess.check_output([cc,"--version"],text=True).strip(),
                cxx=subprocess.check_output([CXX,"--version"],text=True).strip(),
                cflags=cflags,cxxflags=cxxflags,course={u.name:sha(u) for u in units},
                runner_sha256=sha(HERE/"check_grid.cpp"), grid_sha256=sha(out/"grid"))


def check_grid(out, key):
    name, variant = key
    path = out/(name+"_"+variant+".fdulang")
    test = out/(path.stem+".test.fdulang")
    path.write_text(port(name,variant))
    test.write_text(port(name,variant,True))
    require(test.read_text().replace(indent(PROBE,"    "),"")==path.read_text(), test)
    result = json.loads(subprocess.check_output([str(out/"grid"),str(list(PINS).index(name)),str(test)],
                                                text=True,timeout=600))
    require(result["checks"] == 256**3 and 0 < result["zero_hits"] < result["checks"], key)
    print(name,variant,result,flush=True)
    return dict(project=name,variant=variant,file=path.name,sha256=sha(path),
                test_sha256=sha(test), **result)


def trial(binary,out,rows):
    bits = {}
    with (out/"analysis.jsonl").open("w") as log:
        for r in rows:
            name, variant, file = r["project"],r["variant"],r["file"]
            check = invoke(binary, out, ["check",file])
            require(check["status"]=="checked",check)
            sites = check["raw"]["abort_sites"]
            require(len(sites)==len(QUERIES) and all(s["function"]=="probe" for s in sites),sites)
            ordered = sorted(sites,key=lambda s:s["location"]["offset"])
            source = (out/file).read_bytes()
            require(sha(out/file)==r["sha256"] and source.count(b"abort;")==len(ordered)
                    and all(source[s["location"]["offset"]:].startswith(b"abort;") for s in ordered), file)
            witness = invoke(binary,out,["run",file],"0 0 0\n")
            require(witness["status"]=="abort" and witness["raw"]["abort_id"]==ordered[-1]["id"], witness)
            for domain,k in CONFIGS:
                for rep in (1,2):
                    res=analyze(binary,out,file,domain,k,inventory(sites))
                    jsonline(log,dict(res,project=name,variant=variant,repeat=rep,sha256=r["sha256"]))
                    require(res["status"]=="ok",res)
                    for q,s in zip(QUERIES,ordered):
                        key=(name,domain,k,q,variant)
                        bit=str(int(s["id"] in res["reported"]))
                        require(bits.setdefault(key,bit)==bit, f"Unstable {key}")
    results=[]
    for name in PINS:
        for domain,k in CONFIGS:
            for q in QUERIES:
                pattern="".join(bits[name,domain,k,q,v] for v in VARIANTS)
                results.append(dict(project=name,domain=domain,k=k,query=q,reachable=int(q=="zero"),
                                    pattern=pattern,**dict(zip(VARIANTS,pattern))))
    table(out/"quartets.csv",results)
    require(all(r["pattern"]=="1111" for r in results if r["reachable"]),"Missed a witness")
    return results


def run(out,binary,jobs):
    out,binary=out.resolve(),binary.resolve()
    summary=start(out,binary,script_sha256=sha(__file__),projects=list(PINS))
    summary["build"]=prepare(out)
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        rows=list(pool.map(lambda key:check_grid(out,key),[(n,v) for n in PINS for v in VARIANTS]))
    table(out/"grid.csv",rows)
    for name in PINS:
        require(len({(r["zero_hits"],r["sum"]) for r in rows if r["project"]==name})==1,name)
    results=trial(binary,out,rows)
    require(sha(binary)==summary["binary_sha256"],"Binary changed")
    summary.update(status="passed",versions=len(rows),input_triples_per_kernel=256**3,
                   differential_checks=sum(r["checks"] for r in rows), mismatches=0,
                   analyses=2*len(rows)*len(CONFIGS),missed_positive=0,
                   primary=[r for r in results if r["domain"]=="octagon" and r["k"]==1])
    write_json(out/"summary.json",summary)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--out",type=Path,default=ROOT/"out"/"kernels")
    p.add_argument("--binary",type=Path,default=ROOT/"out"/"build"/"fdulang")
    p.add_argument("--jobs",type=int,default=4)
    args=p.parse_args()
    run(args.out,args.binary,args.jobs)
