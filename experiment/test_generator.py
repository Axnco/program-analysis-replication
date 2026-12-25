"""Structural tests only. Never query the static analyzer or label held-out pairs."""
import csv
from itertools import product
from pathlib import Path
import re
import unittest

import generator as g


class GeneratorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = Path(__file__).resolve().parents[1] / "实验方案" / "seed_plan.csv"
        with path.open(encoding="utf-8", newline="") as src:
            cls.rows = list(csv.DictReader(src))
        cls.example = next(r for r in cls.rows if r["planned_id"] == "F1_points_z_plus_c_2")

    def test_all_versions(self):
        seen = set()
        for row, a, b in product(self.rows, range(4), range(5)):
            source = g.render(row, a, b)
            self.assertEqual(source, g.render(row, a, b, "BA"))
            g.check_structure(row, a, b, source)
            self.assertNotIn(source, seen)
            seen.add(source)
            self.assertNotRegex(source, r"//|/\*|q_(pos|neg)")
            sites = g.site_map(source)
            expected_owner = "check" if row["family"] == "F5" else "probe"
            for record in sites.values():
                self.assertEqual(record["function"], expected_owner)
                self.assertTrue(source.encode()[record["offset"]:].startswith(b"abort;"))
            self.assertLess(sites["q_neg"]["offset"], sites["q_pos"]["offset"])
        self.assertEqual(len(seen), 1920)

    def test_call_shapes_and_isolation(self):
        for a, (left, right) in enumerate([("probe", "probe"), ("wrap1", "wrap1"),
                                           ("wrap2", "wrap2"), ("wrap1", "wrap2")]):
            main = g.render(self.example, a, 0).split("\n\n")[0]
            self.assertIn(f"if (s < 0) {{ {left}(-3); }} else {{ {right}(2); }}", main)
            for b in range(5):
                source = g.render(self.example, a, b)
                self.assertEqual(main, source.split("\n\n")[0])
                self.assertEqual(source.split("fn probe")[1], g.render(self.example, 0, b).split("fn probe")[1])
                self.assertEqual(source.count("fn wrap"), (0, 1, 2, 2)[a])
                self.assertEqual(source.count("return probe(v);"), (0, 1, 1, 2)[a])

    def test_assignment_scope(self):
        guards = ("if (y - z != 2) { abort; }", "if (y == 4) { abort; }")
        for b, fragments in enumerate([
            ["let y = z + 2;"],
            ["let h = 2;", "let y = z + h;"],
            ["let u = z;", "let y = u + 2;"],
            ["let y = calc(z);", "return v + 2;"],
            ["let h = z + z;", "let u = h - z;", "let y = u + 2;"]
        ]):
            program = g.render(self.example, 0, b)
            for text in (*guards, *fragments):
                self.assertEqual(program.count(text), 1)

    def test_reordered_sites_with_comments(self):
        text = g.render(self.example, 2, 3)
        guards = re.findall(r"^ *if .*abort;.*$", text, flags=re.M)
        swapped = text.replace("\n".join(guards), "\n".join(reversed(guards)))
        swapped = "/* 含有中文的注释 fn check() { abort; } */\n// abort;\n" + swapped
        mapping = g.site_map(swapped)
        self.assertEqual(mapping["q_pos"]["offset"], swapped.encode().index(b"abort;", swapped.encode().index(b"fn main")))
        self.assertEqual(mapping["q_neg"]["offset"], swapped.encode().rindex(b"abort;"))
        with self.assertRaises(ValueError):
            g.site_map(swapped + "abort;\n")
        with self.assertRaises(ValueError):
            g.site_map(text.replace(guards[1], guards[0]))

    def test_invalid_coordinates(self):
        for a, b, order in [(0, 0, "AA"), (4, 0, "AB"), (0, -1, "BA"), (True, 1, "BA")]:
            with self.assertRaises(ValueError):
                g.render(self.example, a, b, order)
        for col, value in [("c", "2000000000"), ("w_for_q_pos", "42"),
                           ("family", "X"), ("layout", "empty"), ("expression", "y = 0")]:
            with self.assertRaises(ValueError):
                g.render({**self.example, col: value}, 1, 1)

    def test_reject_unregistered_edits(self):
        source = g.render(self.example, 2, 1)
        for before, after in [
            ("let h = 2;", "let h = 3;"),
            ("wrap2(2);", "wrap2(0);"),
            ("if (s > 4) { halt; }", ""),
            ("return probe(v);", "return wrap2(v);"),
            ("input(s);", "input(s); input(s);"),
            ("!= 2", "== 2"),
        ]:
            broken = source.replace(before, after)
            self.assertNotEqual(broken, source)
            with self.assertRaises(ValueError):
                g.check_structure(self.example, 2, 1, broken)


if __name__ == "__main__":
    unittest.main()
