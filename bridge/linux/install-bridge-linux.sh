#!/bin/sh
# Установка моста подписок на Linux (N02). Запуск из каталога bridge/:
#   sudo sh linux/install-bridge-linux.sh --allow "<IP berry>,<IP berry Wi-Fi>" [--token-stdin]
# --token-stdin: BRIDGE_TOKEN читается из stdin (перенос токена с ПК без вывода на экран);
# без него при первой установке токен генерируется. Существующий bridge.env сохраняется
# (меняется только BRIDGE_ALLOW). CLI ставятся отдельно, под пользователем botty (см. S06 §6).
set -eu
ALLOW=""; TOKEN_STDIN=0
while [ $# -gt 0 ]; do
  case "$1" in
    --allow) ALLOW="$2"; shift 2 ;;
    --token-stdin) TOKEN_STDIN=1; shift ;;
    *) echo "unknown arg $1"; exit 2 ;;
  esac
done
[ "$(id -u)" -eq 0 ] || { echo "run as root"; exit 1; }
[ -n "$ALLOW" ] || { echo "--allow is required"; exit 2; }
HERE=$(cd "$(dirname "$0")/.." && pwd)

id botty >/dev/null 2>&1 || useradd --system --home-dir /var/lib/botty --create-home \
  --shell /usr/sbin/nologin --comment "Botty bridge" botty
chmod 0750 /var/lib/botty

install -d -m 0755 /opt/botty-bridge
install -m 0644 "$HERE/botty_bridge.py" /opt/botty-bridge/botty_bridge.py
install -d -m 0750 -o root -g botty /etc/botty-bridge
install -m 0755 "$HERE/linux/botty-bridge-set-claude-token" /usr/local/sbin/botty-bridge-set-claude-token

ENV=/etc/botty-bridge/bridge.env
umask 077
if [ ! -f "$ENV" ]; then
  if [ "$TOKEN_STDIN" -eq 1 ]; then IFS= read -r TOKEN || true; else TOKEN=$(python3 -c 'import secrets;print(secrets.token_urlsafe(32))'); fi
  [ ${#TOKEN} -ge 24 ] || { echo "token too short"; exit 1; }
  sed -e "s|^BRIDGE_TOKEN=.*|BRIDGE_TOKEN=$TOKEN|" -e "s|^BRIDGE_ALLOW=.*|BRIDGE_ALLOW=$ALLOW|" \
    "$HERE/linux/bridge.env.example" | grep -v '^#' > "$ENV"
else
  sed -i "s|^BRIDGE_ALLOW=.*|BRIDGE_ALLOW=$ALLOW|" "$ENV"
fi
chown root:botty "$ENV"; chmod 0640 "$ENV"

NFT_ALLOW=$(echo "$ALLOW" | sed 's/,/, /g')
sed "s|@ALLOW@|$NFT_ALLOW|" "$HERE/linux/fw.nft.template" > /etc/botty-bridge/fw.nft
chmod 0644 /etc/botty-bridge/fw.nft
/usr/sbin/nft -c -f /etc/botty-bridge/fw.nft

install -m 0644 "$HERE/linux/botty-bridge.service" /etc/systemd/system/botty-bridge.service
install -m 0644 "$HERE/linux/botty-bridge-fw.service" /etc/systemd/system/botty-bridge-fw.service
systemctl daemon-reload
systemctl enable --now botty-bridge-fw.service
systemctl enable botty-bridge.service
systemctl restart botty-bridge.service
sleep 2
systemctl --no-pager --lines=5 status botty-bridge.service || true
