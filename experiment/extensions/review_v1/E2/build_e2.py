from pathlib import Path
import hashlib, json, sys
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from build import build, sha
ROOT = Path(__file__).resolve().parent
header = ROOT / 'e2_trace.hpp'
solver = ROOT / 'e2_solver.cpp'
embedded = ROOT / 'e2_solver_embedded.cpp'
embedded.write_text(solver.read_text().replace('#include "e2_trace.hpp"', header.read_text()))
binpath = build(ROOT / 'build', jobs=4, variant='e2', replacements={'interprocedural.cpp': embedded})
meta = json.loads((ROOT / 'build' / 'e2.json').read_text())
meta['e2_sources'] = {'e2_trace.hpp': sha(header), 'e2_solver.cpp': sha(solver),
                      'e2_solver_embedded.cpp': sha(embedded)}
(ROOT / 'build' / 'e2.json').write_text(json.dumps(meta, ensure_ascii=False, indent=2) + '\n')
print(binpath)
