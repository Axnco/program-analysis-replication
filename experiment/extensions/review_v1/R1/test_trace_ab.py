"""Trace validation does not depend on an existing diagnostic batch."""
from copy import deepcopy
import importlib.util
from pathlib import Path
import unittest


spec = importlib.util.spec_from_file_location("trace_ab", Path(__file__).with_name("trace_ab.py"))
trace = importlib.util.module_from_spec(spec)
spec.loader.exec_module(trace)


class TraceTests(unittest.TestCase):
    def test_rounds_must_match(self):
        row = dict(status="ok", exit_code=0, file="AB", q_pos=1, reported=["A1"],
                   raw=dict(status="success", source="AB", may_abort=["A1"],
                            config=dict(domain="octagon", k=1, max_contexts=10000),
                            abort_sites=[dict(id="A1", function="main")]))
        pair = [dict(deepcopy(row), round=i) for i in (1, 2)]
        trace.check_rounds(pair, "AB", 1)
        for path, value in (("round", 1), ("exit_code", 1), ("raw.source", "B"),
                            ("raw.config.max_contexts", 1), ("raw.abort_sites", []),
                            ("raw.may_abort", []), ("q_pos", 0)):
            altered = deepcopy(pair)
            obj = altered[1]
            *keys, last = path.split(".")
            for key in keys:
                obj = obj[key]
            obj[last] = value
            with self.subTest(path=path), self.assertRaises(RuntimeError):
                trace.check_rounds(altered, "AB", 1)

    def test_all_guard_contexts_matter(self):
        entries = [dict(event="entry", function="probe", calls=[i]) for i in range(3)]
        guards = [dict(e, event="guard", true_bottom=True) for e in entries]
        raw = dict(may_abort=["A1"])
        expected = dict(file="AB", q_pos="A1", reported=raw["may_abort"])
        trace.trace_fields(entries + guards, raw, expected)
        guards[1]["true_bottom"] = False
        with self.assertRaises(RuntimeError):
            trace.trace_fields(entries + guards, raw, expected)
        raw["may_abort"].append("A2")
        fields = trace.trace_fields(entries + guards, raw, expected)[-1]
        self.assertEqual((fields["probe_contexts"], fields["nonbottom_guards"]), (3, 1))
        del guards[1]["true_bottom"]
        with self.assertRaises(RuntimeError):
            trace.trace_fields(entries + guards, raw, expected)


if __name__ == "__main__":
    unittest.main()
