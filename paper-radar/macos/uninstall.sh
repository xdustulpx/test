#!/bin/bash
# 移除每日定时任务。数据库、摘要和日志都会保留。
set -euo pipefail
LABEL="com.paperradar.daily"
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
rm -f "$HOME/Library/LaunchAgents/$LABEL.plist"
echo "✓ 已移除定时任务（数据库和摘要都还在）"
