"""Independent, standard-library-only replay. Does not import the scoring harness.
Run only after sealing and scoring. For a development-only self-check use --dev.
"""
import argparse
from collections import Counter, defaultdict
import csv
from hashlib import sha256
import json
from itertools import product
from math import isclose
from pathlib import Path
from statistics import mean,median

OUT=Path(__file__).resolve().parent/'out'
def check(x,msg):
    if not x:
        raise ValueError(msg)
def digest(path):
    return sha256(path.read_bytes()).hexdigest()
def read(path):
    return json.loads(path.read_text(encoding='utf-8'))
def lines(path):
    with path.open(encoding='utf-8') as f:
        yield from map(json.loads,f)
def rows(path):
    with path.open(encoding='utf-8') as f:
        return list(csv.DictReader(f))
def average(xs):
    xs=list(xs)
    return mean(xs) if xs else None

def audit_semantics():
    """Use closed-form values, independent of generator and either interpreter."""
    ds=OUT/'dataset'
    proof=read(ds/'validation.json')
    for name in ['versions','executions']:
        check(digest(ds/(name+'.jsonl'))==proof[name+'_sha256'],name+' changed')
    items={v['file']:v for v in lines(ds/'versions.jsonl')}
    observed=Counter()
    for r in lines(ds/'executions.jsonl'):
        v=items.pop(r['file'])
        check(v['sha256']==r['sha256']==digest(ds/r['file']),'program digest')
        check(len(r['runs'])==13 and {t['s'] for t in r['runs']}==
              set(range(-4,5))|{-5,5,-2147483648,2147483647},'input set')
        def values(s):
            if abs(s)>4:
                return None
            x=s if v['layout']=='ranges' else (-3 if s<0 else 2)
            step=x+1 if x<0 else x-1
            z=[x,abs(x),step,1,x-1,min(1,max(-1,x)),x,step][int(v['family'][1])-1]
            c=v['c']
            y={'z_plus_c':z+c,'z_minus_c':z-c,'c_minus_z':c-z}[v['expression']]
            return dict(z=z,y=y,**({'t':y+2} if v['family']=='F7' else {}))
        for test in r['runs']:
            expected=values(test['s'])
            ref,actual=test['reference'],test['fdulang']
            reachable=expected is not None and expected['y']==values(2)['y']
            logical='q_pos' if reachable else None
            check(ref['checkpoint']==expected and ref['inputs_consumed']==1,'checkpoint '+r['file'])
            check(ref['logical_id']==logical==test['logical_id'] and
                  ref['status']==actual['status']==('abort' if reachable else 'normal'),'stop')
            check(actual.get('abort_id')==(v['sites']['q_pos']['id'] if reachable else None),'site')
            observed[logical or 'normal']+=1
    check(not items and sum(observed.values())==24960,'missing semantic evidence')
    return dict(observed)

