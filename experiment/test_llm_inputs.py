"""Offline tests using only a synthetic development seed and single traces."""
import json
import unittest
from unittest.mock import mock_open, Mock

from generator import render
from llm_inputs import SLOTS, eligible, make_pair, read_singles


class RequestTests(unittest.TestCase):
    def setUp(self):
        p = dict(family="F1", layout="points", expression="z_plus_c", c=2, w_for_q_pos=4)
        self.programs = {k: render(p, *k) for k in SLOTS}
        events = [dict(function="probe", event=e, calls=[1], vars={"z": [1, 1], "y": [3, 3]},
                       relation=[2, 2], private="unavailable") for e in ("entry", "assign_y", "guard")]
        self.records = {k: dict(fp=0, fn=0, events=events) for k in SLOTS}

    def test_filtered_cartesian_product(self):
        self.records[1, 0]["fn"] = 1
        self.records[0, 3]["fp"] = 1
        self.assertEqual(eligible(self.records), [(a, b) for a in (2, 3) for b in (1, 2, 4)])
        self.records[0, 0]["fp"] = 1
        self.assertEqual(eligible(self.records), [])

    def test_reject_unauthorized_rows(self):
        for seed, a, b, k in (("other", 0, 0, 1), ("dev", 1, 1, 1), ("dev", 0, 0, 2)):
            row = json.dumps(dict(seed=seed, a=a, b=b, k=k, fp=0, fn=0))
            path = Mock(open=mock_open(read_data=row))
            with self.assertRaisesRegex(ValueError, "unexpected"):
                read_singles(path, ["dev"])

    def test_paired_anonymous_and_reproducible(self):
        result = make_pair("private", self.records, self.programs)
        self.assertEqual(result, make_pair("private", self.records, self.programs))
        code, full, key = result
        self.assertNotIn("private", json.dumps(full))
        self.assertEqual(len(key), 12)
        summary = full.pop("single_states")
        self.assertEqual(full, code)
        for candidate in code["candidates"]:
            a, b = key[candidate["id"]]
            for which, slot in (("call", (a, 0)), ("assignment", (0, b))):
                name = candidate[which]
                self.assertIn(name, summary[which + "s"])
                text = code["source"]
                for patch in reversed(code[which + "s"][name]):
                    i, old = patch["offset0_in_source"], patch["old"]
                    self.assertTrue(text.startswith(old, i))
                    text = text[:i] + patch["new"] + text[i+len(old):]
                self.assertEqual(text, self.programs[slot])


if __name__ == "__main__":
    unittest.main()
