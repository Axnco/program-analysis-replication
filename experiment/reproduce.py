"""Reproduce the external experiment or all development stages, always offline."""
import argparse
from pathlib import Path
import subprocess
import sys
from analysis_runs import require, run_analysis, run_regression
from build import ROOT, build
from dataset import verify
from diagnostics import run_diagnostics
from interventions import build_diagnostics
from llm_inputs import prepare
from external.svcomp import run as svcomp


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path, help="new directory, existing output is never overwritten")
    parser.add_argument("--scope", choices=("external","development","all"), default="external")
    parser.add_argument("--jobs", type=int, default=4)
    options = parser.parse_args()
    root = options.out.resolve()
    if options.jobs < 1 or root.exists():
        parser.error("Choose a new output path and a positive job count")
    root.mkdir(parents=True)
    binary = build(root/"build", options.jobs)
    build_diagnostics(root/"build", options.jobs)
    if options.scope in ("external","all"):
        svcomp.FD = binary
        svcomp.main(root/"svcomp.json")
        subprocess.run([sys.executable,"-B",str(ROOT/"external/kernels.py"),"--out",str(root/"kernels"),
                        "--binary",str(binary),"--jobs",str(options.jobs)],check=True)
        subprocess.run([sys.executable,"-B",str(ROOT/"external/control.py"),"--root",str(root)],check=True)
    if options.scope in ("development","all"):
        run_regression(binary,root/"regression")
        verify(binary,root/"dataset",options.jobs)
        res = run_analysis(binary,root/"dataset",root/"dev",options.jobs)
        require(res["status"]=="passed", "Review primary development analyses")
        diag = run_diagnostics(root,options.jobs)
        require(diag["status"]=="passed", "Review intervention runs")
        prepare(root/"dataset",root/"diagnostics/singles.jsonl",root/"llm_dev")
    print("Finished:",root)


if __name__=="__main__":
    main()
