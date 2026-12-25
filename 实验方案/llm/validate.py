"""Check the ranked list without opening combined outcomes. No third-party packages."""
from pathlib import Path
import json
import sys


def unique_keys(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError("duplicate JSON key")
    return dict(pairs)


def validate(request, raw):
    data = json.loads(raw, object_pairs_hook=unique_keys)
    if not isinstance(data, dict) or set(data) != {"ranking"}:
        raise ValueError("expected one ranking field")
    ranking = data["ranking"]
    ids = [c["id"] for c in request["candidates"]]
    if not ids or len(ids) != len(set(ids)):
        raise ValueError("invalid request identifiers")
    if not isinstance(ranking, list) or not all(type(v) is str for v in ranking):
        raise ValueError("ranking must be a list of strings")
    if len(ranking) != len(ids) or set(ids) != set(ranking):
        raise ValueError("ranking must be an exact permutation of candidate ids")
    return ranking


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("usage: python3 validate.py REQUEST.json RESPONSE.json")
    print(json.dumps(validate(json.loads(Path(sys.argv[1]).read_text()), Path(sys.argv[2]).read_text())))
