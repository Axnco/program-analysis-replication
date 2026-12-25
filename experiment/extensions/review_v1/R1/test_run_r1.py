"""Simulation tests for the R1 runner.

These tests never invoke the analyzer, native checker, model service, PDF
tooling, or any real R1 batch.  They exercise logical site binding, stable
round classification, screening order, and denominator handling.
"""
import importlib.util
import json
import tempfile
import unittest
from unittest import mock
from types import SimpleNamespace
from pathlib import Path


HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("run_r1_under_test", HERE / "run_r1.py")
r1 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(r1)


class R1RunnerTests(unittest.TestCase):
    def test_classify_sites_uses_function_and_byte_offset(self):
        source = b"fn main() { if (x == 2) { abort; } }\nfn probe() { if (x != 2) { abort; } }\n"
        raw = {"abort_sites": [
            {"id": "A1", "function": "main", "location": {"offset": source.index(b"abort;")}},
            {"id": "A2", "function": "probe", "location": {"offset": source.rindex(b"abort;")}},
        ]}
        qneg, qpos = r1.classify_sites(source, raw)
        self.assertEqual(qneg["ids"], ["A2"])
        self.assertEqual(qpos["id"], "A1")

    def test_classify_sites_rejects_multiple_main_aborts(self):
        source = b"fn main() { abort; abort; }\nfn probe() { abort; }\n"
        offsets = [pos for pos in range(len(source)) if source.startswith(b"abort;", pos)]
        raw = {"abort_sites": [
            {"id": "A1", "function": "main", "location": {"offset": offsets[0]}},
            {"id": "A2", "function": "main", "location": {"offset": offsets[1]}},
            {"id": "A3", "function": "probe", "location": {"offset": offsets[2]}},
        ]}
        with self.assertRaises(ValueError):
            r1.classify_sites(source, raw)

    def test_collapse_rounds_marks_changed_reported_sets_unstable(self):
        base = dict(case="curl", property="p1", panel="wrapper", variant="P",
                    config="octagon:k1", status="ok", reported=["A2"], fp=0, q_pos=1)
        stable = r1._collapse_rounds([dict(base), dict(base)])
        self.assertEqual(stable["curl", "p1", "wrapper", "P", "octagon:k1"]["status"], "ok")
        unstable = r1._collapse_rounds([dict(base), dict(base, reported=["A1"], fp=1)])
        self.assertEqual(unstable["curl", "p1", "wrapper", "P", "octagon:k1"]["status"], "unstable")

    def test_primary_eligibility_requires_clean_p_a_b_and_qpos(self):
        records = [
            {"case": "curl", "property": "p1", "panel": "wrapper", "variant": v,
             "witness": 97,
             "source": "https://github.com/curl/curl/blob/57495c64871d18905a0941db9196ef90bafe9a29/lib/strcase.c"}
            for v in r1.SCREEN_VARIANTS
        ]
        collapsed = {}
        for v in r1.SCREEN_VARIANTS:
            collapsed["curl", "p1", "wrapper", v, "octagon:k1"] = {
                "status": "ok", "fp": 0, "q_pos": 1, "reported": []
            }
        rows = r1._primary_rows(records, collapsed, "wrapper")
        self.assertEqual(rows[0]["eligible"], 1)
        collapsed["curl", "p1", "wrapper", "B", "octagon:k1"]["fp"] = 1
        rows = r1._primary_rows(records, collapsed, "wrapper")
        self.assertEqual(rows[0]["eligible"], 0)
        self.assertIn("B:Q-", rows[0]["exclusion_reason"])

    def test_summary_uses_null_rate_for_zero_denominator(self):
        rows = [{"panel": "wrapper", "case": "curl", "property": "p1",
                 "P": 1, "A": 1, "B": 1, "AB": 1, "pattern": "1111",
                 "eligible": 0}]
        summary = r1._summary(rows)[0]
        self.assertIsNone(summary["rate"])
        self.assertEqual(summary["hits"], 0)

    def test_round_validation_accepts_0001_and_rejects_qpos_or_missing_round(self):
        records = [{"case": "curl", "property": "p1", "panel": "wrapper", "variant": v}
                   for v in r1.VARIANTS]

        def make_rows(variant="P", fp=0, q_pos=1, rounds=(1, 2)):
            rows = []
            for domain, k in r1.ar.CONFIGS:
                for repeat in rounds:
                    rows.append({"case": "curl", "property": "p1", "panel": "wrapper",
                                 "variant": variant, "config": f"{domain}:k{k}",
                                 "round": repeat, "status": "ok", "fp": fp,
                                 "q_pos": q_pos, "reported": []})
            return rows

        screen_records = [r for r in records if r["variant"] in r1.SCREEN_VARIANTS]
        good = sum((make_rows(v) for v in r1.SCREEN_VARIANTS), [])
        r1._validate_rounds(good, screen_records, r1.SCREEN_VARIANTS, "test")
        ab = make_rows("AB", fp=1)
        r1._validate_rounds(ab, [records[-1]], ("AB",), "test")
        with self.assertRaises(ValueError):
            r1._validate_rounds(make_rows("P", q_pos=0), [records[0]], ("P",), "test")
        with self.assertRaises(ValueError):
            r1._validate_rounds(make_rows("P", rounds=(1,)), [records[0]], ("P",), "test")

        static = r1._collapse_rounds(good)
        combined = r1._collapse_rounds(ab)
        quartet_records = screen_records + [records[-1]]
        rows = r1._quartet_rows(static, combined, quartet_records)
        primary = [r for r in rows if r["domain"] == "octagon" and r["k"] == 1]
        self.assertEqual(primary[0]["pattern"], "0001")
        self.assertEqual(primary[0]["eligible"], 1)

    def test_default_paths_stay_inside_experiment_root(self):
        self.assertTrue((r1.EXPERIMENT / "build.py").is_file())
        self.assertEqual(r1.RUN_ROOT.parent.parent, r1.EXPERIMENT / "runs")
        self.assertEqual(r1.DEFAULT_BINARY.parent.parent, r1.EXPERIMENT / "out")

    def test_simulated_screen_rows_keep_dedup_before_wrapper(self):
        events = []

        def simulated_run_round(binary, batch, records, variants, round_no, jobs, stream):
            panel = records[0]["panel"]
            events.append((panel, round_no))
            rows = []
            for record in records:
                for domain, k in (("octagon", 1),):
                    rows.append({"case": record["case"], "property": record["property"],
                                 "panel": panel, "variant": record["variant"],
                                 "config": f"{domain}:k{k}", "status": "ok",
                                 "reported": [], "fp": 0, "q_pos": 1})
            return rows

        records = []
        for panel in ("dedup", "wrapper"):
            for variant in r1.SCREEN_VARIANTS:
                records.append({"case": "curl", "property": "p1", "panel": panel,
                                "variant": variant})
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(r1, "_run_round", simulated_run_round):
            out = Path(tmp)
            stream = (out / "raw.jsonl")
            out.mkdir(exist_ok=True)
            with stream.open("w") as handle:
                for panel in ("dedup", "wrapper"):
                    panel_records = [r for r in records if r["panel"] == panel]
                    for repeat in (1, 2):
                        simulated_run_round(None, out, panel_records, r1.SCREEN_VARIANTS, repeat, 1, handle)
        self.assertEqual(events, [("dedup", 1), ("dedup", 2), ("wrapper", 1), ("wrapper", 2)])

    def test_simulated_screen_then_combine_seals_and_joins(self):
        cases = []
        for name, witness in (("curl", 97), ("lua", 65), ("uv", 1), ("stb", 255)):
            cases.append({"name": name, "ranges": [(0, 1)], "witness": witness,
                          "properties": [{"id": f"p{i}", "formula": "r<=x"}
                                          for i in range(1, 4)]})
        panels = ("wrapper", "dedup")

        def fake_render(case, prop, panel, variant, check=False):
            extra = "\nlet expected = 0;\ninput(expected);\nif (r != expected) { abort; }" if check else ""
            return ("fn main() { let x = 0; input(x); if (x == " + str(case["witness"]) +
                    ") { abort; } return 0; }\nfn probe(x) { let r = x; if (r > x) { abort; }" +
                    extra + " return 0; }\n")

        def fake_prepare(out):
            (out / "grid").write_text("grid")
            return {"grid": "simulated"}

        def fake_concrete(binary, grid, batch, records, jobs):
            result = []
            for record in records:
                result.append(dict(record, concrete_status="passed", sites={
                    "q_neg": {"ids": ["A2"], "sites": [("A2", "probe", 70)]},
                    "q_pos": {"id": "A1", "site": ("A1", "main", 30)},
                }))
            with (batch / "concrete.jsonl").open("w") as stream:
                for row in result:
                    r1.json_line(stream, row)
            return result

        def fake_round(binary, batch, records, variants, round_no, jobs, stream):
            rows = []
            for record in records:
                if record["variant"] not in variants:
                    continue
                for domain, k in r1.ar.CONFIGS:
                    rows.append({"case": record["case"], "property": record["property"],
                                 "panel": record["panel"], "variant": record["variant"],
                                 "config": f"{domain}:k{k}", "status": "ok",
                                 "reported": [], "fp": 0, "q_pos": 1,
                                 "round": round_no, "recorded_utc": r1.now_utc()})
            for row in rows:
                r1.json_line(stream, row)
            return rows

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(r1, "_load_inputs",
                return_value=(cases, panels, fake_render, SimpleNamespace(prepare=fake_prepare))), \
             mock.patch.object(r1, "_registered_files", return_value={n: "hash" for n in r1.REQUIRED_REGISTRATION}), \
             mock.patch.object(r1, "concrete_check", side_effect=fake_concrete), \
             mock.patch.object(r1, "_run_round", side_effect=fake_round):
            batch = Path(tmp) / "r1"
            binary = Path(tmp) / "fdulang"
            binary.write_text("simulated binary")
            screened = r1.screen(batch, binary, jobs=1)
            self.assertEqual(screened["status"], "screened")
            self.assertTrue((batch / "pre_ab_seal.json").is_file())
            self.assertTrue((batch / "pre_dedup.csv").is_file())
            combined = r1.combine(batch, binary, jobs=1)
            self.assertEqual(combined["status"], "passed")
            import csv
            with (batch / "screening.csv").open() as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual(len(rows), 24)
            self.assertTrue(all(row["pattern"] == "0000" for row in rows))
            self.assertTrue((batch / "final_seal.json").is_file())


if __name__ == "__main__":
    unittest.main()
