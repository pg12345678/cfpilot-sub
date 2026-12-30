#!/usr/bin/env python3
"""CFPilot 订阅聚合器单元测试（仅标准库）。

运行：python3 -m unittest discover -s tests -v
"""
import base64
import json
import os
import sys
import tempfile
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


class LatencyTests(unittest.TestCase):
    def test_tcp_probe_returns_latency_ms(self):
        fake_sock = mock.MagicMock()
        with mock.patch.object(aggregate.socket, "create_connection", return_value=fake_sock) as conn, \
                mock.patch.object(aggregate.time, "perf_counter", side_effect=[100.0, 100.025]):
            ms = aggregate.tcp_probe("vless://uuid@example.com:443#n", 1.2)
        self.assertEqual(ms, 25.0)
        conn.assert_called_once_with(("example.com", 443), timeout=1.2)
        fake_sock.close.assert_called_once()

    def test_tcp_probe_returns_none_on_failure(self):
        with mock.patch.object(aggregate.socket, "create_connection", side_effect=OSError("refused")):
            self.assertIsNone(aggregate.tcp_probe("trojan://p@example.com:443#n", 1.2))

    def test_tcp_probe_invalid_uri(self):
        with mock.patch.object(aggregate.socket, "create_connection") as conn:
            self.assertIsNone(aggregate.tcp_probe("not-a-uri", 1.2))
        conn.assert_not_called()

    def test_node_summary(self):
        s = aggregate.node_summary("vless://uuid@example.com:443#%E7%BE%8E%E5%9B%BD%E8%8A%82%E7%82%B9", 12.3)
        self.assertEqual(s, {"latency_ms": 12.3, "protocol": "vless", "server": "example.com",
                             "port": 443, "name": "美国节点"})
        payload = b64(json.dumps({"add": "5.6.7.8", "port": "10086", "ps": "vmess-name"}))
        s2 = aggregate.node_summary("vmess://" + payload, 20.0)
        self.assertEqual(s2["protocol"], "vmess")
        self.assertEqual(s2["server"], "5.6.7.8")
        self.assertEqual(s2["name"], "vmess-name")


class TopSelectionTests(unittest.TestCase):
    def test_pick_top_prefers_distinct_endpoints(self):
        ranked = [
            ("vless://a@h1.example:443#a", 10.0),
            ("vless://b@h1.example:443#b", 11.0),
            ("vless://c@h2.example:443#c", 20.0),
            ("vless://d@h3.example:443#d", 30.0),
        ]
        picked = aggregate.pick_top_nodes(ranked, 3)
        self.assertEqual([u for u, _ in picked],
                         ["vless://a@h1.example:443#a", "vless://c@h2.example:443#c",
                          "vless://d@h3.example:443#d"])
        # 不重复端点不足 N 个时，用剩余节点按延迟顺序补齐
        picked2 = aggregate.pick_top_nodes(ranked, 4)
        self.assertEqual([u for u, _ in picked2][-1], "vless://b@h1.example:443#b")
        self.assertEqual(aggregate.pick_top_nodes(ranked, 0), [])

    def test_main_writes_top_n_sorted_by_latency(self):
        uris = [
            "vless://a@slow.example:443#slow",
            "vless://b@fast.example:443#fast",
            "vless://c@fastest.example:443#fastest",
            "vless://d@dead.example:443#dead",
        ]
        latency = {uris[0]: 50.0, uris[1]: 10.0, uris[2]: 5.0, uris[3]: None}

        def fake_fetch_source(src, now, timeout, max_bytes):
            report = {"name": src["name"], "ok": True, "url": src["candidates"][0], "latency_ms": 1,
                      "speed_kbps": 1.0, "node_count": len(uris), "error": None}
            return report, list(uris)

        with tempfile.TemporaryDirectory() as td:
            sources_path = os.path.join(td, "sources.json")
            with open(sources_path, "w", encoding="utf-8") as f:
                json.dump([{"name": "demo", "candidates": ["https://example.com/sub.txt"]}], f)
            argv = ["aggregate.py", "--sources", sources_path, "--out", td, "--top", "2"]
            with mock.patch.object(aggregate, "fetch_source", side_effect=fake_fetch_source), \
                    mock.patch.object(aggregate, "tcp_probe", side_effect=lambda u, t: latency[u]), \
                    mock.patch.object(sys, "argv", argv):
                aggregate.main()

            with open(os.path.join(td, "top2_raw.txt"), encoding="utf-8") as f:
                top_raw = f.read()
            self.assertEqual(top_raw, "\n".join([uris[2], uris[1]]) + "\n")
            with open(os.path.join(td, "top2.txt"), encoding="ascii") as f:
                top_b64 = f.read()
            self.assertEqual(base64.b64decode(top_b64).decode("utf-8"), top_raw)
            # 全量订阅保持源顺序，只剔除不可达节点
            with open(os.path.join(td, "sub_raw.txt"), encoding="utf-8") as f:
                sub_raw = f.read().splitlines()
            self.assertEqual(sub_raw, [uris[0], uris[1], uris[2]])
            with open(os.path.join(td, "report.json"), encoding="utf-8") as f:
                report = json.load(f)
            self.assertEqual(report["selected_nodes"], 3)
            self.assertEqual(report["top_count"], 2)
            self.assertEqual([n["latency_ms"] for n in report["top_nodes"]], [5.0, 10.0])
            self.assertEqual([n["server"] for n in report["top_nodes"]], ["fastest.example", "fast.example"])


if __name__ == "__main__":
    unittest.main()
