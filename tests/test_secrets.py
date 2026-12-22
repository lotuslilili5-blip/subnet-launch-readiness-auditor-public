"""What counts as key-shaped text: redaction in reports, and what migrate ai refuses to send."""

import unittest

from auditor.secrets import has_key_material, safe_snippet


class SafeSnippetTests(unittest.TestCase):
    def test_bare_hex_key_is_redacted(self):
        key = "ab" * 32  # 64 hex digits, no 0x, not starting with 0
        self.assertEqual(safe_snippet(f'seed = "{key}"'), "<redacted>")

    def test_long_hex_key_is_redacted(self):
        self.assertEqual(safe_snippet(f'k = "{"cd" * 64}"'), "<redacted>")  # 128 hex digits

    def test_0x_hex_key_is_redacted(self):
        self.assertEqual(safe_snippet(f"k = 0x{'ef' * 32}"), "<redacted>")

    def test_hex_key_starting_with_0_is_redacted(self):
        self.assertEqual(safe_snippet(f'k = "0{"1" * 63}"'), "<redacted>")

    def test_short_hex_is_kept(self):
        line = f'h = "{"ab" * 20}"'
        self.assertEqual(safe_snippet(line), line)

    def test_hex_inside_a_longer_word_is_kept(self):
        line = f"name_{'ab' * 32}x = 1"
        self.assertEqual(safe_snippet(line), line)


class KeyMaterialTests(unittest.TestCase):
    def test_hex_key(self):
        self.assertTrue(has_key_material(f'x = 1\nseed = "{"ab" * 32}"\n'))

    def test_pem_block(self):
        begin, end = "-----BEGIN " + "PRIVATE KEY-----", "-----END " + "PRIVATE KEY-----"
        self.assertTrue(has_key_material(f"KEY = '''{begin}\nAAAA\n{end}'''\n"))

    def test_dev_uri(self):
        self.assertTrue(has_key_material('wallet = "//' + 'Alice"\n'))

    def test_an_xpath_is_not_a_dev_uri(self):
        self.assertFalse(has_key_material('title = page.xpath("//title")\n'))

    def test_mnemonic(self):
        words = " ".join(["abandon"] * 11 + ["about"])
        self.assertTrue(has_key_material(f'mnemonic = "{words}"\n'))

    def test_an_english_sentence_is_not_a_mnemonic(self):
        line = "# this function sends the whole request back with every field kept intact here"
        self.assertEqual(safe_snippet(line), "<redacted>")  # reports stay cautious
        self.assertFalse(has_key_material(f"def mock():\n    {line}\n    return 1\n"))

    # Token-shaped test values are built at run time so the file holds no literal token for scanners to flag.
    def test_token_in_an_index_url(self):
        token = "pypi" + "-AgEIcHlwaS5vcmc" + "Q1x2y3z4" * 8
        self.assertTrue(has_key_material(f"--extra-index-url https://__token__:{token}@pypi.example.invalid/simple\n"))
        self.assertTrue(has_key_material("db = 'postgres://app:" + "s3cr3t-Value9" + "@db.internal/app'\n"))

    def test_provider_tokens(self):
        for token in ("sk" + "-proj-" + "a1B2c3D4e5F6g7H8i9J0k1L2", "gh" + "p_" + "a1B2c3D4" * 5,
                      "github" + "_pat_" + "11ABCDEFG0" * 3, "hf" + "_" + "a1B2c3D4e5" * 4, "AK" + "IA" + "Q1W2E3R4T5Y6U7I8",
                      "xo" + "xb-" + "1234567890-abcdefghij"):
            with self.subTest(token=token[:6]):
                self.assertTrue(has_key_material(f'client = Client("{token}")\n'))

    def test_secret_named_assignment(self):
        self.assertTrue(has_key_material('WANDB_API_KEY = "' + "0f1e2d3c4b5a" * 3 + '"\n'))
        self.assertTrue(has_key_material('config = {"auth_token": "' + "Zx9Yw8Vu7Ts6" * 2 + '"}\n'))
        self.assertTrue(has_key_material("API_TOKEN=" + "Zx9Yw8Vu7Ts6" * 2 + "\n"))

    def test_what_is_not_a_token(self):
        for line in (
            'tokenizer_name = "bert-base-uncased-whole-word"',
            'style = "sk-learn-compatible-estimator-name"',
            'url = f"https://{user}:{password}@{host}/simple"',
            'url = "https://user:${PYPI_TOKEN}@pypi.example.invalid/simple"',
            'api_key = os.environ["OPENAI_API_KEY"]',
            'api_key = "<your-api-key>"',
            'secret_name = "validator-hotkey-secret"',
        ):
            with self.subTest(line=line):
                self.assertFalse(has_key_material(line + "\n"))

    def test_plain_code(self):
        self.assertFalse(has_key_material("import bittensor as bt\nx = bt.Subtensor('finney')\n"))


if __name__ == "__main__":
    unittest.main()
