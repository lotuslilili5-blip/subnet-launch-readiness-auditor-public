"""Turn bittensor 10's blocking methods into recipes that serve both of its clients.

v10 has two copies of its client: `Subtensor`, and `AsyncSubtensor` with the same
code and `await` in front of every question to the chain. The adapter keeps one:
the blocking copy, where each such question is yielded,

    balance = self.substrate.query(...)      becomes
    balance = (yield self._chain.query(...))

and a driver that either hands the answer straight back or awaits it first.
What counts as a question is read from v10 itself: calls on `.substrate`, and
calls of the methods that its async copy defines with `async def`.

`self._chain` is bittensor 11's connection. A few methods hand out and take back
objects of async-substrate-interface, v10's connection: those keep `.substrate`.
"""

from __future__ import annotations

import ast

from edits import SKIP, WRITTEN

# Names under which v10's code holds the client (outside the client's own class).
_CLIENTS = frozenset({"subtensor", "self.subtensor"})
# Answered without asking the chain, on both clients.
_AT_ONCE = frozenset({"create_storage_key", "clear_nonce_cache_for_account"})
# What a subnet composes, signs and sends itself, call by call.
_RAW = frozenset({"compose_call", "validate_extrinsic_params", "sign_and_send_extrinsic", "get_extrinsic_fee"})
# v10's builders for the calls of one pallet: SubtensorModule(subtensor).set_mechanism_weights(...)
_PALLETS = frozenset({"SubtensorModule", "Commitments"})
# Questions that templates/70_subtensor.py adds to the client.
_ADDED = frozenset({"_number_of", "_send", "_external_ip", "_pause"})
# How every writing function ends. `_send` is in templates/70_subtensor.py; it refuses `mev_protection`.
_SEND = (
    "response = subtensor._send(call, wallet, sign_with={key}, mev_protection=mev_protection, period=period,"
    " raise_error=raise_error, wait_for_inclusion=wait_for_inclusion, wait_for_finalization=wait_for_finalization,"
    " calling_function={name!r})"
)


def _async_names(tree: ast.Module, class_name: str) -> set[str]:
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == class_name:
            return {item.name for item in node.body if isinstance(item, ast.AsyncFunctionDef)}
    raise SystemExit(f"no class {class_name}")


class _Recipe(ast.NodeTransformer):
    def __init__(self, name: str, own: set[str], client: set[str]) -> None:
        self.name = name
        self.own = own  # methods of this class that the async copy awaits
        self.client = client  # the same for AsyncSubtensor
        self.inner = 0  # inside a comprehension or lambda, where Python allows no yield
        self.raw = name.rpartition(".")[2] in _RAW

    def _ask(self, node: ast.expr) -> ast.expr:
        if self.inner:
            raise SystemExit(f"a question inside a comprehension needs an edit: {ast.unparse(node)[:200]}")
        return ast.Yield(node)

    def visit_If(self, node: ast.If) -> ast.stmt:
        """`if mev_protection: ... else: response = subtensor.sign_and_send_extrinsic(...)` becomes one call."""
        if ast.unparse(node.test) == "mev_protection":
            (sending,) = node.orelse
            given = {word.arg: ast.unparse(word.value) for word in sending.value.keywords}
            key = given.get("sign_with", "'coldkey'")  # v10's default
            return self.visit(ast.parse(_SEND.format(key=key, name=self.name)).body[0])
        self.generic_visit(node)
        return node

    def visit_Call(self, node: ast.Call) -> ast.expr:
        if isinstance(node.func, ast.Name) and node.func.id == "cast":
            return self.visit(node.args[1])
        if isinstance(node.func, ast.Name) and node.func.id == "_Together":
            # Written by an edit: the driver answers these questions side by side.
            questions = node.args[0]
            questions.elt = _Rename().visit(questions.elt)
            questions.generators[0].iter = self.visit(questions.generators[0].iter)
            return node
        if isinstance(node.func, ast.Name) and node.func.id.endswith("_extrinsic"):
            self.generic_visit(node)
            node.func = ast.Attribute(node.func, "recipe", ast.Load())
            return ast.YieldFrom(node)
        self.generic_visit(node)
        if not isinstance(node.func, ast.Attribute):
            return node
        owner, name = ast.unparse(node.func.value), node.func.attr
        pallet = owner.partition("(")[0]
        if pallet in _PALLETS:
            params = ast.Dict(
                [ast.Constant(word.arg) for word in node.keywords], [word.value for word in node.keywords]
            )
            return ast.Tuple([ast.Constant(pallet), ast.Constant(name), params], ast.Load())
        if owner.endswith("._chain") or (self.raw and owner == "self.substrate"):
            return node if name in _AT_ONCE else self._ask(node)
        if (owner == "self" and name in self.own) or (owner in _CLIENTS and name in self.client):
            return self._ask(node)
        return node

    def visit_Attribute(self, node: ast.Attribute) -> ast.expr:
        self.generic_visit(node)
        if node.attr == "substrate":
            node.attr = "substrate" if self.raw else "_chain"
        elif node.attr == "block" and isinstance(node.ctx, ast.Load):
            owner = ast.unparse(node.value)
            if owner in _CLIENTS or (owner == "self" and "get_current_block" in self.own):
                return self._ask(node)
        return node

    def visit_AnnAssign(self, node: ast.AnnAssign) -> ast.stmt | None:
        """Notes for a type checker, dropped; the functions keep theirs."""
        self.generic_visit(node)
        return ast.Assign([node.target], node.value) if node.value else None

    def _comprehension(self, node):
        # The first iterable is evaluated outside the comprehension, so it may ask.
        first, *others = node.generators
        first.iter = self.visit(first.iter)
        self.inner += 1
        first.ifs = [self.visit(test) for test in first.ifs]
        node.generators = [first, *map(self.visit, others)]
        for name, value in ast.iter_fields(node):
            if name != "generators":
                setattr(node, name, self.visit(value))
        self.inner -= 1
        return node

    visit_ListComp = visit_SetComp = visit_DictComp = visit_GeneratorExp = _comprehension

    def visit_Lambda(self, node):
        self.inner += 1
        self.generic_visit(node)
        self.inner -= 1
        return node


