import csv,json,os,subprocess,sys
from pathlib import Path
EXP=Path(__file__).resolve().parent
LAB=EXP.parents[2]
sys.path.insert(0,str(LAB))
from build import sha
DATA=LAB/'out/dataset'; OUT=LAB/'runs/review_v1'/os.environ.get('E2_BATCH','E2'); BASE=LAB/'out/build/trace'; E2=EXP/'build/e2'
versions=[json.loads(x) for x in (DATA/'versions.jsonl').read_text().splitlines()]
selected={}
for r in versions:
 if r['split']=='dev' and r['a']==2 and r['b']==4: selected.setdefault(r['family'],r)
rows=[]
for family,item in sorted(selected.items()):
 values=[]
 for binary in (BASE,E2):
  p=subprocess.run([str(binary),'analyze',item['file'],'--domain','octagon','--mode','inter','--k','1','--json'],cwd=DATA,capture_output=True,text=True,check=True)
  raw=json.loads(p.stdout); values.append(raw['may_abort'])
 rows.append({'family':family,'seed':item['seed'],'a':2,'b':4,'sha256':item['sha256'],
              'baseline_qneg':int(item['sites']['q_neg']['id'] in values[0]),
              'e2_qneg':int(item['sites']['q_neg']['id'] in values[1]),
              'e2_qpos':int(item['sites']['q_pos']['id'] in values[1])})
with (OUT/'development_smoke.csv').open('w',newline='',encoding='utf-8') as f:
 w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
print('dev families',len(rows),'rows',rows)
