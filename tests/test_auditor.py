import json, subprocess, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from auditor.audit import run_audit
from auditor.checks import CHECK_IDS
from auditor.model import AuditError
from auditor.remote import is_url, validate_github_url
from auditor.report import to_dict, to_markdown

ROOT = Path(__file__).resolve().parents[1]

def write(root, rel, text):
    p = root / rel; p.parent.mkdir(parents=True, exist_ok=True); p.write_text(text, encoding="utf-8")

def good_repo(root: Path):
    write(root, "README.md", """# Demo Subnet

A demo subnet that scores miner responses for launch readiness testing.

## Installation
pip install -r requirements.txt

## Miner
Run the miner: python neurons/miner.py --netuid 1

## Validator
Run the validator: python neurons/validator.py --netuid 1

## Mechanism
The incentive mechanism scoring rewards correct responses. Scoring is
documented here and in docs/mechanism.md. Anti-gaming: sybil and
collusion checks, duplicate detection. Validators call set_weights.
Deployment: testnet netuid 1, mainnet netuid 2.
Docs: [mechanism](docs/mechanism.md)
""")
    write(root, "docs/mechanism.md", "# Mechanism\nIncentive mechanism scoring and reward design. Anti-gaming sybil collusion duplicate detection. set_weights each epoch. netuid 1 testnet.\n")
    write(root, "requirements.txt", "bittensor>=8.0,<9.0\nrequests==2.32.0\n")
    write(root, "LICENSE", "MIT License\nCopyright (c) 2026 Demo\nPermission is hereby granted, free of charge.\n")
    write(root, ".gitignore", "wallets/\n*.hotkey\n.bittensor/\n__pycache__/\n")
    write(root, "protocol.py", "from bittensor import Synapse\nclass DemoSynapse(Synapse):\n    prompt: str = ''\n")
    write(root, "reward.py", "def reward(response):\n    return 1.0 if response else 0.0\n")
    write(root, "neurons/miner.py", "from protocol import DemoSynapse\ndef load_wallet():\n    raise NotImplementedError\ndef main():\n    wallet = load_wallet(); axon = wallet.axon\n    print(wallet, axon, DemoSynapse)\nif __name__ == '__main__':\n    main()\n")
    write(root, "neurons/validator.py", "from reward import reward\ndef load_metagraph():\n    raise NotImplementedError\ndef main():\n    metagraph = load_metagraph(); dendrite = metagraph.dendrite\n    print(metagraph, dendrite, reward('x'))\n    set_weights = lambda: None; set_weights()\nif __name__ == '__main__':\n    main()\n")
    write(root, "tests/test_reward.py", "import unittest\nclass T(unittest.TestCase):\n    def test_ok(self): self.assertTrue(True)\n")
    write(root, ".github/workflows/ci.yml", "name: ci\non: [push]\njobs:\n  test:\n    runs-on: ubuntu-latest\n    steps:\n      - run: python -m unittest\n")

