"""Run as a script in fdulang-paper. All tests are read-only."""
import unittest
from unittest.mock import patch

import generator
import oracle
from predict import batch, intervals, predict, read_table, select, SEEDS, unseal
from report import aggregate, index, quartet, trace_fields


class E1Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.seeds = select()
        cls.row = cls.seeds["F8_points_z_plus_c_5"]
        cls.traces = intervals(cls.seeds)

    def test_strict_boundary(self):
        rows = list(predict(self.seeds, self.traces))
        self.assertEqual(len(index(rows)), 288)
        for b, d in ((1, 3), (4, 6)):
            for offset, alert in ((-1, 1), (0, 0), (1, 0)):
                cases = [r for r in rows if r["b"] == b and r["a"] != 3 and r["delta"] == d + offset]
                self.assertEqual(len(cases), 12)
                for r in cases:
                    self.assertEqual(r["alert"], alert)
                    self.assertEqual(r["high"] + offset, r["threshold"])
        self.assertTrue(all(r["width"] == r["alert"] == 0 for r in rows if r["a"] == 3))

    def test_two_digit_offset_and_witness(self):
        s = generator.render(self.row, 1, 4, delta=4)
        t = generator.render(self.row, 1, 4, delta=5)
        self.assertEqual(s.replace("y - z > 9", "y - z > 10"), t)
        for label in ("q_pos", "q_neg"):
            self.assertEqual(generator.site_map(s)[label]["offset"] + 1,
                             generator.site_map(t)[label]["offset"])
        run = oracle.prepare(self.row, t, generator.site_map(t), delta=5)
        self.assertEqual(run(2)["logical_id"], "q_pos")
        for x in (-2147483648, -5, 5, 2147483647):
            self.assertIsNone(run(x)["checkpoint"])

    def test_delta_range(self):
        s = generator.render(self.row, 1, 1)
        for d in (-1, 8, True, 2.0, "2"):
            with self.assertRaises(ValueError):
                generator.render(self.row, 1, 1, delta=d)
            with self.assertRaises(oracle.OracleError):
                oracle.prepare(self.row, s, generator.site_map(s), delta=d)

    def test_ast_and_guard_corruption(self):
        s = generator.render(self.row, 1, 4, delta=3)
        for t in (s.replace("y - z > 8", "y - z > 9"), s.replace("s < -4", "s < -3"),
                  s.replace("y == 6", "y == 5")):
            with self.assertRaises(oracle.OracleError):
                oracle.prepare(self.row, t, generator.site_map(t), delta=3)
        bad = generator.site_map(s)
        bad["q_neg"]["offset"] += 1
        with self.assertRaises(oracle.OracleError):
            oracle.prepare(self.row, s, bad, delta=3)

    def test_f7_shift(self):
        for row in read_table(SEEDS):
            if row["family"] == "F7":
                s = generator.render(row, 2, 4, delta=7)
                self.assertEqual(s, generator.render(row, 2, 4, delta=0))
                run = oracle.prepare(row, s, generator.site_map(s), delta=7)
                self.assertEqual(run(2)["logical_id"], "q_pos")

    def test_bad_quartet(self):
        p = next(predict(self.seeds, self.traces))
        good = dict(status="ok", fp=0, fn=0, trace_match=1, guard_low=p["low"],
                    guard_high=p["high"], guard_contexts=1, branch_alert=1, branch_match=1)
        for update in (dict(status="failed"), dict(status="unstable"), dict(fn=1), dict(fp=1)):
            r = quartet(p, [good, dict(good, **update), good, dict(good, fp=1)])
            self.assertEqual(r["eligible"], 0)
            self.assertTrue(r["reason"])
            self.assertIsNone(r["hit"])
            self.assertIsNone(next(aggregate([r]))["rate"])

    def test_trace_disagreement(self):
        t = dict(status="ok", reported=["A1", "A2"], stderr=
                 '{"function":"probe","event":"entry","calls":[3]}\n'
                 '{"function":"probe","event":"guard","calls":[3],"relation":[-1,5],"true_bottom":false}')
        r = trace_fields(t, dict(status="ok", reported="A2", fp=0), dict(file="x", c=2, delta=3))
        self.assertEqual(r["trace_match"], 0)
        self.assertEqual(r["branch_match"], 0)
        with self.assertRaises(ValueError):
            trace_fields(dict(t, stderr=""), dict(status="failed"), dict(file="x"))

    def test_duplicate_key(self):
        p = next(predict(self.seeds, self.traces))
        with self.assertRaises(ValueError):
            index([p, p])

    def test_seal_tampering(self):
        with patch("predict.digest", return_value="changed"):
            with self.assertRaisesRegex(ValueError, "prediction seal mismatch"):
                unseal(batch("scan_001"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
