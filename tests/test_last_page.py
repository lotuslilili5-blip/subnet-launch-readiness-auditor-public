"""web/last.py: the next page goes on from the public one, and never starts anew because of a lost connection."""

import contextlib
import importlib.util
import io
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("last", ROOT / "web" / "last.py")
last = importlib.util.module_from_spec(spec)
spec.loader.exec_module(last)


def answer(data: bytes, length: int | None = None):
    one = mock.MagicMock()
    one.__enter__.return_value = one
    one.read.return_value = data
    one.headers = {"Content-Length": str(len(data) if length is None else length)}
    return one


def failed(code: int) -> urllib.error.HTTPError:
    return urllib.error.HTTPError("https://page", code, "no", {}, None)


class LastPageTests(unittest.TestCase):
    def run_it(self, *answers, names=("kept.json",)):
        with (
            tempfile.TemporaryDirectory() as tmp,
            mock.patch.object(last.urllib.request, "urlopen", side_effect=answers) as asked,
            mock.patch.object(last.time, "sleep") as slept,
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            try:
                last.main([tmp, *names])
            finally:
                self.asked, self.slept = asked.call_count, slept.call_count
                files = sorted(Path(tmp).rglob("*.json"))
                self.files = {one.relative_to(tmp).as_posix(): one.read_bytes() for one in files}

    def test_it_is_there(self) -> None:
        self.run_it(answer(b"{}"), answer(b"[]"), names=("kept.json", "timeline/7.json"))
        self.assertEqual(self.files, {"kept.json": b"{}", "timeline/7.json": b"[]"})

    def test_a_page_that_has_no_such_file_yet(self) -> None:
        self.run_it(failed(404))
        self.assertEqual((self.files, self.asked, self.slept), ({}, 1, 0))

    def test_a_lost_connection_is_asked_again(self) -> None:
        self.run_it(failed(503), urllib.error.URLError("reset"), answer(b"{", 2), answer(b"{}"))
        self.assertEqual((self.files, self.slept), ({"kept.json": b"{}"}, 3))

    def test_what_stays_lost_ends_the_run(self) -> None:
        """Without that, the page would begin with what the repository brings along, and lose what came after it."""
        with self.assertRaisesRegex(SystemExit, "kept.json could not be fetched from the page"):
            self.run_it(*[failed(503)] * 4)
        self.assertEqual(self.files, {})


if __name__ == "__main__":
    unittest.main()
