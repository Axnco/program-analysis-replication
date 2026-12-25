"""Construct the closed FDULang grammar used by design-v1.0.

Only the two main-call targets and the expression block in probe can change.
The fixed grammar makes it possible to reject changes outside these two slots
before the independent interpreter examines the generated program.
"""
from dataclasses import dataclass, replace
import re
from typing import Tuple


@dataclass(frozen=True)
class Function:
    name: str
    parameters: Tuple[str, ...]
    body: Tuple[str, ...]

    def emit(self):
        head = f"fn {self.name}({', '.join(self.parameters)}) {{"
        return "\n".join((head, *("    " + stmt for stmt in self.body), "}"))


@dataclass(frozen=True)
class Computation:
    """The only expression shape that can be moved into a pure function."""
    form: str
    c: int

    def expr(self, z, h=None):
        h = str(self.c) if h is None else h
        return {"z_plus_c": f"{z} + {h}", "z_minus_c": f"{z} - {h}",
                "c_minus_z": f"{h} - {z}"}[self.form]

    def condition(self, family, delta=2):
        target = "t" if family == "F7" else "y"
        lhs = {"z_plus_c": f"{target} - z", "z_minus_c": f"z - {target}",
               "c_minus_z": f"{target} + z"}[self.form]
        if family == "F8":
            return f"{lhs} > {self.c + delta}"
        shift = 0
        if family == "F7":
            shift = -2 if self.form == "z_minus_c" else 2
        return f"{lhs} != {self.c + shift}"


# Arguments of the protected call sites are atoms. The two occurrences of s
# in ranges are intentionally different static sites even though text matches.
_ARGUMENTS = {"points": ("-3", "2"), "ranges": ("s", "s")}
_PREFIX = ("let s = 0;", "input(s);", "if (s < -4) { halt; }", "if (s > 4) { halt; }")
_Z = {
    "F1": ("let z = x;",),
    "F2": ("let z = 0;", "if (x < 0) { z = -x; } else { z = x; }"),
    "F3": ("let z = choose(x);",),
    "F4": ("let z = 1;",),
    "F5": ("let z = x - 1;",),
    "F6": ("let z = 0;", "if (x < -1) { z = -1; } else { if (x > 1) { z = 1; } else { z = x; } }"),
    "F7": ("let z = x;",),
    "F8": ("let z = 0;", "if (x < 0) { z = x + 1; } else { z = x - 1; }"),
}
_CHOOSE = Function("choose", ("x",), ("if (x < 0) { return x + 1; }", "return x - 1;"))


@dataclass(frozen=True)
class Program:
    family: str
    arguments: Tuple[str, str]
    computation: Computation
    witness_value: int
    # Independent subtrees. Separate function groups guarantee canonical order.
    targets: Tuple[str, str]
    wrappers: Tuple[Function, ...]
    assignment: Tuple[str, ...]
    helpers: Tuple[Function, ...]
    delta: int = 2

    def emit(self):
        left, right = self.targets
        x1, x2 = self.arguments
        branch = f"if (s < 0) {{ {left}({x1}); }} else {{ {right}({x2}); }}"
        main = Function("main", (), _PREFIX + (branch, "halt;"))
        tests = (f"if ({self.computation.condition(self.family, self.delta)}) {{ abort; }}",
                 f"if (y == {self.witness_value}) {{ abort; }}")
        probe = _Z[self.family] + self.assignment
        if self.family == "F7":
            probe += ("let t = y + 2;",)
        probe += ("check(z, y);",) if self.family == "F5" else tests
        functions = [main, *self.wrappers, Function("probe", ("x",), probe + ("return 0;",))]
        if self.family == "F5":
            functions.append(Function("check", ("z", "y"), tests + ("return 0;",)))
        if self.family == "F3":
            functions.append(_CHOOSE)
        functions.extend(self.helpers)
        return "\n\n".join(f.emit() for f in functions) + "\n"


def _seed(row):
    f, form, layout = row["family"], row["expression"], row["layout"]
    c = int(row["c"])
    if f not in _Z or layout not in _ARGUMENTS or c not in (2, 5):
        raise ValueError("unregistered family, layout, or constant")
    if form not in ("z_plus_c", "z_minus_c", "c_minus_z"):
        raise ValueError("unregistered arithmetic expression")
    # Both layouts pass 2 at s=2. Validate the provided w independently of
    # the expression renderer to keep it fixed under all transformations.
    z = 1 if f in ("F3", "F4", "F5", "F6", "F8") else 2
    w = {"z_plus_c": z+c, "z_minus_c": z-c, "c_minus_z": c-z}[form]
    if int(row["w_for_q_pos"]) != w:
        raise ValueError("incorrect witness at s=2")
    e = Computation(form, c)
    return Program(f, _ARGUMENTS[layout], e, w, ("probe", "probe"), (),
                   (f"let y = {e.expr('z')};",), ())


