"""Source-level tests for the R1 case renderer.

These tests run only the FDULang front end and interpreter.  They never invoke
the static-analysis command.
"""

from __future__ import annotations

import importlib.util
import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path


HERE = Path(__file__).resolve().parent
FDULANG = HERE.parents[2] / "out" / "build" / "fdulang"


def load_cases():
    spec = importlib.util.spec_from_file_location("r1_cases", HERE / "cases.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


cases = load_cases()


class CaseShapeTests(unittest.TestCase):
    def test_declared_cases_and_properties(self):
        self.assertEqual([case["name"] for case in cases.CASES], ["curl", "lua", "uv", "stb"])
        expected_ranges = {
            "curl": [(0, 96), (97, 122), (123, 127)],
            "lua": [(48, 57), (65, 70), (97, 102)],
            "uv": [(-4095, 0), (1, 4095)],
            "stb": [(-255, -1), (0, 255), (256, 510)],
        }
        expected_witness = {"curl": 97, "lua": 65, "uv": 1, "stb": 255}
        for case in cases.CASES:
            self.assertEqual(case["ranges"], expected_ranges[case["name"]])
            self.assertEqual(case["witness"], expected_witness[case["name"]])
            self.assertEqual([p["id"] for p in case["properties"]], ["p1", "p2", "p3"])
            for prop in case["properties"]:
                self.assertTrue(prop["formula"].isascii())
                self.assertEqual(prop["witness"], case["witness"])

    def test_render_matrix_and_layout(self):
        for case in cases.CASES:
            for prop in case["properties"]:
                for panel in cases.PANELS:
                    for variant in cases.VARIANTS:
                        source = cases.render(case, prop, panel, variant)
                        self.assertTrue(source.startswith("fn main() {\n"))
                        self.assertLess(source.index("fn main()"), source.index("fn ", 3))
                        main_start = source.index("fn main()")
                        main_end = source.index("\n}\n\nfn ", main_start) + 2
                        main = source[main_start:main_end]
                        self.assertEqual(main.count("abort;"), 1)
                        calls = re.findall(r"^\s+(?:shared|probe(?:_[0-9]+)?)\(x\);$", main, re.MULTILINE)
                        self.assertEqual(len(calls), len(case["ranges"]))
                        self.assertIn(f"if (x == {case['witness']}) {{ abort; }}", main)
                        if panel == "wrapper":
                            self.assertEqual("fn shared(" in source, "A" in variant)
                        else:
                            self.assertNotIn("fn shared(", source)
                            if "A" in variant:
                                self.assertNotIn("fn probe_0(", source)
                            else:
                                for index in range(len(case["ranges"])):
                                    self.assertIn(f"fn probe_{index}(", source)
                        self.assertEqual("fn kernel(" in source, "B" in variant)

    def test_dedup_equivalences_are_byte_identical(self):
        for case in cases.CASES:
            for prop in case["properties"]:
                self.assertEqual(
                    cases.render(case, prop, "dedup", "A"),
                    cases.render(case, prop, "wrapper", "P"),
                )
                self.assertEqual(
                    cases.render(case, prop, "dedup", "AB"),
                    cases.render(case, prop, "wrapper", "B"),
                )

    def test_abort_counts_and_check_oracle(self):
        for case in cases.CASES:
            for prop in case["properties"]:
                for panel in cases.PANELS:
                    for variant in cases.VARIANTS:
                        plain = cases.render(case, prop, panel, variant)
                        checked = cases.render(case, prop, panel, variant, check=True)
                        probes = len(case["ranges"]) if panel == "dedup" and "A" not in variant else 1
                        self.assertEqual(plain.count("abort;"), 1 + probes)
                        self.assertEqual(checked.count("abort;"), 1 + 2 * probes)
                        self.assertIn("let expected = 0;", checked)
                        self.assertIn("input(expected);", checked)
                        self.assertNotIn("let expected = 0;", plain)


class FrontendAndRunTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not FDULANG.exists():
            raise unittest.SkipTest(f"missing {FDULANG}")

    def _check(self, source, path):
        path.write_text(source, encoding="utf-8")
        result = subprocess.run(
            [str(FDULANG), "check", str(path)],
            text=True,
            capture_output=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def _run(self, source, path, value):
        path.write_text(source, encoding="utf-8")
        result = subprocess.run(
            [str(FDULANG), "run", str(path), "--json"],
            input=f"{value}\n",
            text=True,
            capture_output=True,
        )
        result.json = json.loads(result.stdout)
        return result

    def test_all_programs_pass_frontend_check(self):
        checked = 0
        with tempfile.TemporaryDirectory() as directory:
            directory = Path(directory)
            for case in cases.CASES:
                for prop in case["properties"]:
                    for panel in cases.PANELS:
                        for variant in cases.VARIANTS:
                            for oracle in (False, True):
                                path = directory / (
                                    f"{case['name']}_{prop['id']}_{panel}_{variant}_{int(oracle)}.fdulang"
                                )
                                self._check(cases.render(case, prop, panel, variant, oracle), path)
                                checked += 1
        self.assertEqual(checked, 192)

    def test_segment_boundaries_and_lua_gaps_dispatch(self):
        with tempfile.TemporaryDirectory() as directory:
            directory = Path(directory)
            for case in cases.CASES:
                prop = case["properties"][0]
                source = cases.render(case, prop, "wrapper", "P")
                path = directory / f"{case['name']}.fdulang"
                boundaries = sorted({value for pair in case["ranges"] for value in pair})
                for value in boundaries:
                    result = self._run(source, path, value)
                    expected = 1 if value == case["witness"] else 0
                    self.assertEqual(result.returncode, expected, (case["name"], value, result.stderr))
                    if value == case["witness"]:
                        self.assertEqual(result.json["status"], "abort")
                        self.assertEqual(result.json["code"], "explicit_abort")
                        self.assertEqual(result.json["abort_id"], "A1")
                    else:
                        self.assertEqual(result.json["status"], "normal")
                        self.assertEqual(result.json["code"], "main_return")

            lua = next(case for case in cases.CASES if case["name"] == "lua")
            source = cases.render(lua, lua["properties"][0], "wrapper", "P")
            path = directory / "lua-gaps.fdulang"
            for value in (58, 64, 71, 96):
                result = self._run(source, path, value)
                self.assertEqual(result.returncode, 0, (value, result.stderr))
                self.assertEqual(result.json["status"], "normal")
                self.assertEqual(result.json["code"], "halt")


if __name__ == "__main__":
    unittest.main()
