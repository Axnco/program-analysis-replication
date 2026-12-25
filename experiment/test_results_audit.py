from unittest import TestCase
from hashlib import sha256
from results_audit import parse


class IndependentReplayTests(TestCase):
    def test_strict_independent_parser(self):
        mapping = {'X':[1,4], 'Y':[2,1]}
        def score(text, **override):
            row = dict(attempts=1, status=200, usage_reported=True, finish_reason='stop',
                       input_tokens=1050, output_tokens=790, reasoning_tokens=757,
                       text=text, response_sha256=sha256(text.encode()).hexdigest())
            row.update(override)
            return parse(row,mapping)
        good = '{"ranking":["Y","X"]}'
        self.assertEqual(score(good), [[2,1],[1,4]])
        for text in ('{}', '{"ranking":"XY"}', '{"ranking":["X","X"]}',
                     '{"ranking":["X"]}', '{"ranking":["Y","X"],"ranking":["X","Y"]}',
                     '{"ranking":["X","Y"],"comment":1}', '{"ranking":["Y","Z"]}'):
            self.assertIsNone(score(text))
        for kw in (dict(status=429),dict(finish_reason='length'),dict(input_tokens=3501),
                   dict(usage_reported=False),dict(output_tokens=1024)):
            self.assertIsNone(score(good, **kw))
        for kw in (dict(attempts=2),dict(response_sha256='bad')):
            with self.assertRaises(ValueError):
                score(good, **kw)
