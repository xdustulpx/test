#!/bin/bash
# 安装每日定时任务（macOS launchd）。用法：
#   bash macos/install.sh            默认每天 08:43 运行
#   bash macos/install.sh 21 17      改成每天 21:17 运行
# 环境变量 DRY_RUN=1 只打印将要写入的配置，不真正安装。
set -euo pipefail

LABEL="com.paperradar.daily"
HOUR="${1:-8}"
MINUTE="${2:-43}"
PROJECT="$(cd "$(dirname "$0")/.." && pwd)"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"

case "$HOUR$MINUTE" in *[!0-9]*) echo "时间必须是数字，例如：bash macos/install.sh 8 43"; exit 1;; esac
if [ "$HOUR" -gt 23 ] || [ "$MINUTE" -gt 59 ]; then echo "时间超出范围"; exit 1; fi

# macOS 的隐私保护会阻止后台任务读写「文稿 / 桌面 / 下载 / iCloud」里的文件
case "$PROJECT" in
  "$HOME/Documents"*|"$HOME/Desktop"*|"$HOME/Downloads"*|"$HOME/Library/Mobile Documents"*)
    echo "✗ 项目放在了 $PROJECT"
    echo "  macOS 不允许后台定时任务访问「文稿/桌面/下载/iCloud」文件夹，定时运行会失败。"
    echo "  请把整个 paper-radar 文件夹移到个人目录下，例如：mv \"$PROJECT\" ~/paper-radar"
    echo "  然后在新位置重新运行本脚本。"
    exit 1;;
esac

PY="$(command -v python3 || true)"
if [ -z "$PY" ]; then echo "✗ 找不到 python3，请先安装 Python 3.9 或更高版本"; exit 1; fi
"$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' \
  || { echo "✗ $("$PY" --version) 太旧，需要 3.9 或更高"; exit 1; }

cd "$PROJECT"
echo "→ 环境检查"
"$PY" -m radar doctor || { echo "✗ 环境检查没通过，按上面的提示处理后再运行本脚本"; exit 1; }
mkdir -p logs

PLIST_BODY="<?xml version=\"1.0\" encoding=\"UTF-8\"?>
<!DOCTYPE plist PUBLIC \"-//Apple//DTD PLIST 1.0//EN\" \"http://www.apple.com/DTDs/PropertyList-1.0.dtd\">
<plist version=\"1.0\">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key>
  <array>
    <string>$PY</string><string>-m</string><string>radar</string><string>run</string>
  </array>
  <key>WorkingDirectory</key><string>$PROJECT</string>
  <key>StartCalendarInterval</key>
  <dict><key>Hour</key><integer>$((10#$HOUR))</integer><key>Minute</key><integer>$((10#$MINUTE))</integer></dict>
  <key>EnvironmentVariables</key>
  <dict><key>PYTHONIOENCODING</key><string>utf-8</string><key>LANG</key><string>en_US.UTF-8</string></dict>
  <key>StandardOutPath</key><string>$PROJECT/logs/radar.log</string>
  <key>StandardErrorPath</key><string>$PROJECT/logs/radar.log</string>
</dict>
</plist>"

if [ "${DRY_RUN:-0}" = "1" ]; then echo "$PLIST_BODY"; exit 0; fi

mkdir -p "$HOME/Library/LaunchAgents"
printf '%s\n' "$PLIST_BODY" > "$PLIST"
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"

printf '\n✓ 已安装：每天 %02d:%02d 自动抓取并生成摘要\n' "$((10#$HOUR))" "$((10#$MINUTE))"
echo "  摘要目录：$PROJECT/digests"
echo "  运行日志：$PROJECT/logs/radar.log"
echo "  现在就试跑一次：launchctl kickstart -k gui/$(id -u)/$LABEL"
echo "  Mac 睡眠时错过的会在唤醒后补跑；关机时错过的不会补。"
