"""RQ4 rule tests on hand-built intervals and in-memory CSV fragments."""
import io
import unittest
from unittest.mock import Mock

from baselines import features, fit_history, rank


SEED = "F1_points_z_plus_c_2"


def probe(*bounds):
    events = []
    for i, z in enumerate(bounds):
        events.extend([dict(function="probe", event="entry", calls=[i], vars={}),
                       dict(function="probe", event="assign_y", calls=[i], vars={"z": z})])
    return {"events": events}


def singles():
    p = probe((-3, -3), (2, 2))
    merged = probe((-3, 2))
    return {(0, 0): p, (1, 0): merged, (2, 0): merged, (3, 0): p}


def history(data, omit=None):
    path = Mock()
    path.open.return_value = io.StringIO("seed,family,a,b,domain,k,status,pattern\n" + data)
    return fit_history(path, exclude_family=omit)


class TestHistory(unittest.TestCase):
    rows = """F1_points_z_plus_c_2,F1,1,1,octagon,1,ok,0001
F1_ranges_z_plus_c_5,F1,1,1,octagon,1,ok,0000
F2_ranges_z_minus_c_2,F2,1,1,octagon,1,ok,0001
F2_points_z_plus_c_5,F2,1,1,octagon,1,ok,0011
F2_points_z_plus_c_2,F2,1,1,octagon,1,missed_positive,0001
F2_ranges_z_plus_c_2,F2,1,1,octagon,1,failed,
F1_points_z_plus_c_2,F1,1,1,interval,1,ok,0001
F1_points_z_plus_c_2,F1,1,1,octagon,2,ok,0001
"""

    def test_filters_and_smoothing(self):
        self.assertEqual(history(self.rows), {
            (1, 1): 3/5, (1, 1, "z_plus_c"): 1/2, (1, 1, "z_minus_c"): 2/3})
        self.assertEqual(history(self.rows, "F1"), {
            (1, 1): 2/3, (1, 1, "z_minus_c"): 2/3})

    def test_reject_mixed_sources_or_duplicates(self):
        with self.assertRaises(ValueError):
            history(self.rows.replace("F2", "F5"))
        with self.assertRaises(ValueError):
            history(self.rows + self.rows)

    def test_exact_then_pair_then_prior(self):
        rates = history(self.rows)
        pairs = [(2, 2), (1, 1)]
        self.assertEqual(rank(SEED, pairs, singles(), rates)["history"], pairs)
        fallback = SEED.replace("z_plus_c", "c_minus_z")
        self.assertEqual(rank(fallback, pairs, singles(), rates)["history"], pairs[::-1])


class TestFeatures(unittest.TestCase):
    def test_merged_and_preserved(self):
        rows = singles()
        for b in (1, 3, 4):
            self.assertEqual(features(SEED, 1, b, rows), dict(M=1, W=1, L=1, V=1, score=7))
            self.assertEqual(features(SEED, 3, b, rows), dict(M=0, W=0, L=1, V=0, score=0))
        self.assertEqual(features(SEED, 1, 2, rows), dict(M=1, W=1, L=0, V=0, score=0))

    def test_separate_m_and_w(self):
        rows = singles()
        rows[1, 0] = probe((1, 1))
        self.assertEqual(features(SEED, 1, 1, rows)["score"], 1)
        rows[1, 0] = probe((-3, -3), (1, 2))
        self.assertEqual(features(SEED, 1, 1, rows)["score"], 6)
        rows[0, 0] = probe((0, 4), (2, 2))
        self.assertEqual(features(SEED, 1, 1, rows)["score"], 4)

    def test_uses_probe_before_check(self):
        rows = singles()
        for row in rows.values():
            row["events"].append(dict(function="check", event="entry", calls=[7], vars={}))
            row["events"].append(dict(function="check", event="guard", calls=[7],
                                      vars={"z": [-4, 1]}))
        seed = "F5_points_c_minus_z_2"
        self.assertEqual(features(seed, 1, 1, rows)["score"], 7)
        self.assertEqual(features(seed, 3, 1, rows)["score"], 0)

    def test_offset_and_strict_upper(self):
        for form in ("z_plus_c", "z_minus_c", "c_minus_z"):
            rows = singles()
            f7, f8 = f"F7_points_{form}_5", f"F8_points_{form}_2"
            self.assertEqual(features(f7, 3, 1, rows)["V"], 0)
            self.assertEqual(features(f7, 1, 3, rows)["V"], 1)
            rows[1, 0] = probe((-2, 0))
            self.assertEqual(features(f8, 1, 1, rows)["V"], 0)  # upper == c+2
            self.assertEqual(features(f8, 1, 4, rows)["V"], 1)  # B4: upper == c+4
            rows[1, 0] = probe((-2, 1))
            self.assertEqual(features(f8, 1, 1, rows)["V"], 1)
            self.assertEqual(features(f8, 1, 2, rows)["V"], 0)

    def test_invalid_trace_not_zero(self):
        rows = singles()
        rows[1, 0]["events"].pop()
        with self.assertRaises(ValueError):
            features(SEED, 1, 1, rows)


class TestRank(unittest.TestCase):
    def test_ties_and_input_unchanged(self):
        pairs = [(2, 1), (1, 1), (1, 4), (2, 4), (3, 2)]
        result = rank(SEED, pairs.copy(), singles(), {})
        self.assertEqual(result["mechanism"], [(2, 1), (1, 4), (1, 1), (2, 4), (3, 2)])
        self.assertEqual(result["history"], pairs)
        self.assertEqual(result["diversity"][:2], [(2, 1), (3, 2)])
        self.assertEqual(result, rank(SEED, pairs, singles(), {}))
        for order in result.values():
            self.assertCountEqual(order, pairs)
        self.assertEqual(result["history"], pairs)

    def test_summary_hamming_and_novelty(self):
        # A2 differs from A1 by depth, A3 by sharing. B3 adds the return bit.
        pairs = [(1, 2), (3, 4), (2, 3), (2, 1)]
        self.assertEqual(rank(SEED, pairs, singles(), {})["diversity"],
                         [(1, 2), (2, 3), (3, 4), (2, 1)])

    def test_empty_singleton_and_duplicate(self):
        for pairs in ([], [(3, 2)]):
            result = rank(SEED, pairs, singles(), {})
            self.assertEqual(result, dict(history=pairs, mechanism=pairs, diversity=pairs))
        with self.assertRaises(ValueError):
            rank(SEED, [(1, 1)]*2, singles(), {})


if __name__ == "__main__":
    unittest.main()
