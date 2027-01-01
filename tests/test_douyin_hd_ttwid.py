import unittest
from unittest.mock import MagicMock

import requests

import douyin_hd


class TestHDClientTtwid(unittest.TestCase):
    def test_ensure_ttwid_handles_duplicate_cookie_names_across_domains(self):
        client = douyin_hd.HDClient()

        def fake_get(*args, **kwargs):
            client._session.cookies.set("ttwid", "ttwid-ies", domain=".iesdouyin.com", path="/")
            client._session.cookies.set("ttwid", "ttwid-douyin", domain=".douyin.com", path="/")
            resp = MagicMock()
            resp.status_code = 200
            return resp

        client._session.get = fake_get
        ttwid = client.ttwid()
        self.assertEqual(ttwid, "ttwid-douyin")

    def test_ensure_ttwid_returns_single_cookie_value(self):
        client = douyin_hd.HDClient()

        def fake_get(*args, **kwargs):
            client._session.cookies.set("ttwid", "single-ttwid", domain=".iesdouyin.com", path="/")
            resp = MagicMock()
            resp.status_code = 200
            return resp

        client._session.get = fake_get
        self.assertEqual(client.ttwid(), "single-ttwid")

    def test_ensure_ttwid_returns_none_when_missing(self):
        client = douyin_hd.HDClient()

        def fake_get(*args, **kwargs):
            resp = MagicMock()
            resp.status_code = 200
            return resp

        client._session.get = fake_get
        self.assertIsNone(client.ttwid())


if __name__ == "__main__":
    unittest.main()
