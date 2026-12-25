"""Rebuild numeric TeX tables from the sealed study's CSVs. Standard library."""
import csv,json
from pathlib import Path
from collections import Counter
from statistics import median
HERE=Path(__file__).resolve().parent
OUT=HERE.parent/'out'
DEST=HERE/'full'

def read(name):
    return json.loads((OUT/name).read_text())

def rows(name,**matches):
    with (OUT/name).open() as f:
        return [r for r in csv.DictReader(f) if all(r[k]==str(v) for k,v in matches.items())]

def primary(name):
    return rows(name,domain="octagon",k=1)

def tab(key,caption,fmt,head,data):
    output=[r'\tabcap{tab:'+key+'}{'+caption+'}',
            r'{\small\renewcommand{\arraystretch}{1.15}\noindent',
            r'\begin{tabular*}{\linewidth}{@{\extracolsep{\fill}}'+fmt+'@{}}',
            r'\toprule',head+r'\\ \midrule']
    for r in data:
        if isinstance(r,str):
            output.append(r)
        else:
            assert len(r)==len(fmt)
            output.append(' & '.join(map(str,r))+r'\\')
    return '\n'.join(output+[r'\bottomrule',r'\end{tabular*}\par}',r'\smallskip'])+'\n'

def save(name,content):
    (DEST/(name+'.tex')).write_text(content)
def f(x):
    return f'{float(x):.3f}' if x not in (None,'') else '--'
def pct(x):
    return f'{100*float(x):.2f}'+r'\%' if x not in (None,'') else '--'
def static():
    data=[]
    for split,name in [('dev','开发'),('holdout','留出')]:
        single={(int(r['a']),int(r['b'])):r for r in primary(split+'/rq1.csv')}
        data.append([name]+[single[p]['n01'] for p in [(1,0),(2,0),(3,0),(0,1),(0,2),(0,3),(0,4)]])
    save('singles',tab('singles','单项新增误报的种子数（RQ1）。分母各为 48，主配置为八边形域 $k=1$。','lrrrrrrr',
                       '集合 & A1 & A2 & A3 & B1 & B2 & B3 & B4',data)+r'\input{singlecomment}')
    data=[]
    for domain,dom in [('interval','区间'),('octagon','八边形')]:
        dev=rows('dev/rq2_configs.csv',domain=domain)
        test=rows('holdout/rq2_configs.csv',domain=domain)
        for a,b in [(dev,'开发'),(test,'留出')]:
            data.append([b+' / '+dom]+[r['n0001']+'/'+r['eligible'] if int(r['eligible']) else '--' for r in sorted(a,key=lambda r:int(r["k"]))])
    save('depthresults',tab('depth','各配置的组合独有误报数与合格数。各列重新筛选，不能视为固定队列。','lrrrrr',
        '集合与抽象域 & $k=0$ & $k=1$ & $k=2$ & $k=3$ & $k=4$',data)+r'\input{depthcomment}')

METHODS={'random':'随机抽样','diversity':'结构多样性','history':'历史频率','mechanism':'机制规则',
         'code':'Code','state':'State'}
def ranks():
    scores={(r['method'],int(r['budget'])):r for r in rows('scores_holdout/macro.csv')}
    data=[]
    for m,name in METHODS.items():
        r=scores[m,2]
        data.append([name]+[f(scores[m,b]['hits']) for b in [1,2,4]]+
                    [f(r[x]) for x in ['distinct_b','found','first','timed_hits']])
    save('ranktable',tab('ranks','留出集家族宏平均。去重、覆盖率与限时命中均取预算 2，首命中按完整排序仅对有命中的轮次计算。',
         'lrrrrrrr','方法 & Hits@1 & Hits@2 & Hits@4 & 去重 & 覆盖率 & 首命中 & 限时命中',data))
    data=[]
    fam={(r['family'],r['method']):r for r in rows('scores_holdout/families.csv',budget=2)}
    for r in primary('holdout/rq2_families.csv'):
        g=r['family']
        blocks=rows('scores_holdout/blocks.csv',family=g)
        data.append([g,len(blocks),sum(int(x['h'])>0 for x in blocks),r['n0001']+'/'+r['eligible'],pct(r['rate'])]+
                    [f(fam[g,m]['hits']) for m in ['history','mechanism','code','state']])
    save('families',tab('family','主配置的留出家族。阳性种子至少含一个组合独有误报。最后四列为 Hits@2。','lrrrrrrrr',
          '家族 & 种子 & 阳性种子 & 命中/合格 & 条件率 & 历史 & 机制 & Code & State',data))
    loo={(r['omitted'],r['method']):r for r in rows('scores_holdout/leave_one_out.csv',budget=2)}
    data=[]
    for r in primary('holdout/leave_one_out.csv'):
        g=r['omitted']
        s=[float(loo[g,m]['hits']) for m in METHODS]
        data.append([g,pct(r['macro_rate'])]+[f(v) for v in s]+[f(s[5]-s[3]),f(s[5]-s[4])])
    save('omitted',tab('omitted','每次排除一个留出家族，重算条件率宏平均和 Hits@2。$S$、$M$、$C$ 分别指 State、机制与 Code。','lrrrrrrrrr',
         '排除 & 条件率 & 随机 & 多样性 & 历史 & 机制 & Code & State & $S-M$ & $S-C$',data))
    audit=read('audit/metrics.json')['ranking']
    data=[]
    for arm in ('code','state'):
        status=audit['status'][arm]
        stats=audit['usage'][arm]
        data.append([METHODS[arm],str(status.get('valid',0))+'/144',stats['input'],stats['visible'],stats['reasoning']]+
                    [f(scores.get((arm+tail,2),{}).get('hits')) for tail in ('','_valid','_fallback','_combined_cap')])
    joint=[]
    for g,vals in audit['families'].items():
        joint.append([g,vals['distinct_seeds'],vals['valid_pairs'],vals['positive_pairs']]+
                     [vals['hits'][m] for m in ['mechanism','code','state']]+
                     [' / '.join(map(str,vals['win_tie_loss']['code']))])
    save('matched',tab('matched','两组均成功的探索性子集。各列按轮次累计，最后一列以 State 对 Code 为准。','lrrrrrrr',
         '家族 & 种子 & 有效对 & 含阳性对 & 机制命中 & Code 命中 & State 命中 & 胜 / 平 / 负',joint))
    save('usage',tab('usage','正式请求用量与 Hits@2。总量限额列将推理计入 256 个输出 token 的上限。','lrrrrrrrr',
            '组别 & 有效 & 输入 & 可见输出 & 推理 & 主分析 & 仅有效 & 回退 & 总量限额',data))

if __name__=='__main__':
    DEST.mkdir(exist_ok=True)
    static()
    ranks()
