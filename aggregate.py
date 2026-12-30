#!/usr/bin/env python3
"""CFPilot 订阅聚合器（仅用 Python 标准库）

流程：读取 sources.json → 并发抓取每个订阅源（自动尝试 jsDelivr / ghproxy 镜像）→
解析并去重节点 → 可选 TCP 连通性筛选 → 输出 base64 订阅、明文节点与测速报告。

用法：
    python3 aggregate.py --out docs --max-nodes 2000
    python3 aggregate.py --out docs --max-nodes 2000 --probe
"""
import argparse
import base64
import concurrent.futures
import json
import os
import re
import socket
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

TZ = timezone(timedelta(hours=8))
PROTOCOLS = ("vless://", "trojan://", "vmess://", "ss://", "ssr://",
             "hysteria2://", "hy2://", "tuic://", "anytls://", "wireguard://")


def now_local():
    return datetime.now(TZ)


def fill_date(template, now):
    return (template.replace("{yyyy}", now.strftime("%Y"))
                    .replace("{MM}", now.strftime("%m"))
                    .replace("{yyyyMMdd}", now.strftime("%Y%m%d")))


def decode_b64(raw):
    s = raw.strip().replace("-", "+").replace("_", "/")
    s += "=" * ((4 - len(s) % 4) % 4)
    try:
        return base64.b64decode(s).decode("utf-8", "ignore")
    except Exception:
        return None


def extract_uris(text):
    text = text.replace("\ufeff", "")
    uris = []
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("#"):
            continue
        if line.startswith(PROTOCOLS):
            uris.append(line)
    if uris:
        return uris
    # 整段 base64 的订阅
    compact = "".join(text.split())
    if len(compact) > 20:
        dec = decode_b64(compact)
        if dec:
            for line in dec.splitlines():
                line = line.strip()
                if line.startswith(PROTOCOLS):
                    uris.append(line)
    return uris


def fetch(url, timeout, max_bytes):
    req = urllib.request.Request(url, headers={
        "User-Agent": "Shadowrocket/2.2.92",
        "Accept": "*/*",
    })
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = resp.read(max_bytes)
        code = resp.status
    dt = time.time() - t0
    if code != 200:
        raise RuntimeError("HTTP %s" % code)
    text = data.decode("utf-8", "ignore")
    return text, int(dt * 1000), len(data) / 1024.0 / max(dt, 0.001)


def fetch_source(src, now, timeout, max_bytes):
    report = {"name": src["name"], "ok": False, "url": None, "latency_ms": None,
              "speed_kbps": None, "node_count": 0, "error": None}
    last_error = "no candidates"
    for raw in src.get("candidates", []):
        url = fill_date(raw, now)
        try:
            text, ms, kbps = fetch(url, timeout, max_bytes)
        except Exception as e:
            last_error = "%s: %s" % (url.split("/")[2] if "://" in url else "?", str(e)[:80])
            continue
        uris = extract_uris(text)
        if not uris:
            last_error = "no nodes parsed"
            continue
        report.update(ok=True, url=url, latency_ms=ms, speed_kbps=round(kbps, 1),
                      node_count=len(uris))
        return report, uris
    report["error"] = last_error
    return report, []


def parse_host_port(uri):
    if "://" not in uri:
        return None
    scheme = uri.split("://", 1)[0].lower()
    rest = uri.split("://", 1)[1]
    try:
        if scheme == "vmess":
            payload = rest.split("#", 1)[0]
            obj = json.loads(decode_b64(payload) or "{}")
            host = str(obj.get("add", ""))
            port = int(obj.get("port", 443))
            return (host, port) if host and 0 < port < 65536 else None
        if scheme == "ssr":
            body = rest.split("#", 1)[0]
            dec = decode_b64(body) or ""
            main = dec.split("/", 1)[0]
            parts = main.split(":")
            if len(parts) >= 2:
                port = int(parts[1])
                return parts[0], port
            return None
        if scheme == "ss":
            body = rest.split("#", 1)[0].split("?", 1)[0]
            if "@" in body:
                hp = body.rsplit("@", 1)[1]
            else:
                dec = decode_b64(body) or ""
                hp = dec.rsplit("@", 1)[1] if "@" in dec else ""
            if not hp:
                return None
        else:
            u = urllib.parse.urlsplit(uri)
            host = u.hostname
            port = u.port
            return (host, port) if host and port else None
    except Exception:
        return None
    if hp.startswith("["):
        host, _, port = hp[1:].partition("]:")
        try:
            return host, int(port)
        except Exception:
            return None
    if ":" in hp:
        host, port = hp.rsplit(":", 1)
        try:
            return host, int(port)
        except Exception:
            return None
    return None


