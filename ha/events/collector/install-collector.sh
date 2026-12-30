#!/bin/sh
# Установка сборщика афиши на N02. Запуск из каталога ha/events/:
#   sudo sh collector/install-collector.sh [--smb //<IP berry>/botty-events]
# Требует: пользователь botty и claude CLI в его доме (мост подписок, S06 §6).
set -eu
SMB=""
while [ $# -gt 0 ]; do
  case "$1" in
    --smb) SMB="$2"; shift 2 ;;
    *) echo "unknown arg $1"; exit 2 ;;
  esac
done
[ "$(id -u)" -eq 0 ] || { echo "run as root"; exit 1; }
id botty >/dev/null 2>&1 || { echo "нет пользователя botty (сначала мост подписок)"; exit 1; }
HERE=$(cd "$(dirname "$0")/.." && pwd)

command -v smbclient >/dev/null 2>&1 || apt-get install -y --no-install-recommends smbclient

install -d -m 0755 /opt/botty-events
install -m 0644 "$HERE/collector/botty_events_collect.py" /opt/botty-events/botty_events_collect.py
install -m 0644 "$HERE/collector/runs.json" /opt/botty-events/runs.json
install -m 0644 "$HERE/AGENTS-EVENTS.md" /opt/botty-events/AGENTS-EVENTS.md

install -d -m 0750 -o root -g botty /etc/botty-events
ENV=/etc/botty-events/events.env
if [ ! -f "$ENV" ]; then
  grep -v '^#' "$HERE/collector/events.env.example" > "$ENV"
fi
[ -n "$SMB" ] && sed -i "s|^SMB_SHARE=.*|SMB_SHARE=$SMB|" "$ENV"
chown root:botty "$ENV"; chmod 0640 "$ENV"
install -d -m 0700 -o botty -g botty /var/lib/botty/events

install -m 0644 "$HERE/collector/botty-events@.service" /etc/systemd/system/botty-events@.service
install -m 0644 "$HERE/collector/botty-events-weekly.timer" /etc/systemd/system/botty-events-weekly.timer
install -m 0644 "$HERE/collector/botty-events-lodz.timer" /etc/systemd/system/botty-events-lodz.timer
systemctl daemon-reload
systemctl enable --now botty-events-weekly.timer botty-events-lodz.timer
systemctl list-timers 'botty-events-*' --no-pager || true
echo "Первый сбор вручную: sudo systemctl start botty-events@lodz.service; journalctl -u botty-events@lodz -f"
