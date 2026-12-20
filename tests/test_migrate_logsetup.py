"""Where standard library logging is configured (auditor.migrate.logsetup). Offline."""

import tempfile
import unittest
from pathlib import Path

from auditor.files import load_repo
from auditor.migrate.logsetup import find_logging_setup

MINER = (
    "{imports}"
    "def load_wallet():\n    raise NotImplementedError\n"
    "def main():\n    wallet = load_wallet(); axon = wallet.axon\n    print(wallet, axon)\n"
    "if __name__ == '__main__':\n    main()\n"
)


def setup_of(files):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for rel, text in files.items():
            path = root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        return find_logging_setup(load_repo(root))


class LoggingSetupTests(unittest.TestCase):
    def test_setup_reached_from_the_entrypoint(self):
        result = setup_of(
            {
                "neurons/miner.py": MINER.format(imports="import pkg.boot\n"),
                "pkg/__init__.py": "",
                "pkg/boot.py": "from .logconf import configure\n",
                "pkg/logconf.py": "import logging\n\n\ndef configure():\n    logging.basicConfig(level=logging.INFO)\n",
            }
        )
        self.assertEqual(result.searched, "entrypoints")
        self.assertEqual(result.entries, ("neurons/miner.py",))
        self.assertEqual([(e.path, e.line) for e in result.found], [("pkg/logconf.py", 5)])

    def test_setup_in_a_file_the_entrypoint_never_imports(self):
        result = setup_of(
            {
                "neurons/miner.py": MINER.format(imports=""),
                "tools/x.py": "import logging\nlogging.basicConfig()\n",
            }
        )
        self.assertEqual(result.searched, "entrypoints")
        self.assertEqual(result.found, ())

    def test_without_an_entrypoint_the_whole_repository_counts(self):
        result = setup_of({"lib/x.py": "import logging\nlogging.basicConfig()\n"})
        self.assertEqual((result.searched, result.entries), ("repository", ()))
        self.assertEqual([e.path for e in result.found], ["lib/x.py"])

    def test_what_counts_as_a_setup(self):
        result = setup_of(
            {
                "a.py": "from logging.config import dictConfig as dc\ndc({})\n",
                "b.py": "import logging\nroot = logging.getLogger()\nroot.addHandler(logging.StreamHandler())\n",
                "c.py": "import logging.config\nlogging.config.fileConfig('log.ini')\n",
                "d.py": "from logging import basicConfig as setup\nsetup()\n",
                "e.py": "import logging\nlogging.getLogger().setLevel(logging.INFO)\n",
                "f.py": "def basicConfig():\n    pass\nbasicConfig()\n",
                "g.py": "import logging as lg\nlg.root.addHandler(h)\nlg.getLogger('').addHandler(h)\n",
                # a handler on a named logger shows nothing from the modules' own loggers
                "h.py": "import logging\nlogging.getLogger('event').addHandler(h)\nev = logging.getLogger('event')\nev.addHandler(h)\n",
            }
        )
        self.assertEqual(
            [(e.path, e.line) for e in result.found],
            [("a.py", 2), ("b.py", 3), ("c.py", 2), ("d.py", 2), ("g.py", 2), ("g.py", 3)],
        )


if __name__ == "__main__":
    unittest.main()
