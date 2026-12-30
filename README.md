# CFPilot 订阅聚合器（自建稳定订阅地址）

把 40+ 个社区公开订阅源聚合成**你自己的一个订阅 URL**，GitHub Actions 每 30 分钟自动抓取、去重、TCP 连通性筛选并发布。上游某个仓库改名、删库或失效时，只要其它源还活着，你的订阅地址就继续可用；你也可以随时修改 `sources.json` 换源。

## 文件

- `sources.json`：订阅源清单（每个源带多个 jsDelivr / ghproxy 镜像，按顺序回退）
- `aggregate.py`：聚合脚本，仅用 Python 标准库
- `.github/workflows/update.yml`：定时任务，每 30 分钟跑一次并提交结果
- `docs/sub.txt`：生成结果（base64 订阅，可直接粘到小火箭）
- `docs/sub_raw.txt`：明文节点列表（便于自己检查）
- `docs/report.json`：每个源的测速 / 节点数 / 成功失败报告

## 部署到 GitHub（一次配置，之后全自动）

1. 在 GitHub 新建一个 **public** 仓库（例如 `my-sub`）。
2. 把本目录的 `sources.json`、`aggregate.py`、`.github/workflows/update.yml` 推上去。
3. 仓库 **Settings → Actions → General → Workflow permissions** 选 **Read and write permissions** 并保存（否则 Action 无法把新结果 commit 回来）。
4. 进入 **Actions → Update free subscription → Run workflow** 手动跑一次；跑完后仓库里出现 `docs/`。
5. 仓库 **Settings → Pages**：Source 选 **Deploy from a branch**，Branch 选 `main`，目录选 `/docs`，保存。
6. 等一两分钟，你的固定订阅地址就是：

```
https://<你的GitHub用户名>.github.io/<仓库名>/sub.txt
```

备用地址（jsDelivr 镜像，可能有缓存延迟）：

```
https://testingcf.jsdelivr.net/gh/<用户名>/<仓库名>@main/docs/sub.txt
```

查看各源状态：`https://<用户名>.github.io/<仓库名>/report.json`

之后每 30 分钟 Action 自动更新节点；也可以随时在 Actions 页面点「Run workflow」立即刷新。

## 本地运行

```bash
python3 aggregate.py --out docs --max-nodes 2000 --probe
# 不筛选直接输出：
python3 aggregate.py --out docs --max-nodes 2000
```

参数：`--max-nodes` 输出节点上限（默认 2000）、`--probe` 开启 TCP 连通性筛选、`--probe-timeout` 单节点超时秒数、`--probe-workers` 并发数、`--timeout` 抓取订阅超时秒数。

## 换源 / 加源

编辑 `sources.json`，每一项：

```json
{
  "name": "显示名称",
  "candidates": [
    "https://testingcf.jsdelivr.net/gh/用户/仓库@分支/路径",
    "https://raw.githubusercontent.com/用户/仓库/分支/路径"
  ]
}
```

- 支持 `{yyyy}`、`{MM}`、`{yyyyMMdd}` 日期占位符，例如 `https://node.nodefree.me/{yyyy}/{MM}/{yyyyMMdd}.txt`。
- 源的类型支持：明文 URI 列表、整段 base64 的订阅；Clash YAML 无法自动转成小火箭节点，会被当成不可用跳过。
- `sources.json` 中越靠前的源优先级越高，`--max-nodes` 截断时优先保留它们。

## 注意

- 这些是第三方公开共享节点，稳定性和隐私无保障，仅适合临时使用，不要登录敏感账号。
- `--probe` 是在 GitHub Actions 的服务器上测 TCP 连通性，只能筛掉明显死掉的节点，不代表你本机一定能连。
- 想真正长期稳定，最可靠的是自建节点（自己的 VPS 或前面生成的 CFPilot Pages/Workers 部署），用自己的地址。
