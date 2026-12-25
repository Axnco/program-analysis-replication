"""Local archives only. Allowlist the paper and the data needed to audit its results."""
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile,ZipInfo,ZIP_DEFLATED
import json,re
ROOT=Path(__file__).resolve().parents[1]

def write_bundle(name,inputs,base):
    target=ROOT/'output'/name
    records={}
    for path in sorted(set(inputs)):
        assert path.is_file() and not path.is_symlink(),path
        relative=path.relative_to(base).as_posix()
        assert not any(p.startswith('.') for p in Path(relative).parts)
        data=path.read_bytes()
        if path.suffix!='.pdf':
            assert not re.search(rb'/Users/|/home/|https?://[^/]+@|Bearer [^\s]{5,}|(?i:api_key\s*=|base_url\s*=|sk-[a-zA-Z0-9_-]{20,})',data),relative
            data.decode('utf-8')
        records[relative]=data
    records['SHA256SUMS']=''.join(f'{sha256(v).hexdigest()}  {k}\n' for k,v in records.items()).encode()
    with ZipFile(target,'w') as z:
        for path,content in records.items():
            z.writestr(ZipInfo(path),content,compress_type=ZIP_DEFLATED)
    with ZipFile(target) as z:
        assert z.testzip() is None
    print(name,len(records),target.stat().st_size)

if __name__=='__main__':
    root=ROOT/'out'
    assert json.loads((root/'holdout_diagnostics/summary.json').read_text())['status']=='passed'
    assert json.loads((root/'audit/metrics.json').read_text())['ranking']['formal']['requests']==288
    tex=ROOT/'paper/full'
    sources=[p for p in tex.iterdir() if p.suffix in {'.tex','.bib','.pdf','.md'}]
    assert not any(not p.stat().st_size for p in sources)
    write_bundle('paper-latex.zip',sources,tex)
    files=[ROOT/x for x in ('results_audit.py','width_check.py','paper/tables.py','paper/figures.py',
                             'paper/ranking/figure.py','external/paper/figure.py','REPLAY.md')]
    files += [root/x for x in ('dataset/versions.jsonl','dataset/executions.jsonl','dataset/validation.json','lock.json','lock.sha256',
                             'model/holdout.jsonl','model/dev.jsonl','model/holdout.complete','model/accounting.json',
                             'blind_pool/manifest.json','blind_pool/singles.jsonl','blind_pool/prompt.txt',
                             'rank_holdout/random.jsonl','rank_holdout/rankings.jsonl','rank_holdout/features.csv',
                             'rank_dev/features.csv','regression/summary.json','control/contexts.csv',
                             'kernels/grid.csv','kernels/quartets.csv','kernels/sources.json','external_replication.json')]
    for folder in ('dev','holdout','scores_dev','scores_holdout','diagnostics','holdout_diagnostics','audit'):
        files.extend(p for p in (root/folder).iterdir() if p.suffix in {'.csv','.json','.jsonl'} and p.name!='course.jsonl')
    files.extend((root/'blind_pool/requests').glob('*.json'))
    files.extend((root/'dataset/programs').glob('*/*.fdulang'))
    write_bundle('evidence.zip',files,ROOT)