class _Rename(ast.NodeTransformer):
    def visit_Attribute(self, node: ast.Attribute) -> ast.expr:
        self.generic_visit(node)
        if node.attr == "substrate":
            node.attr = "_chain"
        return node


def _asks(node: ast.AST) -> bool:
    """Whether a function yields, not counting functions inside it."""
    inside = [node]
    for item in inside:
        if isinstance(item, (ast.Yield, ast.YieldFrom)):
            return True
        inside += [n for n in ast.iter_child_nodes(item) if not isinstance(n, (ast.FunctionDef, ast.Lambda))]
    return False


def _transform(builder, key: tuple[str, str], node: ast.stmt, own: set[str], client: set[str]) -> str:
    text = builder.edited(key, builder.clean(node))
    recipe = _Recipe(key[1], own, client).visit(ast.parse(text).body[0])
    if key[1].rpartition(".")[2] in own and not _asks(recipe):
        # The driver leaves it a plain method, and `await subtensor.name(...)` would fail.
        raise SystemExit(f"{key} asks nothing, but bittensor 10's awaiting copy is a coroutine function")
    return ast.unparse(ast.fix_missing_locations(recipe))


def build(builder, module: str, class_name: str, new_name: str, twin_module: str, twin_name: str) -> str:
    """The methods of a v10 class as recipes, in a class called `new_name`."""
    client = _async_names(builder.tree("core/async_subtensor.py"), "AsyncSubtensor") | _ADDED
    own = _async_names(builder.tree(twin_module), twin_name)
    if twin_name == "AsyncSubtensor":
        own = client
    for node in builder.tree(module).body:
        if isinstance(node, ast.ClassDef) and node.name == class_name:
            break
    else:
        raise SystemExit(f"{module} defines no {class_name}")
    methods = []
    for item in node.body:
        if hasattr(item, "name"):
            name = item.name
        elif isinstance(item, ast.Assign):
            name = ast.unparse(item.targets[0])
        else:
            continue  # the docstring
        key = (module, f"{class_name}.{name}")
        if key in SKIP:
            builder.left_out(class_name, name)
        elif key not in WRITTEN:
            methods.append(_transform(builder, key, item, own, client))
    body = "\n\n".join(methods)
    return f"class {new_name}:\n" + "\n".join("    " + line if line else line for line in body.split("\n"))


def functions(builder, module: str, names: list[str]) -> str:
    """Module functions of v10 (its extrinsics) as recipes, each driven for the blocking client."""
    client = _async_names(builder.tree("core/async_subtensor.py"), "AsyncSubtensor") | _ADDED
    out = []
    for node in builder.tree(module).body:
        if isinstance(node, ast.FunctionDef) and node.name in names:
            builder.name(module, [node.name])
            out.append("@_blocking\n" + _transform(builder, (module, node.name), node, set(), client))
    if len(out) != len(names):
        raise SystemExit(f"{module}: not all of {names} are functions there")
    return "\n\n\n".join(out)
