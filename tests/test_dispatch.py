"""Shared dispatch regressions. Only the auditor runs. Targets are inert text."""

import contextlib
import io
import json
import shutil
import tempfile
import textwrap
import unittest
from pathlib import Path

from auditor.__main__ import main


_HANDLERS = """\
def f(protocol):
    return protocol.encode()
def g(metagraph):
    return metagraph.casefold()
"""
_TABLE = 'routes = {"miner": f, "validator": g}'
_MATCH = """\
match role:
    case "miner": return f("work")
    case "validator": return g("work")
"""
_IN = """\
if role in ("miner",): return f("work")
elif role in ("validator",): return g("work")
"""


class DispatchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        fixture = Path(__file__).resolve().parents[1] / "examples/fixtures/complete"
        shutil.copytree(fixture, self.root, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("neurons"))
        self.cli = self.root / "scripts/cli.py"
        self.cli.parent.mkdir()

    def audit(self, body, handlers=_HANDLERS, expected=("miner", "validator")):
        source = (handlers + "def main(role, args=None):\n" +
                  textwrap.indent(body, "    ") + "\n")
        self.cli.write_text(source, encoding="utf-8")
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = main([str(self.root), "--threshold", "80", "--json"])
        data = json.loads(output.getvalue())
        checks = {c["id"]: c for c in data["checks"]}
        for role in ("miner", "validator"):
            check = checks[role + "_entrypoint"]
            self.assertEqual(check["status"], "pass" if role in expected else "fail", source)
            self.assertEqual(check["hard_fail"], role not in expected)
            if role in expected:
                proof = check["evidence"][1]
                self.assertEqual(proof["path"], "scripts/cli.py")
                self.assertIn(role, source.splitlines()[proof["line"] - 1])
        self.assertEqual(code, 0 if len(expected) == 2 else 2)
        self.assertEqual(code, data["exit_code"])
        self.assertEqual(data["hard_fail"], code == 2)

    def test_dictionary_lookup_must_call_the_selected_handler(self):
        self.audit(_TABLE + '\nreturn routes[role]("work")')
        self.audit('return routes[args.role]("work")', _HANDLERS + _TABLE + "\n")
        self.audit('return {"miner": f, "validator": g}[role]("work")')
        self.audit(_TABLE + '\nhandler = routes.get(role)\nreturn handler("work")')

    def test_match_and_membership_follow_local_calls(self):
        self.audit(_MATCH)
        self.audit(_IN)
        self.audit(_IN.replace("role in", "args.role in"))
        self.audit("return dispatch(role)", _HANDLERS +
                   "def dispatch(role):\n" + textwrap.indent(_MATCH, "    "))

    def test_unused_mapping_lookup_or_unrelated_selector(self):
        for body in ("print(routes)", "return routes[role]", 'routes["miner"]("work")',
                     'routes[args.color]("work")', "h = routes[role]\nprint(h)",
                     'h = routes[role]\nh = print\nh("work")'):
            with self.subTest(body=body):
                self.audit("wallet = str(role)\n" + _TABLE + "\n" + body, expected=())

    def test_no_handler_or_empty_handler_cannot_borrow_another_role(self):
        for body in (_TABLE + '\nroutes[role]("work")', _MATCH, _IN):
            for stub in ("", "def g(x): pass\n", "def g(x): return None\n",
                         "def g(x): raise NotImplementedError\n",
                         "def g(x): return x.lower()\n"):
                with self.subTest(body=body, stub=stub):
                    self.audit(body, _HANDLERS.split("def g")[0] + stub, ("miner",))

    def test_logging_or_binding_is_not_a_handler_call(self):
        for body in (_MATCH, _IN):
            with self.subTest(body=body):
                self.audit("wallet = str(role)\n" + body.replace('f("work")', 'print(wallet)')
                           .replace('g("work")', 'g'), expected=())

    def test_selector_and_scope_must_agree(self):
        self.audit('if args.role in ("miner",): f("work")\n'
                   'if role in ("validator",): g("work")', expected=("miner",))
        self.audit('match role:\n    case "miner": f("work")\n'
                   'match args.role:\n    case "validator": g("work")', expected=("miner",))
        self.audit("left(role)\nright(role)", _HANDLERS +
                   'def left(role):\n    if role in ("miner",): f("work")\n'
                   'def right(role):\n    if role in ("validator",): g("work")\n',
                   ("miner",))
        self.audit(_MATCH.replace("match role", "match args.color"), expected=())
        self.audit(_IN.replace("role in", "args.color in"), expected=())

    def test_unreachable_dispatch_and_unrelated_bindings(self):
        for prefix in ("def unused(role):\n", "if False:\n"):
            self.audit("wallet = str(role)\n" + prefix + textwrap.indent(_MATCH, "    "),
                       expected=())
        self.audit("return str(role)\n" + _IN, expected=())
        self.audit('wallet = str(role)\nroutes[role]("work")',
                   _HANDLERS + "def unused():\n    " + _TABLE + "\n", ())

    def test_common_wallet_can_supply_context_but_empty_handler_still_fails(self):
        handlers = "def f(x): return x.encode()\ndef g(x): return x.upper()\n"
        self.audit("wallet = str(role)\n" + _IN.replace('"work"', "wallet"), handlers)
        self.audit("wallet = str(role)\n" + _MATCH.replace("g(", "run_validator("),
                   handlers + "def run_validator(x): pass\n", ("miner",))

    def test_role_names_in_unused_data_or_stub_calls_do_not_override_checks(self):
        stubs = "def run_miner(x): pass\ndef run_validator(x): ...\n"
        for body in (_MATCH, _IN):
            calls = body.replace("f(", "run_miner(").replace("g(", "run_validator(")
            self.audit("wallet = str(role)\n" + calls, stubs, ())
        self.audit('wallet = str(role)\nprint({"miner": Miner, "validator": Validator})',
                   expected=())

    def test_no_evidence_from_an_uncalled_nested_helper_or_another_guard(self):
        handlers = _HANDLERS.split("def g")[0] + (
            "def g(x):\n    def unused(): return wallet.read()\n    return x.upper()\n")
        self.audit(_MATCH, handlers, ("miner",))
        self.audit("def unused():\n" + textwrap.indent(_IN, "    "), expected=())
        self.audit('match role:\n    case "validator": g("work")\n',
                   _HANDLERS + 'if __name__ == "__main__":\n'
                   '    if role in ("miner",): f("work")\n', ("validator",))

    def test_selector_reassignment_or_stub_table_cannot_add_a_role(self):
        self.audit('if role in ("miner",): f("work")\n'
                   'role = input()\nif role in ("validator",): g("work")',
                   expected=("miner",))
        self.audit(_TABLE + '\nroutes = {}\nroutes[role]("work")', expected=())
        self.audit('{"miner": f, "validator": None}[role]("work")', expected=("miner",))

    def test_dispatch_nested_in_try_with_and_if(self):
        bodies = (
            "try:\n    return routes[role](\"work\")\nexcept Exception:\n    raise",
            "try:\n    pass\nexcept Exception:\n    raise\nelse:\n"
            + textwrap.indent(_MATCH, "    "),
            "with open('x') as fh:\n" + textwrap.indent(_IN, "    "),
            "if role:\n" + textwrap.indent(_MATCH, "    "),
            "if role:\n    try:\n"
            + textwrap.indent('return routes[role]("work")', "        ")
            + "\n    except Exception:\n        raise",
            "try:\n" + textwrap.indent(_TABLE, "    ")
            + "\nexcept Exception:\n    raise\nreturn routes[role](\"work\")",
        )
        for body in bodies:
            with self.subTest(body=body):
                self.audit(body, _HANDLERS + _TABLE + "\n")

    def test_handler_call_nested_inside_branch(self):
        body = ('match role:\n'
                '    case "miner":\n'
                '        try:\n            return f("work")\n'
                '        except Exception:\n            raise\n'
                '    case "validator":\n'
                '        with open("x"):\n            return g("work")')
        self.audit(body)
        body = ('if role in ("miner",):\n'
                '    if role:\n        return f("work")\n'
                'elif role in ("validator",):\n'
                '    try:\n        return g("work")\n'
                '    except Exception:\n        raise')
        self.audit(body)

    def test_dead_or_empty_nested_dispatch_still_hard_fails(self):
        for guard in ("if False:", "if 1 == 2:", "if not True:", "if 'a' == 'b':"):
            for body in (_MATCH, _IN, 'return routes[role]("work")'):
                nested = guard + "\n" + textwrap.indent(body, "    ")
                with self.subTest(guard=guard, body=body):
                    self.audit("wallet = str(role)\ntry:\n"
                               + textwrap.indent(nested, "    ")
                               + "\nexcept Exception:\n    raise",
                               _HANDLERS + _TABLE + "\n", ())
        # Live else side of a dead test still counts.
        self.audit("if 1 == 2:\n    pass\nelse:\n" + textwrap.indent(_MATCH, "    "))
        # Empty / print-only handlers and uncalled tables stay blocked nested.
        self.audit("try:\n" + textwrap.indent(_MATCH, "    ")
                   + "\nexcept Exception:\n    raise",
                   "def f(x): pass\ndef g(x): pass\n", ())
        self.audit("if role:\n    print(routes)\n", _HANDLERS + _TABLE + "\n", ())
        self.audit('match role:\n    case "miner":\n        try:\n            pass\n'
                   '        except Exception:\n            raise\n'
                   '    case "validator": return g("work")',
                   expected=("validator",))

    def test_registration_cannot_rescue_explicit_calls_to_two_empty_handlers(self):
        setup = ('import argparse\np = argparse.ArgumentParser()\n'
                 'p.add_argument("role", choices=["miner", "validator"])\n'
                 'wallet = str(role)\n')
        for body in (_MATCH, _IN, _TABLE + '\nroutes[role]("work")'):
            with self.subTest(body=body):
                self.audit(setup + body, "def f(x): pass\ndef g(x): pass\n", ())
