"""Offline tests of the API accounting amendment, with no model dependencies."""
from hashlib import sha256
from unittest import TestCase
from api_usage import normalized, summary


def sample(**kw):
    text = '{"ranking":["a"]}'
    return dict(dict(text=text, response_sha256=sha256(text.encode()).hexdigest(),
                     usage_reported=True, input_tokens=3500, output_tokens=1024,
                     reasoning_tokens=768, error="overlength"), **kw)


class AccountingTests(TestCase):
    def test_two_caps_and_raw_immutability(self):
        raw = sample()
        result = summary([{}], [raw], lambda _, r: r["error"] or "valid")
        self.assertEqual((result["visible"], result["reasoning"]), (256, 768))
        self.assertEqual(result["counts"], {"valid": 1})
        self.assertEqual(result["over_total_cap"], 1)
        self.assertEqual((raw["output_tokens"], raw["error"]), (1024, "overlength"))

    def test_input_and_visible_limits(self):
        for row in (sample(input_tokens=3501), sample(reasoning_tokens=767),
                    sample(reasoning_tokens=None)):
            self.assertEqual(normalized(row)["error"], "overlength")

    def test_failures_are_never_repaired(self):
        raw = sample(usage_reported=False, error="http_429", output_tokens=0,
                     reasoning_tokens=None)
        result = summary([{}], [raw], lambda _, r: r["error"])
        self.assertEqual((result["counts"], result["usage_records"]), ({"http_429": 1}, 0))
        self.assertEqual(result["input_tokens"], 0)
        self.assertEqual(normalized(sample(error="timeout"))["error"], "timeout")

    def test_reject_bad_telemetry_or_tampering(self):
        for row in (sample(reasoning_tokens=-1), sample(reasoning_tokens=1025),
                    sample(reasoning_tokens=True), sample(text="changed")):
            with self.assertRaises(ValueError):
                normalized(row)
