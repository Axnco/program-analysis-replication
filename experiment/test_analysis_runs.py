"""Small fixtures only. No holdout or real analyzer runs."""
import csv
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import analysis_runs as ar


def version(a, b):
    return dict(seed="S", family="F1", split="dev", a=a, b=b,
                sha256="hash", file="unused",
                sites={"q_neg":{"id":"A2"}, "q_pos":{"id":"A1"}})


def measured(*ids):
    # IDs intentionally inverted relative to the paper's example.
    return dict(status="ok", reported=sorted(ids), wall_ms=1,
                raw={"stats":dict.fromkeys(ar.STATS,1)})


class AnalysisTests(unittest.TestCase):
    def test_no_holdout_execution(self):
        with patch.object(ar, "invoke") as launch:
            for split, family in [("holdout","F5"), ("dev","F5"), ("holdout","F1")]:
                item = dict(version(0,0),split=split,family=family)
                with self.assertRaises(ValueError):
                    ar.run_once(None,None,item,"interval",1)
            launch.assert_not_called()

    def test_issue_classification(self):
        def summarize(*rows):
            return ar.reduce_runs(version(1,2),"octagon",1,rows)
        clean, bad, missed = measured("A1"), measured("A1","A2"), measured("A2")
        self.assertEqual(summarize(clean,clean)["fp"],0)
        self.assertEqual(summarize(bad,bad)["fp"],1)
        self.assertEqual(summarize(missed,missed)["fn"],1)
        self.assertEqual(summarize(clean,bad,clean,clean,clean)["status"],"unstable")
        self.assertEqual(summarize(clean,dict(status="timeout",wall_ms=10))["status"],"failed")

    def test_one_copy_per_pair_and_correct_bit_order(self):
        index = {("S",a,b,"octagon",1):dict(fp=0,fn=0,status="ok")
                 for a in range(4) for b in range(5)}
        index["S",1,1,"octagon",1]["fp"] = 1
        index["S",2,0,"octagon",1]["fp"] = 1
        index["S",0,4,"octagon",1]["fp"] = 1
        singles, combos = ar.compare(index,[("S","F1")],"octagon",1)
        self.assertEqual((len(singles), len(combos)),(7,12))
        by_pair = {(c["a"], c["b"]): c["pattern"] for c in combos}
        self.assertEqual(by_pair[1,1],"0001")
        self.assertEqual(by_pair[2,4],"0110")
        self.assertEqual(by_pair[2,1],"0100")
        self.assertEqual(by_pair[1,4],"0010")
        report = ar.summarize(combos,4)
        self.assertEqual(report["n0001"],1)
        self.assertEqual(report["eligible"],6)
        self.assertEqual(report["p0"],12)

    def test_missing_denominator_and_qpos_filter(self):
        bad = {"status":"missed_positive","pattern":"0001"}
        result = ar.summarize([bad, {"status":"unstable","pattern":""}],4)
        self.assertIsNone(result["rate"])
        self.assertEqual(result["missing"],1)
        self.assertEqual(result["missed_positive"],1)
        self.assertEqual(result["rate_including_fn"],1)

    def test_pipeline_repeats_only_unstable(self):
        dev = [version(a,b) for a in ar.AS for b in ar.BS]
        seen = []

        def synthetic(binary,dataset,item,d,k):
            key = item["a"], item["b"], d, k
            seen.append(key)
            if key == (1,1,"octagon",1) or (key == (2,1,"interval",0) and seen.count(key)==1):
                return measured("A1","A2")
            return measured("A1")

        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(ar,"development_versions",return_value=dev), \
                patch.object(ar,"sha",return_value="hash"), \
                patch.object(ar,"run_once",side_effect=synthetic):
            out = Path(tmp)
            report = ar.run_analysis(out/"binary",out,out,jobs=1)
            self.assertEqual(report["unstable"],1)
            self.assertEqual(report["extra_runs"],3)
            self.assertEqual(report["runs"],403)
            self.assertEqual(report["primary"]["n0001"],1)
            self.assertEqual(report["primary"]["eligible"],12)
            self.assertEqual(report["primary"]["macro_rate"],1/12)
            self.assertEqual(report["singles"],70)
            self.assertEqual(report["quartets"],120)
            self.assertEqual(json.loads((out/"summary.json").read_text())["status"],"review")
            with (out/"paired_configs.csv").open() as f:
                pairs = list(csv.DictReader(f))
            self.assertEqual(len(pairs),45)
            sample = next(r for r in pairs if r["domain_l"]=="interval" and r["k_l"]=="0"
                          and r["domain_r"]=="octagon" and r["k_r"]=="1")
            self.assertEqual((sample["common"],sample["right_only"]),("11","1"))


if __name__ == "__main__":
    unittest.main()
