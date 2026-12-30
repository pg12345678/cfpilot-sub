#!/bin/bash
# macOS 双击运行：本地抓取、去重、TCP 筛选并输出到 docs/
cd "$(dirname "$0")" || exit 1
echo "CFPilot 订阅聚合器 - 本地运行"
echo "输出目录：$(pwd)/docs"
echo
python3 aggregate.py --out docs --max-nodes 2000 --probe
rc=$?
echo
if [ $rc -eq 0 ]; then
  echo "完成：docs/sub.txt 已更新（Base64 订阅），docs/sub_raw.txt 为明文节点。"
else
  echo "运行失败（退出码 $rc）。旧输出文件保持不变。"
fi
read -r -p "按回车键关闭窗口..." _
exit $rc
