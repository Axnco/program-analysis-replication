"""Exploratory check of the B1/B4 interval-radius derivation; no ranking changes."""
import argparse,csv,json,hashlib
from collections import Counter
from pathlib import Path

BASE=Path(__file__).resolve().parent
OUT=BASE/'out'
def expect(split):
    source=OUT/('diagnostics' if split=='dev' else 'blind_pool')/'singles.jsonl'
    intervals={}
    for row in map(json.loads,source.read_text().splitlines()):
        if not row['a'] or row['b'] or row['k']!=1:
            continue
        items=[e['vars']['z'] for e in row['events'] if e['function']=='probe' and e['event']=='assign_y']
        intervals[row['seed'],row['a']]=max(hi-lo for lo,hi in items)
    with (OUT/('rank_'+split)/'features.csv').open() as f:
        for x in csv.DictReader(f):
            s,a,b=x['seed'],int(x['a']),int(x['b'])
            if b not in (1,4):
                continue
            width=intervals[s,a]
            center=int(s.split('_')[-1])
            if s.startswith('F7'):
                center+=-2 if 'z_minus_c' in s else 2
            radius=width*(2 if b==4 else 1)
            fires=int(radius>(2 if s.startswith('F8') else 0))
            if fires!=int(x['V']):
                raise ValueError('Disagreement with local feature for '+s)
            yield dict(seed=s,a=a,b=b,width=width,radius=radius,low=center-radius,high=center+radius,alert=fires)

def verify(split,predictions):
    directory=OUT/('diagnostics' if split=='dev' else 'holdout_diagnostics')
    data={(r['seed'],r['a'],r['b']):r for r in map(json.loads,(directory/'combined.jsonl').read_text().splitlines())
          if r['k']==1}
    for x in predictions:
        r=data[x['seed'],x['a'],x['b']]
        rel=[e['relation'] for e in r['events'] if e['event']=='guard']
        if not rel or any(None in pair for pair in rel):
            raise ValueError('Missing guard or unbounded relation')
        lo,hi=min(i for i,j in rel),max(j for i,j in rel)
        yield dict(**x,guard_low=lo,guard_high=hi,observed=r['fp'],same_bounds=int([lo,hi]==[x['low'],x['high']]),
                   same_alert=int(x['alert']==r['fp']))

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('split',choices=('dev','holdout'))
    parser.add_argument('--stage',choices=('predict','compare'),required=True)
    args=parser.parse_args()
    out=OUT/'audit'
    out.mkdir(exist_ok=True)
    path=out/(args.split+'_width.csv')
    preds=list(expect(args.split))
    def render(rows):
        import io
        buf=io.StringIO(newline='')
        w=csv.DictWriter(buf,fieldnames=rows[0].keys(),lineterminator='\n')
        w.writeheader()
        w.writerows(rows)
        return buf.getvalue().encode()
    if args.stage=='predict':
        if args.split=='holdout' and (OUT/'lock.json').exists():
            raise ValueError('Prediction closed')
        with path.open('xb') as f:
            f.write(render(preds))
        print('Exploratory predictions',len(preds),hashlib.sha256(path.read_bytes()).hexdigest())
        return
    if path.read_bytes()!=render(preds):
        raise ValueError('Predictions changed')
    if args.split=='holdout' and not (OUT/'scores_holdout/summary.json').is_file():
        raise ValueError('Wait for scoring')
    data=list(verify(args.split,preds))
    (out/(args.split+'_width_result.csv')).write_bytes(render(data))
    print('Rows',len(data),'matched bounds',sum(r['same_bounds'] for r in data),
          'matched alert',sum(r['same_alert'] for r in data))
    print(Counter((r['seed'][:2],r['b'],r['same_bounds'],r['same_alert']) for r in data))
if __name__=='__main__':
    main()
