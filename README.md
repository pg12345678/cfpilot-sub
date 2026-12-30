# CFPilot 订阅聚合器（服务端 / CLI）

把 43 个社区公开订阅源聚合成**一个固定订阅 URL**：GitHub Actions 每 30 分钟抓取、解析、去重、TCP 连通性筛选并发布。仅使用 Python 标准库，无需安装任何第三方依赖。

完整说明见上级目录的 `使用说明书.md`；本文件是开发者快速索引。

## 快速开始

```bash
# 本地运行（需要 Python 3.8+）：全量可达节点 + 延迟最低的 40 个节点
python3 aggregate.py --out docs --max-nodes 2000 --probe --top 40

# macOS 也可双击 run_local.command；Windows 双击 run_local.bat
# 运行测试
python3 -m unittest discover -s tests -v
```

输出：

| 文件 | 说明 |
| --- | --- |
| `docs/sub.txt` | Base64 编码的订阅，直接粘到 Shadowrocket |
| `docs/sub_raw.txt` | 明文节点 URI 列表（每行一个），便于检查 |
| `docs/top40.txt` | 按 TCP 连接延迟升序排列的最低延迟 40 个节点（Base64 订阅） |
| `docs/top40_raw.txt` | 上述 40 个节点的明文列表（按延迟升序） |
| `docs/report.json` | 每个源的抓取状态、耗时、速度、节点数与汇总统计 |

## 文件

- `aggregate.py`：聚合主程序（抓取、解析、去重、TCP 探测、输出）
- `sources.json`：订阅源清单，每个源可配置多个候选镜像，按顺序回退
- `.github/workflows/update.yml`：GitHub Actions 定时任务（每 30 分钟 + 手动触发 + push 触发）
- `run_local.command` / `run_local.bat`：macOS / Windows 一键本地运行
- `tests/test_aggregate.py`：标准库 `unittest` 单元测试（21 项）
- `docs/`：随包附带的一次真实运行输出样例
- `LICENSE`：MIT

## 命令行参数

| 参数 | 默认值 | 说明 |
| --- | --- | --- |
| `--sources` | `sources.json` | 源清单路径（相对脚本目录或绝对路径） |
| `--out` | `docs` | 输出目录 |
| `--max-nodes` | `2000` | 去重后参与筛选/输出的节点上限，优先保留清单靠前的源 |
| `--timeout` | `25.0` | 单个源 HTTP 抓取超时（秒） |
| `--max-bytes` | `6000000` | 单个源最多读取字节数 |
| `--fetch-workers` | `8` | 抓取并发线程数 |
| `--probe` | 关 | 开启 TCP 连通性筛选 |
| `--probe-timeout` | `1.2` | 单节点 TCP 连接超时（秒） |
| `--probe-workers` | `80` | TCP 探测并发线程数 |
| `--top` | `0`（关） | 按 TCP 连接延迟升序取前 N 个，额外输出 `topN.txt` / `topN_raw.txt`；会自动开启 `--probe` |

## 输出规则

- 支持的节点协议前缀：`vless://`、`trojan://`、`vmess://`、`ss://`、`ssr://`、`hysteria2://`、`hy2://`、`tuic://`、`anytls://`、`wireguard://`。
- 源内容可以是明文 URI 列表，也可以是整段 Base64；Clash YAML 不解析。
- 去重键是去掉 `#` 注释后的 URI 主体；不同名称但连接参数相同的节点只保留一条。
- 如果最终没有任何可用节点，程序以退出码 1 结束，**不覆盖**已有的 `docs/` 输出。
- `docs/sub.txt` 是 `sub_raw.txt` 的 Base64（无换行），可直接作为订阅内容。
- `--top N` 会在 TCP 探测后按连接耗时升序排序（耗时相同保持源顺序），取前 N 个写入 `topN.txt`；`sub.txt` 仍保留全部可达节点。为增加可用性，优先让 `server:port` 不重复（同一服务器只保留延迟最低的一条），不重复端点不足 N 个时再用剩余节点按延迟补齐。
- 延迟是抓取机器到节点服务器的 **TCP 连接耗时**（毫秒），不是代理协议握手后的真实延迟；GitHub Actions 的测量机器位于云端，与你手机所在网络的测量结果可能不同。

## 换源 / 加源

编辑 `sources.json`：

```json
{
  "name": "显示名称",
  "candidates": [
    "https://testingcf.jsdelivr.net/gh/用户/仓库@分支/路径",
    "https://raw.githubusercontent.com/用户/仓库/分支/路径"
  ]
}
```

支持日期占位符 `{yyyy}`、`{MM}`、`{yyyyMMdd}`，例如 `https://node.nodefree.me/{yyyy}/{MM}/{yyyyMMdd}.txt`。候选地址按顺序尝试，第一个抓到至少一个可解析节点的地址生效。

## GitHub 自动发布

1. 新建 public 仓库，推入本目录全部文件（含 `.github/workflows/update.yml`）。
2. **Settings → Actions → General → Workflow permissions** 选 **Read and write permissions**。
3. **Actions → Update free subscription → Run workflow** 手动跑一次。
4. **Settings → Pages**：Source 选 **Deploy from a branch**，Branch 选 `main`，目录选 `/docs`。
5. 订阅地址：`https://<用户名>.github.io/<仓库名>/sub.txt`；最低延迟 40 节点：`https://<用户名>.github.io/<仓库名>/top40.txt`；报告：`.../report.json`。

> 节点来自第三方公开共享源，稳定性和隐私无保障，仅适合临时使用，不要登录敏感账号。
