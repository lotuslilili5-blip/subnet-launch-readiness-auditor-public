"""What the official subnet template ships as an example and every subnet has to replace.

Its protocol sends a number, its miner doubles it and its reward function pays for the
right double. A repository that still has only that runs, but it is no subnet yet.
"""

from __future__ import annotations

import ast

SUMMARY = "Only the official template's example"
_FIELDS = {"dummy_input", "dummy_output"}


def example_synapse(node: ast.AST) -> bool:
    """The template's Dummy protocol, under whatever name: a message with a dummy input and output."""
    return isinstance(node, ast.ClassDef) and _FIELDS <= {
        statement.target.id
        for statement in node.body
        if isinstance(statement, ast.AnnAssign) and isinstance(statement.target, ast.Name)
    }


def example_reward(node: ast.AST) -> int | None:
    """The line where a function pays for ``response == query * 2``."""
    for inner in ast.walk(node):
        if (
            isinstance(inner, ast.Compare)
            and len(inner.ops) == 1
            and isinstance(inner.ops[0], ast.Eq)
            and {ast.unparse(inner.left), ast.unparse(inner.comparators[0])} == {"response", "query * 2"}
        ):
            return inner.lineno
    return None
