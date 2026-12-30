#!/bin/sh
# Установка агента состояния на Linux-узел (S12). Из каталога monitoring/:
#   sudo sh linux/install-status-linux.sh --config config/<узел>.example.json --allow "<IP berry>,<IP berry Wi-Fi>"
#   sudo sh linux/install-status-linux.sh --config config/n01-berry.example.json --local --docker     # на berry (рядом с HA)
# --allow  : адреса, которым открыт TCP 8300 (nftables + список в конфиге агента);
# --local  : агент слушает только 127.0.0.1, правила брандмауэра не нужны;
# --docker : таймер снимка состояния контейнеров (агент не получает доступ к docker.sock).
# Существующий /etc/botty-status/status.json сохраняется (токен не меняется); новый конфиг — с флагом --reset-config.
# Токен печатается один раз при создании: вписать в secrets.yaml HA (botty_status_auth_<узел>: "Bearer <токен>").
set -eu
CONF=""; ALLOW=""; LOCAL=0; DOCKER=0; RESET=0
while [ $# -gt 0 ]; do
  case "$1" in
    --config) CONF="$2"; shift 2 ;;
    --allow) ALLOW="$2"; shift 2 ;;
    --local) LOCAL=1; shift ;;
    --docker) DOCKER=1; shift ;;
    --reset-config) RESET=1; shift ;;
    *) echo "unknown arg $1"; exit 2 ;;
  esac
done
[ "$(id -u)" -eq 0 ] || { echo "run as root"; exit 1; }
[ -n "$CONF" ] || { echo "--config is required"; exit 2; }
[ "$LOCAL" -eq 1 ] || [ -n "$ALLOW" ] || { echo "--allow or --local is required"; exit 2; }
HERE=$(cd "$(dirname "$0")/.." && pwd)

id botty-status >/dev/null 2>&1 || useradd --system --no-create-home --home-dir /nonexistent \
  --shell /usr/sbin/nologin --comment "Botty status agent" botty-status
install -d -m 0755 /opt/botty-status
install -m 0644 "$HERE/botty_status.py" /opt/botty-status/botty_status.py
install -d -m 0750 -o root -g botty-status /etc/botty-status

CFG=/etc/botty-status/status.json
umask 077
if [ ! -f "$CFG" ] || [ "$RESET" -eq 1 ]; then
  OLD_TOKEN=""
  [ -f "$CFG" ] && OLD_TOKEN=$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1])).get("token",""))' "$CFG")
  python3 - "$CONF" "$CFG" "$ALLOW" "$LOCAL" "$OLD_TOKEN" <<'PY'
import json, secrets, sys
src, dst, allow, local, old = sys.argv[1:6]
c = json.load(open(src, encoding="utf-8"))
c["token"] = old if len(old) >= 24 else secrets.token_urlsafe(32)
if local == "1":
    c["bind"], c["allow"] = "127.0.0.1", []
else:
    c["allow"] = [a.strip() for a in allow.split(",") if a.strip()]
json.dump(c, open(dst, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
if not old:
    print("TOKEN (один раз, в secrets.yaml HA):", c["token"])
PY
else
  echo "$CFG уже есть — не трогаю (новый конфиг: --reset-config)."
fi
chown root:botty-status "$CFG"; chmod 0640 "$CFG"

if [ "$LOCAL" -eq 0 ]; then
  NFT_ALLOW=$(echo "$ALLOW" | sed 's/,/, /g')
  sed "s|@ALLOW@|$NFT_ALLOW|" "$HERE/linux/fw.nft.template" > /etc/botty-status/fw.nft
  chmod 0644 /etc/botty-status/fw.nft
  /usr/sbin/nft -c -f /etc/botty-status/fw.nft
  install -m 0644 "$HERE/linux/botty-status-fw.service" /etc/systemd/system/botty-status-fw.service
fi
install -m 0644 "$HERE/linux/botty-status.service" /etc/systemd/system/botty-status.service
if [ "$LOCAL" -eq 0 ]; then
  sed -i -e 's/^After=network-online.target$/After=network-online.target botty-status-fw.service/' \
         -e '/^Wants=network-online.target$/a Requires=botty-status-fw.service' /etc/systemd/system/botty-status.service
fi
if [ "$DOCKER" -eq 1 ]; then
  install -m 0644 "$HERE/linux/botty-status-docker.service" /etc/systemd/system/
  install -m 0644 "$HERE/linux/botty-status-docker.timer" /etc/systemd/system/
fi
systemctl daemon-reload
[ "$LOCAL" -eq 0 ] && systemctl enable --now botty-status-fw.service
if [ "$DOCKER" -eq 1 ]; then systemctl enable --now botty-status-docker.timer; systemctl start botty-status-docker.service; fi
systemctl enable botty-status.service
systemctl restart botty-status.service
sleep 2
curl -s "http://127.0.0.1:8300/health" && echo
systemctl --no-pager --lines=5 status botty-status.service || true
