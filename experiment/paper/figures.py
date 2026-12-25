"""Vector figures for the paper. Only reads completed experiment artifacts."""
from pathlib import Path
import json,csv
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.colors import HexColor
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

HERE=Path(__file__).resolve().parent
OUT=HERE.parent/'out'
for name,style in [('N',''),('B',' Bold')]:
    pdfmetrics.registerFont(TTFont(name,'/System/Library/Fonts/Supplemental/Arial'+style+'.ttf'))

ink='#17374C'
dim='#486075'
teal='#00695F'
rust='#A73A17'
rule='#B6CDD1'
def page(name,h):
    global p
    p=Canvas(str(HERE/'full'/(name+'.pdf')),pagesize=(460,h),invariant=True)
    p.setTitle(name)
def text(x,y,s,font='N',size=9,color=ink,center=True):
    p.setFont(font,size)
    p.setFillColor(HexColor(color))
    (p.drawCentredString if center else p.drawString)(x,y,str(s))
def rect(x,y,w,h,color):
    p.setFillColor(HexColor(color))
    p.rect(x,y,w,h,stroke=0,fill=1)
def line(x,y,X,Y,color=rule,w=.6):
    p.setStrokeColor(HexColor(color));p.setLineWidth(w);p.line(x,y,X,Y)

def example():
    data={}
    for src in ('singles','combined'):
        for r in map(json.loads,(OUT/'diagnostics'/(src+'.jsonl')).read_text().splitlines()):
            if r['seed']=='F1_points_z_plus_c_2' and r['k']==1 and max(r['a'],r['b'])<=1:
                data[r['a'],r['b']]=[e for e in r['events'] if e['event']=='guard']
    page('witness',156)
    text(48,140,'Call structure',size=9,color=dim)
    text(188,140,'y = z + 2','B',11)
    text(370,140,'h = 2,   y = z + h','B',11)
    for a in range(2):
        y=70-a*68
        line(0,y+61,460,y+61)
        text(46,y+44,['Direct calls','Shared wrapper'][a])
        text(46,y+8,['Two contexts','One context'][a],size=8,color=dim)
        for dy in (0,13):
            line(24,y+21+dy,46,y+21+(6.5 if a else dy),dim,1.1)
            line(46,y+21+(6.5 if a else dy),69,y+21+(6.5 if a else dy),dim,1.1)
            for x,yy in [(24,dy),(69,6.5 if a else dy)]:
                p.setFillColor(HexColor(teal if x==69 else ink));p.circle(x,y+21+yy,2.6,stroke=0,fill=1)
        if a: rect(43,y+24.5,6,6,dim)
        for b in range(2):
            x=99+182*b
            g=data[a,b]
            assert len(g)==2-a
            alert=not all(e['true_bottom'] for e in g)
            assert alert==bool(a*b)
            rel=g[0]['relation']
            assert all(e['relation']==rel for e in g)
            col=rust if alert else teal
            rect(x,y+1,178,55,'#FCECE2' if alert else '#EAF5F2')
            text(x+10,y+39,['P','B1','A1','A1 + B1'][a*2+b],'B',10,col,False)
            text(x+141,y+39,'False positive' if alert else 'Proved',size=9,color=col)
            text(x+89,y+24,'z :   [−3, −3]    [2, 2]' if not a else 'z :   [−3, 2]', 'N',9,dim)
            text(x+89,y+8,'y − z :   ['+str(rel[0]).replace('-','−')+', '+str(rel[1])+']','B',10,col)
    p.save()

if __name__=='__main__':
    (HERE/'full').mkdir(exist_ok=True)
    example()

def matrix():
    from collections import Counter,defaultdict
    pairs=defaultdict(Counter)
    for split in ['dev','holdout']:
        with (OUT/split/'quartets.csv').open() as f:
            for r in csv.DictReader(f):
                if r['domain']=='octagon' and r['k']=='1':
                    pairs[r['family'],int(r['a']),int(r['b'])][r['pattern']]+=1
    page('pairs',175)
    text(0,163,'Split',size=8,color=dim,center=False)
    text(38,163,'F',size=8,color=dim)
    for i,title in enumerate(['A1   one shared layer','A2   two shared layers','A3   separate layers']):
        x=48+i*139
        text(x+65,163,title,'B',size=9,color=ink)
        line(x,159,x+132,159,teal)
        for j in range(4):
            text(x+16.5+33*j,148,'B'+str(j+1),'B',8.4,dim)
    for i in range(8):
        fam=f'F{i+1}'
        y=130-i*16-3*(i>=4)
        if i==4: line(0,y+16.5,459,y+16.5)
        text(38,y+4.5,fam,'B',8.8)
        if i in (0,4): text(0,y+4.5,'Dev.' if i==0 else 'Held-out',size=7.6,color=dim,center=False)
        for a in range(3):
            for b in range(4):
                c=pairs[fam,a+1,b+1]
                assert sum(c.values())==12
                h=c['0001']
                total=h+c['0000']
                x=48+139*a+33*b
                rect(x,y,32,14,('#00695F' if h==total else '#B8E3DA') if h else ('#EDF2F5' if total else '#F6F7F8'))
                text(x+16,y+4.2,f'{h}/{total}' if total else '–','B' if h else 'N',8.2,
                     '#FFFFFF' if total==h and h else (teal if h else dim))
    text(0,2,'Composition-only false positives / eligible quadruples',size=8,color=dim,center=False)
    text(460-63,2,'Dash = no eligible quadruples',size=8,color=dim)
    p.save()

if __name__=='__main__' and (OUT/'scores_holdout/summary.json').exists():
    matrix()
