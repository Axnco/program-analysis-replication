"""Independent concrete oracle for the acyclic, single-input FDULang experiment.

Parse the actual emitted UTF-8 text. No generator objects, analyzer results, Python
eval, or FDULang front-end code are used. The grammar intentionally rejects
constructs outside the experiment (e.g. loops and nested comparison expressions).
"""
import operator
import re


class OracleError(ValueError):
    """The source, site mapping or execution violates the experiment contract."""


def _require(ok, message):
    if not ok:
        raise OracleError(message)


def _i32(value):
    _require(type(value) is int and -(2**31) <= value < 2**31,
             f"not a signed 32-bit integer: {value!r}")
    return value


# Tokenize bytes so offsets keep their meaning even with Chinese comments.
_TOKEN = re.compile(
    rb"\s+|//[^\r\n]*|/\*.*?\*/|[a-zA-Z_][a-zA-Z_0-9]*|[0-9]+"
    rb"|<=|>=|==|!=|[(){};,=+<>-]|.", re.S)
_KEYWORDS = set("fn let input if else while return halt abort".split())
_COMPARE = {"==": operator.eq, "!=": operator.ne, "<": operator.lt,
            ">": operator.gt, "<=": operator.le, ">=": operator.ge}


def _lex(source):
    for m in _TOKEN.finditer(source.encode("utf-8")):
        b = m.group()
        if b.isspace() or b.startswith((b"//", b"/*")):
            continue
        _require(b.isascii(), f"non-ASCII token at byte {m.start()}")
        yield b.decode("ascii"), m.start()
    yield "<eof>", -1


