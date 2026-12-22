"""Abort checks in add-on Python: Kodi's methods, names bound to them, own functions using them."""

from __future__ import annotations

import ast

from .access import last_name
from .origins import finder, own_nodes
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

    def truth(self, rel: str, expr: ast.AST) -> bool | None:
        """Truth of a condition once Kodi has asked to stop; None when no abort check decides it."""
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
        """Truth the returns an abort check decides share; None when they differ or none do."""
        nodes = own_nodes(function)
        checked = [self.truth(rel, n.value) for n in nodes if isinstance(n, ast.Return) and n.value is not None]
        reached = [self._given(rel, r) for n in nodes if isinstance(n, ast.If) for r in self._abort_returns(rel, n)]
        return _agreed([value for value in checked if value is not None] + reached)

    def _abort_returns(self, rel: str, node: ast.If) -> list[ast.Return]:
        """Returns in the branch an if takes once Kodi has asked to stop; none when undecided."""
        asked = self.truth(rel, node.test)
        branch = node.body if asked else node.orelse if asked is False else []
        return [n for s in branch for n in (s, *own_nodes(s)) if isinstance(n, ast.Return)]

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
