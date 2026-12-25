import json, subprocess
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
DS=ROOT/'out/dataset/programs'; BASE=ROOT/'out/build/trace'; E2=Path(__file__).resolve().parent/'build/e2'
seeds=['F5_points_z_plus_c_2','F6_points_z_minus_c_5','F7_points_z_minus_c_2','F8_points_c_minus_z_5']
for seed in seeds:
    f=DS/seed/'A1B1.fdulang'
    def run(bin):
        p=subprocess.run([str(bin),'analyze',str(f),'--domain','octagon','--mode','inter','--k','1','--json'],capture_output=True,text=True,check=True)
        out=json.loads(p.stdout)
        gs=[json.loads(x) for x in p.stderr.splitlines() if '"event":"guard"' in x]
        return out,gs
    a,ga=run(BASE); b,gb=run(E2)
    def norm(x):
        r=x.get('relation')
        if isinstance(r,str): r=tuple(map(int,r.strip('[]').split(',')))
        elif isinstance(r,list): r=tuple(r)
        return (r,x['true_bottom'])
    ka={(x['function'],tuple(x.get('calls',[])),x['node']):norm(x) for x in ga}
    kb={(x['function'],tuple(x.get('calls',[])),x['node']):norm(x) for x in gb}
    print(seed, 'guards',len(ka),len(kb), 'same',ka==kb)
    if ka!=kb: raise SystemExit((seed,ka,kb))