class _Parser:
    """Recursive descent. Expressions and statements are tagged tuples."""

    def __init__(self, source):
        self.tokens = iter(_lex(source))
        self.tok, self.offset = next(self.tokens)
        self.functions = {}
        self.calls = {}
        self.sites = {}
        self.reads = 0
        while self.tok != "<eof>":
            self.take("fn")
            self.name = self.ident()
            _require(self.name not in self.functions, "duplicate function")
            self.calls[self.name] = []
            args = self.list_in_parens(self.ident)
            self.visible = set(args)
            _require(len(args) == len(self.visible), "duplicate parameter")
            self.defined = self.visible.copy()
            self.functions[self.name] = args, self.block()
        self.check_calls()
        _require("main" in self.functions and not self.functions["main"][0],
                 "expected parameterless main")
        prefix = (("let", "s", 0), ("input", "s"),
                  ("if", ("<", "s", -4), (("halt",),), ()),
                  ("if", (">", "s", 4), (("halt",),), ()))
        _require(self.reads == 1 and self.functions["main"][1][:4] == prefix,
                 "expected single input followed by unchanged [-4,4] guards")

    def check_calls(self):
        # Include calls in unreachable branches and disconnected functions.
        visiting, done = set(), set()

        def visit(name):
            if name in done:
                return
            _require(name not in visiting, f"recursive call to {name}")
            visiting.add(name)
            for target, arity in self.calls[name]:
                _require(target in self.functions and target != "main" and
                         len(self.functions[target][0]) == arity, f"bad call to {target}")
                visit(target)
            visiting.remove(name)
            done.add(name)

        for fn in self.functions:
            visit(fn)

    def take(self, expected=None):
        got = self.tok
        _require(got != "<eof>" and (expected is None or got == expected),
                 f"expected {expected}, got {got} at byte {self.offset}")
        self.tok, self.offset = next(self.tokens)
        return got

    def ident(self):
        s = self.take()
        _require(s not in _KEYWORDS and (s[0].isalpha() or s[0] == "_"),
                 f"invalid identifier: {s}")
        return s

    def list_in_parens(self, parse_item):
        self.take("(")
        items = []
        if self.tok != ")":
            items.append(parse_item())
            while self.tok == ",":
                self.take()
                items.append(parse_item())
        self.take(")")
        return tuple(items)

    def call(self, name):
        args = self.list_in_parens(self.expr)
        self.calls[self.name].append((name, len(args)))
        return "call", name, args

    def unary(self):
        if self.tok in ("+", "-"):
            op = self.take()
            if op == "-" and self.tok.isdigit() and int(self.tok) == 2**31:
                self.take()
                return -(2**31)
            value = self.unary()
            if op == "+":
                return value
            if type(value) is int and value >= 0:
                return -value
            return "neg", value
        if self.tok == "(":
            self.take()
            tree = self.expr()
            self.take(")")
            return tree
        if self.tok.isdigit():
            return _i32(int(self.take()))
        name = self.ident()
        if self.tok == "(":
            return self.call(name)
        _require(name in self.visible, f"unbound variable: {name}")
        return name

    def expr(self):
        tree = self.unary()
        while self.tok in ("+", "-"):
            tree = (self.take(), tree, self.unary())
        return tree

    def block(self):
        self.take("{")
        outer = self.visible
        self.visible = outer.copy()
        body = []
        while self.tok != "}":
            body.append(self.statement())
        self.take()
        self.visible = outer
        return tuple(body)

    def statement(self):
        if self.tok == "if":
            self.take()
            self.take("(")
            left = self.expr()
            op = self.take()
            _require(op in _COMPARE, f"invalid comparison: {op}")
            condition = (op, left, self.expr())
            self.take(")")
            yes, no = self.block(), ()
            if self.tok == "else":
                self.take()
                no = (self.statement(),) if self.tok == "if" else self.block()
            return "if", condition, yes, no
        if self.tok == "let":
            self.take()
            name = self.ident()
            _require(name not in self.defined, f"duplicate declaration: {name}")
            self.take("=")
            stmt = ("let", name, self.expr())
            self.visible.add(name)
            self.defined.add(name)
        elif self.tok == "input":
            self.take()
            args = self.list_in_parens(self.ident)
            _require(len(args) == 1 and args[0] in self.visible, "invalid input target")
            self.reads += 1
            stmt = ("input", args[0])
        elif self.tok == "return":
            self.take()
            stmt = ("return", self.expr())
        elif self.tok == "abort":
            self.sites[self.offset] = self.name
            stmt = ("abort", self.offset)
            self.take()
        elif self.tok == "halt":
            stmt = (self.take(),)
        else:
            name = self.ident()
            if self.tok == "(":
                stmt = self.call(name)
            else:
                _require(name in self.visible, f"unbound target: {name}")
                self.take("=")
                stmt = ("assign", name, self.expr())
        self.take(";")
        return stmt


def _reference(row, s):
    """Closed-form values for the intended seed, independent of its variants."""
    if not -4 <= s <= 4:
        return None, None
    x = {"points": -3 if s < 0 else 2, "ranges": s}[row["layout"]]
    family, c = row["family"], int(row["c"])
    z = {"F1": x, "F2": abs(x), "F3": x + (1 if x < 0 else -1), "F4": 1,
         "F5": x-1, "F6": max(-1, min(x, 1)), "F7": x,
         "F8": x + (1 if x < 0 else -1)}[family]
    y = {"z_plus_c": z+c, "z_minus_c": z-c, "c_minus_z": c-z}[row["expression"]]
    values = {"z": z, "y": y}
    if family == "F7":
        values["t"] = y+2
    return x, values


