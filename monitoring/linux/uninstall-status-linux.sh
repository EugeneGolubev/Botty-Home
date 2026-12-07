#!/bin/sh
# Откат S12 на Linux-узле: останавливает и удаляет агента, таймер Docker и правило nftables.
# Конфиг с токеном /etc/botty-status удаляется только с --purge.
set -eu
[ "$(id -u)" -eq 0 ] || { echo "run as root"; exit 1; }
for u in botty-status.service botty-status-docker.timer botty-status-fw.service; do
  systemctl disable --now "$u" 2>/dev/null || true
done
rm -f /etc/systemd/system/botty-status.service /etc/systemd/system/botty-status-fw.service \
      /etc/systemd/system/botty-status-docker.service /etc/systemd/system/botty-status-docker.timer
systemctl daemon-reload
nft delete table inet botty_status 2>/dev/null || true
rm -rf /opt/botty-status /run/botty-status
if [ "${1:-}" = "--purge" ]; then rm -rf /etc/botty-status; userdel botty-status 2>/dev/null || true; fi
echo "botty-status удален"
