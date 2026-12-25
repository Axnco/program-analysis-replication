"""Reproducible E2 paired analysis, with targets derived from archived quartet labels."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import csv, hashlib, json, subprocess, sys, time
from pathlib import Path

HERE=Path(__file__).resolve().parent
LAB=HERE.parents[2]
sys.path.insert(0,str(LAB))
import analysis_runs as ar
import confirmatory
from build import sha,write_json

DATA=LAB/'out/dataset'
ANALYSIS=LAB/'out/holdout/analysis.csv'
QUARTETS=LAB/'out/holdout/quartets.csv'
BASE=LAB/'out/build/fdulang'
E2=HERE/'build/e2'
OUT=LAB/'runs/review_v1/E2/final01'
JOBS=4
CFG=['--domain','octagon','--mode','inter','--k','1','--widen-delay','2','--max-contexts','10000','--max-iterations','1000000','--json']


def read_csv(path):
    with path.open(newline='',encoding='utf-8') as f:return list(csv.DictReader(f))
def parse_events(stderr):
    out=[]
    for line in stderr.splitlines():
        try:r=json.loads(line)
        except ValueError:continue
        if r.get('event') in ('e2','guard'):out.append(r)
    return out

def invoke(binary,item):
    start=time.perf_counter()
    p=subprocess.run([str(binary),'analyze',item['file'],*CFG],cwd=DATA,capture_output=True,text=True,timeout=120)
    elapsed=(time.perf_counter()-start)*1000
    try:raw=json.loads(p.stdout)
    except ValueError:raw={}
    status='ok' if p.returncode==0 and raw.get('status')=='success' else 'failed'
    ids={s['id'] for s in item['sites'].values()}
    if status=='ok' and {s.get('id') for s in raw.get('abort_sites',[])}!=ids:status='invalid_sites'
    if status=='ok' and raw.get('config',{}).get('k')!=1:status='invalid_config'
    return {'status':status,'exit_code':p.returncode,'elapsed_ms':round(elapsed,3),'raw':raw,'stdout':p.stdout,'stderr':p.stderr}

def measurement(item,run,base,e2):
    qneg=item['sites']['q_neg']['id'];qpos=item['sites']['q_pos']['id']
    before=int(qneg in base['raw'].get('may_abort',[])); after=int(qneg in e2['raw'].get('may_abort',[]))
    before_fn=int(qpos not in base['raw'].get('may_abort',[]))
    fn=int(qpos not in e2['raw'].get('may_abort',[]))
    events=parse_events(e2['stderr']); matches=[x for x in events if x.get('event')=='e2' and x.get('matched')]
    event=matches[-1] if matches else None
    guards=[x for x in events if x.get('event')=='guard']
    return {'round':run,'before_fp':before,'after_fp':after,'before_fn':before_fn,'before_qplus':1-before_fn,'after_fn':fn,'qplus':1-fn,
      'applied':int(bool(event and event.get('applied'))),
      'contexts':e2['raw'].get('stats',{}).get('contexts'),
      'match_nodes':f"{event.get('add')}->{event.get('node')}@{','.join(map(str,event.get('calls',[])))}" if event else '',
      'skip_reason':event.get('reason') if event else 'no_candidate',
      'pre_relation':event.get('pre_relation','') if event else '',
      'post_relation':event.get('post_relation','') if event else '',
      'guard_events':guards,'base_status':base['status'],'e2_status':e2['status'],
      'e2_wall_ms':e2['elapsed_ms']}

def main():
    global OUT
    parser=argparse.ArgumentParser(description='Run the paired E2 holdout experiment.')
    parser.add_argument('--out',default='runs/review_v1/E2/final01',
                        help='new empty output directory relative to experiment')
    OUT=(LAB/parser.parse_args().out).resolve()
    if not OUT.is_relative_to(LAB.resolve()):
        raise SystemExit('--out must stay inside experiment')
    OUT.mkdir(parents=True,exist_ok=True)
    if any(OUT.iterdir()):raise SystemExit(f'Output must be empty: {OUT}')
    require=lambda cond,msg: (_ for _ in ()).throw(ValueError(msg)) if not cond else None
    require(sha(BASE)==json.loads((LAB/'out/build/fdulang.json').read_text())['binary_sha256'],'baseline build hash mismatch')
    require(sha(E2)==json.loads((HERE/'build/e2.json').read_text())['binary_sha256'],'E2 build hash mismatch')
    versions=confirmatory._holdout_versions(DATA,sha(BASE))
    vindex={(r['seed'],r['a'],r['b']):r for r in versions}
    require(len(vindex)==960,'expected 960 unique holdout versions')
    analysis=read_csv(ANALYSIS); quartets=read_csv(QUARTETS)
    baseline={(r['seed'],int(r['a']),int(r['b'])):r for r in analysis if r['domain']=='octagon' and r['k']=='1'}
    require(len(baseline)==960,'archived baseline matrix incomplete')
    targets={(r['seed'],int(r['a']),int(r['b'])) for r in quartets if r['domain']=='octagon' and r['k']=='1' and r['status']=='ok' and r['pattern']=='0001' and int(r['b'])==4}
    require(len(targets)==48 and Counter(a for _,a,_ in targets)=={1:24,2:24},'target group must be 24 A1 and 24 A2')
    # Class labels are frozen and must agree with archived k=1 individual observations.
    for r in quartets:
        if r['domain']!='octagon' or r['k']!='1' or r['status']!='ok':continue
        key=(r['seed'],int(r['a']),int(r['b']))
        if key not in vindex:continue
        q=vindex[key]; br=baseline[key]
        require(int(br['fp'])==int(r['pattern'][-1]),f"quartet/analysis disagreement {key}")
    groups={'targets_0001_b4':targets,
      'b4_0011':{(r['seed'],int(r['a']),int(r['b'])) for r in quartets if r['domain']=='octagon' and r['k']=='1' and r['status']=='ok' and r['pattern']=='0011' and int(r['b'])==4},
      'b4_0000':{(r['seed'],int(r['a']),int(r['b'])) for r in quartets if r['domain']=='octagon' and r['k']=='1' and r['status']=='ok' and r['pattern']=='0000' and int(r['b'])==4},
      'a0b4':{k for k in vindex if k[1]==0 and k[2]==4}}
    for name,keys in groups.items():require(len(keys)=={'targets_0001_b4':48,'b4_0011':72,'b4_0000':24,'a0b4':48}[name],f'bad group {name}: {len(keys)}')
    require(not (groups['targets_0001_b4'] & groups['b4_0011'] or groups['targets_0001_b4'] & groups['b4_0000'] or groups['a0b4'] & groups['targets_0001_b4'] or groups['a0b4'] & groups['b4_0011'] or groups['a0b4'] & groups['b4_0000'] or groups['b4_0011'] & groups['b4_0000']),'group overlap detected')
    groups['other_768']=set(vindex)-groups['targets_0001_b4']-groups['b4_0011']-groups['b4_0000']-groups['a0b4']
    require(len(groups['other_768'])==768,'other group should contain 768 versions')
    manifest={'status':'pending','experiment':'E2','target_definition':'archived octagon k=1, status=ok, pattern=0001, b=4',
      'target_keys_count':48,'target_a_counts':{'1':24,'2':24},'group_counts':{k:len(v) for k,v in groups.items()},
      'rounds':2,'jobs':JOBS,'configuration':{'domain':'octagon','mode':'inter','k':1,'widen_delay':2,'max_contexts':10000,'max_iterations':1000000},
      'paths':{'experiment':'extensions/review_v1/E2','dataset':'out/dataset','baseline':'out/build/fdulang','intervention':'extensions/review_v1/E2/build/e2','output':'runs/review_v1/E2/final01'},
      'hashes':{'baseline':sha(BASE),'intervention':sha(E2),'dataset_manifest':sha(DATA/'versions.jsonl'),'analysis':sha(ANALYSIS),'quartets':sha(QUARTETS)},
      'recovery_rule':'target key, stable two rounds, both analyzers success, baseline Q- alarm, E2 Q- absent, Q+ retained, rule applied',
      'raw_log':'raw_cli.jsonl stores both CLI stdout/stderr and parsed JSON per version per round'}
    write_json(OUT/'manifest.json',manifest)
    tasks=[(rnd,item) for rnd in (1,2) for item in versions]
    raw_rows=[]; effect_rows=[]
    def launch(task):
        rnd,item=task;b=invoke(BASE,item);e=invoke(E2,item)
        return item,rnd,b,e,measurement(item,rnd,b,e)
    with ThreadPoolExecutor(max_workers=JOBS) as pool,(OUT/'raw_cli.jsonl').open('w',encoding='utf-8') as log:
        for i,(item,rnd,b,e,m) in enumerate(pool.map(launch,tasks),1):
            raw={'seed':item['seed'],'family':item['family'],'a':item['a'],'b':item['b'],'sha256':item['sha256'],'round':rnd,
                 'baseline':b,'intervention':e,'measurement':m}
            raw_rows.append(raw);log.write(json.dumps(raw,ensure_ascii=False,separators=(',',':'))+'\n')
            effect_rows.append({'seed':item['seed'],'family':item['family'],'a':item['a'],'b':item['b'],'k':1,'round':rnd,
             'program_sha256':item['sha256'],'target_0001_b4':int((item['seed'],item['a'],item['b']) in targets),
             **{k:m[k] for k in ('before_fp','after_fp','before_fn','before_qplus','after_fn','qplus','applied','contexts','e2_wall_ms','match_nodes','skip_reason','pre_relation','post_relation','base_status','e2_status')}})
            if i%240==0:print(f'paired versions completed {i}/{len(tasks)}',flush=True)
    # Validate every archived sample, result status and two-round stability before summarizing.
    pair={}
    for r in effect_rows:pair.setdefault((r['seed'],r['a'],r['b']),[]).append(r)
    require(len(pair)==960 and all(len(v)==2 for v in pair.values()),'missing or duplicate pair')
    stable={k:all(tuple(x[n] for n in ('before_fp','after_fp','before_fn','before_qplus','after_fn','qplus','applied','skip_reason','pre_relation','post_relation','base_status','e2_status'))==tuple(v[0][n] for n in ('before_fp','after_fp','before_fn','before_qplus','after_fn','qplus','applied','skip_reason','pre_relation','post_relation','base_status','e2_status')) for x in v) for k,v in pair.items()}
    for k,v in pair.items():
        item=vindex[k]
        require(all(x['program_sha256']==item['sha256'] for x in v),f'hash mismatch {k}')
        require(all(x['base_status']==x['e2_status']=='ok' for x in v),f'run failed {k}')
        require(all(x['before_fp']==int(baseline[k]['fp']) for x in v),f'baseline differs from archived analysis {k}')
        require(all(x['before_fn']==int(baseline[k]['fn']) for x in v),f'baseline Q+ differs from archived analysis {k}')
    recovered={k for k in targets if stable[k] and all(int(x['applied'])==1 and int(x['before_fp'])==1 and int(x['after_fp'])==0 and int(x['before_fn'])==0 and int(x['after_fn'])==0 and int(x['qplus'])==1 for x in pair[k])}
    # Keep the full result even if an expectation fails. D1 consumes one aggregate row per version.
    if not all(stable.values()): print('WARNING unstable pairs',sum(not x for x in stable.values()))
    round_fields=list(effect_rows[0])
    with (OUT/'records.csv').open('w',newline='',encoding='utf-8') as f:
        w=csv.DictWriter(f,fieldnames=round_fields);w.writeheader();w.writerows(effect_rows)
    aggregate=[]
    for k,rs in sorted(pair.items()):
        first=rs[0]; st=stable[k]
        agg={n:first[n] for n in ('seed','family','a','b','k','program_sha256','target_0001_b4')}
        agg.update(before_fp=first['before_fp'],after_fp=first['after_fp'],before_fn=first['before_fn'],before_qplus=first['before_qplus'],after_fn=first['after_fn'],qplus=first['qplus'],
          applied=first['applied'],contexts=first['contexts'],wall_ms=first['e2_wall_ms'],match_nodes=first['match_nodes'],
          skip_reason=first['skip_reason'],pre_relation=first['pre_relation'],post_relation=first['post_relation'],
          status='stable' if st and first['base_status']==first['e2_status']=='ok' else 'review',repeated=2,
          recovered=int(k in recovered))
        aggregate.append(agg)
    write_csv(OUT/'effects.csv',aggregate)
    # Summarize by the preregistered groups, including the 48 single B4 controls.
    group_counts={}
    for name,keys in groups.items():
        members=[x for k in keys for x in pair[k]]
        group_counts[name]={'versions':len(keys),'baseline_fp':sum(int(x['before_fp']) for x in members)//2,
          'intervention_fp':sum(int(x['after_fp']) for x in members)//2,
          'applied_versions':sum(int(x['applied']) for x in members)//2,
          'qplus_fn':sum(int(x['after_fn']) for x in members)//2,
          'stable':sum(int(stable[k]) for k in keys)}
    summary={'status':'passed' if len(recovered)==len(targets) and all(stable.values()) and all(x['after_fn']==0 for x in aggregate) else 'review','versions':960,'rounds':2,'baseline_runs':1920,'intervention_runs':1920,
      'target_count':48,'target_a_counts':{'1':24,'2':24},'recovered':len(recovered),'groups':group_counts,
      'all_stable':sum(stable.values()),'all_baseline_qplus_fn':sum(int(x['before_fn']) for x in effect_rows)//2,
      'all_qplus_fn':sum(int(x['after_fn']) for x in effect_rows)//2,
      'archived_baseline_mismatches':0,'files':{}}
    (OUT/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n')
    write_csv(OUT/'groups.csv',[{'group':k,**v} for k,v in group_counts.items()])
    summary['files']={p.name:sha(p) for p in sorted(OUT.iterdir()) if p.is_file() and p.name not in ('summary.json','manifest.json')}
    (OUT/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n')
    manifest['status']=summary['status'];manifest['completed_counts']={'raw_cli_rows':len(raw_rows),'record_rows':len(effect_rows),'effect_rows':len(aggregate),'stable_versions':sum(stable.values()),'recovered_targets':len(recovered)}
    write_json(OUT/'manifest.json',manifest)
    (OUT/'summary.md').write_text(render_summary(summary),encoding='utf-8')
    print(json.dumps(summary,ensure_ascii=False,indent=2))

def render_summary(s):
    groups=s['groups']
    return ('# E2 配对干预结果\n\n'
      f"- 状态：{s['status']}。48 个标签目标来自归档的 octagon、k=1、status=ok、pattern=0001、b=4，其中 A1/A2 各 24。\n"
      f"- 两轮原版分析 1,920 次，干预分析 1,920 次。稳定版本 {s['all_stable']}/960。目标恢复 {s['recovered']}/48。\n"
      f"- 基线 Q+ 漏报 {s['all_baseline_qplus_fn']}，干预后 Q+ 漏报 {s['all_qplus_fn']}。\n"
      f"- 分组为目标 48、B4 的 0011 共 {groups['b4_0011']['versions']}、B4 的 0000 共 {groups['b4_0000']['versions']}、A0B4 单项 48、其他 768。\n"
      '- raw_cli.jsonl 保存每轮双方 CLI 原始 stdout、stderr 与解析 JSON。records.csv 按轮逐项，effects.csv 每版本一行。\n\n'
      '## 复现\n\n从课程作业目录运行。先运行 build_e2.py 和测试，再以空的新批次目录执行本脚本，最后在该批次的 course_regression 子目录执行课程回归。\n\n'
      '```sh\nconda run -n fdulang-paper python extensions/review_v1/E2/build_e2.py\n'
      'conda run -n fdulang-paper python extensions/review_v1/E2/test_e2.py\n'
      'conda run -n fdulang-paper python extensions/review_v1/E2/test_guard_parity.py\n'
      'conda run -n fdulang-paper python extensions/review_v1/E2/run_e2.py --out runs/review_v1/E2/new-batch\n'
      'conda run -n fdulang-paper python extensions/review_v1/E2/course_check.py --out runs/review_v1/E2/new-batch/course_regression\n'
      '```\n')

def write_csv(path,rows):
    with path.open('w',newline='',encoding='utf-8') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
if __name__=='__main__':main()
