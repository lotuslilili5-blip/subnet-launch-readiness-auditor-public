"""Where a new module can be imported from, judged by the imports a repository already has."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from auditor.files import load_repo
from auditor.migrate.placement import Home, Homes, Planner

SDK = "import bittensor as bt\n"


def planner(files: dict[str, str], taken: tuple[str, ...] = ()) -> Planner:
    with tempfile.TemporaryDirectory() as tmp:
        for name, text in files.items():
            path = Path(tmp, name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        repo = load_repo(Path(tmp))
        for rel in repo.files:
            repo.text(rel)  # read while it is there
        return Planner(repo, taken)


def plan(
    files: dict[str, str], *users: str, existing: tuple[str, ...] = (), taken: tuple[str, ...] = ()
) -> Homes:
    """The homes of ``users``, or of every file that imports bittensor."""
    wanted = users or sorted(name for name, text in files.items() if "bittensor" in text)
    return planner(files, taken).plan(list(wanted), existing)


def said(homes: Homes) -> dict[str, tuple[str, str]]:
    return {path: (home.folder, home.package) for path, home in homes.imports.items()}


class OwnEvidenceTests(unittest.TestCase):
    """What the file itself imports."""

    def test_an_absolute_import_of_a_package(self) -> None:
        homes = plan(
            {
                "neurons/miner.py": SDK + "from template.protocol import Dummy\n",
                "template/__init__.py": "",
                "template/protocol.py": "class Dummy: pass\n",
            }
        )
        self.assertEqual(said(homes), {"neurons/miner.py": ("template", "template")})
        self.assertEqual(homes.copies, ("template",))
        home = homes.imports["neurons/miner.py"]
        self.assertEqual((home.evidence, home.after), ("own", 0))
        self.assertIn("template.protocol", home.because)

    def test_a_package_under_src(self) -> None:
        homes = plan(
            {
                "scripts/run.py": SDK + "import app.config\n",
                "src/app/__init__.py": "",
                "src/app/config.py": "",
            }
        )
        self.assertEqual(said(homes), {"scripts/run.py": ("src/app", "app")})

    def test_a_flat_repository(self) -> None:
        homes = plan({"miner.py": SDK + "import settings\n", "settings.py": "X = 1\n"})
        self.assertEqual(said(homes), {"miner.py": ("", "")})
        self.assertEqual(homes.copies, ("",))

    def test_a_relative_import_stays_relative(self) -> None:
        homes = plan(
            {
                "pkg/__init__.py": "",
                "pkg/util.py": "",
                "pkg/chain/__init__.py": "",
                "pkg/chain/near.py": SDK + "from . import other\n",
                "pkg/chain/far.py": SDK + "from ..util import x\n",
                "pkg/chain/other.py": "",
            }
        )
        # one copy serves both only where near.py is known to be inside pkg, which nothing here shows
        self.assertEqual(
            said(homes), {"pkg/chain/far.py": ("pkg/chain", "."), "pkg/chain/near.py": ("pkg/chain", ".")}
        )
        self.assertEqual(homes.copies, ("pkg/chain",))

    def test_as_far_up_as_its_own_relative_imports_go(self) -> None:
        homes = plan(
            {
                "pkg/util.py": SDK + "from .chain import far\n",
                "pkg/chain/__init__.py": "",
                "pkg/chain/far.py": SDK + "from ..util import x\n",
            }
        )
        self.assertEqual(said(homes), {"pkg/chain/far.py": ("pkg", ".."), "pkg/util.py": ("pkg", ".")})

    def test_a_folder_without_init(self) -> None:
        homes = plan({"run.py": SDK + "from neurons import helper\n", "neurons/helper.py": "x = 1\n"})
        self.assertEqual(said(homes), {"run.py": ("neurons", "neurons")})

    def test_the_evidence_is_worth_nothing_before_sys_path_is_changed(self) -> None:
        code = (
            "import os, sys\n" + SDK + "ROOT = os.path.dirname(os.path.dirname(__file__))\n"
            "sys.path.insert(0, ROOT)\nfrom config.loader import load\n"
        )
        homes = plan({"neurons/validator.py": code, "config/__init__.py": "", "config/loader.py": ""})
        self.assertEqual(homes.imports["neurons/validator.py"].after, 4)
        for change in (
            "if ROOT not in sys.path:\n    sys.path.append(ROOT)\n",
            "sys.path += [ROOT]\n",
            "sys.path[:0] = [ROOT]\n",
            "import site; site.addsitedir(ROOT)\n",
            "def setup():\n    sys.path.append(ROOT)\nsetup()\n",
        ):
            with self.subTest(change=change):
                code = f"import sys\n{SDK}ROOT = '..'\n{change}from config.loader import load\n"
                homes = plan({"neurons/v.py": code, "config/__init__.py": "", "config/loader.py": ""})
                self.assertEqual(homes.imports["neurons/v.py"].after, code.count("\n") - 1)

    def test_an_import_before_the_change_needs_no_wait(self) -> None:
        code = SDK + "import sys\nfrom app import a\nsys.path.append('x')\nfrom app import b\n"
        homes = plan({"run.py": code, "app/__init__.py": "", "app/a.py": "", "app/b.py": ""})
        self.assertEqual(homes.imports["run.py"].after, 0)

    def test_a_package_of_that_name_without_the_module(self) -> None:
        """tests/validator/ is no answer to `from validator import weights` when it has no such module."""
        files = {
            "validator/weights.py": SDK,
            "tests/__init__.py": "",
            "tests/validator/__init__.py": "",
            "tests/validator/test_weights.py": SDK + "from validator import weights\n",
        }
        self.assertEqual(plan(files).declined, {})
        self.assertEqual(said(plan(files))["tests/validator/test_weights.py"], ("validator", "validator"))
        files["tests/validator/__init__.py"] = "weights = 1\n"
        self.assertIn("more than one folder", plan(files).declined["tests/validator/test_weights.py"])

    def test_the_same_name_in_two_places_is_no_evidence(self) -> None:
        homes = plan(
            {
                "neurons/miner.py": SDK + "from utils.misc import x\nif __name__ == '__main__': pass\n",
                "neurons/utils/__init__.py": "",
                "neurons/utils/misc.py": "x = 1\n",
                "utils/__init__.py": "",
                "utils/misc.py": "x = 1\n",
            }
        )
        self.assertEqual(homes.imports, {})
        self.assertIn("more than one folder", homes.declined["neurons/miner.py"])

    def test_an_installed_package_is_not_the_folder_of_that_name(self) -> None:
        files = {
            "docker/__init__.py": "",
            "docker/build.py": "",
            "run.py": SDK + "import docker\nfrom docker import DockerClient\n",
            "requirements.txt": "docker==7.1.0\n",
        }
        self.assertEqual(said(plan(files)), {"run.py": ("", "")})
        self.assertEqual(plan(files).imports["run.py"].evidence, "script")

    def test_an_import_that_may_fail_is_weaker_than_one_that_must_work(self) -> None:
        code = (
            SDK + "try:\n    from extra.a import x\nexcept ImportError:\n    x = None\n"
            "def later():\n    from late.b import y\nfrom app.c import z\n"
        )
        files = {"extra/a.py": "x=1\n", "late/b.py": "y=1\n", "app/c.py": "z=1\n", "run.py": code}
        self.assertEqual(said(plan(files)), {"run.py": ("app", "app")})


class SharedPathTests(unittest.TestCase):
    """All files of one program have the same sys.path, so what one of them can import the others can too."""

    def test_what_it_loads_shows_more(self) -> None:
        homes = plan(
            {
                "services/a/run.py": SDK + "from core.config import x\n",
                "services/a/core/config.py": "from shared.types import T\nx = 1\n",
                "services/b/run.py": SDK + "from shared.types import T\n",
                "src/shared/__init__.py": "",
                "src/shared/types.py": "T = int\n",
            }
        )
        self.assertEqual(homes.copies, ("src/shared",))
        self.assertIn("through it", homes.imports["services/a/run.py"].because)

    def test_but_not_what_it_may_load(self) -> None:
        for code in (
            "try:\n    import shared.types\nexcept ImportError:\n    pass\n",
            "def later():\n    import shared.types\n",
            "import sys\nsys.path.append('x')\nimport shared.types\n",
        ):
            with self.subTest(code=code):
                homes = plan(
                    {
                        "run.py": SDK + "from core.config import x\n",
                        "core/config.py": code + "x = 1\n",
                        "tool.py": SDK + "from shared.types import T\n",
                        "shared/types.py": "T = int\n",
                    }
                )
                self.assertEqual(said(homes), {"run.py": ("core", "core"), "tool.py": ("shared", "shared")})

    def test_a_module_that_changes_sys_path_when_it_is_loaded(self) -> None:
        code = SDK + "import setpath\nfrom app import a\n"
        files = {
            "run.py": code,
            "setpath.py": "import sys\nsys.path.append('lib')\n",
            "lib/app/a.py": "a = 1\n",
        }
        homes = plan(files)
        self.assertEqual(said(homes), {"run.py": ("", "")})  # setpath itself is found without the change
        homes = plan(files, taken=("",))
        self.assertEqual((said(homes), homes.imports["run.py"].after), ({"run.py": ("lib/app", "app")}, 2))

    def test_what_all_importers_can_import(self) -> None:
        files = {
            "miner.py": SDK + "from common.base import x\nfrom clique import protocol\n",
            "validator.py": SDK + "from common.base import x\nfrom clique.protocol import P\n",
            "clique/__init__.py": "",
            "clique/protocol.py": SDK + "P = 1\n",
            "common/__init__.py": "",
            "common/base.py": "x = 1\n",
        }
        homes = plan(files)
        self.assertEqual(homes.copies, ("clique",))
        files["common/chain.py"] = files["common/util.py"] = SDK + "from common.base import x\n"
        self.assertEqual(plan(files).copies, ("common",))
        files["other.py"] = "from clique.protocol import P\n"  # may run where common is not installed
        self.assertEqual(said(plan(files))["clique/protocol.py"], ("clique", "clique"))

    def test_a_relative_import_and_an_importer_that_knows_the_whole_name(self) -> None:
        homes = plan(
            {
                "neurons/validator.py": SDK + "from swarm.utils import config\n",
                "swarm/__init__.py": "",
                "swarm/utils/__init__.py": "",
                "swarm/utils/config.py": SDK + "from .logging import setup\n",
                "swarm/utils/logging.py": "def setup(): pass\n",
            }
        )
        self.assertEqual(homes.copies, ("swarm",))
        self.assertEqual(said(homes)["swarm/utils/config.py"], ("swarm", ".."))

    def test_a_script_may_be_started_in_another_way_than_the_known_one(self) -> None:
        files = {
            "tools/all.py": "from neurons import validator\n",
            "neurons/__init__.py": "",
            "neurons/validator.py": SDK
            + "from template.protocol import D\nif __name__ == '__main__': pass\n",
            "neurons/a.py": SDK + "from neurons import validator\n",
            "neurons/b.py": SDK + "from neurons import validator\n",
            "template/protocol.py": "class D: pass\n",
        }
        self.assertEqual(said(plan(files))["neurons/validator.py"], ("template", "template"))

    def test_two_files_that_import_each_other(self) -> None:
        files = {"p/a.py": SDK + "from p import b\n", "p/b.py": SDK + "def f():\n    from p import a\n"}
        self.assertEqual(said(plan(files)), {"p/a.py": ("p", "p"), "p/b.py": ("p", "p")})


class OtherEvidenceTests(unittest.TestCase):
    """What imports the file, what is beside it, and how it is started."""

    def test_the_importer(self) -> None:
        homes = plan(
            {
                "run.py": "from app.core import chain\n",
                "app/__init__.py": "",
                "app/core/__init__.py": "",
                "app/core/chain.py": SDK,
            }
        )
        self.assertEqual(said(homes), {"app/core/chain.py": ("app", "app")})
        home = homes.imports["app/core/chain.py"]
        self.assertEqual(home.evidence, "importer")
        self.assertIn("run.py", home.because)

    def test_the_importers_relative_import(self) -> None:
        homes = plan({"pkg/__init__.py": "from .chain import Chain\n", "pkg/chain.py": SDK})
        self.assertEqual(said(homes), {"pkg/chain.py": ("pkg", ".")})

    def test_what_the_importer_can_import_the_imported_can_too(self) -> None:
        homes = plan(
            {
                "run.py": SDK + "from app import a\n",
                "app/__init__.py": "",
                "app/a.py": "from .sub import b\n",
                "app/sub/__init__.py": "",
                "app/sub/b.py": SDK,
            }
        )
        self.assertEqual(said(homes), {"run.py": ("app", "app"), "app/sub/b.py": ("app", "app")})

    def test_a_file_in_the_same_folder(self) -> None:
        homes = plan(
            {
                "neurons/miner.py": SDK,
                "neurons/validator.py": SDK + "from template.protocol import Dummy\n",
                "template/protocol.py": "class Dummy: pass\n",
            }
        )
        self.assertEqual(
            said(homes),
            {"neurons/miner.py": ("template", "template"), "neurons/validator.py": ("template", "template")},
        )
        self.assertEqual(homes.imports["neurons/miner.py"].evidence, "folder")

    def test_a_neighbour_that_changes_sys_path_shows_nothing(self) -> None:
        homes = plan(
            {
                "neurons/miner.py": SDK,
                "neurons/validator.py": "import sys\nsys.path.append('.')\nfrom template.protocol import D\n",
                "template/protocol.py": "class D: pass\n",
            }
        )
        self.assertEqual(said(homes), {"neurons/miner.py": ("neurons", "")})

    def test_a_script_on_its_own_gets_a_copy_beside_it(self) -> None:
        homes = plan({"tools/check.py": SDK + "print(bt)\n"})
        self.assertEqual(said(homes), {"tools/check.py": ("tools", "")})
        self.assertEqual(homes.imports["tools/check.py"].evidence, "script")

    def test_a_module_that_is_started_with_m(self) -> None:
        for where, text in {
            "README.md": "Run `python -m neurons.miner --netuid 1`.\n",
            "Dockerfile": 'CMD ["python", "-m", "neurons.miner"]\n',
            "pyproject.toml": '[project.scripts]\nminer = "neurons.miner:main"\n',
        }.items():
            with self.subTest(where=where):
                homes = plan({"neurons/miner.py": SDK, where: text}, "neurons/miner.py")
                self.assertEqual(said(homes), {"neurons/miner.py": ("neurons", "neurons")})
                self.assertIn(where, homes.imports["neurons/miner.py"].because)

    def test_a_script_that_is_also_started_with_m(self) -> None:
        text = "python neurons/miner.py\n\nor: python -m neurons.miner\n"
        homes = plan({"neurons/miner.py": SDK, "README.md": text}, "neurons/miner.py")
        self.assertEqual(homes.imports, {})
        self.assertIn("no place that all of them", homes.declined["neurons/miner.py"])

    def test_importers_that_know_it_by_different_names(self) -> None:
        files = {
            "run.py": "from app.common import chain\n",
            "app/tool.py": "from common import chain\n",
            "app/common/__init__.py": "",
            "app/common/chain.py": SDK,
        }
        self.assertEqual(said(plan(files)), {"app/common/chain.py": ("app/common", ".")})

    def test_a_script_in_a_package_folder(self) -> None:
        files = {
            "pkg/__init__.py": "",
            "pkg/check.py": SDK + "if __name__ == '__main__': pass\n",
            "run.sh": "exec python3 -u pkg/check.py --netuid 1\n",
        }
        homes = plan(files, "pkg/check.py")
        self.assertEqual(said(homes), {"pkg/check.py": ("pkg", "")})
        self.assertEqual(homes.imports["pkg/check.py"].evidence, "script")

    def test_a_script_that_only_tests_import(self) -> None:
        files = {
            "tools/check.py": SDK + "if __name__ == '__main__': pass\n",
            "README.md": "python tools/check.py\n",
            "tests/test_check.py": "from tools.check import bt\n",
        }
        self.assertEqual(said(plan(files, "tools/check.py")), {"tools/check.py": ("tools", "")})

    def test_a_script_that_tests_import_under_another_name(self) -> None:
        """What the file itself can import serves both, and the script's own folder only one."""
        files = {
            "net/__init__.py": "",
            "net/status.py": "import sys\nsys.path.insert(0, '.')\n\n\ndef check():\n    import bittensor\n"
            "    from utils import config\n",
            "utils/__init__.py": "",
            "utils/config.py": "",
            "ci.yml": "run: python net/status.py\n",
        }
        self.assertEqual(said(plan(files, "net/status.py")), {"net/status.py": ("net", "")})
        files["tests/test_status.py"] = "from net import status\n"
        self.assertEqual(said(plan(files, "net/status.py")), {"net/status.py": ("utils", "utils")})

    def test_a_module_of_a_package_that_nothing_here_imports(self) -> None:
        library = plan({"pkg/__init__.py": "", "pkg/chain.py": SDK + "def head(): return bt\n"})
        self.assertEqual(said(library), {"pkg/chain.py": ("pkg", ".")})

    def test_a_script_in_a_package_that_nothing_shows_the_start_of(self) -> None:
        main = SDK + "if __name__ == '__main__': pass\n"
        homes = plan({"pkg/__init__.py": "", "pkg/chain.py": main})
        self.assertEqual(said(homes), {"pkg/chain.py": ("pkg", "")})
        self.assertEqual(
            homes.copies, ("", "pkg")
        )  # `python -m pkg.chain` looks above, `python pkg/chain.py` beside it
        self.assertIn("python -m", homes.imports["pkg/chain.py"].because)
        deep = {"a/__init__.py": "", "a/b/__init__.py": "", "a/b/c.py": main, "z.py": SDK}
        self.assertEqual(plan(deep, "a/b/c.py").copies, ("", "a/b"))
        for taken in ("", "a/b"):
            homes = plan(deep, "a/b/c.py", taken=(taken,))
            self.assertEqual((homes.copies, homes.imports), ((), {}))
            self.assertIn("another module called bittensor_v10", homes.declined["a/b/c.py"])


