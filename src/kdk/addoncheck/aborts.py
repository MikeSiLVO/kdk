"""Abort checks in add-on Python: Kodi's methods, names bound to them, own functions using them."""

from __future__ import annotations

import ast

from .access import last_name
from .fallbacks import _before
from .origins import finder, own_nodes
from .plugin import _parents_of
from .submission import Submission

METHODS = ("waitForAbort", "abortRequested")


class Aborts:
    """Abort checks of one run, each called expression traced once."""

    def __init__(self, sub: Submission):
        self.sub = sub
        self.stops = _callables(sub)
        self.traced: dict[int, bool | None] = {}

    def direct(self, func: ast.AST) -> bool:
        """True for Kodi's abort methods and the names the add-on binds them to."""
        return _method(func) or (isinstance(func, (ast.Name, ast.Attribute)) and last_name(func) in self.stops)

    def truth(self, rel: str, expr: ast.AST | None) -> bool | None:
        """Truth of a condition once Kodi has asked to stop; None when no abort check decides it."""
        if isinstance(expr, (ast.Name, ast.NamedExpr)):
            return self.truth(rel, self._held(rel, expr))
        if isinstance(expr, ast.UnaryOp) and isinstance(expr.op, ast.Not):
            inner = self.truth(rel, expr.operand)
            return None if inner is None else not inner
        if isinstance(expr, ast.BoolOp):
            values = [self.truth(rel, value) for value in expr.values]
            settling = isinstance(expr.op, ast.Or)
            return settling if settling in values else None if None in values else not settling
        if not isinstance(expr, ast.Call):
            return None
        if isinstance(expr.func, ast.Name) and expr.func.id == "bool" and len(expr.args) == 1:
            return self.truth(rel, expr.args[0])
        return self._called(rel, expr.func)

    def _held(self, rel: str, name: ast.Name | ast.NamedExpr) -> ast.expr | None:
        """Held value: a walrus's, or the last set before the if or return; None when unsure."""
        if isinstance(name, ast.NamedExpr):
            return name.value
        parents = _parents_of(self.sub, rel)
        node: ast.AST = name
        while not isinstance(node, (ast.stmt, ast.Lambda)):
            node = parents[node]
        # a while tests the name again without rerunning what precedes it
        earlier = _before(node, parents[node]) if isinstance(node, (ast.If, ast.Return)) else []
        for statement in reversed(earlier):
            stores = [n for n in ast.walk(statement) if isinstance(n, ast.Name) and n.id == name.id and
                      not isinstance(n.ctx, ast.Load)]
            if stores and isinstance(statement, (ast.Assign, ast.AnnAssign)) and parents[stores[0]] is statement:
                return statement.value
            if stores:
                return None
        return None

    def _called(self, rel: str, func: ast.AST) -> bool | None:
        """Truth of what calling the expression gives, when every function it may be agrees."""
        if self.direct(func):
            return True
        if isinstance(func, ast.Lambda):
            return self.truth(rel, func.body)
        if id(func) not in self.traced:
            # a function that calls itself finds this
            self.traced[id(func)] = None
            self.traced[id(func)] = _agreed(self._candidates(rel, func))
        return self.traced[id(func)]

    def _candidates(self, rel: str, func: ast.AST) -> list[bool | None]:
        """Truth from each function the expression may be: passed in, bound, made or defined."""
        origins = finder(self.sub)
        if isinstance(func, ast.Call):
            made = origins.function(rel, func.func)
            return [self._called(made[0], node.value) for node in own_nodes(made[1])
                    if isinstance(node, ast.Return) and node.value is not None] if made else []
        held = origins.passed(rel, func) or [(rel, value) for value in origins.bindings(rel, func)]
        if held:
            return [None if value is None else self._called(file, value) for file, value in held]
        defined = origins.function(rel, func)
        return [self._returned(*defined)] if defined else []

    def _returned(self, rel: str, function: ast.AST) -> bool | None:
        """Truth its returns share once Kodi asks to stop; None if they differ or check no abort."""
        tests = [n.test if isinstance(n, ast.If) else n.value for n in own_nodes(function)
                 if isinstance(n, (ast.If, ast.Return))]
        if all(test is None or self.truth(rel, test) is None for test in tests):
            return None
        found, left = self._outcomes(rel, [n for n in ast.iter_child_nodes(function) if isinstance(n, ast.stmt)])
        return _agreed(found if left else [*found, False])

    def _outcomes(self, rel: str, body: list[ast.stmt]) -> tuple[list[bool | None], bool]:
        """Truths the block may return once Kodi has asked to stop, and whether it always leaves."""
        found: list[bool | None] = []
        for node in body:
            if isinstance(node, (ast.Return, ast.Raise)):
                return found + ([self._given(rel, node)] if isinstance(node, ast.Return) else []), True
            blocks = self._blocks(rel, node)
            results = [self._outcomes(rel, block) for block in blocks]
            found += [truth for truths, _ in results for truth in truths]
            if blocks and all(left for _, left in results):
                return found, True
            if not blocks and not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                found += [self._given(rel, n) for n in own_nodes(node) if isinstance(n, ast.Return)]
        return found, False

    def _blocks(self, rel: str, node: ast.stmt) -> list[list[ast.stmt]]:
        """Blocks of an if or with that may run once Kodi has asked to stop; empty for the rest."""
        if isinstance(node, (ast.With, ast.AsyncWith)):
            return [node.body]
        if not isinstance(node, ast.If):
            return []
        asked = self.truth(rel, node.test)
        return [node.body, node.orelse] if asked is None else [node.body if asked else node.orelse]

    def _given(self, rel: str, node: ast.Return) -> bool | None:
        """Truth of a return's value, a bare return and constants included."""
        if node.value is None or isinstance(node.value, ast.Constant):
            return bool(node.value and node.value.value)
        return self.truth(rel, node.value)


def _agreed(values: list[bool | None]) -> bool | None:
    """The one truth all values share, else None."""
    return values[0] if len(set(values)) == 1 else None


def _callables(sub: Submission) -> set[str]:
    """Names the add-on's code binds or passes an uncalled abortRequested or waitForAbort under."""
    found = set()
    for tree in sub.own_code().values():
        for node in ast.walk(tree):
            if isinstance(node, ast.keyword) and node.arg and _method(node.value):
                found.add(node.arg)
            elif isinstance(node, ast.Assign) and _method(node.value):
                found.update(t.id if isinstance(t, ast.Name) else t.attr for t in node.targets
                             if isinstance(t, (ast.Name, ast.Attribute)))
    return found


def _method(node: ast.AST) -> bool:
    """True for a waitForAbort or abortRequested attribute."""
    return isinstance(node, ast.Attribute) and node.attr in METHODS
