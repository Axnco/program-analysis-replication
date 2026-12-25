"""Prepare paired, offline RQ4 smoke requests. Only prompt.txt and a single
request JSON may be sent to a model. Keep the manifest on the evaluator side.
"""
import csv
import hashlib
import itertools
import json
import random
import re
from difflib import SequenceMatcher
from pathlib import Path

from build import PLAN, ROOT, sha, write_json
from generator import render


BASE = 2251
SLOTS = {(a, 0) for a in range(4)} | {(0, b) for b in range(1, 5)}
BLOCKS = set(itertools.product(("F1", "F2", "F3", "F4"), ("points", "ranges")))


def read_singles(path, seeds):
    records = {seed: {} for seed in seeds}
    with path.open(encoding="utf-8") as f:
        for line in f:
            r = json.loads(line)
            key = r["a"], r["b"]
            if (r["seed"] not in records or key not in SLOTS or r["k"] != 1 or
                    key in records[r["seed"]] or any(r[k] not in (0, 1) for k in ("fp", "fn"))):
                raise ValueError("unexpected or duplicate single")
            records[r["seed"]][key] = r
    if any(set(rows) != SLOTS for rows in records.values()):
        raise ValueError("missing single records")
    return records


def eligible(rows):
    good = {slot for slot, r in rows.items() if not r["fp"] and not r["fn"]}
    if (0, 0) not in good:
        return []
    return [(a, b) for a in range(1, 4) for b in range(1, 5)
            if (a, 0) in good and (0, b) in good]


def edits(source, target):
    """All offsets refer to the unchanged P. Apply from right to left."""
    # Keep a function's closing brace with its last statement so an inserted
    # wrapper appears as a whole function, even with identical brace lines.
    p, q = (re.findall(r"[^\n]*\n(?:}\n)?", text) for text in (source, target))
    result = []
    for tag, i, j, u, v in SequenceMatcher(None, p, q, autojunk=False).get_opcodes():
        if tag != "equal":
            result.append({"offset0_in_source": len("".join(p[:i])),
                           "old": "".join(p[i:j]), "new": "".join(q[u:v])})
    check = source
    for e in reversed(result):
        i = e["offset0_in_source"]
        check = check[:i] + e["new"] + check[i + len(e["old"]):]
    if not result or check != target:
        raise ValueError("patch does not recover a distinct verified single")
    return result


def operations(program):
    ops = []
    for rhs in re.findall(r"let [huy] = ([^;]+);", program):
        if rhs == "calc(z)":
            ops.append("scalar_call")
        elif " " not in rhs:
            ops.append("literal" if rhs.isdigit() else "copy")
        else:
            left, op, right = rhs.split()
            ops.append("_".join(("literal" if left.isdigit() else "var",
                                 {"+": "plus", "-": "minus"}[op],
                                 "literal" if right.isdigit() else "var")))
    return ops


def state(program, events):
    """Retain only probe bounds and relevant helper summaries, never raw logs."""
    contexts = {}
    helpers = {}
    check_fn = "fn check(" in program
    check_guards = []
    for e in sorted(events, key=lambda item: (item["function"], item["calls"])):
        name, kind = e["function"], e["event"]
        if name in ("calc", "choose") and kind == "entry":
            helpers.setdefault(name, []).append(e.get("returns"))
        if name == "check" and kind == "guard":
            check_guards.append(e)
        if check_fn and name == "probe" and kind == "call" and "y" in e["vars"]:
            kind = "call_check"
        if name == "probe" and kind in ("entry", "guard", "assign_y", "call_check"):
            ctx = contexts.setdefault(tuple(e["calls"]), {})
            if kind in ctx:
                raise ValueError("ambiguous context")
            ctx[kind] = e
    expected = {"entry", "assign_y", "call_check" if check_fn else "guard"}
    if not contexts or any(set(c) != expected for c in contexts.values()):
        raise ValueError("incomplete probe trace")
    if check_fn:
        # A shared check(z, y) call has its own merged context. Never attach
        # that single guard to the individual pre-call probe contexts.
        if len(check_guards) != 1:
            raise ValueError("expected one check context at k=1")
        g = check_guards[0]
        before = [{"z_before_y": c["assign_y"]["vars"].get("z"),
                   "z": c["call_check"]["vars"].get("z"),
                   "y": c["call_check"]["vars"].get("y")} for c in contexts.values()]
        return {"entry_contexts": len(contexts), "op": operations(program),
                "probe_before_check": before, "check_entry_contexts": len(check_guards),
                "at_check": [{"z": g["vars"].get("z"), "y": g["vars"].get("y"),
                              "relation": g.get("relation")}],
                "scalar_returns": helpers or None}
    checks = []
    for ctx in contexts.values():
        g = ctx["guard"]
        checks.append({"z_before_y": ctx["assign_y"]["vars"].get("z"),
                       "z": g["vars"].get("z"), "y": g["vars"].get("y"),
                       "relation": g.get("relation")})
        if "let t =" in program:
            checks[-1]["t"] = g["vars"].get("t")
    return {"entry_contexts": len(contexts), "op": operations(program),
            "at_check": checks, "scalar_returns": helpers or None}