class AuditorTests(unittest.TestCase):
    def test_good_repo_high_score_exit0(self):
        with tempfile.TemporaryDirectory() as d:
            good_repo(Path(d)); r = run_audit(d)
            self.assertEqual(tuple(c.id for c in r.checks), CHECK_IDS)
            self.assertEqual(len(r.checks), 20)
            self.assertFalse(r.hard_fail, r.hard_fail_reasons)
            self.assertGreaterEqual(r.percent, 80, to_markdown(r))
            self.assertEqual(r.exit_code, 0)
    def test_bad_repo_hard_fail_exit2(self):
        with tempfile.TemporaryDirectory() as d:
            write(Path(d), "README.md", "# x\n")
            r = run_audit(d)
            self.assertTrue(r.hard_fail); self.assertEqual(r.exit_code, 2)
            self.assertLess(r.percent, 70)
    def test_empty_miner_is_hard_fail(self):
        with tempfile.TemporaryDirectory() as d:
            good_repo(Path(d)); write(Path(d), "neurons/miner.py", "")
            r = run_audit(d)
            self.assertEqual(r.check("miner_entrypoint").status, "fail")
            self.assertEqual(r.exit_code, 2)
    def test_secret_redacted_hard_fail(self):
        with tempfile.TemporaryDirectory() as d:
            good_repo(Path(d))
            # Deliberately invalid words. Exercise the detector without a real mnemonic.
            secret = "zzinert " * 11 + "zzstop"
            write(Path(d), "config.py", f'MNEMONIC = "{secret}"\n')
            r = run_audit(d)
            self.assertTrue(r.hard_fail)
            self.assertNotIn(secret, to_markdown(r))
            self.assertNotIn(secret, json.dumps(to_dict(r)))
    def test_threshold_exit1_without_hard_fail(self):
        with tempfile.TemporaryDirectory() as d:
            good_repo(Path(d)); r = run_audit(d, threshold=100)
            if r.percent < 100:
                self.assertEqual(r.exit_code, 1)
    def test_cli_json_and_markdown(self):
        with tempfile.TemporaryDirectory() as d:
            good_repo(Path(d))
            out = subprocess.run([sys.executable, "-m", "auditor", d, "--json"],
                                 cwd=ROOT, capture_output=True, text=True)
            self.assertEqual(out.returncode, 0, out.stderr)
            data = json.loads(out.stdout)
            self.assertEqual(len(data["checks"]), 20)
            self.assertIn("categories", data)
            out2 = subprocess.run([sys.executable, "-m", "auditor", d],
                                  cwd=ROOT, capture_output=True, text=True)
            self.assertIn("Category subscores", out2.stdout)
    def test_cli_bad_path(self):
        # Tool/input error is exit 3, distinct from hard fail (2), and
        # produces no JSON report on stdout.
        out = subprocess.run([sys.executable, "-m", "auditor", "/nonexistent-xyz", "--json"],
                             cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(out.returncode, 3)
        self.assertEqual(out.stdout, "")
        self.assertIn("error:", out.stderr)
    def test_subcommand_neuron_entrypoint_both_roles(self):
        # scripts/neuron.py miner|validator dispatcher (specwright layout):
        # no neurons/miner.py, roles proven by argparse choices in-file.
        with tempfile.TemporaryDirectory() as d:
            root = Path(d); good_repo(root)
            (root / "neurons/miner.py").unlink(); (root / "neurons/validator.py").unlink()
            write(root, "protocol.py", "VALUE = 1\n")  # no Synapse: wire format must carry it
            write(root, "specwright/__init__.py", "")
            write(root, "specwright/neurons.py",
                  "class Miner:\n    def __init__(self, wallet): self.wallet = wallet\n"
                  "class Validator:\n    def __init__(self, wallet): self.wallet = wallet\n")
            write(root, "specwright/protocol.py",
                  "from dataclasses import dataclass\n"
                  "@dataclass(frozen=True)\nclass PackInfo:\n    netuid: int\n"
                  "def format_pack(i):\n    return str(i.netuid)\n"
                  "def parse_pack(text):\n    return PackInfo(int(text))\n")
            write(root, "scripts/neuron.py",
                  '"""Run: python scripts/neuron.py miner --netuid 1\n'
                  '     python scripts/neuron.py validator --netuid 1"""\n'
                  "import argparse\nfrom specwright import neurons, protocol\n"
                  "def main():\n"
                  "    ap = argparse.ArgumentParser()\n"
                  "    ap.add_argument('role', choices=['owner', 'miner', 'validator'])\n"
                  "    ap.add_argument('--wallet', required=True)\n"
                  "    a = ap.parse_args()\n"
                  "    wallet = a.wallet\n"
                  "    neuron = neurons.Miner(wallet) if a.role == 'miner' else neurons.Validator(wallet)\n"
                  "    print(neuron, protocol.PackInfo)\n"
                  "if __name__ == '__main__':\n    main()\n")
            r = run_audit(d)
            for role in ("miner", "validator"):
                check = r.check(f"{role}_entrypoint")
                self.assertEqual(check.status, "pass", to_markdown(r))
                self.assertTrue(any(e.path == "scripts/neuron.py" and e.line > 0
                                    for e in check.evidence), check.evidence)
            self.assertFalse(r.hard_fail, r.hard_fail_reasons)
            # dataclass/parse/format wire format in protocol.py passes protocol
            proto = r.check("protocol")
            self.assertEqual(proto.status, "pass", to_markdown(r))
            self.assertTrue(any("wire-format" in e.message for e in proto.evidence), proto.evidence)
    def test_shared_dispatcher_without_role_is_hard_fail(self):
        # A neuron.py that only serves miner must not pass validator, and a
        # shell dispatcher with no main/auth reference stays HARD FAIL.
        with tempfile.TemporaryDirectory() as d:
            root = Path(d); good_repo(root)
            (root / "neurons/miner.py").unlink(); (root / "neurons/validator.py").unlink()
            write(root, "scripts/neuron.py",
                  "import argparse\n"
                  "def main():\n"
                  "    ap = argparse.ArgumentParser()\n"
                  "    ap.add_argument('role', choices=['miner'])\n"
                  "    ap.add_argument('--wallet', required=True)\n"
                  "    wallet = ap.parse_args().wallet\n    print(wallet)\n"
                  "if __name__ == '__main__':\n    main()\n")
            r = run_audit(d)
            self.assertEqual(r.check("miner_entrypoint").status, "pass")
            self.assertEqual(r.check("validator_entrypoint").status, "fail")
            self.assertTrue(r.hard_fail); self.assertEqual(r.exit_code, 2)
        with tempfile.TemporaryDirectory() as d:
            root = Path(d); good_repo(root)
            (root / "neurons/miner.py").unlink(); (root / "neurons/validator.py").unlink()
            write(root, "scripts/neuron.py",
                  "import argparse\nap = argparse.ArgumentParser()\n"
                  "ap.add_argument('role', choices=['miner', 'validator'])\n")
            r = run_audit(d)
            self.assertEqual(r.check("miner_entrypoint").status, "fail")
            self.assertTrue(r.hard_fail); self.assertEqual(r.exit_code, 2)
    def test_dataclass_outside_protocol_module_does_not_pass(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d); good_repo(root)
            write(root, "protocol.py", "VALUE = 1\n")
            write(root, "config.py",
                  "from dataclasses import dataclass\n@dataclass\nclass Cfg:\n    x: int = 1\n"
                  "def parse_cfg(t):\n    return Cfg()\n")
            r = run_audit(d)
            self.assertEqual(r.check("protocol").status, "fail", to_markdown(r))
    def test_relative_links_exist_pass_missing_warn(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d); good_repo(root)  # README links docs/mechanism.md (exists)
            r = run_audit(d)
            self.assertEqual(r.check("links").status, "pass", to_markdown(r))
            readme = (root / "README.md").read_text()
            write(root, "README.md", readme + "\n[missing](docs/nope.md) and [ok](docs/mechanism.md#scoring)\n")
            r2 = run_audit(d)
            links = r2.check("links")
            self.assertEqual(links.status, "warn", to_markdown(r2))
            self.assertTrue(any("broken relative link" in e.message and "docs/nope.md" in e.message
                                for e in links.evidence), links.evidence)
    def test_archived_banner_and_json_field(self):
        with tempfile.TemporaryDirectory() as d:
            good_repo(Path(d))
            plain = run_audit(d)
            self.assertFalse(plain.archived)
            self.assertNotIn("Maintenance risk", to_markdown(plain))
            self.assertIsNone(to_dict(plain)["maintenance_risk"])
            r = run_audit(d, archived=True)
            self.assertTrue(r.archived)
            self.assertEqual(r.percent, plain.percent)  # banner only, no score change
            md = to_markdown(r)
            self.assertIn("Maintenance risk: high (archived repository)", md)
            self.assertIn("--archived", md)
            data = to_dict(r)
            self.assertTrue(data["archived"]); self.assertIn("archived", data["maintenance_risk"])
            out = subprocess.run([sys.executable, "-m", "auditor", d, "--archived", "--json"],
                                 cwd=ROOT, capture_output=True, text=True)
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertTrue(json.loads(out.stdout)["archived"])
    def test_readme_role_tree_or_heading_only_is_warn(self):
        # Directory-tree lines / headings / prose mentions are not run docs.
        with tempfile.TemporaryDirectory() as d:
            root = Path(d); good_repo(root)
            write(root, "README.md", """# Demo Subnet

A demo subnet that scores miner responses for launch readiness testing.

## Miner
## Validator

```
├── miner.py          # Miner node script
├── validator.py      # Validator node script
```

- `neurons/miner.py`: defines miner behavior.
- `neurons/validator.py`: defines validator behavior.
""")
            r = run_audit(d)
            self.assertEqual(r.check("readme_miner").status, "warn", to_markdown(r))
            self.assertEqual(r.check("readme_validator").status, "warn", to_markdown(r))
    def test_readme_role_fenced_run_command_passes(self):
        # Shared-dispatcher commands in a fenced block under a Run heading.
        with tempfile.TemporaryDirectory() as d:
            root = Path(d); good_repo(root)
            write(root, "scripts/neuron.py", "def main():\n    pass\n")
            write(root, "README.md", """# Demo Subnet

A demo subnet that scores miner responses for launch readiness testing.

## Run

```bash
python scripts/neuron.py validator --netuid 1 --wallet W
python scripts/neuron.py miner --netuid 1 --wallet W
```
""")
            r = run_audit(d)
            self.assertEqual(r.check("readme_miner").status, "pass", to_markdown(r))
            self.assertEqual(r.check("readme_validator").status, "pass", to_markdown(r))
    def test_keyword_stuffing_and_placeholder_wallet_hard_fail(self):
        # Perfect README, but entrypoints are keyword shells: no main in
        # miner, and validator only binds wallet/metagraph to None.
        with tempfile.TemporaryDirectory() as d:
            root = Path(d); good_repo(root)
            write(root, "neurons/miner.py",
                  "# wallet metagraph axon dendrite protocol reward miner\n"
                  "KEYWORDS = 'wallet metagraph axon dendrite protocol reward'\n")
            write(root, "neurons/validator.py",
                  "def main():\n    wallet = None; metagraph = None; axon = None\n"
                  "    print(wallet, metagraph, axon)\n"
                  "if __name__ == '__main__':\n    main()\n")
            r = run_audit(d)
            self.assertEqual(r.check("miner_entrypoint").status, "fail")
            self.assertEqual(r.check("validator_entrypoint").status, "fail", to_markdown(r))
            self.assertTrue(r.hard_fail); self.assertEqual(r.exit_code, 2)
    def test_shallow_clone_activity_annotated(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d); good_repo(root)
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)
            subprocess.run(["git", "-C", str(root), "add", "-A"], check=True)
            subprocess.run(["git", "-C", str(root), "-c", "user.email=t@t",
                            "-c", "user.name=t", "commit", "-qm", "init"], check=True)
            (root / ".git/shallow").write_text("0" * 40 + "\n")
            r = run_audit(d)
            act = r.check("activity_hint")
            self.assertIn("shallow clone", act.summary)
            self.assertNotIn("1 commit", act.summary)
            self.assertIn("x 100", to_markdown(r))
            self.assertIn("points_max", to_dict(r)["score_explanation"])
    def test_github_url_validation_no_network(self):
        self.assertEqual(validate_github_url("https://github.com/owner/repo"),
                         "https://github.com/owner/repo.git")
        self.assertEqual(validate_github_url("https://github.com/owner/repo.git/"),
                         "https://github.com/owner/repo.git")
        for bad in ("http://github.com/owner/repo",
                    "https://token@github.com/owner/repo",
                    "https://user:pass@github.com/owner/repo",
                    "https://gitlab.com/owner/repo",
                    "https://github.com/owner",
                    "https://github.com/owner/repo?x=1",
                    "git@github.com:owner/repo.git",
                    "ssh://git@github.com/owner/repo.git"):
            with self.assertRaises(AuditError, msg=bad):
                validate_github_url(bad)
        self.assertTrue(is_url("https://github.com/owner/repo"))
        self.assertFalse(is_url("/tmp/repo"))
        out = subprocess.run([sys.executable, "-m", "auditor",
                              "http://github.com/owner/repo"],
                             cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(out.returncode, 3)
        self.assertIn("https", out.stderr)

    def test_nested_auditor_tool_does_not_inflate_target(self):
        # CI pollution regression: the auditor cloned inside the target
        # (auditor-tool/) must not lend the target its tests/protocol.
        with tempfile.TemporaryDirectory() as d:
            root = Path(d); good_repo(root)
            (root / "tests/test_reward.py").unlink()
            (root / ".github/workflows/ci.yml").unlink()
            before = run_audit(d)
            write(root, "auditor-tool/tests/test_auditor.py",
                  "def test_tool():\n    assert True\n")
            write(root, "auditor-tool/auditor/checks.py",
                  "def protocol_reward():\n    return 1\n")
            write(root, "auditor-tool/.github/workflows/ci.yml",
                  "jobs:\n  t:\n    steps:\n      - run: pytest\n")
            after = run_audit(d)
            self.assertEqual(before.percent, after.percent)
            self.assertEqual(before.exit_code, after.exit_code)
            self.assertEqual(
                [(c.id, c.status) for c in before.checks],
                [(c.id, c.status) for c in after.checks])
            for check in after.checks:
                for e in check.evidence:
                    self.assertFalse(e.path.startswith("auditor-tool/"), e)
        # The shipped CI example isolates target/ and auditor-tool/.
        yml = (ROOT / "examples/github-action.yml").read_text()
        self.assertIn("path: target", yml)
        self.assertIn("path: auditor-tool", yml)
        self.assertIn("lotuslilili5-blip/subnet-launch-readiness-auditor", yml)
        self.assertIn("../target", yml)
        self.assertIn("if: always()", yml)
        self.assertNotIn("<owner>", yml)
    def test_empty_main_uncalled_helper_and_ci_comments(self):
        # Codex counter-example: empty mains, uncalled protocol_label,
        # print-only test, CI that is only a comment.
        entry = "def main(): pass\ndef protocol_label(): return 'draft'\n"
        results = []
        for comment in ("# TODO: pytest\n", "# TODO: tests\n"):
            with tempfile.TemporaryDirectory() as d:
                root = Path(d)
                write(root, "README.md", "# Demo\n\nA disposable example.\n\n"
                      "## Run\npython miner.py\npython validator.py\n")
                write(root, "miner.py", entry)
                write(root, "validator.py", entry)
                write(root, "protocol.py", "def parse_label(text): return text\n")
                write(root, "tests/test_note.py",
                      "def test_note(): print('TODO')\n")
                write(root, ".github/workflows/ci.yml", comment)
                r = run_audit(d)
                results.append(r)
                self.assertEqual(r.check("miner_entrypoint").status, "fail")
                self.assertEqual(r.check("validator_entrypoint").status, "fail")
                self.assertTrue(r.hard_fail); self.assertEqual(r.exit_code, 2)
                self.assertEqual(r.check("tests").status, "warn")
                self.assertEqual(r.check("ci").status, "warn")
        # The two comments must give identical CI verdicts and scores.
        self.assertEqual(results[0].percent, results[1].percent)
        self.assertEqual(results[0].check("ci").status,
                         results[1].check("ci").status)
    def test_ci_step_name_is_not_a_command_and_assert_tests_pass(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d); good_repo(root)
            write(root, ".github/workflows/ci.yml",
                  "jobs:\n  t:\n    steps:\n      - name: Run pytest suite\n"
                  "        run: echo hello # pytest\n")
            r = run_audit(d)
            self.assertEqual(r.check("ci").status, "warn", to_markdown(r))
            write(root, ".github/workflows/ci.yml",
                  "jobs:\n  t:\n    steps:\n      - name: Tests\n"
                  "        run: |\n          python -m pytest -q\n")
            self.assertEqual(run_audit(d).check("ci").status, "pass")
            write(root, "tests/test_reward.py",
                  "import pytest\ndef test_raises():\n"
                  "    with pytest.raises(ValueError):\n"
                  "        raise ValueError\n")
            self.assertEqual(run_audit(d).check("tests").status, "pass")
    def test_relative_import_matches_absolute_evidence(self):
        def build(root, import_line):
            write(root, "src/demo/__init__.py", "")
            write(root, "src/demo/engine.py",
                  "def run(role):\n    protocol = role\n    return protocol\n")
            for role in ("miner", "validator"):
                write(root, f"src/demo/{role}.py",
                      f"{import_line}\ndef main():\n    print(run('{role}'))\n"
                      "if __name__ == '__main__':\n    main()\n")
        evidences = []
        for import_line in ("from .engine import run", "from demo.engine import run"):
            with tempfile.TemporaryDirectory() as d:
                root = Path(d); good_repo(root)
                (root / "neurons/miner.py").unlink()
                (root / "neurons/validator.py").unlink()
                build(root, import_line)
                r = run_audit(d)
                for role in ("miner", "validator"):
                    check = r.check(f"{role}_entrypoint")
                    self.assertEqual(check.status, "pass", to_markdown(r))
                    evidences.append(
                        [(e.path, e.line) for e in check.evidence
                         if "engine" in e.path])
        self.assertEqual(evidences[0], evidences[2])  # miner rel == abs
        self.assertEqual(evidences[1], evidences[3])  # validator rel == abs
        # Beyond-root, missing-target, and circular imports must not crash.
        with tempfile.TemporaryDirectory() as d:
            root = Path(d); good_repo(root)
            write(root, "neurons/miner.py",
                  "from ...nowhere import thing\nfrom .missing import x\n"
                  "def main():\n    wallet = thing\n    print(wallet, x)\n")
            write(root, "neurons/validator.py",
                  "from neurons.miner import main as other\n"
                  "def main():\n    metagraph = other\n    print(metagraph)\n")
            r = run_audit(d)  # must not raise
            self.assertEqual(r.check("miner_entrypoint").status, "warn")  # its file is not there
    def test_cli_py_via_pyproject_and_explicit_entrypoint(self):
        cli = ("import argparse\n"
               "def run_miner(wallet):\n    print('miner', wallet)\n"
               "def run_validator(wallet):\n    print('validator', wallet)\n"
               "def main():\n"
               "    ap = argparse.ArgumentParser()\n"
               "    sub = ap.add_subparsers(dest='role', required=True)\n"
               "    sub.add_parser('miner'); sub.add_parser('validator')\n"
               "    ap.add_argument('--wallet', default='demo')\n"
               "    a = ap.parse_args()\n"
               "    if a.role == 'miner':\n        run_miner(a.wallet)\n"
               "    else:\n        run_validator(a.wallet)\n"
               "if __name__ == '__main__':\n    main()\n")
        with tempfile.TemporaryDirectory() as d:
            root = Path(d); good_repo(root)
            (root / "neurons/miner.py").unlink()
            (root / "neurons/validator.py").unlink()
            write(root, "scripts/cli.py", cli)
            write(root, "pyproject.toml",
                  '[project]\nname = "demo"\nversion = "0.1.0"\n'
                  '[project.scripts]\ndemo-subnet = "scripts.cli:main"\n')
            r = run_audit(d)
            self.assertEqual(r.check("miner_entrypoint").status, "pass", to_markdown(r))
            self.assertEqual(r.check("validator_entrypoint").status, "pass", to_markdown(r))
            self.assertFalse(r.hard_fail)
            # Explicit shared entrypoint works without pyproject too.
            (root / "pyproject.toml").unlink()
            r2 = run_audit(d, entrypoint="scripts/cli.py")
            self.assertEqual(r2.check("miner_entrypoint").status, "pass")
            self.assertEqual(r2.check("validator_entrypoint").status, "pass")
            out = subprocess.run(
                [sys.executable, "-m", "auditor", d,
                 "--entrypoint", "scripts/cli.py", "--json"],
                cwd=ROOT, capture_output=True, text=True)
            self.assertIn(out.returncode, (0, 1), out.stderr)
            self.assertFalse(json.loads(out.stdout)["hard_fail"])
        # Single-role cli must not pass the other role.
        with tempfile.TemporaryDirectory() as d:
            root = Path(d); good_repo(root)
            (root / "neurons/miner.py").unlink()
            (root / "neurons/validator.py").unlink()
            write(root, "scripts/cli.py",
                  cli.replace("sub.add_parser('validator')", "pass")
                     .replace("run_validator(a.wallet)", "print(a.wallet)"))
            r = run_audit(d, entrypoint="scripts/cli.py")
            self.assertEqual(r.check("miner_entrypoint").status, "pass", to_markdown(r))
            self.assertEqual(r.check("validator_entrypoint").status, "fail", to_markdown(r))
            self.assertTrue(r.hard_fail); self.assertEqual(r.exit_code, 2)
    def test_monorepo_subproject_path(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            sub = root / "apps/a"; sub.mkdir(parents=True)
            good_repo(sub)
            r = run_audit(sub)
            self.assertEqual(r.check("miner_entrypoint").status, "pass")
            self.assertEqual(r.check("validator_entrypoint").status, "pass")
            self.assertFalse(r.hard_fail)
    def test_shipped_fixtures_exit_codes(self):
        expected = {"complete": (0, False), "below": (1, False),
                    "missing-validator": (2, True)}
        for name, (code, hard) in expected.items():
            out = subprocess.run(
                [sys.executable, "-m", "auditor",
                 f"examples/fixtures/{name}", "--threshold", "80", "--json"],
                cwd=ROOT, capture_output=True, text=True)
            self.assertEqual(out.returncode, code, (name, out.stderr))
            data = json.loads(out.stdout)
            self.assertEqual(data["hard_fail"], hard, name)
            self.assertEqual(data["archive_status"], "unknown", name)
    def test_report_first_screen_and_archive_status(self):
        with tempfile.TemporaryDirectory() as d:
            good_repo(Path(d))
            plain = run_audit(d)
            md = to_markdown(plain)
            head = "\n".join(md.splitlines()[:8])
            self.assertIn("Archive status: unknown", head)
            self.assertIn("Static gate:", head)
            self.assertIn("Runtime not verified", head)
            self.assertIn(f"{plain.percent:.2f}/100", md.splitlines()[0])
            self.assertNotIn("Authentic", md)
            data = to_dict(plain)
            self.assertEqual(data["archive_status"], "unknown")
            self.assertIn("not supplied", data["archive_status_source"])
            self.assertFalse(data["runtime_verified"])
            arch = run_audit(d, archived=True)
            amd = to_markdown(arch)
            self.assertLess(amd.index("Maintenance risk"),
                            amd.index("Category subscores"))
            adata = to_dict(arch)
            self.assertEqual(adata["archive_status"], "archived")
            self.assertIn("--archived", adata["archive_status_source"])
    def test_invalid_input_no_report_file(self):
        with tempfile.TemporaryDirectory() as d:
            output = Path(d) / "report.json"
            out = subprocess.run(
                [sys.executable, "-m", "auditor", "/nonexistent-xyz",
                 "--json", "--output", str(output)],
                cwd=ROOT, capture_output=True, text=True)
            self.assertEqual(out.returncode, 3)
            self.assertEqual(out.stdout, "")
            self.assertFalse(output.exists())
    def test_activity_unscored(self):
        with tempfile.TemporaryDirectory() as d:
            good_repo(Path(d)); r = run_audit(d)
            act = [c for c in r.categories if c.id == "activity"][0]
            self.assertIsNone(act.score); self.assertFalse(act.scored)
            self.assertEqual(r.points_max, 90)

if __name__ == "__main__":
    unittest.main()
