"""Integrity checks for the external benchmark, including a negative control."""
from pathlib import Path
import json
import subprocess
import tempfile
import unittest
from external import kernels
from build import sha


class KernelChecks(unittest.TestCase):
    def test_pinned_source(self):
        for repo,rev,path,digest,first,last,symbol,lic in kernels.PINS.values():
            src = kernels.HERE/"upstream"/Path(path).name
            self.assertEqual(sha(src),digest)
            self.assertIn(symbol+"(","\n".join(src.read_text().splitlines()[first-1:last]))

    def test_only_test_program_reads_oracle(self):
        for name in kernels.PINS:
            for variant in kernels.VARIANTS:
                main=kernels.port(name,variant)
                diff=kernels.port(name,variant,True)
                self.assertEqual(main.count("input("),3)
                self.assertNotIn("expected",main)
                self.assertEqual(diff.count("input("),4)
                self.assertEqual(diff.replace(kernels.indent(kernels.PROBE,"    "),"",1),main)
                self.assertEqual(main.count("abort;"),len(kernels.QUERIES))
                self.assertEqual("fn shared(" in main, "A" in variant)
                self.assertEqual("fn predict(" in main, "B" in variant)

    def test_incorrect_port_rejected_on_first_input(self):
        directory=kernels.ROOT/"out"/"kernels"
        grid=directory/"grid"
        if not grid.exists():
            self.skipTest("run external/kernels.py to build the native driver")
        meta=json.loads((directory/"summary.json").read_text())
        self.assertEqual(sha(grid),meta["build"]["grid_sha256"])
        with tempfile.TemporaryDirectory() as temp:
            mutant=Path(temp)/"bad.fdulang"
            for index,name in enumerate(kernels.PINS):
                source=kernels.port(name,"AB",True)
                mutant.write_text(source.replace("let expected = 0;","r = r + 1;\n    let expected = 0;"))
                proc=subprocess.run([grid,str(index),mutant],text=True,capture_output=True,timeout=10)
                self.assertEqual(proc.returncode,1,proc.stderr)
                self.assertIn("Divergence 0 0 0 C=0 FDULang=explicit_abort site=1",proc.stderr)
