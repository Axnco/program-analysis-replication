"""Produce two column-width vector figures from the archived analyzer logs."""
from pathlib import Path
import json,csv
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.colors import HexColor
from reportlab.pdfbase.pdfmetrics import registerFont
from reportlab.pdfbase.ttfonts import TTFont
here=Path(__file__).resolve().parent
out=here.parent/'out'
fonts=Path('/System/Library/Fonts')
for font,suffix in [('b',' Bold'),('r','')]:
    registerFont(TTFont(font,str(fonts/f'Supplemental/Arial{suffix}.ttf')))
ink='#16354A'
muted='#455F70'
teal='#005E55'
rust='#9B3519'
def start(name,h):
    global p
    p=Canvas(str(here/'ieee'/(name+'.pdf')),pagesize=(252,h),invariant=True)
    p.setTitle(name)
def box(x,y,w,h,c):
    p.setFillColor(HexColor(c))
    p.rect(x,y,w,h,fill=1,stroke=0)
def txt(x,y,t,face='r',size=8,c=ink,side='C'):
    p.setFont(face,size)
    p.setFillColor(HexColor(c))
    fn={'L':p.drawString,'R':p.drawRightString,'C':p.drawCentredString}[side]
    fn(x,y,str(t))
def example():
    start('example',116)
    groups={}
    for file in ['singles','combined']:
        for r in map(json.loads,(out/'diagnostics'/(file+'.jsonl')).read_text().splitlines()):
            if r['seed']=='F1_points_z_plus_c_2' and r['k']==1 and r['a']<2 and r['b']<2:
                groups[r['a'],r['b']]=[x for x in r['events'] if x['event']=='guard']
    txt(88,107,'y = z + 2','b',8.5)
    txt(198,107,'h = 2,  y = z + h','b',8.5)
    for a in (0,1):
        y=53-52*a
        txt(16,y+28,'Direct' if a==0 else 'Shared','b',8)
        txt(16,y+14,'2 keys' if a==0 else '1 key',size=8,c=muted)
        for b in (0,1):
            gs=groups[a,b]
            x=34+110*b
            lo,hi=gs[0]['relation']
            alert=any(not g['true_bottom'] for g in gs)
            assert len(gs)==2-a and alert==bool(a*b)
            color=rust if alert else teal
            box(x,y,108,49,'#FCEAE2' if alert else '#ECF5F4')
            box(x,y+47.5,108,1.5,color)
            txt(x+6,y+34,['P','B1','A1','A1 + B1'][2*a+b],'b',8.5,color,'L')
            txt(x+102,y+34,'False positive' if alert else 'Proved',c=color,side='R')
            vals=sorted(g['vars']['z'] for g in gs)
            ranges=' ;  '.join('[%d, %d]'%tuple(v) for v in vals).replace('-','−')
            txt(x+54,y+20,'z :  '+ranges,'r',8.5,muted)
            txt(x+54,y+6,('y − z :  [%d, %d]'%(lo,hi)).replace('-','−'),'b',8.6,color)
    p.save()
def external():
    variants = ('P', 'A', 'D', 'B', 'AB', 'DB')
    control = out / 'control'
    with (control / 'contexts.csv').open(newline='') as f:
        rows = list(csv.DictReader(f))
    data = {(r['variant'], int(r['k'])): (int(r['probe_contexts']), int(r['fp']))
            for r in rows}
    traces = [json.loads(line) for line in (control / 'traces.jsonl').read_text().splitlines()]
    keys = {(v, k) for v in variants for k in range(5)}
    if (set(data) != keys or len(rows) != len(keys) or len(traces) != len(keys)
            or {(r['variant'], r['k']) for r in traces} != keys):
        raise ValueError('Incomplete or duplicated FFmpeg controls')
    for r in traces:
        key = r['variant'], r['k']
        entries = [e['calls'] for e in r['events']
                   if e['function'] == 'probe' and e['event'] == 'entry']
        alerts = set(r['base']['reported'])
        # A6 is the reachable monitor. Only A3--A5 test the relations.
        if (alerts != set(r['trace']['reported']) or 'A6' not in alerts
                or alerts - {'A3', 'A4', 'A5', 'A6'}
                or data[key] != (len(entries), len(alerts - {'A6'}))):
            raise ValueError(f'FFmpeg trace disagrees with the plotted counts at {key}')
    if any(data[v, 0] != (1, 3) for v in variants):
        raise ValueError('The k=0 counts no longer match the caption')
    print('FFmpeg trace checks:', len(traces), 'k=0 (contexts, FPs):',
          {v: data[v, 0] for v in variants})

    start('contexts', 102)
    # Share the explicit k labels so a bare 0 cannot be mistaken for the P cell.
    for k in range(5):
        y = 65 - 16*k
        box(0, y, 22, 15, '#F2F5F7')
        txt(11, y+4.7, f'k = {k}', 'r', 7.7, muted)
    palettes = ({1: '#2B5770', 2: '#DFEAF1'}, {0: '#E3F2ED', 3: rust})
    for idx, name in enumerate(('Entry contexts', 'False positives')):
        x = 26 + idx*117
        txt(x+54, 94, name, 'b', 8.5)
        for j, v in enumerate(variants):
            u = x + j*18.25
            txt(u+8.625, 82.8, v, 'b', 7.8)
            for k in range(5):
                y = 65 - 16*k
                n = data[v, k][idx]
                box(u, y, 17.25, 15, palettes[idx][n])
                txt(u+8.625, y+4.7, n, 'b', 8, '#FFFFFF' if n in (1, 3) else ink)
    p.save()
if __name__=='__main__':
    example()
    external()
