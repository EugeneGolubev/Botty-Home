#!/bin/sh
# Удаление сборщика афиши с N02 (данные в /var/lib/botty/events остаются).
set -eu
[ "$(id -u)" -eq 0 ] || { echo "run as root"; exit 1; }
systemctl disable --now botty-events-weekly.timer botty-events-lodz.timer 2>/dev/null || true
rm -f /etc/systemd/system/botty-events@.service /etc/systemd/system/botty-events-weekly.timer \
      /etc/systemd/system/botty-events-lodz.timer
systemctl daemon-reload
rm -rf /opt/botty-events
echo "Оставлены: /etc/botty-events (настройки), /var/lib/botty/events (outbox)"
