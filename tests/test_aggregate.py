#!/usr/bin/env python3
"""CFPilot 订阅聚合器单元测试（仅标准库）。

运行：python3 -m unittest discover -s tests -v
"""
import base64
import json
import os
import sys
import unittest
from datetime import datetime
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import aggregate  # noqa: E402


def b64(s):
    return base64.b64encode(s.encode()).decode()


class HelperTests(unittest.TestCase):
    def test_fill_date(self):
        now = datetime(2026, 12, 30)
        tpl = "https://x/{yyyy}/{MM}/{yyyyMMdd}.txt"
        self.assertEqual(aggregate.fill_date(tpl, now), "https://x/2026/12/20261230.txt")

    def test_decode_b64_standard_and_urlsafe(self):
        self.assertEqual(aggregate.decode_b64(b64("hello")), "hello")
        raw = base64.urlsafe_b64encode(b"a?b>c").decode().rstrip("=")
        self.assertEqual(aggregate.decode_b64(raw), "a?b>c")

    def test_extract_plain_uris(self):
        text = "# comment\nvless://a@h:443#n1\ntrojan://p@h:443#n2\n\n"
        self.assertEqual(aggregate.extract_uris(text),
                         ["vless://a@h:443#n1", "trojan://p@h:443#n2"])

    def test_extract_base64_subscription(self):
        plain = "ss://abc@1.2.3.4:8388#n1\nvmess://xyz\n"
        self.assertEqual(aggregate.extract_uris(b64(plain)), ["ss://abc@1.2.3.4:8388#n1", "vmess://xyz"])

    def test_extract_empty(self):
        self.assertEqual(aggregate.extract_uris("not a subscription"), [])
        self.assertEqual(aggregate.extract_uris(""), [])


class HostPortTests(unittest.TestCase):
    def test_vless(self):
        self.assertEqual(aggregate.parse_host_port("vless://uuid@example.com:443?security=tls#n"),
                         ("example.com", 443))

    def test_trojan(self):
        self.assertEqual(aggregate.parse_host_port("trojan://pass@example.com:8443#n"),
                         ("example.com", 8443))

    def test_ss_sip002(self):
        self.assertEqual(aggregate.parse_host_port("ss://YWVzLTI1Ni1nY206cGFzcw@1.2.3.4:8388#n"),
                         ("1.2.3.4", 8388))

    def test_ss_legacy_base64(self):
        uri = "ss://" + b64("aes-256-gcm:pass@1.2.3.4:8388") + "#n"
        self.assertEqual(aggregate.parse_host_port(uri), ("1.2.3.4", 8388))

    def test_vmess(self):
        payload = b64(json.dumps({"add": "5.6.7.8", "port": "10086", "id": "x"}))
        self.assertEqual(aggregate.parse_host_port("vmess://" + payload), ("5.6.7.8", 10086))

    def test_ssr(self):
        main = "1.2.3.4:8388:origin:aes-256-cfb:plain:" + b64("pass")
        uri = "ssr://" + b64(main + "/?remarks=" + b64("n"))
        self.assertEqual(aggregate.parse_host_port(uri), ("1.2.3.4", 8388))

    def test_ipv6(self):
        self.assertEqual(aggregate.parse_host_port("vless://uuid@[2001:db8::1]:443#v6"),
                         ("2001:db8::1", 443))

    def test_invalid(self):
        self.assertIsNone(aggregate.parse_host_port("not-a-uri"))
        self.assertIsNone(aggregate.parse_host_port("vless://uuid@host-without-port"))


class FetchSourceTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 30)
        self.src = {"name": "demo", "candidates": ["https://bad.example/a.txt", "https://good.example/b.txt"]}

    def test_falls_back_to_next_candidate(self):
        def fake_fetch(url, timeout, max_bytes):
            if "bad.example" in url:
                raise OSError("boom")
            return "vless://a@h:443#1\nvless://b@h:443#2\n", 120, 88.8

        with mock.patch.object(aggregate, "fetch", side_effect=fake_fetch):
            report, uris = aggregate.fetch_source(self.src, self.now, 5, 1000)
        self.assertTrue(report["ok"])
        self.assertEqual(report["url"], "https://good.example/b.txt")
        self.assertEqual(report["node_count"], 2)
        self.assertEqual(len(uris), 2)

    def test_no_nodes_parsed_marks_failure(self):
        with mock.patch.object(aggregate, "fetch", return_value=("hello", 10, 1.0)):
            report, uris = aggregate.fetch_source(self.src, self.now, 5, 1000)
        self.assertFalse(report["ok"])
        self.assertEqual(uris, [])
        self.assertEqual(report["error"], "no nodes parsed")


if __name__ == "__main__":
    unittest.main()
