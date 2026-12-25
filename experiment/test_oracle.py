"""Independent tests for the concrete checker. No model or static-analysis calls."""
import csv
import itertools
from pathlib import Path
import unittest

from oracle import OracleError, prepare


ROW = {"family": "F1", "layout": "points", "expression": "z_plus_c",
       "c": "2", "w_for_q_pos": "4"}
SOURCE = """
fn main() {
    let s = 0;
    input(s);
    if (s < -4) { halt; }
    if (s > 4) { halt; }
    if (s < 0) { probe(-3); } else { probe(2); }
    halt;
}
fn probe(x) {
    let z = x;
    let h = 2;
    let y = z + h;
    if (y - z != 2) { abort; }
    if (y == 4) { abort; }
    return 0;
}
"""


def positions(src):
    """Fixed two-site test fixture, independent of the generator's site finder."""
    text = src.encode()
    return {"q_neg": {"function": "probe", "offset": text.index(b"abort;")},
            "q_pos": {"function": "probe", "offset": text.rindex(b"abort;")}}


class OracleTest(unittest.TestCase):
    def test_utf8_offsets_and_inputs(self):
        src = "/* 入口保护 */\n" + SOURCE
        execute = prepare(ROW, src, positions(src))
        for s in (-2**31, -5, 5, 2**31-1):
            self.assertEqual(execute(s), {"status": "normal", "logical_id": None,
                                         "checkpoint": None, "inputs_consumed": 1})
        for s in range(-4, 5):
            x = -3 if s < 0 else 2
            self.assertEqual(execute(s)["checkpoint"], {"z": x, "y": x+2})
            self.assertEqual(execute(s)["logical_id"], None if s < 0 else "q_pos")
        for invalid in (-2**31-1, 2**31, True, 2.0):
            with self.assertRaises(OracleError):
                execute(invalid)

    def test_wrong_map_and_witness(self):
        mapping = positions(SOURCE)
        for bad in ({}, {"q_pos": mapping["q_neg"], "q_neg": mapping["q_pos"]},
                    dict(mapping, q_neg=mapping["q_pos"]),
                    dict(mapping, q_pos=dict(mapping["q_pos"], function="main"))):
            with self.assertRaises(OracleError):
                prepare(ROW, SOURCE, bad)
        with self.assertRaisesRegex(OracleError, "witness"):
            prepare(dict(ROW, w_for_q_pos="3"), SOURCE, mapping)

    def test_invalid_structure_even_in_dead_code(self):
        for src in (
            SOURCE.replace("s < -4", "s < -3"),
            SOURCE.replace("s > 4", "s > 4 - 1"),
            SOURCE.replace("y - z != 2", "y - z != 3"),
            SOURCE.replace("y == 4", "y == 5"),
            SOURCE + "fn unused() { let s = 0; input(s); }",
            SOURCE + "fn f() { g(); } fn g() { f(); }",
            SOURCE + "fn f() { while (1 == 0) { halt; } }",
            SOURCE + "fn f() { probe(2,3); }",
            SOURCE + "fn f() { if (1 == 0) { let x = 0; } return x; }",
            SOURCE + "fn f(x) { let x = 1; }",
            SOURCE + "fn f() { return 2147483648; }",
            SOURCE + "fn f() { abort; }",
        ):
            with self.subTest(src=src), self.assertRaises(OracleError):
                prepare(ROW, src, positions(src))

    def test_semantic_counterexamples(self):
        for old, new in (("h = 2", "h = 3"),
                         ("probe(2)", "probe(0)"),
                         ("probe(2)", "halt"),
                         ("probe(2)", "probe(-3); probe(2)"),
                         ("let z = x", "let z = x + 1")):
            src = SOURCE.replace(old, new)
            # Last mutation still satisfies the checked relation, so just testing
            # Q- would not detect this change to the intermediate z and y.
            with self.subTest(mutation=new), self.assertRaises(OracleError):
                prepare(ROW, src, positions(src))(2)

    def test_intermediate_overflow_before_cancellation(self):
        for expression in ("2147483647 + 1 - 1", "-2147483648 - 1 + 1", "--2147483648"):
            src = SOURCE.replace("let z", f"let ignored = {expression}; let z")
            with self.subTest(expr=expression), self.assertRaisesRegex(OracleError, "32-bit"):
                prepare(ROW, src, positions(src))(1)
        src = SOURCE.replace("let z", "let edge = -2147483648; let z")
        self.assertEqual(prepare(ROW, src, positions(src))(1)["logical_id"], "q_pos")

    def test_full_crossing_concrete_only(self):
        from generator import render, site_map
        path = Path(__file__).resolve().parents[1] / "实验方案" / "seed_plan.csv"
        with path.open(encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), 96)
        for row, a, b in itertools.product(rows, range(4), range(5)):
            src = render(row, a, b)
            execute = prepare(row, src, site_map(src))
            for s in (*range(-4, 5), -2**31, -5, 5, 2**31-1):
                result = execute(s)
                if s == 2:
                    self.assertEqual(result["logical_id"], "q_pos")
                if -4 <= s <= 4:
                    self.assertEqual("t" in result["checkpoint"], row["family"] == "F7")


if __name__ == "__main__":
    unittest.main()
