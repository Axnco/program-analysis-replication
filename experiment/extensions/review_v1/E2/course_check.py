import argparse, hashlib, json, sys
from pathlib import Path
EXP=Path(__file__).resolve().parent
LAB=EXP.parents[2]
sys.path.insert(0,str(LAB))
import analysis_runs as ar

def main():
    parser=argparse.ArgumentParser(description='Compare E2 against all frozen course references.')
    parser.add_argument('--out',default='runs/review_v1/E2/final01/course_regression',
                        help='output directory relative to experiment')
    args=parser.parse_args()
    out=(LAB/args.out).resolve()
    if not out.is_relative_to(LAB.resolve()):
        raise SystemExit('--out must stay inside experiment')
    report=ar.run_regression(EXP/'build/e2',out)
    parent=out.parent
    summary_path=parent/'summary.json'
    manifest_path=parent/'manifest.json'
    if out.name=='course_regression' and summary_path.is_file() and manifest_path.is_file():
        summary=json.loads(summary_path.read_text(encoding='utf-8'))
        manifest=json.loads(manifest_path.read_text(encoding='utf-8'))
        summary['course_regression']={'status':report['status'],'cases':report['cases'],
            'runs':report['runs'],'witnesses':report['witnesses'],'mismatches':report['mismatches'],
            'failed':report['failed'],'fn':report['fn'],'reference_comparisons':len(report['configs']),
            'output':'course_regression'}
        summary['files'].update({p.relative_to(parent).as_posix():hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(out.rglob('*')) if p.is_file()})
        summary['baseline_qplus_fn']=summary.get('all_baseline_qplus_fn',0)
        summary['intervention_qplus_fn']=summary.get('all_qplus_fn',0)
        summary_path.write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        manifest['course_regression']={'status':report['status'],'cases':report['cases'],
            'analyses':report['runs'],'witnesses':report['witnesses'],'reference_mismatches':report['mismatches'],
            'failed':report['failed'],'fn':report['fn'],'output':'course_regression'}
        manifest_path.write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False,indent=2))

if __name__=='__main__':
    main()