def _validate_sites(parser, row, sites, w, delta=2):
    _require(set(sites) == {"q_neg", "q_pos"}, "expected Q- and Q+ site map")
    fn = "check" if row["family"] == "F5" else "probe"
    _require(fn in parser.functions and len(parser.sites) == 2, "wrong monitor locations")
    cell = "t" if row["family"] == "F7" else "y"
    lhs = {"z_plus_c": ("-", cell, "z"), "z_minus_c": ("-", "z", cell),
           "c_minus_z": ("+", cell, "z")}[row["expression"]]
    rhs = int(row["c"])
    if cell == "t":
        rhs += -2 if row["expression"] == "z_minus_c" else 2
    _require(type(delta) is int and 0 <= delta <= 7, "delta must be in 0..7")
    neg = (">", lhs, rhs+delta) if row["family"] == "F8" else ("!=", lhs, rhs)
    by_offset = {}
    for label, cond in (("q_neg", neg), ("q_pos", ("==", "y", w))):
        site = sites[label]
        off = site["offset"]
        _require(type(off) is int and site["function"] == parser.sites.get(off) == fn,
                 f"{label} function/offset conflict: {site}")
        _require(("if", cond, (("abort", off),), ()) in parser.functions[fn][1],
                 f"{label} does not point at the intended check: {cond}")
        by_offset[off] = label
    _require(len(by_offset) == 2, "abort site alias")
    return by_offset


class _Stop(Exception):
    """Nonlocal termination by halt or abort."""


def prepare(row, source, sites, delta=2):
    """Validate the restricted source, then return a checked executor for one input."""
    parser = _Parser(source)
    _, witness = _reference(row, 2)
    w = witness["y"]
    _require(int(row["w_for_q_pos"]) == w, "bad Q+ witness in plan")
    labels = _validate_sites(parser, row, sites, w, delta=delta)

    def run(s):
        _i32(s)
        x, expected = _reference(row, s)
        consumed = 0
        probe_args = []
        visited = []

        def call(name, args):
            params, body = parser.functions[name]
            if name == "probe":
                probe_args.append(args)
            result = execute(body, dict(zip(params, args)))
            return 0 if result is None else result

        def evaluate(expr, env):
            if type(expr) is int:
                return expr
            if isinstance(expr, str):
                return env[expr]
            op = expr[0]
            if op == "call":
                return call(expr[1], tuple(evaluate(v, env) for v in expr[2]))
            left = evaluate(expr[1], env)
            if op == "neg":
                return _i32(-left)
            right = evaluate(expr[2], env)
            if op in _COMPARE:
                return _COMPARE[op](left, right)
            return _i32(left + right if op == "+" else left - right)

        def execute(body, env):
            nonlocal consumed
            for stmt in body:
                op = stmt[0]
                if op in ("let", "assign"):
                    env[stmt[1]] = evaluate(stmt[2], env)
                elif op == "input":
                    consumed += 1
                    env[stmt[1]] = s
                elif op == "call":
                    evaluate(stmt, env)
                elif op == "return":
                    return evaluate(stmt[1], env)
                elif op == "halt":
                    raise _Stop(None)
                elif op == "abort":
                    raise _Stop(labels[stmt[1]])
                elif op == "if":
                    yes, no = stmt[2:]
                    if len(yes) == 1 and yes[0][0] == "abort":
                        logical = labels[yes[0][1]]
                        visited.append(logical)
                        _require(expected is not None, "guarded-out input reached check")
                        observed = {k: env[k] for k in expected}
                        _require(observed == expected,
                                 f"s={s} {logical}: got {observed}, expected {expected}")
                    result = execute(yes if evaluate(stmt[1], env) else no, env)
                    if result is not None:
                        return result
            return None

        actual = None
        try:
            call("main", ())
        except _Stop as end:
            actual = end.args[0]
        wanted = "q_pos" if expected and expected["y"] == w else None
        _require(consumed == 1 and probe_args == ([] if x is None else [(x,)]),
                 f"s={s}: wrong input consumption or probe arguments: {consumed}, {probe_args}")
        _require(visited == ([] if x is None else ["q_neg", "q_pos"]),
                 f"s={s}: wrong checkpoint order or count: {visited}")
        _require(actual == wanted, f"s={s}: got {actual}, expected {wanted}")
        return {"status": "abort" if actual else "normal", "logical_id": actual,
                "inputs_consumed": consumed, "checkpoint": expected}

    return run