def audit_static(split):
    folder=OUT/split
    versions={r["file"]:r for r in lines(OUT/'dataset/versions.jsonl') if r["split"]==split}
    check(len(versions)==960,split)
    alerts=defaultdict(dict)
    for r in lines(folder/'raw.jsonl'):
        v=versions[r["file"]]
        raw=r["raw"]
        cfg=raw["config"]
        sites=v["sites"]
        check(r["status"]=="ok" and raw["status"]=="success" and
              v["sha256"]==r["sha256"] and v["verified"],'bad run')
        observed={a["location"]["offset"]:a["id"] for a in raw["abort_sites"]}
        check(all(observed[q["offset"]]==q["id"] for q in sites.values()),'position')
        check(sites["q_pos"]["id"] in raw["may_abort"],'missing witness')
        key=(cfg["domain"],cfg["k"],v["seed"],v["a"],v["b"])
        check(r["round"] not in alerts[key],'duplicate')
        alerts[key][r["round"]]=str(int(sites["q_neg"]["id"] in raw["may_abort"]))
    check(len(alerts)==9600 and all(set(x)=={1,2} and x[1]==x[2] for x in alerts.values()),'inconsistent rounds')
    groups=defaultdict(dict)
    for r in rows(folder/'quartets.csv'):
        s,a,b,k,d=r["seed"],int(r["a"]),int(r["b"]),int(r["k"]),r["domain"]
        pat=''.join(alerts[d,k,s,i,j][1] for i,j in [(0,0),(a,0),(0,b),(a,b)])
        key=(s,a,b)
        check(r['status']=='ok' and pat==r["pattern"] and key not in groups[d,k], 'quartet')
        groups[d,k][key]=pat
    check(len(groups)==10 and all(len(x)==576 for x in groups.values()),'incomplete')
    for row in rows(folder/'rq2_configs.csv'):
        data=groups[row['domain'],int(row['k'])]
        counts=Counter(data.values())
        check(all(counts[pat]==int(row["n"+pat]) for pat in map(''.join,product('01',repeat=4))),'pattern counts')
        by_family=defaultdict(list)
        for (s,a,b),pat in data.items():
            if pat.startswith('000'):
                by_family[s[:2]].append(int(pat[-1]))
        macro=average(mean(g) for g in by_family.values())
        check(len(by_family)==int(row['defined_families']) and
              (isclose(float(row["macro_rate"]),macro) if macro is not None else not row["macro_rate"]),'macro')
    main=groups['octagon',1]
    hits=[key for key,pat in main.items() if pat=='0001']
    eligible=[key for key,pat in main.items() if pat.startswith('000')]
    sub=[key for key in eligible if key[2]!=4]
    both=[x for x in eligible if groups['octagon',2][x].startswith('000')]
    diag=OUT/('diagnostics' if split=='dev' else 'holdout_diagnostics')
    effects=rows(diag/'effects.csv')
    local={(r['seed'],int(r['a']),int(r['b'])):int(r['after']) for r in effects if r['k']=='1'}
    check(len(effects)==768 and len(local)==384,'effects')
    repairs=Counter()
    for x in hits:
        _,a,b=x
        for k in (2,3,4):
            if groups["octagon",k][x][-1]=='0':
                repairs[f'k{k}_B{b}']+=1
        if x in local and not local[x]:
            repairs[f'local_B{b}']+=1
    return main,dict(runs=sum(len(x) for x in alerts.values()),quartets=sum(map(len,groups.values())),
        patterns=Counter(main.values()),eligible=len(eligible),without_B4=[sum(main[x]=='0001' for x in sub),len(sub)],
        common_k12=[len(both),sum(main[x]=='0001' for x in both),sum(groups['octagon',2][x]=='0001' for x in both)],
        transitions=Counter(main[x]+'>'+groups['octagon',2][x] for x in main),
        by_pair=Counter(f'A{a}B{b}' for s,a,b in hits),by_layout=Counter(s.split('_')[1] for s,a,b in hits),
        positive_seeds=len(set(s for s,a,b in hits)),repairs=repairs,
        introduced=sum(int(r['introduced']) for r in effects),fn=sum(int(r['fn']) for r in effects))

def parse(r,mapping):
    check(r['attempts']==1 and sha256(r['text'].encode()).hexdigest()==r['response_sha256'],'attempt or digest')
    if r['status']!=200 or not r["usage_reported"] or r.get("finish_reason")!='stop':
        return None
    if r["input_tokens"]>3500 or r["output_tokens"]-(r["reasoning_tokens"] or 0)>256:
        return None
    try:
        def unique(items):
            if len(dict(items))!=len(items):
                raise ValueError('duplicate JSON property')
            return dict(items)
        obj=json.loads(r["text"],object_pairs_hook=unique)
        if type(obj)!=dict or list(obj)!=['ranking'] or type(obj['ranking'])!=list or sorted(obj["ranking"])!=sorted(mapping):
            return None
        return [mapping[i] for i in obj["ranking"]]
    except (ValueError,TypeError,KeyError):
        return None

