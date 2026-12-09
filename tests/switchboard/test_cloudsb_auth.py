"""Tests of fleetkit/switchboard/remote_auth.py."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from fleetkit.switchboard import remote_auth as cba_mod  # noqa: E402

CBA_TOKEN = "tok-example-secret-1"


def cba_headers(value):
    return {"Authorization": value}


class cba_TestRemoteAuth(unittest.TestCase):
    def setUp(self):
        self.store = cba_mod.TokenStore([("widget-api", cba_mod.hash_token(CBA_TOKEN))])

    def test_hash_is_stable_sha256_hex(self):
        self.assertEqual(cba_mod.hash_token("a"), cba_mod.hash_token("a"))
        self.assertEqual(len(cba_mod.hash_token("a")), 64)
        self.assertNotEqual(cba_mod.hash_token("a"), cba_mod.hash_token("b"))

    def test_valid_token_returns_the_principal(self):
        self.assertEqual(self.store.authenticate(cba_headers("Bearer " + CBA_TOKEN)), "widget-api")
        self.assertEqual(self.store.authenticate({"authorization": "bearer " + CBA_TOKEN}), "widget-api")

    def test_rejections(self):
        for headers in ({}, cba_headers("Basic " + CBA_TOKEN), cba_headers("Bearer wrong"), cba_headers("Bearer "),
                        cba_headers("Bearer"), cba_headers(""), cba_headers("Bearer x"), cba_headers(CBA_TOKEN),
                        cba_headers("Bearer " + CBA_TOKEN + "extra")):
            self.assertIsNone(self.store.authenticate(headers), headers)

    def test_extra_spaces_are_deterministic(self):
        self.assertEqual(self.store.authenticate(cba_headers("  Bearer   " + CBA_TOKEN + "  ")), "widget-api")
        self.assertIsNone(self.store.authenticate(cba_headers("Bearer " + CBA_TOKEN[:5] + " " + CBA_TOKEN[5:])))

    def test_from_env_parsing(self):
        d1, d2 = cba_mod.hash_token("one"), cba_mod.hash_token("two")
        store = cba_mod.TokenStore.from_env({cba_mod.ENV_NAME: " a:%s,, b:%s ," % (d1, d2.upper())})
        self.assertEqual(store.authenticate(cba_headers("Bearer one")), "a")
        self.assertEqual(store.authenticate(cba_headers("Bearer two")), "b")
        self.assertIsNone(cba_mod.TokenStore.from_env({}).authenticate(cba_headers("Bearer one")))
        self.assertIsNone(cba_mod.TokenStore.from_env({cba_mod.ENV_NAME: " , "}).authenticate(cba_headers("Bearer one")))

    def test_malformed_pairs_are_rejected_and_do_not_leak(self):
        for bad in ("nocolon", ":" + "a" * 64, "n:short", "n:" + "z" * 64):
            with self.assertRaises(ValueError) as ctx:
                cba_mod.TokenStore.from_env({cba_mod.ENV_NAME: bad})
            self.assertNotIn(bad, str(ctx.exception))

    def test_the_constructor_rejects_a_raw_token_instead_of_a_digest(self):
        with self.assertRaises(ValueError) as ctx:
            cba_mod.TokenStore([("widget-api", CBA_TOKEN)])
        self.assertNotIn(CBA_TOKEN, str(ctx.exception))

    def test_token_never_in_repr_or_str(self):
        for text in (repr(self.store), str(self.store)):
            self.assertNotIn(CBA_TOKEN, text)
            self.assertNotIn(cba_mod.hash_token(CBA_TOKEN), text)


if __name__ == "__main__":
    unittest.main()
