#!/bin/sh
# Откат: sudo sh linux/uninstall-bridge-linux.sh [--purge]
# Без --purge сохраняются /etc/botty-bridge (токены) и пользователь botty с входами CLI.
set -u
[ "$(id -u)" -eq 0 ] || { echo "run as root"; exit 1; }
systemctl disable --now botty-bridge.service botty-bridge-fw.service 2>/dev/null
rm -f /etc/systemd/system/botty-bridge.service /etc/systemd/system/botty-bridge-fw.service
systemctl daemon-reload
nft delete table inet botty_bridge 2>/dev/null
rm -rf /opt/botty-bridge /usr/local/sbin/botty-bridge-set-claude-token
if [ "${1:-}" = "--purge" ]; then
  rm -rf /etc/botty-bridge
  userdel -r botty 2>/dev/null
fi
echo done
