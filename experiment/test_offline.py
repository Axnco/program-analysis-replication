"""Tiny fake backend for the offline runner's length rules; no paper predictions."""
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from hashlib import sha256
import os
import json

import offline_model as runner


class Inputs(dict):
    def __init__(self,n):
        super().__init__(input_ids=SimpleNamespace(shape=(1,n)))
    def to(self,device):
        return self


class Tokenizer:
    chat_template="fixture"
    def apply_chat_template(self,msgs,**kwargs):
        return msgs[1]["content"]
    def __call__(self,text,**kwargs):
        return Inputs(int(text))
    def decode(self,ids,**kwargs):
        return "invalid"


class Dummy:
    config=SimpleNamespace(max_position_embeddings=4096)
    def to(self,x):
        return self
    def eval(self):
        return self
    def generate(self,**kw):
        raise RuntimeError("expected test failure")


class LocalTests(TestCase):
    def test_skips_long_inputs_and_does_not_retry(self):
        with TemporaryDirectory() as d:
            root=Path(d)
            (root/"dev").mkdir()
            (root/"weights").mkdir()
            (root/"weights/w.safetensors").write_text("unit test")
            (root/"prompt.txt").write_text("test")
            cfg={"prompt_sha256":runner.digest(root/"prompt.txt"),"dev":[]}
            for arm,n in [("code",3500),("state",3501)]:
                name="dev/"+arm+".json"
                (root/name).write_text(str(n))
                cfg["dev"].append(dict(group="toy",arm=arm,file=name,request_sha256=runner.digest(root/name)))
            (root/"packet.json").write_text(json.dumps(cfg))
            transformers=SimpleNamespace(__version__="test",
                AutoTokenizer=SimpleNamespace(from_pretrained=lambda *a,**kw:Tokenizer()),
                AutoModelForCausalLM=SimpleNamespace(from_pretrained=lambda *a,**kw:Dummy()))
            torch=SimpleNamespace(__version__="test",inference_mode=nullcontext)
            with patch.dict("sys.modules",torch=torch,transformers=transformers),patch.dict(os.environ):
                runner.run_local(root,root/"model","dev",root/"weights","cpu")
                with self.assertRaisesRegex(ValueError,"existing log"):
                    runner.run_local(root,root/"model","dev",root/"weights","cpu")
            log=list(map(json.loads,(root/"model/dev.jsonl").read_text().splitlines()))
            self.assertEqual([(r["attempts"],r["error"]) for r in log],[(1,"RuntimeError"),(0,"overlength")])
            (root/"dev/state.json").write_text("changed")
            with self.assertRaisesRegex(ValueError,"Unexpected payload"):
                runner.packet(root,"dev")
