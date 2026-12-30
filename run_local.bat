@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo CFPilot 订阅聚合器 - 本地运行
echo 输出目录：%cd%\docs
echo.
python aggregate.py --out docs --max-nodes 2000 --probe
if errorlevel 1 (
  echo.
  echo 运行失败，旧输出文件保持不变。请确认已安装 Python 3 并加入 PATH。
) else (
  echo.
  echo 完成：docs\sub.txt 已更新，docs\sub_raw.txt 为明文节点。
)
echo.
pause