def ranking(main):
    pool=OUT/'blind_pool'
    score=OUT/'scores_holdout'
    attempts=list(lines(OUT/'model/holdout.jsonl'))
    lock=read(OUT/'lock.json')
    locked={(r['group'],r['arm']):r for r in lock['models']}
    received={(r['group'],r['arm']):r for r in attempts}
    check(len(locked)==len(received)==len(attempts)==288,'expected 288 unique responses')
    groups={r['group']:r for r in lines(OUT/'rank_holdout/rankings.jsonl')}
    labels=defaultdict(set)
    valid=defaultdict(set)
    for (s,a,b),pat in main.items():
        if pat.startswith('000'):
            valid[s].add((a,b))
        if pat=='0001':
            labels[s].add((a,b))
    check(len(valid)==48 and min(map(len,valid.values()))>2,'primary sample')
    scores=defaultdict(list)
    paired=[]
    status=defaultdict(Counter)
    def calc(s,name,order):
        if order:
            check(len(order)==len(valid[s]) and set(map(tuple,order))==valid[s],'bad permutation')
        for b in [1,2,4]:
            hit=sum(tuple(p) in labels[s] for p in (order or [])[:b])
            scores[s,name,b].append(hit)
        return scores[s,name,2][-1]
    for r in lines(OUT/'rank_holdout/random.jsonl'):
        for order in r['orders']:
            calc(r['seed'],'random',order)
    for meta in read(pool/'manifest.json')['pairs']:
        g,s=meta['group'],meta['seed']
        row=groups[g]
        check(row['seed']==s and row['round']==meta['round'],'shuffle identity')
        check(len(meta['id_to_a_b'])==len(valid[s]),'candidate count')
        joint={'seed':s,'family':s[:2],'round':row['round'],'m':len(valid[s]),'h':len(labels[s])}
        for name,order in row['orders'].items():
            joint[name]=calc(s,name,order)
        for arm in ('code','state'):
            r=received[g,arm]
            spec=meta['requests'][arm]
            check(r['request_sha256']==spec['sha256']==digest(pool/spec['file']),'request mismatch')
            order=parse(r,meta['id_to_a_b'])
            strict=order if r['output_tokens']<=256 else None
            check(order==locked[g,arm]['order'] and strict==locked[g,arm]['combined_cap_order'],'API score mismatch')
            joint[arm]=calc(s,arm,order)
            joint[arm+'_ok']=int(order is not None)
            status[arm][locked[g,arm]['failure'] or 'valid']+=1
            if order is not None:
                calc(s,arm+'_valid',order)
            calc(s,arm+'_combined_cap',strict)
            calc(s,arm+'_fallback',order or row['orders']['mechanism'])
        paired.append(joint)
    raw=rows(score/'scores.csv')
    check(len(scores)==len(raw),'unmatched scores')
    for x in raw:
        key=(x['seed'],x['method'],int(x['budget']))
        check(len(scores[key])==int(x['n_orders']) and isclose(mean(scores[key]),float(x['hits'])),str(key))
    for row in rows(score/'macro.csv'):
        by_family=defaultdict(list)
        for (s,name,b),hits in scores.items():
            if name==row['method'] and b==int(row['budget']):
                by_family[s[:2]].append(mean(hits))
        check(isclose(mean(map(mean,by_family.values())),float(row['hits'])),'macro hits')
    subset=[x for x in paired if x['code_ok'] and x['state_ok']]
    def info(items):
        return dict(valid_pairs=len(items),distinct_seeds=len(set(x['seed'] for x in items)),
                    positive_pairs=sum(x['h']>0 for x in items),
                    hits={a:sum(x[a] for x in items) for a in ('state','code','mechanism')},
                    win_tie_loss={a:[sum((x['state']>x[a])-(x['state']<x[a])==i for x in items)
                                   for i in (1,0,-1)] for a in ('code','mechanism')})
    def usage(items):
        ok=[x for x in items if x['usage_reported']]
        return dict(requests=len(items),reported=len(ok),input=sum(x['input_tokens'] for x in ok),
                    visible=sum(x['output_tokens']-(x['reasoning_tokens'] or 0) for x in ok),
                    reasoning=sum(x['reasoning_tokens'] or 0 for x in ok),
                    median_all_ms=median(x['wall_ms'] for x in items),
                    median_reported_ms=median(x['wall_ms'] for x in ok) if ok else None,
                    under_total=sum(x['output_tokens']<=256 for x in ok))
    result=dict(status=status,usage={arm:usage([r for r in attempts if r['arm']==arm]) for arm in status},
                formal=usage(attempts),pilot_and_formal=usage(attempts+list(lines(OUT/'model/dev.jsonl'))),
                paired_valid_only=info(subset),all_rounds=info(paired),
                families={f:info([x for x in subset if x['family']==f]) for f in sorted({s[:2] for s in valid})})
    return result,paired

def run():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--dev',action='store_true')
    cli.add_argument('--save',type=Path)
    args=cli.parse_args()
    audit={'semantics':audit_semantics(),'dev':audit_static('dev')[1]}
    if not args.dev:
        check((OUT/'scores_holdout/summary.json').is_file(),'requires completed and scored holdout')
        check(digest(OUT/'lock.json')==(OUT/'lock.sha256').read_text().strip()==read(OUT/'holdout/summary.json')['lock_sha256'],'lock hash')
        main,audit['holdout']=audit_static('holdout')
        audit['ranking'],paired=ranking(main)
        if args.save:
            args.save.mkdir(exist_ok=True,parents=True)
            with (args.save/'rounds.csv').open('w',newline='') as f:
                writer=csv.DictWriter(f,fieldnames=paired[0].keys())
                writer.writeheader()
                writer.writerows(paired)
    value=json.dumps(audit,ensure_ascii=False,indent=2)
    if args.save:
        (args.save/('dev.json' if args.dev else 'metrics.json')).write_text(value+'\n')
    print(value)

if __name__=='__main__':
    run()
