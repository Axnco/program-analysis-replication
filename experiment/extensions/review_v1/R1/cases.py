"""Source-level case generator for the R1 relation-property experiment.

The cases describe the mathematical input partitions and properties.  The
wrapper and dedup panels are deliberately generated here, so the harness can
keep the native computation separate from the experiment-provided shell.
"""

from __future__ import annotations

from typing import Dict, Iterable, List, Sequence


PANELS = ("wrapper", "dedup")
VARIANTS = ("P", "A", "B", "AB")


CASES = [
    {
        "name": "curl",
        "ranges": [(0, 96), (97, 122), (123, 127)],
        "properties": [
            {"id": "p1", "formula": "r<=x", "witness": 97},
            {"id": "p2", "formula": "r>=x-32", "witness": 97},
            {"id": "p3", "formula": "97<=x<=122 => r<x", "witness": 97},
        ],
        "witness": 97,
    },
    {
        "name": "lua",
        "ranges": [(48, 57), (65, 70), (97, 102)],
        "properties": [
            {"id": "p1", "formula": "r<=x-48", "witness": 65},
            {"id": "p2", "formula": "r>=x-87", "witness": 65},
            {"id": "p3", "formula": "48<=x<=57 => r==x-48", "witness": 65},
        ],
        "witness": 65,
    },
    {
        "name": "uv",
        "ranges": [(-4095, 0), (1, 4095)],
        "properties": [
            {"id": "p1", "formula": "r<=x", "witness": 1},
            {"id": "p2", "formula": "r+x<=0", "witness": 1},
            {"id": "p3", "formula": "x>0 => r+x==0", "witness": 1},
        ],
        "witness": 1,
    },
    {
        "name": "stb",
        "ranges": [(-255, -1), (0, 255), (256, 510)],
        "properties": [
            {"id": "p1", "formula": "r-x<=255", "witness": 255},
            {"id": "p2", "formula": "x-r<=255", "witness": 255},
            {"id": "p3", "formula": "0<=x<=255 => r==x", "witness": 255},
        ],
        "witness": 255,
    },
]


_CALC_LINES = {
    "curl": (
        "let r = x;",
        "if (x > 96) {",
        "    if (x <= 122) {",
        "        r = x - 32;",
        "    }",
        "}",
    ),
    "lua": (
        "let r = 0;",
        "if (x >= 48) {",
        "    if (x <= 57) {",
        "        r = x - 48;",
        "    } else {",
        "        if (x >= 65) {",
        "            if (x <= 70) {",
        "                r = x - 55;",
        "            } else {",
        "                if (x >= 97) {",
        "                    if (x <= 102) {",
        "                        r = x - 87;",
        "                    } else {",
        "                        halt;",
        "                    }",
        "                } else {",
        "                    halt;",
        "                }",
        "            }",
        "        } else {",
        "            halt;",
        "        }",
        "    }",
        "} else {",
        "    halt;",
        "}",
    ),
    "uv": (
        "let r = x;",
        "if (x > 0) {",
        "    r = 0 - x;",
        "}",
    ),
    "stb": (
        "let r = x;",
        "if (x < 0) {",
        "    r = 0;",
        "} else {",
        "    if (x > 255) {",
        "        r = 255;",
        "    }",
        "}",
    ),
}


def _indent(lines: Iterable[str], amount: int = 4) -> str:
    prefix = " " * amount
    return "\n".join(prefix + line for line in lines)


def _validate(case: Dict, prop: Dict, panel: str, variant: str) -> None:
    if panel not in PANELS:
        raise ValueError(f"unknown panel: {panel}")
    if variant not in VARIANTS:
        raise ValueError(f"unknown variant: {variant}")
    if case not in CASES:
        raise ValueError("case must be one of CASES")
    if prop not in case["properties"]:
        raise ValueError("property must belong to case")


