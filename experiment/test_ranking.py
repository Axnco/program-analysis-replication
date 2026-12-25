"""Guardrail tests with small in-memory records; no model calls or joint analyses."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import evaluate
import freeze
from ranking import orders, permutation


class ScoreTests(unittest.TestCase):
    def test_permutation_and_repeatability(self):
        pairs=[(1,2),(1,4),(3,1)]
        first=list(orders("toy",pairs,1000))
        self.assertEqual(first,list(orders("toy",list(reversed(pairs)),1000)))
        self.assertTrue(all(permutation(r,pairs) for r in first))
        self.assertFalse(permutation([pairs[0]]*3,pairs))
        self.assertEqual(len(set(map(tuple,first))),6)
        self.assertIsNone(evaluate.expected_hits(0,0,2))
        self.assertEqual(evaluate.expected_hits(3,2,4),2)

    def test_same_b_is_counted_once_and_time_cutoff(self):
        hits=[(1,1),(2,1),(3,4)]
        stats=evaluate.outcomes(hits,set(hits),2,dict.fromkeys(hits,3),2,7)
        self.assertEqual((stats["hits"],stats["distinct_b"],stats["timed_hits"]),(2,1,1))
        self.assertEqual(stats["first"],1)
        self.assertEqual(stats["recall"],2/3)
        stats=evaluate.outcomes(hits,set(),2)
        self.assertEqual(stats["found"],0)
        self.assertIsNone(stats["first"])
        self.assertIsNone(stats["recall"])

    def test_invalid_response_is_zero_not_replaced(self):
        row=evaluate.outcomes(None,{(2,3)},2)
        self.assertEqual((row["hits"],row["failed"]),(0,1))

    def test_macro_weights_families_and_keeps_zero_hits(self):
        def record(f,hits,primary=1):
            fields=dict.fromkeys(evaluate.METRICS,0)
            fields.update(hits=hits,first=None,primary=primary,family=f,budget=2,method="m")
            return fields
        rows=[record("a",2),record("a",2),record("b",0),record("b",2,0)]
        self.assertEqual(evaluate.macro(rows)[0]["hits"],1)
        self.assertEqual(evaluate.macro(rows,"a")[0]["hits"],0)
        self.assertIsNone(evaluate.macro(rows)[0]["first"])

    def test_holdout_evaluator_requires_lock(self):
        with TemporaryDirectory() as d, patch.object(evaluate,"load_truth") as truth:
            with self.assertRaisesRegex(ValueError,"No sealed"):
                evaluate.evaluate(d,"holdout")
            truth.assert_not_called()


class SealTests(unittest.TestCase):
    def test_model_output_validation(self):
        req={"candidates":[{"id":"a"},{"id":"z"}]}
        meta={"group":"g","requests":{"code":{"sha256":"dig"}},"id_to_a_b":{"a":[1,2],"z":[3,4]}}
        row=dict(group="g",arm="code",attempts=1,request_sha256="dig",input_tokens=2,output_tokens=1,
                 wall_ms=1,prepare_ms=1,cost=0,text='{"ranking":["z","a"]}',error=None)
        self.assertEqual(freeze.response(req,meta,"code",row)["order"],[[3,4],[1,2]])
        for text in ('{}','{"ranking":["a","a"]}','{"ranking":["z","a"],"ranking":["a","z"]}'):
            answer=freeze.response(req,meta,"code",dict(row,text=text))
            self.assertIsNone(answer["order"])
            self.assertEqual(answer["failure"],"invalid_response")
        with self.assertRaises(ValueError):
            freeze.response(req,meta,"code",dict(row,attempts=2))
        with self.assertRaises(ValueError):
            freeze.response(req,meta,"code",dict(row,input_tokens=3501))
        skip=freeze.response(req,meta,"code",dict(row,input_tokens=3501,attempts=0,text=""))
        self.assertEqual(skip["failure"],"overlength")

    def test_missing_lock_tampering_and_overwrite(self):
        with TemporaryDirectory() as d,patch.object(freeze,"snapshot") as snap:
            root=Path(d)
            snap.return_value={"files":{"file":"hash"},"models":[],"with_model":False}
            freeze.seal(root,False,"fixture")
            with self.assertRaises(ValueError):
                freeze.seal(root,False,"duplicate")
            snap.return_value={"files":{"file":"other"},"models":[],"with_model":False}
            with self.assertRaisesRegex(ValueError,"Locked methods"):
                freeze.verify_lock(root)
            (root/"lock.json").write_text("{}")
            with self.assertRaisesRegex(ValueError,"Changed lock"):
                freeze.verify_lock(root)
