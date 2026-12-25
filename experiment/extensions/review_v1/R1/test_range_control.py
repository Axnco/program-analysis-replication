"""Tests for the exact, non-analyzer range control."""

from __future__ import annotations

import csv
import importlib.util
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path


HERE = Path(__file__).resolve().parent


def load(name: str):
    spec = importlib.util.spec_from_file_location(name, HERE / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


cases = load("cases")
control = load("range_control")


class RangeControlTests(unittest.TestCase):
    def test_real_values_and_true_pairs(self):
        expected_support = {"curl": 26, "lua": 10, "uv": 4095, "stb": 256}
        for case in cases.CASES:
            for prop in case["properties"]:
                global_pairs = control._pairs(case)
                self.assertTrue(all(
                    control._property_holds(case["name"], prop["id"], x, r)
                    for x, r in global_pairs
                ))
                self.assertEqual(
                    sum(control._antecedent(case["name"], "p3", x) for x, _ in global_pairs),
                    expected_support[case["name"]],
                )

    def test_global_cartesian_products_have_witnesses(self):
        result = [row for row in control.rows() if row["scope"] == "global"]
        self.assertEqual(len(result), 12)
        for row in result:
            self.assertEqual(row["actual_pairs_hold"], 1)
            self.assertEqual(row["cartesian_violation"], 1)
            self.assertNotEqual(row["wrong_x"], "")
            self.assertNotEqual(row["wrong_r"], "")
            self.assertNotEqual(row["wrong_r_source_x"], "")
            source_x = int(row["wrong_r_source_x"])
            wrong_r = int(row["wrong_r"])
            self.assertEqual(control.real_value(row["case"], source_x), wrong_r)

    def test_segment_rows_keep_true_pairs_and_p3_scope(self):
        result = control.rows()
        self.assertEqual(len(result), 45)
        for row in result:
            self.assertEqual(row["actual_pairs_hold"], 1)
            self.assertIn(row["p3_valid_range"], {"97..122", "48..57", "1..4095", "0..255"})
            if row["property"] == "p3":
                self.assertGreaterEqual(int(row["p3_support"]), 0)

    def test_p3_checks_every_valid_input(self):
        case = next(item for item in cases.CASES if item["name"] == "uv")
        prop = next(item for item in case["properties"] if item["id"] == "p3")
        seen = []

        def record_property(case_name, prop_id, x, r):
            seen.append((case_name, prop_id, x, r))
            return True

        with patch.object(control, "_property_holds", side_effect=record_property):
            violation = control._first_violation(
                case,
                prop,
                inputs=[1, 2],
                values=[-1, 0],
                origins={-1: [1], 0: [2]},
            )
        self.assertIsNone(violation)
        self.assertEqual(
            [(entry[2], entry[3]) for entry in seen],
            [(1, -1), (1, 0), (2, -1), (2, 0)],
        )

    def test_csv_export_is_new_file_only(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "range_control.csv"
            control.write_csv(output)
            with output.open(newline="", encoding="utf-8") as stream:
                records = list(csv.DictReader(stream))
            self.assertEqual(len(records), 45)
            with self.assertRaises(FileExistsError):
                control.write_csv(output)


if __name__ == "__main__":
    unittest.main()
