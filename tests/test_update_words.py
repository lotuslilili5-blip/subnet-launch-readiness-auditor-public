"""What the authors say about an update, and what they leave out."""

import re

from auditor.update import leaflet, show
from auditor.update.show import to_markdown
from tests.test_update import Versions, git


class WordsTests(Versions):
    def test_the_words_of_the_authors_stand_first(self):
        old = self.say("start", {"a.py": "x = 1\n", "tests/test_a.py": "def test_old():\n    pass\n"})
        self.say("ci: newer runner", {"b.txt": "1"})
        self.say("Let credit uploads skip the cooldown\n\nThe owner asked.", {"a.py": "x = 2\n"})
        new = self.say(
            "tests",
            {
                "tests/test_a.py": "def test_old():\n    pass\ndef test_credit_uploads_never_wait():\n    pass\n",
                "web/tests/a.test.ts": "it('refuses a second upload', () => {})",
                "pkg/a_test.go": "func TestSlowMinerIsRejected(t *testing.T) {}",
                "CHANGELOG.md": "## 1.2\n- Credit uploads are free of the cooldown\n",
            },
        )
        found = leaflet.read(self.root, old, new)
        self.assertEqual(found.words.said[0], "Let credit uploads skip the cooldown")
        self.assertNotIn("ci: newer runner", found.words.said)
        self.assertEqual(
            set(found.words.tested),
            {"credit uploads never wait", "refuses a second upload", "slow miner is rejected"},
        )
        self.assertEqual(found.words.written, ("Credit uploads are free of the cooldown",))
        text = to_markdown(found)
        self.assertLess(text.index("## What the authors say"), text.index("## What the code does"))

    def test_a_change_to_rewards_that_nobody_mentions(self):
        old = self.say("start", {"pay.py": "HUMANIZER_SHARE = 0.2\nBURN_RATE = 0.1\n"})
        new = self.say("Raise the humanizer's part", {"pay.py": "HUMANIZER_SHARE = 0.35\nBURN_RATE = 0.9\n"})
        found = leaflet.read(self.root, old, new)
        self.assertEqual([(one.what, one.told) for one in found.items], [("HUMANIZER_SHARE", True), ("BURN_RATE", False)])  # fmt: skip
        text = to_markdown(found)
        self.assertIn("`BURN_RATE`: `0.1` -> `0.9` (`pay.py:2`). **The authors do not name it.**", text)
        self.assertIn(
            "Going by names, 2 changes may touch rewards or give the program new powers; the authors do not name 1 of them",
            text,
        )

    def test_an_updater_starts_programs(self):
        run = "import subprocess\nsubprocess.run(['git', 'fetch'])\n"
        old = self.say("start", {"a.py": "x = 1\n"})
        found = leaflet.read(self.root, old, self.say("validator auto-update", {"up.py": run}))
        self.assertEqual([one.told for one in found.items if one.topic == "powers"], [True])
        self.say("more", {"up.py": "x = 1\n"})
        old = git(self.root, "rev-parse", "HEAD")
        found = leaflet.read(self.root, old, self.say("Update the notes", {"up.py": run}))
        self.assertEqual([one.told for one in found.items if one.topic == "powers"], [False])

    def test_going_back_is_said(self):
        old = self.say("start", {"a.py": "x = 1\n"})
        new = self.say("more", {"a.py": "x = 2\n"})
        found = leaflet.read(self.root, new, old)
        self.assertEqual((found.words.said, found.words.dropped), ((), 1))
        self.assertIn("leaves out 1 commit of the version you run", to_markdown(found))

    def test_a_history_that_is_not_there_makes_no_claim(self):
        old = self.say("start", {"pay.py": "SHARE = 0.2\n"})
        new = self.say("more", {"pay.py": "SHARE = 0.3\n"})
        found = leaflet.read(self.root, old, new, history=self.root / "nowhere")
        self.assertIsNone(found.items[0].told)
        self.assertNotIn("do not name", to_markdown(found))
        self.assertIn("could not be read", to_markdown(found))


class HostileTests(Versions):
    def test_a_control_character_does_not_make_two_messages_of_one(self):
        old = self.say("start", {"a.py": "x = 1\n"})
        new = self.say("Tidy up\x1fnothing else\x1eRaise the pay of miners", {"a.py": "x = 2\n"})
        self.assertEqual(len(leaflet.read(self.root, old, new).words.said), 1)

    def test_what_others_wrote_cannot_dress_up_the_page(self):
        """A message, a value or a file name must not turn into a link, a picture or a heading of ours."""
        old = self.commit({"reward.py": "SHARE='a'\n", "CHANGELOG.md": "# x\n"})
        new = self.say(
            "See [this](https://a.example) ![p](https://a.example/p.png) <img src=x>",
            {
                "reward.py": "SHARE='b`](https://a.example) <img src=x>\\n# Heading'\n",
                "CHANGELOG.md": "# x\n- [click](https://a.example)\n",
                "we`ird](x).py": "SHARE_B=3\n",
            },
        )
        found = leaflet.read(self.root, old, new)
        text = show.to_markdown(found)
        outside = re.sub(r"`[^`\n]*`", "", text)
        self.assertNotRegex(outside, r"\]\(|<|`")
        self.assertIn("SHARE_B", text)
        self.assertIn("the authors do not name it.**", text)
        for _, lines in show.sections(found):
            self.assertTrue(all(line.text.count("`") % 2 == 0 for line in lines))
