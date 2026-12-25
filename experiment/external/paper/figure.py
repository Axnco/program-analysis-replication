"""Vector figure regenerated from converged states of the FFmpeg control."""
import csv
from pathlib import Path
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.colors import HexColor
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

HERE = Path(__file__).resolve().parent
RESULT = HERE.parents[1]/'out/control/contexts.csv'
def draw():
    records=list(csv.DictReader(RESULT.open()))
    cells={(r["variant"],int(r["k"])):r for r in records}
    if len(cells)!=len(records) or len(cells)!=30:
        raise ValueError("Incomplete context trace table")
    pdfmetrics.registerFont(TTFont('cn','/System/Library/Fonts/STHeiti Medium.ttc',subfontIndex=1))
    for key, suffix in [('Label',''),('Label-Bold',' Bold'),('Label-Italic',' Italic')]:
        pdfmetrics.registerFont(TTFont(key,'/System/Library/Fonts/Supplemental/Arial'+suffix+'.ttf'))
    c=Canvas(str(HERE/'contexts.pdf'),pagesize=(460,156),invariant=True)
    c.setTitle('FFmpeg / mid_pred')
    def text(x,y,s,size=9,font='cn',color='#193348',center=False):
        c.setFillColor(HexColor(color))
        c.setFont(font,size)
        (c.drawCentredString if center else c.drawString)(x,y,str(s))
    variants=('P','A','D','B','AB','DB')
    for panel,(field,title,desc) in enumerate([
            ('probe_contexts','检查函数的入口上下文数','较深颜色表示仅剩一个上下文'),
            ('fp','关系性质的误报数','每个版本共检查三条关系性质')]):
        start=panel*238
        text(start+1,144,chr(97+panel).upper(),10,'Label-Bold','#007169')
        text(start+16,144,title,10.5)
        text(start+1,129,desc,8,'cn','#4D6373')
        text(start+10,110,'k',9,'Label-Italic',center=True)
        for j,v in enumerate(variants):
            left=start+23+33*j
            text(left+15.5,110,v,8.7,'Label-Bold',center=True)
            for k in range(5):
                y=86-20*k
                if j==0:
                    text(start+10,y+6,k,9,'Label',center=True)
                n=int(cells[v,k][field])
                if panel==0:
                    bg,fg={2:('#DEEAF1','#21435C'),1:('#25536F','#FFFFFF')}[n]
                else:
                    bg,fg={0:('#E1F2ED','#006458'),3:('#AF462C','#FFFFFF')}[n]
                c.setFillColor(HexColor(bg))
                c.rect(left,y,31,18,fill=1,stroke=0)
                text(left+15.5,y+5.5,n,9.8,'Label-Bold',fg,True)
    c.showPage()
    c.save()

if __name__=='__main__':
    draw()
