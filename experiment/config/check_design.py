"""Validate the paper's proposed design, not the empirical results. No model calls."""
import csv
from collections import Counter
import hashlib
import itertools
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
spec = json.loads((ROOT / 'design.json').read_text())
manifest = ROOT / spec['regression_manifest']
lab = json.loads(manifest.read_text())['cases']
for sample in lab:
    assert hashlib.sha256((manifest.parent / sample['source']).read_bytes()).hexdigest() == sample['source_sha256']
labels = Counter(q['reachable'] for p in lab for q in p['aborts'])
assert (len(lab), labels[True], labels[False]) == (46, 23, 43)
print('Lab hashes and counts OK:', len(lab), 'programs,', labels[True], 'reachable,', labels[False], 'unreachable sites.')

def reference(fam, layout, form, c, s):
    # Arithmetic specification of the design only. Not a replacement for independent
    # concrete execution of the actual program files in the future experiment.
    x = (-3 if s < 0 else 2) if layout == 'points' else s
    z = {
        'F1': x, 'F2': abs(x), 'F3': x + 1 if x < 0 else x - 1, 'F4': 1,
        'F5': x - 1, 'F6': min(1, max(-1, x)), 'F7': x,
        'F8': x + 1 if x < 0 else x - 1
    }[fam]
    y = {'z_plus_c': z+c, 'z_minus_c': z-c, 'c_minus_z': c-z}[form]
    t = y + 2 if fam == 'F7' else y
    r = {'z_plus_c': t-z, 'z_minus_c': z-t, 'c_minus_z': t+z}[form]
    offset = (2 if form != 'z_minus_c' else -2) if fam == 'F7' else 0
    bad = r > c+2 if fam == 'F8' else r != c + offset
    assert not bad and all(-(2**31) <= v < 2**31 for v in (x,z,z+z,(z+z)-z,y,t,r))
    return y

inp = spec['input']
domain = range(inp['lo'], inp['hi']+1)
assert inp['positive_witness'] in domain
dev, hold = spec['development_families'], spec['holdout_families']
assert not set(dev).intersection(hold)
rows = []
for fam,layout,expr,c in itertools.product(dev+hold, spec['layouts'], spec['expressions'],spec['constants']):
    w = reference(fam,layout,expr,c,inp['positive_witness'])
    y = [reference(fam,layout,expr,c,s) for s in domain]
    assert y[inp['positive_witness']-inp['lo']] == w
    rows.append([f'{fam}_{layout}_{expr}_{c}', 'dev' if fam in dev else 'holdout', fam,layout,expr,c,w])
assert len(set(r[0] for r in rows)) == len(rows)
if '--emit' in sys.argv:
    with (ROOT / 'seed_plan.csv').open('w', newline='') as out:
        writer = csv.writer(out)
        writer.writerow(['planned_id','split','family','layout','expression','c','w_for_q_pos'])
        writer.writerows(rows)
else:
    with (ROOT / 'seed_plan.csv').open() as f:
        assert list(csv.reader(f))[1:] == [[str(v) for v in row] for row in rows]
a,b=len(spec['call_transforms']),len(spec['assignment_transforms'])
n=len(rows)
assert (n, a, b)==(96,3,4)
analysis=spec['analysis']
configs=len(analysis['k'])*len(analysis['domains'])
versions=n*(a+1)*(b+1)
pairs=n*a*b
runs=versions*configs
n_hold=sum(row[1]=='holdout' for row in rows)
m=spec['llm']
assert len(m['shuffle_seeds'])==m['repeats']
print('Planned dev / holdout:', n-n_hold, n_hold)
print('Reference arithmetic checks:', n*len(domain), 'guarded inputs')
print('Planned program versions / quartets / quartet-configs:', versions,pairs, pairs*configs)
print('Planned concrete executions:', versions*(len(domain)+len(inp['outside_smoke'])))
print('Planned main per pass / both passes:',runs,runs*analysis['clean_runs'])
print('Planned extra mechanism runs (all AB, each eligible build):',
      n*a*(1+1)*len(spec['mechanism']['k']), '(B1 and B3 only)')
print('Max LLM holdout runs:',n_hold*len(m['views'])*m['repeats'])
print('Max LLM calls including development:',
      (n_hold*m['repeats']+m['development_smoke_seeds'])*len(m['views']))
print('No measured analysis outcomes or LLM labels were generated.')
