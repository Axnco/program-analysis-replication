"""Exact relation controls for the R1 input/output ranges.

This module compares true pairs with Cartesian products of valid inputs and
observed return values.  It is a mathematical control only.  It does not
render programs or invoke the static analyzer.
"""

from __future__ import annotations

import argparse
import csv
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

try:
    from cases import CASES
except ImportError:  # pragma: no cover - package-style import
    from .cases import CASES


def real_value(case_name: str, x: int) -> int:
    if case_name == "curl":
        return x - 32 if 97 <= x <= 122 else x
    if case_name == "lua":
        if 48 <= x <= 57:
            return x - 48
        if 65 <= x <= 70:
            return x - 55
        if 97 <= x <= 102:
            return x - 87
    if case_name == "uv":
        return x if x <= 0 else 0 - x
    if case_name == "stb":
        if x < 0:
            return 0
        if x > 255:
            return 255
        return x
    raise ValueError(f"invalid input {x} for {case_name}")


def _property_holds(case_name: str, prop_id: str, x: int, r: int) -> bool:
    if case_name == "curl":
        return {
            "p1": r <= x,
            "p2": r >= x - 32,
            "p3": not (97 <= x <= 122) or r < x,
        }[prop_id]
    if case_name == "lua":
        return {
            "p1": r <= x - 48,
            "p2": r >= x - 87,
            "p3": not (48 <= x <= 57) or r == x - 48,
        }[prop_id]
    if case_name == "uv":
        return {
            "p1": r <= x,
            "p2": r + x <= 0,
            "p3": x <= 0 or r + x == 0,
        }[prop_id]
    if case_name == "stb":
        return {
            "p1": r - x <= 255,
            "p2": x - r <= 255,
            "p3": not (0 <= x <= 255) or r == x,
        }[prop_id]
    raise ValueError(f"unknown case {case_name}")


def _antecedent(case_name: str, prop_id: str, x: int) -> bool:
    if prop_id != "p3":
        return False
    return {
        "curl": 97 <= x <= 122,
        "lua": 48 <= x <= 57,
        "uv": x > 0,
        "stb": 0 <= x <= 255,
    }[case_name]


def _p3_range(case_name: str) -> str:
    return {
        "curl": "97..122",
        "lua": "48..57",
        "uv": "1..4095",
        "stb": "0..255",
    }[case_name]


def _inputs(rng: Tuple[int, int]) -> List[int]:
    return list(range(rng[0], rng[1] + 1))


def _pairs(case: Dict, rng: Optional[Tuple[int, int]] = None) -> List[Tuple[int, int]]:
    inputs = _inputs(rng) if rng is not None else [
        x for lo, hi in case["ranges"] for x in range(lo, hi + 1)
    ]
    return [(x, real_value(case["name"], x)) for x in inputs]


def _first_violation(
    case: Dict,
    prop: Dict,
    inputs: Sequence[int],
    values: Sequence[int],
    origins: Dict[int, List[int]],
) -> Optional[Tuple[int, int, int]]:
    if prop["id"] == "p3":
        # A conditional relation has a separate antecedent for every valid
        # input.  Check both value extrema for each such input.  This is
        # complete here because each p3 consequent is an equality or a
        # monotone affine comparison in r.
        for target_x in inputs:
            if not _antecedent(case["name"], "p3", target_x):
                continue
            for wrong_r in (min(values), max(values)):
                if not _property_holds(case["name"], prop["id"], target_x, wrong_r):
                    source_x = origins[wrong_r][0]
                    if real_value(case["name"], source_x) != wrong_r:
                        raise AssertionError("witness return value is not observed")
                    return target_x, wrong_r, source_x
        return None

    # p1 and p2 are affine inequalities. Their extrema over a Cartesian
    # product occur at endpoint values, so four endpoint pairs suffice.
    for x in (min(inputs), max(inputs)):
        for wrong_r in (min(values), max(values)):
            if not _property_holds(case["name"], prop["id"], x, wrong_r):
                source_x = origins[wrong_r][0]
                if real_value(case["name"], source_x) != wrong_r:
                    raise AssertionError("witness return value is not observed")
                return x, wrong_r, source_x
    return None


def _row(case: Dict, prop: Dict, scope: str, pairs: Sequence[Tuple[int, int]]) -> Dict[str, object]:
    inputs = [x for x, _ in pairs]
    values = sorted({r for _, r in pairs})
    origins: Dict[int, List[int]] = {}
    for x, r in pairs:
        origins.setdefault(r, []).append(x)
    actual_ok = all(_property_holds(case["name"], prop["id"], x, r) for x, r in pairs)
    violation = _first_violation(case, prop, inputs, values, origins)
    if not actual_ok:
        raise AssertionError(f"true pair violates {case['name']} {prop['id']}")
    row: Dict[str, object] = {
        "case": case["name"],
        "property": prop["id"],
        "formula": prop["formula"],
        "scope": scope,
        "input_lo": min(inputs),
        "input_hi": max(inputs),
        "input_count": len(inputs),
        "r_min": min(values),
        "r_max": max(values),
        "distinct_r_count": len(values),
        "actual_pair_count": len(pairs),
        "actual_pairs_hold": int(actual_ok),
        "cartesian_pair_count": len(inputs) * len(values),
        "cartesian_pairs_hold": int(violation is None),
        "cartesian_violation": int(violation is not None),
        "wrong_x": "" if violation is None else violation[0],
        "wrong_r": "" if violation is None else violation[1],
        "wrong_r_source_x": "" if violation is None else violation[2],
        "p3_valid_range": _p3_range(case["name"]),
        "p3_support": sum(_antecedent(case["name"], "p3", x) for x in inputs),
    }
    return row


def rows() -> List[Dict[str, object]]:
    output: List[Dict[str, object]] = []
    for case in CASES:
        for prop in case["properties"]:
            output.append(_row(case, prop, "global", _pairs(case)))
            for index, rng in enumerate(case["ranges"]):
                output.append(_row(case, prop, f"segment{index}", _pairs(case, rng)))
    return output


FIELDNAMES = [
    "case", "property", "formula", "scope", "input_lo", "input_hi",
    "input_count", "r_min", "r_max", "distinct_r_count", "actual_pair_count",
    "actual_pairs_hold", "cartesian_pair_count", "cartesian_pairs_hold",
    "cartesian_violation", "wrong_x", "wrong_r", "wrong_r_source_x",
    "p3_valid_range", "p3_support",
]


def write_csv(output: Path) -> None:
    if output.exists():
        raise FileExistsError(f"refusing to overwrite {output}")
    with output.open("x", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=FIELDNAMES)
        writer.writeheader()
        writer.writerows(rows())


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args(argv)
    write_csv(args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