class ProgramTests(unittest.TestCase):
    def test_files_that_import_each_other_are_one_program(self) -> None:
        files = {
            "app/__init__.py": "",
            "app/chain.py": SDK,
            "app/run.py": "def main():\n    from . import chain\n",
            "neurons/a.py": "import b\n",
            "neurons/b.py": "import json\n",
            "tests/test_run.py": "from app.run import main\n",
            "tools/broken.py": "def (\n",
            "tools/one.py": SDK,
        }
        self.assertEqual(
            planner(files).programs(),
            [
                ("app/__init__.py", "app/chain.py", "app/run.py", "tests/test_run.py"),
                ("neurons/a.py", "neurons/b.py"),
                ("tools/broken.py",),
                ("tools/one.py",),
            ],
        )


class CopyTests(unittest.TestCase):
    """How many copies there are, and where."""

    def test_the_place_that_serves_most_files(self) -> None:
        homes = plan(
            {
                "neurons/miner.py": SDK + "from template.a import a\nfrom shared.b import b\n",
                "neurons/validator.py": SDK + "from shared.b import b\n",
                "tests/test_a.py": SDK + "from shared.b import b\nfrom template.a import a\n",
                "template/a.py": "a = 1\n",
                "shared/b.py": "b = 1\n",
            }
        )
        self.assertEqual(homes.copies, ("shared",))
        self.assertEqual(len(homes.imports), 3)

    def test_two_services_get_a_copy_each(self) -> None:
        homes = plan(
            {
                f"services/{name}/{path}": text
                for name in ("miner", "validator")
                for path, text in {
                    "main.py": SDK + "from app.config import x\n",
                    "app/__init__.py": "",
                    "app/config.py": "x = 1\n",
                }.items()
            }
        )
        self.assertEqual(homes.copies, ("services/miner/app", "services/validator/app"))
        self.assertEqual(
            said(homes),
            {
                "services/miner/main.py": ("services/miner/app", "app"),
                "services/validator/main.py": ("services/validator/app", "app"),
            },
        )

    def test_a_copy_that_is_there_is_used_again(self) -> None:
        files = {
            "a.py": SDK + "from one.x import x\nfrom two.y import y\n",
            "one/x.py": "x = 1\n",
            "two/y.py": "y = 1\n",
        }
        self.assertEqual(plan(files).copies, ("one",))
        homes = plan(files, existing=("two",))
        self.assertEqual((homes.copies, said(homes)), (("two",), {"a.py": ("two", "two")}))

    def test_a_folder_with_another_module_of_that_name(self) -> None:
        files = {"a.py": SDK + "from one.x import x\n", "one/x.py": "x = 1\n"}
        homes = plan(files, taken=("one",))
        self.assertEqual(homes.imports, {})
        self.assertIn("one", homes.declined["a.py"])

    def test_a_file_that_does_not_parse(self) -> None:
        homes = plan({"a.py": SDK + "def (:\n"})
        self.assertEqual(homes.imports, {})
        self.assertIn("a.py", homes.declined)

    def test_a_home_says_how_to_import_from_it(self) -> None:
        for package, whole, names in (
            ("template", "from template import bittensor_v10 as bt", "from template.bittensor_v10 import A"),
            ("a.b", "from a.b import bittensor_v10 as bt", "from a.b.bittensor_v10 import A"),
            ("", "import bittensor_v10 as bt", "from bittensor_v10 import A"),
            (".", "from . import bittensor_v10 as bt", "from .bittensor_v10 import A"),
            ("..", "from .. import bittensor_v10 as bt", "from ..bittensor_v10 import A"),
        ):
            home = Home("x", package, 0, "own", "")
            self.assertEqual(home.whole("bt"), whole)
            self.assertEqual(f"from {home.module} import A", names)
        self.assertEqual(Home("x", "", 0, "own", "").whole("bittensor_v10"), "import bittensor_v10")


if __name__ == "__main__":
    unittest.main()
