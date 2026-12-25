"""Synthetic-only tests. No real programs, analyzer, lock or output files are used."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from itertools import product
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import confirmatory as co


def item(family="F5", i=0, a=0, b=0):
    seed = f"{family}_fake_{i}"
    owner = "check" if family == "F5" else "probe"
    return dict(seed=seed, family=family, split="holdout", a=a, b=b, verified=True,
                file=f"{seed}_{a}_{b}", sha256="synthetic",
                sites={"q_neg": dict(id="A1", function=owner, offset=11),
                       "q_pos": dict(id="A2", function=owner, offset=22)})


def measured(fp=False, owner="check"):
    event = dict(event="guard", function=owner, relation=[1, 2], true_bottom=not fp)
    return dict(status="ok", reported=["A1", "A2"] if fp else ["A2"], wall_ms=1,
                raw={"stats": dict.fromkeys(co.ar.STATS, 1)}, stderr=json.dumps(event))


class ConfirmatoryTests(unittest.TestCase):
    def test_no_access_before_lock(self):
        freeze = SimpleNamespace(verify_lock=Mock(side_effect=ValueError("unsealed")))
        with TemporaryDirectory() as tmp, patch.dict(sys.modules, freeze=freeze), \
                patch.object(co.ar, "analyze") as analyze, patch.object(co, "_binaries") as binaries:
            with self.assertRaisesRegex(ValueError, "unsealed"):
                co.run(tmp)
            freeze.verify_lock.assert_called_once_with(Path(tmp).resolve())
            self.assertEqual(list(Path(tmp).iterdir()), [])
            binaries.assert_not_called()
            analyze.assert_not_called()

    def test_reject_invalid_partition_and_changed_source(self):
        with TemporaryDirectory() as tmp, patch.object(co.ar, "development_versions"):
            dataset = Path(tmp)
            r = dict(item(), seed="F5_points_z_plus_c_2", c=2, expression="z_plus_c", layout="points")
            for changes in (dict(family="F4"), dict(split="test"), dict(c=5), dict(verified=False)):
                (dataset / "versions.jsonl").write_text(json.dumps(dict(r, **changes)))
                with self.assertRaisesRegex(ValueError, "Wrong partition"):
                    co._holdout_versions(dataset, "digest")
            (dataset / "versions.jsonl").write_text(json.dumps(r))
            (dataset / r["file"]).write_text("tampered")
            with self.assertRaisesRegex(ValueError, "Changed source"):
                co._holdout_versions(dataset, "digest")

    def test_blind_parity_requires_both_flags_and_all_singles(self):
        r = dict(item(), k=1, domain="octagon", fp=0, fn=0, status="ok")
        prior = {r["seed"]: {(0, 0): r}}
        ignored = [dict(r, k=2), dict(r, domain="interval"), dict(r, a=1, b=1)]
        self.assertEqual(co._blind_mismatches([r] + ignored, prior), [])
        for changes in (dict(fp=1), dict(fn=1), dict(status="unstable")):
            self.assertEqual(co._blind_mismatches([dict(r, **changes)], prior), [[r["seed"], 0, 0]])
        for rows in ([], [r, r]):
            with self.assertRaises(ValueError):
                co._blind_mismatches(rows, prior)

    def test_f5_guard_location_and_parity(self):
        for row in (measured(owner="probe"), dict(measured(True), reported=["A2"])):
            with self.assertRaisesRegex(ValueError, "Guard mismatch"):
                co._diagnostic(lambda *args: row, "trace", item(), 1)

    def test_only_disagreement_gets_three_extra_rounds(self):
        seen = Counter()

        def fake(variant, version, d, k):
            seen[d, k] += 1
            return measured(d == "octagon" and k == 2 and seen[d, k] == 1)

        report = dict(runs=0, extra_runs=0, shuffle_seeds=[])
        with TemporaryDirectory() as tmp, ThreadPoolExecutor(max_workers=1) as workers:
            rows = co._matrix(Path(tmp), [item()], fake, workers, report)
        self.assertEqual((report["runs"], report["extra_runs"]), (23, 3))
        self.assertEqual([r["status"] for r in rows if r["n_runs"] == 5], ["unstable"])

    def test_full_simulation(self):
        versions = [item(*key) for key in product(co.FAMILIES, range(12), co.ar.AS, co.ar.BS)]
        keys = {v["file"]: v for v in versions}
        counts = Counter()
        freeze = SimpleNamespace(verify_lock=Mock(return_value={"sealed": True}))

        def simulate(binary, dataset, file, domain, k, sites):
            self.assertTrue(freeze.verify_lock.called)
            counts[binary.name] += 1
            v = keys[file]
            hit = (v["a"], v["b"], domain, k) == (1, 1, "octagon", 1) and binary.name != "singleton"
            return measured(hit, v["sites"]["q_neg"]["function"])

        hashes = dict.fromkeys(("fdulang", "trace", "singleton", "helper_affine"), "synthetic")
        with TemporaryDirectory() as tmp, patch.dict(sys.modules, freeze=freeze), \
                patch.object(co, "_binaries", return_value=hashes), \
                patch.object(co, "_holdout_versions", return_value=versions), \
                patch.object(co, "sha", new=lambda p: "synthetic"), \
                patch.object(co.ar, "sha", new=lambda p: "synthetic"), \
                patch.object(co.ar, "analyze", new=simulate), \
                patch.object(co.diag, "course_checks", return_value=[dict(fn=0, runs=276)]):
            root = Path(tmp)
            (root / "blind_pool").mkdir()
            with (root / "blind_pool/singles.jsonl").open("w") as log:
                for v in versions:
                    if not (v["a"] and v["b"]):
                        co.jsonline(log, dict(v, k=1, fp=0, fn=0))
            main, diag = co.run(root, jobs=1)
            self.assertEqual(freeze.verify_lock.call_count, 3)
            self.assertEqual(counts, {"fdulang": 19200, "trace": 1920,
                                      "singleton": 384, "helper_affine": 384})
            self.assertEqual((main["status"], diag["status"]), ("passed", "passed"))
            self.assertEqual((main["blind_singles"], main["blind_mismatches"]), (384, 0))
            self.assertEqual((main["primary"]["n0001"], main["quartets"]), (48, 5760))
            self.assertEqual(diag["trace_files"], {"singles": 384, "singles_k2": 384, "combined": 1152})
            self.assertEqual(sum(r["on_0001"].get("either", 0) for r in diag["recovery"]), 48)
            with self.assertRaisesRegex(ValueError, "empty output"):
                co.run(root)


if __name__ == "__main__":
    unittest.main()