def _calls(p, a):
    if a == 0:
        return p
    first = Function("wrap1", ("v",), ("return probe(v);",))
    if a == 1:
        return replace(p, targets=("wrap1", "wrap1"), wrappers=(first,))
    if a == 2:
        second = Function("wrap2", ("v",), ("return wrap1(v);",))
        return replace(p, targets=("wrap2", "wrap2"), wrappers=(first, second))
    return replace(p, targets=("wrap1", "wrap2"), wrappers=(first, replace(first, name="wrap2")))


def _assignment(p, b):
    e = p.computation
    if b == 0:
        return p
    if b == 1:
        return replace(p, assignment=(f"let h = {e.c};", f"let y = {e.expr('z', 'h')};"))
    if b == 3:
        calc = Function("calc", ("v",), (f"return {e.expr('v')};",))
        return replace(p, assignment=("let y = calc(z);",), helpers=(calc,))
    # The protected input and bounded _Z forms imply |z| <= 5, hence z+z
    # and (z+z)-z are representable. This expansion is not a general int32 rule.
    copy = ("let u = z;",) if b == 2 else ("let h = z + z;", "let u = h - z;")
    return replace(p, assignment=copy + (f"let y = {e.expr('u')};",))


def render(row, a, b, order="AB", delta=2) -> str:
    """Render one seed_plan.csv row and one pair of transformation indices."""
    if type(a) is not int or a not in range(4) or type(b) is not int or b not in range(5):
        raise ValueError("invalid A/B index")
    if order not in ("AB", "BA"):
        raise ValueError("order must be AB or BA")
    program = _seed(row)
    if type(delta) is not int or delta < 0 or delta > 7:
        raise ValueError("delta must be an integer in 0..7")
    program = replace(program, delta=delta)
    for slot in order:
        program = _calls(program, a) if slot == "A" else _assignment(program, b)
    return program.emit()


# Work in bytes throughout: the course front end uses UTF-8 byte offsets.
_COMMENTS = re.compile(rb"//[^\n]*|/\*.*?\*/", re.S)
_SITES = re.compile(rb"\bfn\s+(?P<fn>[a-zA-Z_]\w*)\s*\("
                    rb"|\bif\s*\(\s*(?P<lhs>[^(){};]+?)\s*\)\s*\{\s*(?P<id>abort)\s*;\s*\}")


def site_map(source) -> dict:
    """Logical identity follows the checked expression, not physical order."""
    data = _COMMENTS.sub(lambda m: b" " * len(m[0]), source.encode("utf-8"))
    found, function = {}, None
    for match in _SITES.finditer(data):
        if match["fn"]:
            function = match["fn"].decode("ascii")
            continue
        cond = re.sub(rb"\s+", b"", match["lhs"])
        if re.fullmatch(rb"y(?:==|!=)-?[0-9]+", cond):
            label = "q_pos"
        elif re.fullmatch(rb"(?:[yt][-+]z|z-[yt])(?:!=|==|>|<=)-?[0-9]+", cond):
            label = "q_neg"
        else:
            raise ValueError("unrecognized assertion guard")
        if function not in ("probe", "check") or label in found:
            raise ValueError("unexpected or duplicate assertion")
        found[label] = dict(function=function, offset=match.start("id"))
    if len(found) != 2 or len(re.findall(rb"\babort\b", data)) != 2:
        raise ValueError("exactly two mapped assertions required")
    return found


def check_structure(row, a, b, source, delta=2):
    """Require canonical output of the closed grammar and verify call invariants.

    The exact-match check excludes additions (e.g. extra inputs, side effects,
    cycles, or changed guards). This is a grammar gate, not a semantic oracle.
    """
    expected = render(row, a, b, order="BA", delta=delta)
    if source != expected:
        raise ValueError("source differs from the registered transformation grammar")
    if not source.startswith("fn main() {\n" + "".join(f"    {s}\n" for s in _PREFIX)):
        raise ValueError("unprotected entry")
    if source.count("input(") != 1 or "while" in source:
        raise ValueError("unexpected input or loop")
    # Verify both paths independently: depth, sharing of the last call site,
    # pure pass-through parameters, and absence of cycles.
    paths = [[], []]
    for index, target in enumerate(_calls(_seed(row), a).targets):
        while target != "probe":
            if target in paths[index]:
                raise ValueError("recursive forwarding")
            paths[index].append(target)
            wrapper = re.search(r"fn " + target + r"\(v\) \{\s*return (\w+)\(v\);\s*\}", source)
            if not wrapper:
                raise ValueError("wrapper must forward v exactly once")
            target = wrapper[1]
    if any(len(path) != (0, 1, 2, 1)[a] for path in paths):
        raise ValueError("incorrect wrapping depth")
    if (paths[0] == paths[1]) != (a != 3):
        raise ValueError("incorrect wrapper sharing")
    sites = site_map(source)
    owner = "check" if row["family"] == "F5" else "probe"
    if any(s["function"] != owner for s in sites.values()):
        raise ValueError("wrong assertion placement")