def make_pair(seed, rows, programs, base=BASE):
    pairs = eligible(rows)
    rng = random.Random(hashlib.sha256(f"{base}:{seed}".encode()).digest())
    rng.shuffle(pairs)
    # Randomize both aliases and order. Mapping by sorted slot alone would
    # leave insertion order in the JSON as a stable transformation index.
    def aliases(indices, alphabet):
        order = sorted(indices)
        rng.shuffle(order)
        return dict(zip(order, rng.sample(alphabet, len(order))))

    calls = aliases({a for a, b in pairs}, "LMN")
    assignments = aliases({b for a, b in pairs}, "JKRS")
    ids = rng.sample(range(100), len(pairs))
    key = {f"V{i:02d}": (a, b) for i, (a, b) in zip(ids, pairs)}
    p = programs[0, 0]
    guards = re.findall(r"if \(([^()]+)\) \{ abort; \}", p)
    if len(guards) != 2 or not re.fullmatch(r"(?:[yt] [-+] z|z - [yt]) (?:!=|>) -?\d+", guards[0]):
        raise ValueError("unexpected target")
    code = {"domain": "octagon", "k": 1, "source": p, "target_predicate": guards[0],
            "calls": {name: edits(p, programs[a, 0]) for a, name in calls.items()},
            "assignments": {name: edits(p, programs[0, b]) for b, name in assignments.items()},
            "candidates": [{"id": v, "call": calls[a], "assignment": assignments[b]}
                           for v, (a, b) in key.items()]}

    def summary(a, b):
        return state(programs[a, b], rows[a, b]["events"])

    states = {"P": summary(0, 0),
              "calls": {name: summary(a, 0) for a, name in calls.items()},
              "assignments": {name: summary(0, b) for b, name in assignments.items()}}
    return code, dict(code, single_states=states), key


def verified_sources(dataset, plan):
    validation = json.loads((dataset / "validation.json").read_text(encoding="utf-8"))
    if (validation["status"] != "passed" or
            validation["dependencies"]["generator.py"] != sha(ROOT / "generator.py") or
            validation["dependencies"]["seed_plan.csv"] != sha(PLAN / "seed_plan.csv")):
        raise ValueError("missing or stale equivalence validation")
    # versions.jsonl is a generation manifest, with no analysis results.
    versions = dataset / "versions.jsonl"
    if sha(versions) != validation["versions_sha256"]:
        raise ValueError("stale source manifest")
    programs = {seed: {} for seed in plan}
    with versions.open(encoding="utf-8") as f:
        for line in f:
            r = json.loads(line)
            seed, a, b = r["seed"], r["a"], r["b"]
            if seed not in plan or (a, b) not in SLOTS:
                continue
            name = f"programs/{seed}/A{a}B{b}.fdulang"
            if (r["split"] != "dev" or r["verified"] is not True or
                    (a, b) in programs[seed] or r["file"] != name or
                    sha(dataset / name) != r["sha256"]):
                raise ValueError("unverified or duplicate single")
            source = (dataset / name).read_text(encoding="utf-8")
            # The canonical grammar emits fixed names, ASCII and no comments.
            if source != render(plan[seed], a, b) or not source.isascii() or "/" in source:
                raise ValueError("noncanonical program")
            programs[seed][a, b] = source
    if any(set(p) != SLOTS for p in programs.values()):
        raise ValueError("missing program")
    return programs


def prepare(dataset: Path, singles: Path, out: Path):
    with (PLAN / "seed_plan.csv").open(encoding="utf-8", newline="") as f:
        plan = {r["planned_id"]: r for r in csv.DictReader(f) if r["split"] == "dev"}
    if len(plan) != 48 or {(r["family"], r["layout"]) for r in plan.values()} != BLOCKS:
        raise ValueError("unexpected development plan")
    rows = read_singles(singles, plan)
    programs = verified_sources(dataset, plan)
    chosen = {}
    for seed, r in plan.items():
        if eligible(rows[seed]):
            chosen.setdefault((r["family"], r["layout"]), seed)
    if set(chosen) != BLOCKS:
        raise ValueError("a development block has no eligible seed")
    prompt = (PLAN / "llm" / "prompt.txt").read_bytes()
    digest = lambda data: hashlib.sha256(data).hexdigest()
    files = {"prompt.txt": prompt}
    manifest = {"stage": "dev_smoke", "base": BASE, "prompt_sha256": digest(prompt),
                "singles_sha256": sha(singles), "validation_sha256": sha(dataset / "validation.json"),
                "generator_sha256": sha(Path(__file__)), "tokenizer_check_required": True,
                "input_token_cap": 3500, "output_token_cap": 256, "pairs": []}
    for seed in chosen.values():
        code, with_state, mapping = make_pair(seed, rows[seed], programs[seed])
        if len(mapping) < 2:
            raise ValueError("single candidate, no model request permitted")
        group = digest(f"dev:{BASE}:{seed}".encode())[:12]
        pair = {"seed": seed, "group": group, "id_to_a_b": mapping, "requests": {}}
        for arm, data in (("code", code), ("state", with_state)):
            raw = json.dumps(data, separators=(",", ":"), allow_nan=False).encode()
            path = f"requests/{group}_{arm}.json"
            files[path] = raw
            pair["requests"][arm] = {"file": path, "sha256": digest(raw),
                                     "bytes_with_prompt": len(raw) + len(prompt),
                                     "chars_with_prompt": len(raw) + len(prompt.decode())}
        manifest["pairs"].append(pair)
    if len(files) != 17:
        raise ValueError("request count mismatch")
    (out / "requests").mkdir(parents=True, exist_ok=True)
    for path, data in files.items():
        (out / path).write_bytes(data)
    write_json(out / "manifest.json", manifest)
    return manifest


if __name__ == "__main__":
    root = ROOT / "out"
    info = prepare(root / "dataset", root / "diagnostics" / "singles.jsonl", root / "llm_dev")
    print("Dev-only request pairs:", len(info["pairs"]))
    print("Candidates per pair:", [len(p["id_to_a_b"]) for p in info["pairs"]])
