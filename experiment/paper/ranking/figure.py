"""Recreate the development-budget vector chart and table from scores.csv."""
from pathlib import Path
import csv
import json
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.colors import HexColor
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

HERE=Path(__file__).resolve().parent
SOURCE=HERE.parents[1]/"out/scores_dev"
COLORS={"random":"#52677C","diversity":"#AC5329","history":"#24527C","mechanism":"#00766D"}
NAMES={"random":"随机抽样","diversity":"结构多样性","history":"历史频率","mechanism":"机制规则"}


def draw():
    records={(r["method"],int(r["budget"])):r for r in csv.DictReader((SOURCE/"macro.csv").open())}
    ceiling=json.loads((SOURCE/"summary.json").read_text())["ceiling_macro"]
    pdfmetrics.registerFont(TTFont("ZH","/System/Library/Fonts/STHeiti Medium.ttc",subfontIndex=1))
    pdfmetrics.registerFont(TTFont("Num","/System/Library/Fonts/Supplemental/Arial.ttf"))
    p=Canvas(str(HERE/"budget.pdf"),pagesize=(460,147),invariant=True)
    p.setTitle("Development set / mean hits per seed")
    def label(x,y,t,size=9,c="#18374D",face="ZH",center=False):
        p.setFillColor(HexColor(c))
        p.setFont(face,size)
        (p.drawCentredString if center else p.drawString)(x,y,str(t))
    label(0,136,"每个种子的平均命中数",10)
    label(260,136,"按家族等权平均",8,"#496174")
    label(358,136,"虚线表示可达上限",8,"#496174")
    for i in range(5):
        y=27+22*i
        label(10,y-2.6,f"{i/4:.2f}",7.8,"#496174","Num",True)
        p.setStrokeColor(HexColor("#D1DDE1"))
        p.setLineWidth(.45)
        p.line(26,y,451,y)
    for j,b in enumerate([1,2,4]):
        x=41+j*145
        label(x+53,5,"预算 "+str(b)+" 次",9,center=True)
        y=27+88*ceiling[str(b)]
        p.setStrokeColor(HexColor("#273C53"))
        p.setLineWidth(.7)
        p.setDash(2,2)
        p.line(x-6,y,x+111,y)
        p.setDash()
        for i,key in enumerate(COLORS):
            h=88*float(records[key,b]["hits"])
            left=x+27*i
            p.setFillColor(HexColor(COLORS[key]))
            p.rect(left,27,23,h,stroke=0,fill=1)
            p.setFillColor(HexColor("#FFFFFF"))
            p.rect(left+1,30+h,21,7,stroke=0,fill=1)
            label(left+11.5,31+h,format(h/88,".3f"),7.5,COLORS[key],"Num",True)
            label(left+11.5,16,("随机","多样","历史","机制")[i],7.8,COLORS[key],center=True)
    p.showPage()
    p.save()
    with (HERE/"rows.tex").open("w") as f:
        print(r"\def\budgetrows{",file=f)
        for key,name in NAMES.items():
            row=records[key,2]
            values=[name]+[f"{float(row[col]):.3f}" for col in ("hits","distinct_b","found","first")]
            print(" & ".join(values)+chr(92)*2,file=f)

        print("}",file=f)

if __name__=="__main__":
    draw()
