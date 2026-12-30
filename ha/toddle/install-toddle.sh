#!/bin/sh
# Установка сборщика писем Toddle на N02 (S19). Запуск из каталога ha/toddle/:
#   sudo sh install-toddle.sh [--smb //<IP berry>/botty-news]
# Требует: пользователь botty и claude CLI в его доме (мост подписок, S06 §6), smbclient.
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
HERE=$(cd "$(dirname "$0")" && pwd)

command -v smbclient >/dev/null 2>&1 || apt-get install -y --no-install-recommends smbclient

install -d -m 0755 /opt/botty-toddle
install -m 0644 "$HERE/botty_toddle_mail.py" /opt/botty-toddle/botty_toddle_mail.py

install -d -m 0750 -o root -g botty /etc/botty-toddle
ENV=/etc/botty-toddle/toddle.env
[ -f "$ENV" ] || grep -v '^#' "$HERE/toddle.env.example" > "$ENV"
[ -n "$SMB" ] && sed -i "s|^SMB_SHARE=.*|SMB_SHARE=$SMB|" "$ENV"
chown root:botty "$ENV"; chmod 0640 "$ENV"
PW=/etc/botty-toddle/imap.password
[ -f "$PW" ] || install -m 0640 -o root -g botty /dev/null "$PW"
install -d -m 0700 -o botty -g botty /var/lib/botty/toddle

install -m 0644 "$HERE/botty-toddle.service" /etc/systemd/system/botty-toddle.service
install -m 0644 "$HERE/botty-toddle.timer" /etc/systemd/system/botty-toddle.timer
systemctl daemon-reload
if grep -q '^IMAP_USER=.\+' "$ENV" && [ -s "$PW" ]; then
  systemctl enable --now botty-toddle.timer
  systemctl list-timers botty-toddle.timer --no-pager || true
else
  echo "Заполните IMAP_USER в $ENV и пароль приложения в $PW, затем: systemctl enable --now botty-toddle.timer"
fi
echo "Пробный запуск без отправки: sudo -u botty python3 /opt/botty-toddle/botty_toddle_mail.py --config $ENV --dry-run"
