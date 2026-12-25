"""Frozen RQ4 ranking rules. Only fit_history opens a results table.

Input candidate order is the common random permutation for the current round.
No rule samples again or updates itself from the outcome of a joint analysis.
"""
import csv
import re
from collections import Counter
from pathlib import Path


_SEED = re.compile(r"(F[1-8])_(?:points|ranges)_(z_plus_c|z_minus_c|c_minus_z)_([25])")
# Structural Hamming coordinates: added depth, shared wrapper, operation
# sequence, scalar summary. B4 is distinguished from a simple copy in B2.
_CALL = {1: (1, True), 2: (2, True), 3: (1, False)}
_ASSIGN = {1: ("variable", False), 2: ("copy_offset", False),
           3: ("scalar_call", True), 4: ("expand_offset", False)}


def _seed(seed):
    match = _SEED.fullmatch(seed)
    if not match:
        raise ValueError(f"unregistered seed {seed!r}")
    return match[1], match[2], int(match[3])


def fit_history(dev_quartets: Path, exclude_family=None):
    """Laplace rates by (a,b,expression) and, as a fallback, by (a,b)."""
    hits, total = Counter(), Counter()
    seen = set()
    with dev_quartets.open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream):
            family, form, _ = _seed(row["seed"])
            if family != row["family"] or family not in ("F1", "F2", "F3", "F4"):
                raise ValueError("history requires development families only")
            if family == exclude_family or row["domain"] != "octagon" or row["k"] != "1":
                continue
            a, b = int(row["a"]), int(row["b"])
            key = row["seed"], a, b
            if a not in _CALL or b not in _ASSIGN or key in seen:
                raise ValueError(f"invalid or duplicate primary quartet {key}")
            seen.add(key)
            if row["status"] != "ok" or row["pattern"] not in ("0000", "0001"):
                continue
            for group in ((a, b, form), (a, b)):
                total[group] += 1
                hits[group] += row["pattern"] == "0001"
    return {group: (hits[group] + 1) / (n + 2) for group, n in total.items()}


def _probe(row):
    # F5's check may have a single merged guard even when probe has two
    # contexts. Match probe entry and assignment by call string, never guard.
    entries, bounds = set(), {}
    for event in row["events"]:
        if event["function"] != "probe" or event["event"] not in ("entry", "assign_y"):
            continue
        ctx = tuple(event["calls"])
        if event["event"] == "entry":
            if ctx in entries:
                raise ValueError("duplicate probe entry")
            entries.add(ctx)
        else:
            z = event["vars"].get("z")
            if (ctx in bounds or not z or len(z) != 2 or
                    not all(type(x) is int for x in z) or z[0] > z[1]):
                raise ValueError("missing, duplicate or invalid probe z interval")
            bounds[ctx] = tuple(z)
    if not entries or entries != bounds.keys():
        raise ValueError("probe entry and assign_y contexts do not match")
    widths = [hi - lo for lo, hi in bounds.values()]
    return len(entries), max(widths), tuple(bounds.values())


def _possible(family, form, c, b, z):
    """One local approximation per A context, without constructing AB."""
    if b == 2:
        # u=z and a literal offset preserve the target equality, including
        # argument binding in F5 and the constant offset in F7.
        return False
    lo, hi = z
    u, v = lo, hi
    if b == 4:
        # h=z+z; u=h-z. Interval subtraction forgets the correlation.
        u, v = 2 * lo - hi, 2 * hi - lo
    # For B1 the second operand has singleton bounds. For B3 only the
    # scalar range of calc for this local input survives the return.
    if form == "z_plus_c":
        yl, yh = u + c, v + c
    elif form == "z_minus_c":
        yl, yh = u - c, v - c
    else:
        yl, yh = c - v, c - u
    rhs = c
    if family == "F7":
        yl, yh = yl + 2, yh + 2
        rhs += -2 if form == "z_minus_c" else 2
    if form == "z_plus_c":
        relation = yl - hi, yh - lo
    elif form == "z_minus_c":
        relation = lo - yh, hi - yl
    else:
        relation = yl + lo, yh + hi
    if family == "F8":
        return relation[1] > c + 2
    return relation != (rhs, rhs)


def features(seed, a, b, singles):
    """Evaluate the predeclared mechanism for one eligible candidate."""
    family, form, c = _seed(seed)
    if a not in _CALL or b not in _ASSIGN:
        raise ValueError("unknown transformation")
    p_count, p_width, _ = _probe(singles[0, 0])
    count, width, intervals = _probe(singles[a, 0])
    m = int(count < p_count)
    w = int(width > p_width)
    loss = int(b in (1, 3, 4))
    v = int(any(_possible(family, form, c, b, z) for z in intervals))
    return dict(M=m, W=w, L=loss, V=v, score=4*v + 2*w*loss + m*loss)


def _greedy(pairs, priority):
    # max returns the first item on ties, preserving the common random order.
    remaining, chosen = list(pairs), []
    seen_a, seen_b = set(), set()
    while remaining:
        def key(pair):
            a, b = pair
            return priority(pair, a not in seen_a, b not in seen_b, chosen)

        pair = max(remaining, key=key)
        remaining.remove(pair)
        chosen.append(pair)
        seen_a.add(pair[0])
        seen_b.add(pair[1])
    return chosen


def rank(seed: str, pairs: list[tuple[int, int]], singles: dict, history):
    """Return three complete permutations. The caller has filtered P/A/B."""
    if len(pairs) != len(set(pairs)):
        raise ValueError("duplicate candidate")
    _, form, _ = _seed(seed)
    scores = {p: features(seed, *p, singles)["score"] for p in pairs}
    structure = {(a, b): _CALL[a] + _ASSIGN[b] for a, b in pairs}

    def diversity(p, new_a, new_b, chosen):
        def distance(q):
            return sum(i != j for i, j in zip(structure[p], structure[q]))
        return new_a + new_b, min(map(distance, chosen), default=0)

    def mechanism(p, new_a, new_b, chosen):
        return scores[p], new_b

    def frequency(p):
        return history.get((*p, form), history.get(p, 0.5))

    return dict(diversity=_greedy(pairs, diversity),
                history=sorted(pairs, key=frequency, reverse=True),
                mechanism=_greedy(pairs, mechanism))
