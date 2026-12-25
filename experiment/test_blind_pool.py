"""Guard and pairing checks. No analyzer or completed holdout run is required."""
import json
import unittest
from unittest.mock import patch

from blind_pool import ROUNDS, SLOTS, collapse, launch, requests
from generator import render
from llm_inputs import state


def event(kind, call=1, fn="probe", **values):
    return dict(function=fn, calls=[call], event=kind, vars=values)


class BlindTests(unittest.TestCase):
    def setUp(self):
        seed = "F8_points_z_plus_c_2"
        self.item = dict(seed=seed, split="holdout", family="F8", verified=True, a=0, b=0,
                         file=f"programs/{seed}/A0B0.fdulang",
                         sites={"q_neg": dict(id="A1", function="probe"), "q_pos": dict(id="A2")})
        plan = dict(family="F8", expression="z_plus_c", c=2, layout="points", w_for_q_pos=3)
        self.programs = {k: render(plan, *k) for k in SLOTS}
        events = []
        for i in (1, 2):
            events.extend([event("entry", i), event("assign_y", i, z=[1, 1]),
                           dict(event("guard", i, z=[1, 1], y=[3, 3]),
                                relation=[2, 2], true_bottom=True)])
        self.rows = {k: dict(fp=0, fn=0, events=events) for k in SLOTS}

    @patch("blind_pool.analyze")
    def test_refuse_combined_even_if_filename_disagrees(self, analyzer):
        for bad in (dict(a=1, b=1), dict(file=self.item["file"].replace("A0B0", "A2B3")),
                    dict(verified=False), dict(split="dev"), dict(family="F4")):
            with self.assertRaisesRegex(ValueError, "Only verified"):
                launch(None, None, dict(self.item, **bad))
        analyzer.assert_not_called()

    def test_instability_or_trace_disagreement(self):
        clean = dict(reported=["A2"], wall_ms=5)
        wrong = dict(reported=["A1", "A2"])
        for second, trace in ((wrong, clean), (clean, wrong)):
            with self.assertRaisesRegex(ValueError, "Unstable"):
                collapse(self.item, self.programs[0, 0], clean, second, trace)
        events = self.rows[0, 0]["events"]
        trace = dict(clean, stderr="\n".join(map(json.dumps, events)))
        r = collapse(self.item, self.programs[0, 0], clean, dict(clean, wall_ms=7), trace)
        self.assertEqual((r["wall_ms"], r["fp"], r["fn"]), (6, 0, 0))
        events[-1]["true_bottom"] = False
        with self.assertRaisesRegex(ValueError, "Guard trace mismatch"):
            collapse(self.item, self.programs[0, 0], clean, clean,
                     dict(trace, stderr="\n".join(map(json.dumps, events))))

    def test_extracted_check_and_shifted_target(self):
        events = []
        for i in (1, 2):
            events.extend([event("entry", i), event("assign_y", i, z=[i, i]),
                           event("call", i, z=[i, i], y=[i+2, i+2])])
        events.append(dict(event("guard", 3, "check", z=[1, 2], y=[3, 4]), relation=[2, 2]))
        s = state("fn check(z, y) {}", events)
        self.assertEqual((s["entry_contexts"], s["check_entry_contexts"]), (2, 1))
        self.assertEqual(s["at_check"][0]["z"], [1, 2])
        self.assertEqual([r["z"] for r in s["probe_before_check"]], [[1, 1], [2, 2]])
        shifted = self.rows[0, 0]["events"]
        for e in shifted:
            if e["event"] == "guard":
                e["vars"]["t"] = [5, 5]
        self.assertEqual(state("let t = y + 2;", shifted)["at_check"][0]["t"], [5, 5])

    def test_paired_rounds_and_non_strict_pool_sizes(self):
        seen = set()
        for base in ROUNDS:
            pair, files = requests(self.item["seed"], base, self.rows, self.programs, b"")
            self.assertEqual(len(files), 2)
            self.assertEqual(len(pair["id_to_a_b"]), 12)
            code, full = [json.loads(files[pair["requests"][n]["file"]]) for n in ("code", "state")]
            full.pop("single_states")
            self.assertEqual(code, full)
            self.assertEqual(code["target_predicate"], "y - z > 4")
            seen.add(tuple(pair["id_to_a_b"]))
        self.assertEqual(len(seen), 3)
        for slot, r in self.rows.items():
            r["fp"] = int(max(slot) > 1)
        for expected in ("singleton", "empty"):
            pair, files = requests(self.item["seed"], ROUNDS[0], self.rows, self.programs, b"")
            self.assertEqual((pair["status"], pair["requests"], files), (expected, {}, {}))
            self.rows[0, 0]["fn"] = 1


if __name__ == "__main__":
    unittest.main()
