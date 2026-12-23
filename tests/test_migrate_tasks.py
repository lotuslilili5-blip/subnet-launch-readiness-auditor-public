"""`migrate tasks`: the task list built from findings, verify results and the scaffold. Offline."""

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from auditor.migrate.apply import apply_repo
from auditor.migrate.report import tasks_to_json, tasks_to_markdown
from auditor.migrate.tasks import PHASES, build_tasks

from tests.test_migrate_synapses import TEMPLATE
from tests.test_migrate_verify import INVENTED, MINER, V10_CALL, V11

PHASE_ORDER = [phase for phase, _heading in PHASES]


def tree(base: Path, files: dict[str, str]) -> None:
    for rel, text in files.items():
        path = base / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


class _Repos(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.work = self.root / "work"
        self.before = self.root / "before"
        self.work.mkdir()
        self.before.mkdir()

    def build(self, *, baseline=False):
        if baseline:
            return build_tasks(self.work, baseline=self.before, target="work", baseline_label="before")
        return build_tasks(self.work, target="work")


class FindingTaskTests(_Repos):
    def test_a_subtensor_call_names_its_v11_signature(self):
        tree(self.work, {"a.py": V10_CALL})
        tasks = self.build()
        [task] = tasks.tasks
        self.assertEqual((task.id, task.phase, task.kind, task.path, task.line), ("T1", "chain", "B-SUBTENSOR", "a.py", 3))
        self.assertEqual(task.target, "bittensor.Subtensor.subnets.metagraph")
        self.assertEqual(task.signature, "bittensor.Subtensor.subnets.metagraph(netuid, block, *, commitments, revealed_encoding)")
        self.assertEqual(task.snippet, "graph = sub.metagraph(1)")
        self.assertIn("Subtensor.metagraph is not in bittensor 11.3", task.change)
        self.assertEqual(task.action, "Replace `sub.metagraph(1)` with `sub.subnets.metagraph(1)`.")
        self.assertEqual(task.tier, "B")
        self.assertEqual(tasks.exit_code, 1)
        self.assertEqual(tasks.acceptance, "python3 -m auditor migrate verify work")

    def test_properties_and_attributes_are_named_with_their_kind(self):
        tree(self.work, {"a.py": 'import bittensor as bt\nsub = bt.Subtensor("finney")\nb = sub.get_current_block()\n'})
        [task] = self.build().tasks
        self.assertEqual((task.kind, task.target), ("A-BLOCK", "bittensor.Subtensor.block"))
        self.assertEqual(task.signature, "bittensor.Subtensor.block (property)")

    def test_the_list_names_the_way_that_keeps_the_code(self):
        tree(self.work, {"a.py": V10_CALL})
        command = "`python3 -m auditor migrate apply work --adapter`"
        tasks = self.build()
        self.assertEqual(tasks.instead, command.strip("`"))
        self.assertIn(command, tasks_to_markdown(tasks))
        self.assertEqual(json.loads(tasks_to_json(tasks))["instead"], command.strip("`"))
        apply_repo(self.work, write=True, force=True, adapter=True)
        tree(self.work, {"b.py": "from bittensor.mock import MockSubtensor\n"})  # which the adapter leaves out
        tasks = self.build()
        self.assertTrue(tasks.tasks)
        self.assertEqual(tasks.instead, "")
        self.assertNotIn("--adapter", tasks_to_markdown(tasks))

    def test_no_such_way_where_no_file_takes_the_adapter(self):
        moved = "import bittensor as bt\nfrom bittensor_wallet import Keypair\nbt.Subtensor().subnets.metagraph(1)\n"
        for code in (moved, "import bittensor as bt\nprint(getattr(bt, 'Subtensor'))\n"):
            tree(self.work, {"a.py": code})
            tasks = self.build()
            self.assertTrue(tasks.tasks)
            self.assertEqual(tasks.instead, "")

    def test_automatic_findings_say_apply_and_add_a_before_step(self):
        tree(self.work, {"a.py": 'import bittensor as bt\nbt.logging.info("hi")\n'})
        tasks = self.build()
        task = next(t for t in tasks.tasks if t.kind == "A-LOG-CALL")
        self.assertEqual(task.phase, "logging")
        self.assertTrue(
            task.action.startswith("Automatic: `python3 -m auditor migrate apply work --write` makes this change"),
            task.action,
        )
        self.assertIn('make it by hand: replace `bt.logging.info("hi")` with `logger.info("hi")`.', task.action)
        self.assertTrue(any("`python3 -m auditor migrate apply work --write`" in step for step in tasks.before))

    def test_a_change_apply_declines_is_by_hand_and_not_promised_as_automatic(self):
        tree(self.work, {"a.py": "import bittensor as bt\n\n\ndef tick(self):\n    return self.subtensor.get_current_block()\n"})
        tasks = self.build()
        [task] = tasks.tasks
        self.assertEqual(task.kind, "A-BLOCK")
        self.assertFalse(task.action.startswith("Automatic"), task.action)
        self.assertTrue(task.action.startswith("By hand: `python3 -m auditor migrate apply work --write` leaves this one ("), task.action)
        self.assertIn("check that it is a blocking Subtensor", task.action)
        self.assertIn("replace `self.subtensor.get_current_block()` with `self.subtensor.block`", task.action)
        self.assertFalse(any("Automatic" in step for step in tasks.before), tasks.before)

    def test_a_suggestion_needing_a_client_uses_the_calls_client_or_says_what_subtensor_is(self):
        tree(self.work, {"a.py": (
            'import bittensor as bt\n\n\nclass M:\n    def __init__(self):\n        self.subtensor = bt.Subtensor("finney")\n'
            "        self.metagraph = self.subtensor.metagraph(1)\n\n    def resync(self):\n"
            "        self.metagraph.sync(subtensor=self.subtensor)\n        w = self.metagraph.W\n"
        )})
        actions = {t.line: t.action for t in self.build().tasks}
        self.assertEqual(
            actions[10],
            "Replace `self.metagraph.sync(subtensor=self.subtensor)` with "
            "`self.metagraph = self.subtensor.subnets.metagraph(self.metagraph.netuid)`.",
        )
        self.assertEqual(
            actions[11],
            "Replace `self.metagraph.W` with `subtensor.weights.weights(self.metagraph.netuid)`, where `subtensor` "
            "is your bittensor 11 client (a bittensor.Subtensor).",
        )

    def log_action(self, text):
        tree(self.work, {"a.py": text})
        [task] = [t for t in self.build().tasks if t.kind in ("A-LOG-CALL", "A-LOG-LEVEL")]
        return task.action

    def test_a_declined_log_call_with_logger_taken_uses_another_name(self):
        action = self.log_action(
            'import bittensor as bt\nfrom loguru import logger\n\ndef go():\n    logger.info("x")\n    bt.logging.info("hello")\n'
        )
        self.assertIn("leaves this one (the name logger is already used in this file)", action)
        self.assertIn("`log = logging.getLogger(__name__)`", action)
        self.assertIn('replace `bt.logging.info("hello")` with `log.info("hello")`', action)
        self.assertNotIn('`logger.info("hello")`', action)

    def test_a_declined_early_log_call_defines_the_logger_above_it(self):
        action = self.log_action(
            'import bittensor as bt\nbt.logging.info("early")\nimport logging\nlogger = logging.getLogger(__name__)\n'
        )
        self.assertIn("before the logger could be defined", action)
        self.assertIn("above the first log call", action)
        self.assertIn('replace `bt.logging.info("early")` with `logger.info("early")`', action)

    def test_a_declined_log_call_with_logging_taken_imports_the_standard_module_under_another_name(self):
        action = self.log_action('import bittensor as bt\nimport mylib.logging as logging\n\ndef go():\n    bt.logging.info("hello")\n')
        self.assertIn("the name logging means something else", action)
        self.assertIn("`import logging as std_logging`", action)
        self.assertIn("`logger = std_logging.getLogger(__name__)`", action)

    def test_a_declined_log_call_after_a_star_import_defines_the_logger_after_it(self):
        action = self.log_action('import bittensor as bt\nfrom os import *\n\ndef go():\n    bt.logging.warning("star")\n')
        self.assertIn("a star import", action)
        self.assertIn("after the star import", action)
        self.assertIn("`import logging as std_logging`", action)

    def test_an_automatic_log_call_names_the_logger_it_needs(self):
        action = self.log_action('import bittensor as bt\nbt.logging.info("hi")\n')
        self.assertTrue(action.startswith("Automatic"), action)
        self.assertIn("`import logging` and `logger = logging.getLogger(__name__)`", action)

    def test_the_pin_comes_last_and_says_apply_again(self):
        tree(self.work, {"a.py": V10_CALL, "requirements.txt": "bittensor==10.5.0\n"})
        last = self.build().tasks[-1]
        self.assertEqual((last.kind, last.phase, last.path), ("A-DEP-PIN", "dependencies", "requirements.txt"))
        self.assertIn("again", last.action)
        self.assertIn("bittensor>=11.3.16,<11.4", last.action)

    def test_generic_and_signature_suggestions_stay_prose(self):
        tree(self.work, {"a.py": 'import bittensor as bt\nw = bt.wallet(config=None)\ndendrite = bt.Dendrite(wallet=w)\n'})
        kinds = {t.kind: t for t in self.build().tasks}
        self.assertTrue(kinds["B-SIGNATURE"].action.startswith("Pass only the arguments"), kinds["B-SIGNATURE"].action)
        self.assertNotIn("Replace", kinds["wire-client"].action)

    def test_a_replacement_spanning_lines_is_named_without_its_old_text(self):
        tree(self.work, {"a.py": 'import bittensor as bt\nsub = bt.Subtensor("finney")\ngraph = sub.metagraph(\n    1,\n)\n'})
        [task] = self.build().tasks
        self.assertEqual(task.action, "Change the flagged code (lines 3-5) to `sub.subnets.metagraph(1,)`.")

    def test_findings_in_tests_go_to_the_tests_phase(self):
        tree(self.work, {"tests/test_a.py": V10_CALL, "a.py": V10_CALL})
        phases = [(t.path, t.phase, t.in_tests) for t in self.build().tasks]
        self.assertEqual(phases, [("a.py", "chain", False), ("tests/test_a.py", "tests", True)])

    def test_no_baseline_is_a_before_step(self):
        tree(self.work, {"a.py": V10_CALL})
        self.assertTrue(any("--baseline" in step for step in self.build().before))
        tree(self.before, {"a.py": V10_CALL})
        self.assertFalse(any("--baseline" in step for step in self.build(baseline=True).before))

    def test_a_clean_repository_has_no_task(self):
        tree(self.work, {"a.py": V11})
        tasks = self.build()
        self.assertEqual((tasks.tasks, tasks.exit_code), ((), 0))


class VerifyTaskTests(_Repos):
    def test_logging_setup_is_a_task_after_a_log_migration(self):
        tree(self.before, {"neurons/miner.py": MINER.format(imports='import bittensor as bt\nbt.logging.info("up")\n')})
        migrated = MINER.format(imports='import logging\nlogger = logging.getLogger(__name__)\nlogger.info("up")\n')
        tree(self.work, {"neurons/miner.py": migrated})
        tasks = self.build(baseline=True)
        self.assertEqual([(t.kind, t.phase, t.path) for t in tasks.tasks], [("logging-setup", "logging", "neurons/miner.py")])
        self.assertIn("basicConfig", tasks.tasks[0].action)
        self.assertEqual(tasks.acceptance, "python3 -m auditor migrate verify work --baseline before")

    def test_a_broken_file_is_fixed_first(self):
        tree(self.before, {"a.py": "import bittensor as bt\nx = 1\n", "b.py": V10_CALL})
        tree(self.work, {"a.py": "import bittensor as bt\nx = (\n", "b.py": V10_CALL})
        tasks = self.build(baseline=True)
        first = tasks.tasks[0]
        self.assertEqual((first.id, first.phase, first.kind, first.path), ("T1", "fix", "broken", "a.py"))
        self.assertEqual(first.snippet, "x = (")
        self.assertEqual([t.kind for t in tasks.tasks], ["broken", "B-SUBTENSOR"])

    def test_introduced_findings_are_listed_once_to_fix(self):
        tree(self.before, {"a.py": V11})
        tree(self.work, {"a.py": INVENTED})
        tasks = self.build(baseline=True)
        self.assertEqual([(t.phase, t.kind) for t in tasks.tasks], [("fix", "introduced")])
        self.assertIn("introduced", tasks.tasks[0].change)

    def test_deleted_imports_and_missing_scaffold_are_fixed_first(self):
        protocol = "import bittensor as bt\n\n\nclass Ping(bt.Synapse):\n    text: str\n"
        tree(self.before, {"pkg/__init__.py": "from . import protocol\n", "pkg/protocol.py": protocol})
        tree(self.work, {"pkg/__init__.py": "from . import protocol\n"})
        tasks = self.build(baseline=True)
        kinds = [(t.phase, t.kind, t.path) for t in tasks.tasks]
        self.assertIn(("fix", "deleted-import", "pkg/__init__.py"), kinds)
        self.assertIn(("fix", "missing-scaffold", "pkg/protocol_v11_server.py"), kinds)

    def test_scaffold_not_yet_generated_is_a_before_step_not_a_missing_file(self):
        tree(self.before, TEMPLATE)
        tree(self.work, TEMPLATE)
        tasks = self.build(baseline=True)
        self.assertNotIn("missing-scaffold", [t.kind for t in tasks.tasks])
        self.assertTrue(any("--scaffold` first" in step and "generates" in step for step in tasks.before), tasks.before)

    def test_ids_follow_the_phase_order(self):
        tree(self.before, {"a.py": "import bittensor as bt\nx = 1\n"})
        tree(
            self.work,
            {
                "a.py": "import bittensor as bt\nx = (\n",
                "b.py": 'import bittensor as bt\nbt.logging.info("x", "y")\n',
                "c.py": V10_CALL,
                "requirements.txt": "bittensor==10.5.0\n",
            },
        )
        tasks = self.build(baseline=True)
        order = [PHASE_ORDER.index(t.phase) for t in tasks.tasks]
        self.assertEqual(order, sorted(order))
        self.assertEqual([t.id for t in tasks.tasks], [f"T{n}" for n in range(1, len(tasks.tasks) + 1)])



FORWARD = "async def dummy(self, request: DummyRequest, caller: bittensor.http_auth.Caller) -> DummyResponse"


class NetworkTaskTests(_Repos):
    def files(self, extra=None):
        return {**TEMPLATE, "requirements.txt": "bittensor==10.5.0\n", **(extra or {})}

    def scaffolded(self, extra=None):
        tree(self.before, self.files(extra))
        tree(self.work, self.files(extra))
        apply_repo(self.work, write=True, force=True, scaffold=True)
        return self.build(baseline=True)

    def kinds(self, tasks):
        found = {}
        for task in tasks.tasks:
            found.setdefault(task.kind, []).append(task)
        return found

    def test_scaffold_tasks_name_the_generated_symbols(self):
        tasks = self.scaffolded()
        kinds = self.kinds(tasks)
        [forward] = kinds["forward"]
        self.assertEqual((forward.phase, forward.path, forward.line), ("server", "neurons/miner.py", 6))
        self.assertEqual(forward.target, "template/protocol_v11_server.py:Handlers.dummy")
        self.assertEqual(forward.signature, FORWARD)
        [blacklist] = kinds["blacklist"]
        self.assertEqual(blacklist.target, "template/protocol_v11_server.py:check_caller")
        self.assertTrue(blacklist.signature.startswith("def check_caller(metagraph: Optional[bittensor.Metagraph]"))
        [call] = kinds["call-site"]
        self.assertEqual((call.phase, call.path, call.line), ("client", "template/validator/forward.py", 5))
        self.assertEqual(call.target, "template/protocol_v11_client.py:query_dummy")
        self.assertTrue(call.signature.startswith("async def query_dummy("), call.signature)
        [deserialize] = kinds["deserialize"]
        self.assertEqual((deserialize.phase, deserialize.target), ("models", "template/protocol_v11.py:DummyResponse"))
        self.assertEqual(
            deserialize.signature,
            "DummyRequest(dummy_input: int)\nDummyResponse(dummy_output: typing.Optional[int] = None)",
        )
        self.assertTrue(tasks.scaffold)
        self.assertFalse(any("--scaffold" in step for step in tasks.before))

    def test_the_axon_and_dendrite_are_wired_to_the_scaffold(self):
        kinds = self.kinds(self.scaffolded())
        [wire] = kinds["wire-server"]
        self.assertEqual((wire.phase, wire.path, wire.line, wire.tier), ("server", "template/base/miner.py", 6, "C"))
        self.assertEqual(wire.target, "template/protocol_v11_server.py:create_app")
        self.assertIn("def create_app(", wire.signature)
        self.assertIn("def create_router(*, hotkey_ss58: str, get_metagraph:", wire.signature)
        self.assertIn("async def publish_endpoint(", wire.signature)
        self.assertIn("uvicorn", wire.action)

    def test_the_dendrite_is_wired_to_the_query_functions(self):
        validator = (
            "import bittensor as bt\n\n\nclass BaseValidatorNeuron:\n"
            "    def __init__(self, wallet):\n        self.dendrite = bt.Dendrite(wallet=wallet)\n"
        )
        [wire] = self.kinds(self.scaffolded({"template/base/validator.py": validator}))["wire-client"]
        self.assertEqual((wire.phase, wire.path, wire.line), ("client", "template/base/validator.py", 6))
        self.assertEqual(wire.target, "template/protocol_v11_client.py:query_dummy")
        self.assertTrue(wire.signature.startswith("async def query_dummy("), wire.signature)
        self.assertIn("template/protocol_v11_client.py", wire.action)

    def test_without_a_scaffold_the_axon_and_dendrite_are_wired_by_hand(self):
        tree(self.work, {
            "miner.py": "import bittensor as bt\naxon = bt.Axon(port=8091)\n",
            "client.py": "import bittensor as bt\ndendrite = bt.Dendrite(wallet=None)\n",
        })
        tasks = self.build()
        kinds = self.kinds(tasks)
        [server], [client] = kinds["wire-server"], kinds["wire-client"]
        self.assertEqual((server.target, client.target), ("bittensor.ServeAxon", "bittensor.http_auth.sign"))
        self.assertIn("No server was generated here", server.action)
        self.assertIn("bittensor.http_auth.verify", server.action)
        self.assertIn("No client was generated here", client.action)
        self.assertTrue(client.signature.startswith("bittensor.http_auth.sign(wallet, *"))
        self.assertFalse(tasks.scaffold)
        self.assertNotIn("scaffold-deps", kinds)

    def test_wiring_follows_the_protocol_each_file_uses(self):
        tree(self.work, {
            "app/protocol.py": "import bittensor as bt\nclass Ping(bt.Synapse):\n    x: int = 0\n",
            "app/miner.py": (
                "import bittensor as bt\nfrom app.protocol import Ping\nasync def fwd(s: Ping) -> Ping:\n"
                "    return s\nax = bt.Axon()\nax.attach(forward_fn=fwd)\n"
            ),
            "stream/protocol.py": "import bittensor as bt\nclass Flow(bt.StreamingSynapse):\n    z: int = 0\n",
            "stream/client.py": "import bittensor as bt\nfrom protocol import Flow\nd = bt.Dendrite(wallet=None)\n",
            "stream/miner.py": (
                "import bittensor as bt\nfrom protocol import Flow\nasync def flow(s: Flow) -> Flow:\n"
                "    return s\nax = bt.Axon()\nax.attach(forward_fn=flow)\n"
            ),
        })
        wires = {(t.path, t.kind): t for t in self.build().tasks if t.kind.startswith("wire-")}
        self.assertEqual(wires[("app/miner.py", "wire-server")].target, "app/protocol_v11_server.py:create_app")
        stream_server = wires[("stream/miner.py", "wire-server")]
        self.assertEqual(stream_server.target, "bittensor.ServeAxon")
        self.assertTrue(stream_server.action.startswith("No server was generated for Flow"), stream_server.action)
        self.assertNotIn("protocol_v11", stream_server.action)
        stream_client = wires[("stream/client.py", "wire-client")]
        self.assertEqual(stream_client.target, "bittensor.http_auth.sign")
        self.assertTrue(stream_client.action.startswith("No client was generated for Flow"), stream_client.action)
        self.assertNotIn("query_ping", stream_client.action)

    def test_every_synapse_class_is_retired_once(self):
        protocol = TEMPLATE["template/protocol.py"] + (
            "\n\nclass Base(\n    bt.Synapse,\n):\n    shared: str = ''\n\n\nclass Child(Base):\n    extra: int = 0\n"
        )
        tree(self.work, self.files({"template/protocol.py": protocol}))
        tasks = self.build()
        retired = [(t.line, t.action.split(" once")[0]) for t in tasks.tasks if t.kind == "retire-class"]
        self.assertEqual(retired, [(5, "Delete class Dummy"), (13, "Delete class Base"), (19, "Delete class Child")])
        neuron = [t for t in tasks.tasks if t.kind == "C-NEURON" and t.path == "template/protocol.py"]
        self.assertEqual(neuron, [])
        child = next(t for t in tasks.tasks if t.kind == "retire-class" and t.line == 19)
        self.assertIn("not-attached", child.action)

    def test_retiring_the_protocol_names_every_importer(self):
        kinds = self.kinds(self.scaffolded())
        [retire] = kinds["retire-class"]
        self.assertEqual((retire.phase, retire.path, retire.line), ("retire", "template/protocol.py", 5))
        self.assertEqual(retire.target, "template/protocol_v11.py:DummyRequest")
        self.assertIn("Delete class Dummy", retire.action)
        [package] = kinds["package-import"]
        self.assertEqual((package.phase, package.path, package.line), ("retire", "template/__init__.py", 1))
        self.assertIn("template/protocol_v11_server.py", package.action)
        self.assertEqual(
            sorted((t.path, t.line) for t in kinds["retire-import"]),
            [("neurons/miner.py", 6), ("template/validator/forward.py", 1)],
        )

    def test_the_scaffold_needs_its_packages_declared(self):
        [deps] = self.kinds(self.scaffolded())["scaffold-deps"]
        self.assertEqual((deps.phase, deps.path), ("dependencies", "requirements.txt"))
        for name in ("fastapi", "httpx", "pydantic", "uvicorn"):
            self.assertIn(name, deps.action)
        self.assertIn(" in requirements.txt", deps.action)
        declared = "bittensor==10.5.0\nfastapi>=0.110\nhttpx\npydantic>=2\n"
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.work, self.before = self.root / "work", self.root / "before"
        self.assertNotIn("scaffold-deps", self.kinds(self.scaffolded({"requirements.txt": declared})))

    def test_a_script_import_names_the_protocol_beside_it(self):
        protocol = "import bittensor as bt\n\n\nclass {name}(bt.Synapse):\n    text: str\n"
        tree(self.work, {
            "a/protocol.py": protocol.format(name="Alpha"),
            "b/protocol.py": protocol.format(name="Beta"),
            "b/client.py": "from protocol import Beta\n",
        })
        [task] = [t for t in self.build().tasks if t.kind == "retire-import"]
        self.assertEqual((task.path, task.line), ("b/client.py", 1))
        self.assertIn("b/protocol.py (which defines Beta)", task.change)

    def test_before_apply_the_scaffold_is_a_before_step(self):
        tree(self.work, self.files())
        tasks = self.build()
        step = next(step for step in tasks.before if "--scaffold" in step)
        self.assertIn("`python3 -m auditor migrate apply work --write --scaffold`", step)
        self.assertIn("template/protocol_v11_server.py", step)
        forward = next(t for t in tasks.tasks if t.kind == "forward")
        self.assertEqual(forward.signature, FORWARD)
        self.assertFalse((self.work / "template/protocol_v11_server.py").exists())

    def test_a_synapse_only_sent_gets_a_manual_call_site_task(self):
        protocol = TEMPLATE["template/protocol.py"] + "\n\nclass Ping(bt.Synapse):\n    text: str\n"
        validator = (
            "import bittensor as bt\nfrom template.protocol import Ping\n\n\n"
            "async def probe(dendrite):\n    return await dendrite(axons=[], synapse=Ping(text='x'))\n"
        )
        tree(self.work, self.files({"template/protocol.py": protocol, "neurons/validator.py": validator}))
        tasks = self.build()
        [call] = [t for t in tasks.tasks if t.kind == "call-site" and t.path == "neurons/validator.py"]
        self.assertEqual((call.phase, call.line, call.target), ("client", 6, "bittensor.http_auth.sign"))
        self.assertIn("No client function was generated for Ping", call.action)
        self.assertTrue(call.signature.startswith("bittensor.http_auth.sign(wallet, *, method, path, body, receiver_ss58"))
        self.assertIn("not-attached", self.kinds(tasks))

    def test_streaming_and_unresolved_attach_tasks_are_kept(self):
        protocol = TEMPLATE["template/protocol.py"] + "\n\nclass Stream(bt.StreamingSynapse):\n    text: str\n"
        extra = "import bittensor as bt\n\n\ndef wire(axon):\n    axon.attach(forward_fn=lambda synapse: synapse)\n"
        tree(self.work, self.files({"template/protocol.py": protocol, "template/base/extra.py": extra}))
        kinds = self.kinds(self.build())
        self.assertEqual([t.phase for t in kinds["streaming"]], ["server"])
        self.assertEqual([(t.phase, t.path) for t in kinds["attach"]], [("server", "template/base/extra.py")])


if __name__ == "__main__":
    unittest.main()
