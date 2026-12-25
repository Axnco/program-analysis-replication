"""Create isolated analyzer builds from the checked-in course sources."""
from pathlib import Path

from build import build, CODE, ROOT, sha, write_json


def replace_once(source, old, new):
    if source.count(old) != 1:
        raise ValueError("Course source changed. Review the intervention anchor: " + old)
    return source.replace(old,new)


def build_diagnostics(out, jobs=4):
    out=Path(out).resolve()
    out.mkdir(parents=True,exist_ok=True)
    # Embed the diagnostic header, so the build cache key covers the instrumentation.
    header=(ROOT/'trace.hpp').read_text().replace('#pragma once','')
    source=(CODE/'src/interprocedural.cpp').read_text()
    solver=replace_once(source, 'namespace fdulang {',header+'\nnamespace fdulang {')
    anchor='            process_node(job);\n        }\n        return result_;'
    solver=replace_once(solver,anchor,'''            process_node(job);
        }
        if (result_.status == AnalysisStatus::Success)
            experiment::trace(program_, contexts_);
        return result_;''')
    log=out/'solver_trace.cpp'
    log.write_text(solver)
    bind='            output.assign_return(node.target, *callee->returns);'
    affine=out/'solver_affine.cpp'
    affine.write_text(replace_once(solver,bind,'''            if (!experiment::bind_affine(cfg, node, output))
                output.assign_return(node.target, *callee->returns);'''))
    octagon=(CODE/'src/labs/lab2_octagon.cpp').read_text()
    needle='        const auto rhs = read(right);\n        if (!subtract)'
    singleton=out/'octagon_singleton.cpp'
    singleton.write_text(replace_once(octagon,needle,'''        const auto rhs = read(right);
        if (!left.is_constant && !right.is_constant) {
            if (rhs.singleton()) {
                affine_image(target, left.variable, 1, subtract ? -rhs.lower : rhs.lower);
                return;
            }
            if (lhs.singleton()) {
                affine_image(target, right.variable, subtract ? -1 : 1, lhs.lower);
                return;
            }
        }
        if (!subtract)'''))
    for variant, replacements in [
        ('trace',{'interprocedural.cpp':log}),
        ('singleton',{'interprocedural.cpp':log,'labs/lab2_octagon.cpp':singleton}),
        ('helper_affine',{'interprocedural.cpp':affine})]:
        build(out,jobs,variant,replacements)


if __name__=='__main__':
    build_diagnostics(ROOT/'out/build')
