"""Offline replay and analysis of the two selected SV-Benchmarks cases."""
from pathlib import Path
import hashlib
from itertools import product
import json
import os
import random
import re
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
FD = HERE.parents[1] / 'out/build/fdulang'
CC = os.environ.get('CC', 'cc')
CASES = 'upstream/c/loop-invariants'
COMMIT = '2e1723fde6aa65a250dcb677efa45edaa4b6b631'


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def require(value, details):
    if not value:
        raise ValueError(details)


def vectors():
    edge = (0, 1, 2, 127, 128, 254, 255)
    corpus = [(), *product(edge, repeat=1), *product(edge, repeat=2)]
    corpus.extend((v,)*255 for v in edge)
    rnd = random.Random(20261221)
    while len(corpus) < 128:
        values = tuple(rnd.randrange(256) for _ in range(rnd.randrange(3, 256)))
        if values not in corpus:
            corpus.append(values)
    return corpus


def cli(argv, inp=''):
    return subprocess.run(argv, cwd=HERE, text=True, input=inp, capture_output=True,
                          timeout=10)


def experiment(case, tmp):
    base = f'{CASES}/linear-inequality-inv-{case}'
    name = f'{case}.fdulang'
    meta = (HERE / f'{base}.yml').read_text()
    match = re.search(r'unreach-call\.prp\s+expected_verdict:\s*(true|false)',meta)
    require(match and (match[1] == 'true') == (case == 'a'), meta)
    reach = {'A1':case == 'b', 'A2':False}
    native = tmp / case
    flags = ['-std=c11', '-O0', f'-DCASE_FILE="{base}.c"']
    proc = cli([CC,*flags,'replay.c','-o',native])
    require(proc.returncode == 0, proc.stderr)
    checked = cli([FD,'check',name,'--json'])
    require(checked.returncode == 0, checked.stderr)
    sites = json.loads(checked.stdout)['abort_sites']
    require([x['id'] for x in sites] == list(reach), sites)
    rows = []
    for values in vectors():
        tokens = (len(values), *values)
        text = ' '.join(map(str, tokens))+'\n'
        c = cli([native],text)
        fd = cli([FD,'run',name,'--json'],text)
        answer = json.loads(fd.stdout)
        total = sum(values) if case == 'a' else sum(values) % 256
        bad = bool(values and total < values[-1])
        require(c.stdout.strip() == ('reach_error' if bad else 'normal')+' '+str(len(tokens)),
                (case, tokens, c.stdout))
        require(fd.returncode == c.returncode == int(bad), (tokens,answer,c.stderr))
        require(answer['status'] == ('abort' if bad else 'normal') and
                answer.get('abort_id') == ('A1' if bad else None), (tokens,answer))
        rows.append(dict(input=tokens,sum=total, c_result=c.stdout.split()[0],
                         fdulang=answer['status'], site=answer.get('abort_id')))
    configs = []
    for domain,k in product(('interval','octagon'),range(5)):
        res = cli([FD,'analyze',name,'--mode','inter','--domain',domain,'--k',str(k),'--json'])
        require(res.returncode == 0,res.stderr)
        a = json.loads(res.stdout)
        require(a['status']=='success' and a['abort_sites']==sites,a)
        alarms = set(a['may_abort'])
        require(alarms <= set(reach),a)
        configs.append(dict(domain=domain,k=k,reported=sorted(alarms),
                            false_positive=sorted(q for q in alarms if not reach[q]),
                            false_negative=sorted(q for q in reach if reach[q] and q not in alarms),
                            raw=a))
    return dict(expected_unreach_call=match[1]=='true', assertion_reachable=reach,
                program_sha256=digest(HERE/name),source=base+'.c',flags=flags,
                compiler_diagnostics=proc.stderr,
                concrete_pairs=len(rows),concrete_hits=sum(r['site']=='A1' for r in rows),
                runs=rows, analyses=configs)


def main(output=HERE/'results.json'):
    for line in (HERE/'SHA256SUMS').read_text().splitlines():
        ref, path = line.split()
        require(digest(HERE/path) == ref, ('upstream hash changed', path))
    version=cli([CC,'--version']).stdout.splitlines()[0]
    result=dict(commit=COMMIT, compiler=version, binary_sha256=digest(FD),
                replay_sha256=digest(HERE/'replay.c'),cases={})
    with tempfile.TemporaryDirectory(dir=HERE) as td:
        for case in ('a','b'):
            data=experiment(case,Path(td))
            result['cases'][case]=data
            print(case,data['concrete_pairs'],'C/FD pairs,',data['concrete_hits'],'reach_error')
            for x in data['analyses']:
                print(x['domain'],x['k'],x['reported'],'FP',x['false_positive'],'FN',x['false_negative'])
    output.write_text(json.dumps(result,ensure_ascii=False,indent=1)+'\n')


if __name__=='__main__':
    main()