def tcp_probe(item, timeout):
    """对节点做一次 TCP 连接探测，返回连接耗时（毫秒）；不可达返回 None。"""
    parsed = parse_host_port(item)
    if not parsed:
        return None
    host, port = parsed
    try:
        t0 = time.perf_counter()
        s = socket.create_connection((host, port), timeout=timeout)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        s.close()
        return round(elapsed_ms, 1)
    except Exception:
        return None


def node_summary(uri, latency_ms):
    """提取用于报告展示的节点元信息（不包含凭据）。"""
    scheme = uri.split("://", 1)[0].lower()
    parsed = parse_host_port(uri)
    name = ""
    if "#" in uri:
        name = urllib.parse.unquote(uri.split("#", 1)[1])
    elif scheme == "vmess":
        try:
            obj = json.loads(decode_b64(uri.split("://", 1)[1].split("#", 1)[0]) or "{}")
            name = str(obj.get("ps", ""))
        except Exception:
            pass
    return {
        "latency_ms": latency_ms,
        "protocol": scheme,
        "server": parsed[0] if parsed else None,
        "port": parsed[1] if parsed else None,
        "name": name[:80],
    }


def pick_top_nodes(ranked, limit):
    """按延迟升序取前 limit 个节点；优先保证 server:port 不重复，不足时再用剩余节点补齐。"""
    if limit <= 0:
        return []
    ordered = sorted(ranked, key=lambda x: x[1])  # sorted 是稳定排序，同延迟保持源顺序
    picked = []
    seen_endpoints = set()
    picked_set = set()
    for uri, ms in ordered:
        parsed = parse_host_port(uri)
        key = (parsed[0].lower(), parsed[1]) if parsed else ("", uri)
        if key in seen_endpoints:
            continue
        seen_endpoints.add(key)
        picked.append((uri, ms))
        picked_set.add(uri)
        if len(picked) >= limit:
            return picked
    for uri, ms in ordered:
        if uri in picked_set:
            continue
        picked.append((uri, ms))
        picked_set.add(uri)
        if len(picked) >= limit:
            break
    return picked


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sources", default="sources.json")
    ap.add_argument("--out", default="docs")
    ap.add_argument("--max-nodes", type=int, default=2000)
    ap.add_argument("--timeout", type=float, default=25.0)
    ap.add_argument("--max-bytes", type=int, default=6_000_000)
    ap.add_argument("--fetch-workers", type=int, default=8)
    ap.add_argument("--probe", action="store_true", help="对节点做 TCP 连通性筛选")
    ap.add_argument("--probe-timeout", type=float, default=1.2)
    ap.add_argument("--probe-workers", type=int, default=80)
    ap.add_argument("--top", type=int, default=0,
                    help="按 TCP 连接延迟升序保留前 N 个节点，额外输出 topN.txt / topN_raw.txt（自动开启 --probe）")
    args = ap.parse_args()
    if args.top < 0:
        ap.error("--top must be >= 0")
    if args.top > 0:
        args.probe = True

    here = os.path.dirname(os.path.abspath(__file__))
    sources_path = args.sources if os.path.isabs(args.sources) else os.path.join(here, args.sources)
    with open(sources_path, encoding="utf-8") as f:
        sources = json.load(f)
    now = now_local()
    print("[*] %d sources, fetching..." % len(sources))

    results = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.fetch_workers) as ex:
        futs = [ex.submit(fetch_source, s, now, args.timeout, args.max_bytes) for s in sources]
        for fut in concurrent.futures.as_completed(futs):
            report, uris = fut.result()
            results.append((report, uris))
            if report["ok"]:
                print("  OK   %-28s %5d nodes %5d ms %6.1f KB/s" % (
                    report["name"][:28], report["node_count"], report["latency_ms"], report["speed_kbps"]))
            else:
                print("  FAIL %-28s %s" % (report["name"][:28], report["error"]))

    # 保持 sources.json 的顺序，保证 max-nodes 截断优先选排在前面的精选源
    order = {s["name"]: i for i, s in enumerate(sources)}
    results.sort(key=lambda x: order.get(x[0]["name"], 9999))
    reports = [r for r, _ in results]

    seen = set()
    unique = []
    for report, uris in results:
        if not report["ok"]:
            continue
        for u in uris:
            key = u.split("#", 1)[0].strip()
            if not key or key in seen:
                continue
            seen.add(key)
            unique.append(u)

    selected = unique[:args.max_nodes]
    reachable = 0
    top_nodes = []
    if args.probe and selected:
        print("[*] TCP latency probing %d nodes..." % len(selected))
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.probe_workers) as ex:
            latencies = list(ex.map(lambda u: tcp_probe(u, args.probe_timeout), selected))
        ranked = [(u, ms) for u, ms in zip(selected, latencies) if ms is not None]
        reachable = len(ranked)
        selected = [u for u, _ in ranked]  # 保持源顺序，供全量订阅使用
        print("    reachable: %d" % reachable)
        if ranked:
            fastest = sorted(ranked, key=lambda x: x[1])[:5]
            print("    fastest: " + ", ".join("%.1fms" % ms for _, ms in fastest))
            if args.top > 0:
                top_nodes = pick_top_nodes(ranked, args.top)
                print("    top %d selected: %.1fms .. %.1fms" % (
                    len(top_nodes), top_nodes[0][1], top_nodes[-1][1]))

    if not selected:
        print("[!] no usable nodes, keep previous output untouched", file=sys.stderr)
        sys.exit(1)

    outdir = args.out if os.path.isabs(args.out) else os.path.join(here, args.out)
    os.makedirs(outdir, exist_ok=True)
    raw_text = "\n".join(selected) + "\n"
    b64_text = base64.b64encode(raw_text.encode("utf-8")).decode("ascii")
    with open(os.path.join(outdir, "sub_raw.txt"), "w", encoding="utf-8") as f:
        f.write(raw_text)
    with open(os.path.join(outdir, "sub.txt"), "w", encoding="ascii") as f:
        f.write(b64_text)
    top_file = None
    if args.top > 0 and top_nodes:
        top_file = "top%d.txt" % args.top
        top_raw_text = "\n".join(u for u, _ in top_nodes) + "\n"
        with open(os.path.join(outdir, top_file), "w", encoding="ascii") as f:
            f.write(base64.b64encode(top_raw_text.encode("utf-8")).decode("ascii"))
        with open(os.path.join(outdir, "top%d_raw.txt" % args.top), "w", encoding="utf-8") as f:
            f.write(top_raw_text)
    summary = {
        "updated_at": now.isoformat(timespec="seconds"),
        "timezone": "Asia/Shanghai",
        "sources_total": len(sources),
        "sources_ok": sum(1 for r in reports if r["ok"]),
        "unique_nodes": len(unique),
        "max_nodes": args.max_nodes,
        "probe_enabled": bool(args.probe),
        "selected_nodes": len(selected),
        "sources": reports,
    }
    if args.top > 0:
        summary["top_requested"] = args.top
        summary["top_file"] = top_file
        summary["top_count"] = len(top_nodes)
        summary["top_nodes"] = [
            dict(rank=i + 1, **node_summary(u, ms)) for i, (u, ms) in enumerate(top_nodes)
        ]
    with open(os.path.join(outdir, "report.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    print("[+] written %d nodes (%d unique before cap) from %d/%d sources -> %s" % (
        len(selected), len(unique), summary["sources_ok"], len(sources), outdir))
    if top_file:
        print("[+] top %d by TCP latency -> %s" % (len(top_nodes), os.path.join(outdir, top_file)))


if __name__ == "__main__":
    main()
