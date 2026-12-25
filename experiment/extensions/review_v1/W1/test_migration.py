import importlib.util
from pathlib import Path
import unittest


HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("migration", HERE / "migration.py")
migration = importlib.util.module_from_spec(spec)
spec.loader.exec_module(migration)


class MigrationTests(unittest.TestCase):
    def test_frozen_holdout_transition_counts(self):
        analysis = migration.index(migration.HOLDOUT / "analysis.csv")
        quartets = migration.index(migration.HOLDOUT / "quartets.csv")
        pairs = migration.reconstruct(analysis, quartets)
        stats = migration.summarize(pairs)
        self.assertEqual(len(pairs), 576)
        self.assertEqual(stats["edges"], migration.EXPECTED)
        self.assertEqual(stats["newly_eligible_B3"], 72)
        self.assertEqual(stats["new_0001_B3"], 48)
        self.assertEqual(stats["k1"]["eligible"], 288)
        self.assertEqual(stats["k2"]["eligible"], 360)


if __name__ == "__main__":
    unittest.main()
