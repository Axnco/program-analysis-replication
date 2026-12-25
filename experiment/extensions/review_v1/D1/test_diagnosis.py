import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import diagnosis


class DiagnosisUnitTests(unittest.TestCase):
    def test_mode_rejects_missing_flag(self):
        with self.assertRaises(ValueError):
            diagnosis.mode_for((0, 0, 1))

    def test_evidence_failure_and_inapplicable(self):
        self.assertEqual(diagnosis.check_evidence("0001", False, "ok"), "证据不足")
        self.assertEqual(diagnosis.check_evidence("0011", True, "ok"), "先定位首个失败版本")
        self.assertEqual(diagnosis.check_evidence("0000", True, "ok"), "无需诊断")
        self.assertEqual(diagnosis._intervention_validation(None), "缺记录")
        self.assertEqual(diagnosis._intervention_validation({"before": "0", "after": "0", "fn": "0"}), "不适用")

    def test_frozen_holdout_batch_has_576_rows_and_separate_modes(self):
        root = HERE.parents[2]
        with (root / "runs/review_v1/D1/scan_009/diagnosis.csv").open() as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual(len(rows), 576)
        self.assertEqual({r["mode"] for r in rows}, {"0000", "0001", "0011"})
        self.assertEqual(sum(r["mode"] == "0001" for r in rows), 96)
        self.assertEqual(sum(r["mode"] == "0011" for r in rows), 288)
        with (root / "out/holdout/quartets.csv").open() as stream:
            expected = {(r["seed"], r["a"], r["b"]): r["pattern"] for r in csv.DictReader(stream)
                        if r["domain"] == "octagon" and r["k"] == "1"}
        observed = {(r["seed"], r["a"], r["b"]): r["mode"] for r in rows}
        self.assertEqual(observed, expected)

    def test_a3_does_not_offer_context_depth_action(self):
        root = HERE.parents[2]
        with (root / "runs/review_v1/D1/scan_009/diagnosis.csv").open() as stream:
            rows = list(csv.DictReader(stream))
        a3_hits = [r for r in rows if r["a"] == "3" and r["mode"] == "0001"]
        self.assertEqual(a3_hits, [])
        self.assertTrue(all(r["actions"] != "increase_k" for r in rows if r["a"] == "3"))

    def test_summary_confirms_e2_connection(self):
        root = HERE.parents[2]
        summary = json.loads((root / "runs/review_v1/D1/scan_009/summary.json").read_text())
        self.assertEqual(summary["e2"]["status"], "passed")
        self.assertEqual(summary["e2"]["target_rows"], 48)
        self.assertEqual(summary["e2"]["matched_rows"], 48)
        self.assertEqual(summary["e2"]["validations"], {"已恢复": 48})
        self.assertEqual(summary["ffmpeg_control"]["trace_mismatches"], 0)

    def test_context_depth_and_singleton_counts_are_verified(self):
        root = HERE.parents[2]
        with (root / "runs/review_v1/D1/scan_009/diagnosis.csv").open() as stream:
            rows = list(csv.DictReader(stream))
        hits = [r for r in rows if r["mode"] == "0001"]
        self.assertEqual(sum("increase_k" in r["actions"] and r["trial_fp"] == "0" for r in hits), 96)
        b1 = [r for r in hits if r["b"] == "1"]
        self.assertEqual(sum(r["action_validation"].endswith("已恢复") for r in b1), 48)

    def test_missing_or_failed_e2_cannot_count_as_recovery(self):
        row = {"seed": "S", "a": "1", "b": "4", "mode": "0001", "actions": "e2_relation",
               "action_validation": "待核实", "result": "待核实"}
        rows = [dict(row, seed=f"S{i}") for i in range(48)]
        hashes = {(r["seed"], 1, 4): f"h{i}" for i, r in enumerate(rows)}
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "effects.csv"
            fields = ["seed", "a", "b", "k", "program_sha256", "before_fp", "after_fp", "after_fn",
                      "applied", "qplus", "status"]
            with path.open("w", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=fields)
                writer.writeheader()
                for i, r in enumerate(rows):
                    writer.writerow({"seed": r["seed"], "a": 1, "b": 4, "k": 1,
                                     "program_sha256": f"h{i}", "before_fp": 1, "after_fp": 0,
                                     "after_fn": 0, "applied": 0, "qplus": 1,
                                     "status": "stable"})
            diagnosis._attach_e2(rows, path, hashes)
        self.assertTrue(all(r["e2_validation"] == "不适用" for r in rows))

    def test_e2_join_uses_exact_0001_b4_targets_and_hashes(self):
        root = HERE.parents[2]
        with (root / "runs/review_v1/D1/scan_009/diagnosis.csv").open() as stream:
            rows = list(csv.DictReader(stream))
        targets = [r for r in rows if r["mode"] == "0001" and r["b"] == "4"]
        hashes = diagnosis._expected_program_hashes(root)
        self.assertEqual(len(targets), 48)
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "effects.csv"
            fields = ["seed", "a", "b", "k", "program_sha256", "before_fp", "after_fp", "after_fn",
                      "applied", "qplus", "status", "target_b4", "recovered"]
            with path.open("w", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=fields)
                writer.writeheader()
                for row in targets:
                    key = (row["seed"], int(row["a"]), int(row["b"]))
                    writer.writerow({"seed": key[0], "a": key[1], "b": key[2], "k": 1,
                                     "program_sha256": hashes[key], "before_fp": 1, "after_fp": 0,
                                     "after_fn": 0, "applied": 1, "qplus": 1,
                                     "status": "stable", "target_b4": 0, "recovered": 0})
            report = diagnosis._attach_e2(rows, path, hashes)
            self.assertEqual(report["validations"], {"已恢复": 48})
            self.assertTrue(all(r["e2_validation"] == "已恢复" for r in targets))
            # An invalid source digest must fail closed.
            content = path.read_text().replace(hashes[(targets[0]["seed"],  int(targets[0]["a"]), 4)], "bad", 1)
            path.write_text(content)
            with self.assertRaisesRegex(ValueError, "digest mismatch"):
                diagnosis._attach_e2(rows, path, hashes)


if __name__ == "__main__":
    unittest.main()
