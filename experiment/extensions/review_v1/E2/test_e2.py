import json, subprocess, tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parent
BIN=ROOT/'build/e2'
BASE=ROOT.parents[2]/'out/build/fdulang'
CASES={
'positive': '''fn main() {\n    probe(2);\n    halt;\n}\nfn probe(x) {\n    let z = x;\n    let h = z + z;\n    let u = h - z;\n    let y = u + 2;\n    if (y - z > 4) { abort; }\n    if (y == 4) { abort; }\n    return 0;\n}\n''',
'wrong_rhs': '''fn main() {\n    probe(2);\n    halt;\n}\nfn probe(x) {\n    let z = x;\n    let h = z + z;\n    let u = h - x;\n    let y = u + 2;\n    if (y - z > 4) { abort; }\n    if (y == 4) { abort; }\n    return 0;\n}\n''',
'overwrite': '''fn main() {\n    probe(2);\n    halt;\n}\nfn probe(x) {\n    let z = x;\n    let h = z + z;\n    z = z + 1;\n    let u = h - z;\n    let y = u + 2;\n    if (y - z > 4) { abort; }\n    if (y == 4) { abort; }\n    return 0;\n}\n''',
'branch_pred': '''fn main() {\n    probe(2);\n    halt;\n}\nfn probe(x) {\n    let z = x;\n    let h = z + z;\n    let junk = 0;\n    if (x < 0) { junk = 1; } else { junk = 2; }\n    let u = h - z;\n    let y = u + 2;\n    if (y - z > 4) { abort; }\n    if (y == 4) { abort; }\n    return 0;\n}\n''',
'overflow': '''fn main() {\n    let s = 0;\n    input(s);\n    probe(s);\n    halt;\n}\nfn probe(x) {\n    let z = x;\n    let h = z + z;\n    let u = h - z;\n    let y = u + 2;\n    if (y - z > 4) { abort; }\n    if (y == 4) { abort; }\n    return 0;\n}\n''',
'rename': '''fn main() {\n    probe(2);\n    halt;\n}\nfn probe(x) {\n    let alpha = x;\n    let beta = alpha + alpha;\n    let noise = 1;\n    let gamma = beta - alpha;\n    let y = gamma + 2;\n    if (y - alpha > 4) { abort; }\n    if (y == 4) { abort; }\n    return 0;\n}\n''',
'bottom_subtraction': '''fn main() {\n    let s = 0;\n    input(s);\n    let t = s + s;\n    let q = t - 2147483647 - 2147483647;\n    let v = s + 2147483647 + 2147483647;\n    let u = t - s;\n    halt;\n}\n''',
}
with tempfile.TemporaryDirectory() as td:
    for name,src in CASES.items():
        f=Path(td)/(name+'.fdulang'); f.write_text(src)
        p=subprocess.run([str(BIN),'analyze',str(f),'--domain','octagon','--mode','inter','--k','1','--json'],capture_output=True,text=True)
        if p.returncode != 0: raise SystemExit((name,p.returncode,p.stdout,p.stderr))
        out=json.loads(p.stdout)
        if out.get('status') != 'success': raise SystemExit((name,'status',out))
        events=[json.loads(x) for x in p.stderr.splitlines() if '"event":"e2"' in x]
        matches=[e for e in events if e['matched']]
        print(name, 'status=',p.returncode, 'matches=',[(e['applied'],e['reason'],e['pre_relation'],e['post_relation']) for e in matches])
        if name=='positive' and not any(e['applied'] and e['post_relation']=='[0,0]' for e in matches): raise SystemExit('positive failed')
        if name in ('wrong_rhs','overwrite','branch_pred') and any(e['applied'] for e in matches): raise SystemExit(name+' unexpectedly applied')
        if name=='overflow' and not any(e['reason']=='possible_int32_overflow' and not e['applied'] for e in matches): raise SystemExit('overflow did not conservatively skip')
        if name=='rename' and not any(e['applied'] for e in matches): raise SystemExit('rename failed')
        if name=='bottom_subtraction':
            baseline=subprocess.run([str(BASE),'analyze',str(f),'--domain','octagon','--mode','inter','--k','1','--json'],capture_output=True,text=True)
            if baseline.returncode != 0 or json.loads(baseline.stdout).get('status') != 'success':
                raise SystemExit(('baseline bottom-subtraction regression',baseline.returncode,baseline.stdout,baseline.stderr))
