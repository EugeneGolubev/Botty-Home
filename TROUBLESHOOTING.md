# Техническая память проекта
## Реестр
Не переносить предположения из планирования в реестр как факты.

| ID | Компонент | Статус |
|---|---|---|
| [TS-001](#ts-001) | SSH ПК → Pi | Решена |
| [TS-002](#ts-002) | Hailo-10H на N02 | Открыта |
| [TS-003](#ts-003) | watchtower на N01 | Открыта |

## TS-001 — SSH с ПК на Pi: Permission denied при BatchMode
- Дата / статус: 2026-12-05, решена.
- Компонент: OpenSSH-клиент Windows ПК (Git Bash ssh и C:\Windows\System32\OpenSSH\ssh.exe) → sshd на N01 и N02.
- Симптом: `ssh -o BatchMode=yes <user>@<Pi>` → `Permission denied (publickey,password)` на обоих Pi.
- Поисковые ключи: ssh BatchMode passphrase, ssh-agent disabled Windows, "Server accepts key" но отказ.
- Диагностика: `ssh -v` показывает `Server accepts key: ~/.ssh/id_ed25519` — публичный ключ на Pi установлен верно. `ssh-keygen -y -P ""` не читает ключ → приватный ключ защищен паролем. Служба Windows `ssh-agent`: Stopped, StartupType Disabled. В BatchMode пароль ключа запросить нельзя.
- Первопричина: подтверждена — ключ с паролем без запущенного агента.
- Рабочее решение (не применено, делает владелец): от администратора `Set-Service ssh-agent -StartupType Manual; Start-Service ssh-agent`, затем от своего пользователя `ssh-add $env:USERPROFILE\.ssh\id_ed25519` (пароль ключа вводится только в терминале). Использовать Windows `ssh.exe`, т.к. Git Bash ssh не видит агент Windows. Откат: `Stop-Service ssh-agent; Set-Service ssh-agent -StartupType Disabled`.
- Проверка: `ssh.exe -o BatchMode=yes <user>@<Pi> hostname` возвращает имя хоста — ожидается после действий владельца.
- 2026-12-05 20:34 UTC: после повторного `ssh-add` `ssh-add -l` показывает ключ, оба Pi отвечают. Решено. Агент держит ключ до выхода из Windows-сессии/перезагрузки — тогда `ssh-add` повторить.
- 2026-12-05 20:33 UTC: после действий владельца служба ssh-agent Running/Manual, но `ssh-add -l` → «The agent has no identities»; SSH по-прежнему Permission denied. Ключ в агент не попал; ждем повторного `ssh-add` с проверкой `ssh-add -l`.
- Связи: S01.

## Шаблон записи TS-000 (не инцидент)
- Дата / статус: открыта, частично решена, решена, не воспроизводится.
- Компонент, версии, окружение (без секретов).
- Симптомы, точная ошибка, условия воспроизведения.
- Поисковые ключи / альтернативные формулировки.
- Диагностика и наблюдения.
- Первопричина: подтверждена / гипотеза / неизвестна.
- Попытки: команда или действие, результат, почему не помогло.
- Рабочее решение: шаги, предварительные условия, откат.
- Проверка: ожидаемый и фактический результат, дата проверки.
- Предотвращение, ограничения применимости.
- Источники: URL, дата, версия документации.
- Связи: ADR, R, S, commit.

## Поиск и обновление
Перед внешним поиском проверить этот файл по компоненту, точной ошибке, симптомам и версии. Проверить применимость старого решения; не выполнять команды вслепую. Если найдено совпадение, дополнить существующую запись новым наблюдением, не создавать дубль. Если не найдено, создать TS с новым ID. Даже неудачную диагностику фиксировать как открытую. Архитектурные причины выбора хранятся в DECISIONS.md, здесь только технические доказательства и устранение.

## TS-002 — Hailo-10H на Pi 5 (N02) недоступен после простоя
- Дата / статус: 2026-12-05, открыта. Ничего не менялось.
- Компонент: N02, Raspberry Pi 5 Rev 1.1, Debian 13, ядро 6.18.34+rpt-rpi-2712; AI HAT+ 2 (Hailo-10H); h10-hailort и h10-hailort-pcie-driver 5.1.1, модуль hailo1x_pci.
- Симптом: `hailortcli fw-control identify` → `Failed to open device file /dev/hailo0 with error 5`, `HAILO_DRIVER_OPERATION_FAILED(36)`.
- Поисковые ключи: hailo1x "Unable to change power state from D3hot to D0", "Failed waking up board -5", Hailo-10H runtime PM.
- Наблюдения: lspci видит Hailo-10H; /dev/hailo0 существует (crw-rw-rw-). dmesg: на 7 с прошивка загружена, плата добавлена; на ~2490 с (≈41 мин) `Unable to change power state from D3hot to D0, device inaccessible` / `Failed waking up board -5`, затем то же из D3cold. Питание в норме (throttled=0x0), 34 °C.
- Первопричина: гипотеза — PCIe runtime power management: устройство уходит в D3 и не просыпается. Не подтверждено.
- Возможные направления (не проверены, не применять без согласования): параметр модуля `hailo_pci` `no_power_mode` упоминается в обсуждении другой проблемы; проверить, есть ли аналог у hailo1x_pci 5.1.1. Перезагрузка, вероятно, временно вернет устройство (dmesg до сбоя).
- Источники (2026-12-05): [Hailo community: deadlock hailo_pci, no_power_mode](https://community.hailo.ai/t/bug-deadlock-in-hailo-pci-driver-on-raspberry-pi-5-kernel-6-12-x/15259); [Hailo-10H деградация, ASPM/D3hot](https://community.hailo.ai/t/hailo-10h-throughput-degrades-irreversibly-within-minutes-of-continuous-use-125-41-fps-only-host-reboot-recovers/19218); [Hailo-10H таймауты на AI HAT+ 2](https://community.hailo.ai/t/hailo-10h-on-raspberry-pi-ai-hat-2-times-out-during-inference-including-direct-hailortcli-run2/18868).
- Связи: S01, N02, V04.

## TS-003 — watchtower на N01 в цикле перезапуска
- Дата / статус: 2026-12-05, открыта. Ничего не менялось.
- Компонент: N01, контейнер watchtower (containrrr/watchtower:latest) в стеке telegrambotonsteroids; Docker 29.5.3.
- Симптом: статус `Restarting (1)`, compose-проект `restarting(1), running(6)`. Лог раз в минуту: `client version 1.25 is too old. Minimum supported API version is 1.40`.
- Первопричина: подтверждена по логу — образ watchtower использует Docker API 1.25, а Docker 29 требует минимум 1.40. Автообновление контейнеров стека фактически не работает.
- Остальные контейнеры работают.
- Инструкция (для отдельной сессии владельца, вне S01; не выполнялась):
  1. Решить, нужен ли автоапдейт вообще. Он обновляет образы без проверки и после установки HA может так же обновить и его. Если не нужен — удалить сервис watchtower из `docker-compose.yml` стека и `docker compose up -d --remove-orphans`.
  2. Если нужен — бэкап: `cp docker-compose.yml docker-compose.yml.bak` в каталоге стека.
  3. В сервисе watchtower заменить образ `containrrr/watchtower:latest` (проект заброшен) на поддерживаемый форк `nickfedor/watchtower:latest`; переменные и метки те же, версию API он согласует сам. Проверить README форка перед заменой.
  4. Ограничить область: включить `WATCHTOWER_LABEL_ENABLE=true` и метку `com.centurylinklabs.watchtower.enable=true` только на нужных контейнерах, чтобы он не трогал будущий HA.
  5. `docker compose pull watchtower && docker compose up -d watchtower` — пересоздается только watchtower, бот не перезапускается.
  6. Проверка: `docker ps` — watchtower `Up`, `docker logs --tail 20 watchtower` — нет `too old`.
  7. Откат: вернуть `docker-compose.yml.bak` и `docker compose up -d watchtower`.
  - Временная альтернатива без смены образа: переменная `DOCKER_API_VERSION=1.44` у watchtower; заброшенный образ при этом остается.
  - Изменение compose надо перенести и в репозиторий TelegramBotOnSteroids, иначе при обновлении стека оно потеряется.
- Источники (2026-12-05): [containrrr/watchtower#2124](https://github.com/containrrr/watchtower/issues/2124), [nicholas-fedor/watchtower](https://github.com/nicholas-fedor/watchtower), [Docker Engine v29](https://www.docker.com/blog/docker-engine-version-29/).
- Связи: S01, V01.
