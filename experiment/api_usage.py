"""API adapter for the predeclared visible-output budget; preserve raw usage."""
from hashlib import sha256
from collections import Counter
import json


def normalized(row):
    # The gateway reports completion_tokens INCLUDING reasoning. Subtract
    # only an explicitly reported nonnegative reasoning_tokens field.
    r=dict(row)
    if r["usage_reported"]:
        hidden=r["reasoning_tokens"]
        if hidden is None:
            hidden=0
        if type(hidden)!=int or not 0<=hidden<=r["output_tokens"]:
            raise ValueError("Inconsistent reasoning-token telemetry")
        r["output_tokens"]-=hidden
        if r["error"]=="overlength" and r["input_tokens"]<=3500 and r["output_tokens"]<=256:
            r["error"]=None
    if r["response_sha256"]!=sha256(r["text"].encode()).hexdigest():
        raise ValueError("Response digest mismatch")
    return r


def summary(items,results,check):
    checked=[normalized(r) for r in results]
    status=[check(item,row) for item,row in zip(items,checked)]
    if len(status)!=len(results):
        raise ValueError("Unexpected output count")
    valid=[r for r in checked if r["usage_reported"]]
    return dict(rows=len(checked),counts=dict(Counter(status)),usage_records=len(valid),
                input_tokens=sum(r["input_tokens"] for r in valid),
                visible=sum(r["output_tokens"] for r in valid),
                reasoning=sum(r["reasoning_tokens"] or 0 for r in valid),
                over_total_cap=sum(r["output_tokens"]>256 for r in results),
                max_input=max((r["input_tokens"] for r in valid),default=None),
                max_visible=max((r["output_tokens"] for r in valid),default=None))