# Keep the lookup keyed by the exact function name while keeping the public
# property records compact and easy to serialize.
_relation_guard_map = {
    "curl": {
        "p1": ("if (r > x) { abort; }",),
        "p2": ("if (r < x - 32) { abort; }",),
        "p3": ("if (x >= 97) {", "    if (x <= 122) {", "        if (r >= x) { abort; }", "    }", "}"),
    },
    "lua": {
        "p1": ("if (r > x - 48) { abort; }",),
        "p2": ("if (r < x - 87) { abort; }",),
        "p3": ("if (x >= 48) {", "    if (x <= 57) {", "        if (r != x - 48) { abort; }", "    }", "}"),
    },
    "uv": {
        "p1": ("if (r > x) { abort; }",),
        "p2": ("if (r + x > 0) { abort; }",),
        "p3": ("if (x > 0) {", "    if (r + x != 0) { abort; }", "}"),
    },
    "stb": {
        "p1": ("if (r - x > 255) { abort; }",),
        "p2": ("if (x - r > 255) { abort; }",),
        "p3": ("if (x >= 0) {", "    if (x <= 255) {", "        if (r != x) { abort; }", "    }", "}"),
    },
}


def _main_dispatch(case: Dict, panel: str, variant: str) -> List[str]:
    if panel == "wrapper":
        target = "shared" if "A" in variant else "probe"
        names = [target] * len(case["ranges"])
    elif "A" in variant:
        names = ["probe"] * len(case["ranges"])
    else:
        names = [f"probe_{i}" for i in range(len(case["ranges"]))]

    def emit(index: int, level: int) -> List[str]:
        lo, hi = case["ranges"][index]
        prefix = "    " * level
        body = [f"{prefix}if (x < {lo}) {{ halt; }} else {{"]
        body.append(f"{prefix}    if (x <= {hi}) {{")
        body.append(f"{prefix}        {names[index]}(x);")
        body.append(f"{prefix}    }} else {{")
        if index + 1 < len(case["ranges"]):
            body.extend(emit(index + 1, level + 2))
        else:
            body.append(f"{prefix}        halt;")
        body.append(f"{prefix}    }}")
        body.append(f"{prefix}}}")
        return body

    return emit(0, 0)


def _probe_names(case: Dict, panel: str, variant: str) -> List[str]:
    if panel == "dedup" and "A" not in variant:
        return [f"probe_{i}" for i in range(len(case["ranges"]))]
    return ["probe"]


def _probe_body(case: Dict, prop: Dict, panel: str, variant: str, check: bool) -> List[str]:
    body: List[str] = []
    use_kernel = "B" in variant
    if use_kernel:
        body.append("let r = kernel(x);")
    else:
        body.extend(_CALC_LINES[case["name"]])
    if check:
        body.extend((
            "let expected = 0;",
            "input(expected);",
            "if (r != expected) { abort; }",
        ))
    body.extend(_relation_guard_map[case["name"]][prop["id"]])
    body.append("return 0;")
    return body


def render(case: Dict, prop: Dict, panel: str, variant: str, check: bool = False) -> str:
    """Render one R1 program for one property, panel, and variant."""
    _validate(case, prop, panel, variant)
    lines = ["fn main() {", "    let x = 0;", "    input(x);"]
    lines.extend(_indent(_main_dispatch(case, panel, variant), 4).splitlines())
    lines.extend((
        f"    if (x == {case['witness']}) {{ abort; }}",
        "    return 0;",
        "}",
    ))

    if panel == "wrapper" and "A" in variant:
        lines.extend(("", "fn shared(x) {", "    probe(x);", "    return 0;", "}"))

    probe_names = _probe_names(case, panel, variant)
    if "B" in variant:
        lines.extend(("", "fn kernel(x) {"))
        lines.extend(_indent(_CALC_LINES[case["name"]], 4).splitlines())
        lines.extend(("    return r;", "}"))

    for name in probe_names:
        lines.extend(("", f"fn {name}(x) {{"))
        if panel == "dedup" and "A" not in variant:
            lines.extend(_indent(_probe_body(case, prop, panel, variant, check), 4).splitlines())
        else:
            lines.extend(_indent(_probe_body(case, prop, panel, variant, check), 4).splitlines())
        lines.append("}")

    return "\n".join(lines) + "\n"


__all__ = ["CASES", "PANELS", "VARIANTS", "render"]
