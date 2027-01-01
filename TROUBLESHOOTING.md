# Техническая память проекта
## Реестр
Не переносить предположения из планирования в реестр как факты.

| ID | Компонент | Статус |
|---|---|---|
| [TS-001](#ts-001) | SSH ПК → Pi | Решена |
| [TS-002](#ts-002) | Hailo-10H на N02 | Решена |
| [TS-003](#ts-003) | watchtower на berry | Открыта |
| [TS-004](#ts-004) | hailo-ollama: 500 на `tools` | Обход (без tools) |
| [TS-005](#ts-005) | Мост подписок: окружение CLI | Предотвращено |
| [TS-006](#ts-006) | Брандмауэр ПК: широкое правило pythonw.exe | Решена |
| [TS-007](#ts-007) | Установка моста на N02: загрузка Codex, токен из stdin | Решена |
| [TS-008](#ts-008) | ПК: AppData виртуализирована для Claude desktop; трей Ollama не поднимает сервер | Обход |
| [TS-011](#ts-011) | HACS на HA 2026.12: установщик отказывает | Обход (Marketplace, ручная установка) |
| [TS-012](#ts-012) | Samba на berry: allowlist не пускает новых клиентов | Известное ограничение |
| [TS-013](#ts-013) | HA: уязвимость orjson, обновление до 2026.12.2 | Решена |

## TS-001 — SSH с ПК на Pi: Permission denied при BatchMode
- Дата / статус: 2026-12-05, решена.
- Компонент: OpenSSH-клиент Windows ПК (Git Bash ssh и C:\Windows\System32\OpenSSH\ssh.exe) → sshd на berry и N02.
- Симптом: `ssh -o BatchMode=yes <user>@<Pi>` → `Permission denied (publickey,password)` на обоих Pi.
- Поисковые ключи: ssh BatchMode passphrase, ssh-agent disabled Windows, "Server accepts key" но отказ.
- Диагностика: `ssh -v` показывает `Server accepts key: ~/.ssh/id_ed25519` — публичный ключ на Pi установлен верно. `ssh-keygen -y -P ""` не читает ключ → приватный ключ защищен паролем. Служба Windows `ssh-agent`: Stopped, StartupType Disabled. В BatchMode пароль ключа запросить нельзя.
- Первопричина: подтверждена — ключ с паролем без запущенного агента.
- Рабочее решение (не применено, делает владелец): от администратора `Set-Service ssh-agent -StartupType Manual; Start-Service ssh-agent`, затем от своего пользователя `ssh-add $env:USERPROFILE\.ssh\id_ed25519` (пароль ключа вводится только в терминале). Использовать Windows `ssh.exe`, т.к. Git Bash ssh не видит агент Windows. Откат: `Stop-Service ssh-agent; Set-Service ssh-agent -StartupType Disabled`.
- Проверка: `ssh.exe -o BatchMode=yes <user>@<Pi> hostname` возвращает имя хоста — ожидается после действий владельца.
- 2026-12-05 20:34 UTC: после повторного `ssh-add` `ssh-add -l` показывает ключ, оба Pi отвечают. Решено. Агент держит ключ до выхода из Windows-сессии/перезагрузки — тогда `ssh-add` повторить.
- 2026-12-05 20:33 UTC: после действий владельца служба ssh-agent Running/Manual, но `ssh-add -l` → «The agent has no identities»; SSH по-прежнему Permission denied. Ключ в агент не попал; ждем повторного `ssh-add` с проверкой `ssh-add -l`.
- Связи: S01.

## TS-005 — CLI подписок наследуют чужие переменные окружения
- Дата / статус: 2026-12-05, предотвращено (до сбоя).
- Компонент: мост подписок на ПК (S06), Claude Code 2.1.334, Codex CLI 0.174.0, Antigravity CLI 1.5.25, Windows 11.
- Наблюдение: процесс, запущенный из Claude desktop (сессия агента), получает `ANTHROPIC_BASE_URL`, `USE_LOCAL_OAUTH`, `USE_STAGING_OAUTH` и ~30 переменных `CLAUDE_CODE_*`. В переменных пользователя и системы Windows их нет. Если мост запустить из такой сессии, `claude -p` унаследует чужой адрес сервера и параметры входа; аналогично `*_API_KEY` перевели бы CLI на платный API (ADR-010).
- Поисковые ключи: ANTHROPIC_BASE_URL claude -p wrong endpoint, CLAUDE_CODE env inherited, API key billing claude -p.
- Первопричина: подтверждена (переменные видны в окружении сессии агента; в `[Environment]::GetEnvironmentVariables('User'/'Machine')` их нет).
- Решение: мост передает CLI только allowlist системных переменных (`ENV_KEEP` в `bridge/botty_bridge.py`) и не стартует, если в его окружении есть ключи платных API. Мост запускается Планировщиком, а не из сессии агента.
- Проверка: 2026-12-05 тесты `test_child_env_drops_keys`; живые ответы трех CLI через установленный мост.
- Связи: ADR-010, ADR-013, S06.

## TS-006 — брандмауэр ПК: широкое правило для pythonw.exe
- Дата / статус: 2026-12-05, решена.
- Компонент: Windows Defender Firewall, `...\Python313\pythonw.exe`.
- Наблюдение: мост на 0.0.0.0:8200 был доступен с berry до создания своего правила. Найдены два включенных правила «pythonw.exe» (Inbound, Allow, TCP и UDP, любой порт, любой адрес, профили Private и Public) — вероятно, созданы окном «Разрешить доступ» при первом запуске. Любая программа на pythonw доступна из сети, включая публичные сети.
- Первопричина: подтверждена (`Get-NetFirewallApplicationFilter`).
- Смягчение: мост сам отвечает 403 всем, кроме адресов из `BRIDGE_ALLOW`, и 401 без токена.
- Рабочее решение (делает владелец от администратора): выключить широкие правила `Get-NetFirewallRule -DisplayName 'pythonw.exe' | Disable-NetFirewallRule` и создать узкое (`bridge/firewall-rule.ps1`). Откат: `Enable-NetFirewallRule` для этих правил. Проверка: с berry `curl /health` → 200, с другого устройства LAN — нет соединения.
- Проверка 2026-12-05: владелец выключил оба правила pythonw.exe и создал «Botty Bridge (LAN, Pi only)» (случайно дважды, копии одинаковые); с berry `/health` → 200.
- Связи: S06, R14.
- Повтор 2026-12-06 (S05) с `ollama.exe`: после запуска `ollama serve` на 0.0.0.0:11434 (задача «Botty Ollama») появились два правила «ollama.exe» (Inbound, Allow, любой адрес, Private+Public); Ollama стала доступна с berry и N02 до создания своего правила. У Ollama нет аутентификации, поэтому решение то же: `pc/ollama/firewall-ollama.ps1` выключает широкие правила и создает «Botty Ollama (LAN, Pi only)» (от администратора, владелец). Проверка: `Get-NetFirewallApplicationFilter` по пути `ollama.exe`.


## TS-007 — установка моста на N02: загрузка Codex и токен из stdin
- Дата / статус: 2026-12-06, решена.
- Компонент: N02 (Debian 13, Wi-Fi), установщик Codex CLI 0.174.0 (`chatgpt.com/codex/install.sh`), `bridge/linux/install-bridge-linux.sh`.
- Наблюдение 1: установщик Codex скачивал архив (190 МБ) с releases.openai.com и прервался по таймауту 300 с (`curl: (28) ... 9592832 out of 189665556 bytes`), затем сам повторил загрузку с GitHub Releases и установил CLI. Итог — успешно, но установка заняла больше 6 минут. Предотвращение: запускать в фоне, таймаут команды ≥10 мин.
- Наблюдение 2: `install-bridge-linux.sh --token-stdin` молча завершался с кодом 1: токен передавался без перевода строки, `read` возвращал 1 и `set -e` прерывал скрипт. Решение: `read -r TOKEN || true` (исправлено в скрипте). Проверка: повторный запуск, хеши токена на ПК и N02 совпали.
- Наблюдение 3: установщик Claude Code отказывается работать под `sudo` из-под обычного пользователя; под `sudo -u botty -H` проверка не срабатывает (uid не 0). Команды CLI от имени `botty` запускать из `/` (`cd / && sudo -u botty -H ...`), иначе CLI получает недоступный текущий каталог.
- Связи: ADR-016, S06 §6.

## TS-008 — ПК: AppData виртуализирована для Claude desktop; трей Ollama не поднимает сервер
- Дата / статус: 2026-12-06, обход.
- Компонент: Windows 11 Pro 10.0.26300, Claude desktop (MSIX, `WindowsApps\Claude_…`), Ollama 0.40.21, Планировщик заданий.
- Наблюдение 1: задача «Botty Ollama» с файлами в `%LOCALAPPDATA%\botty-ollama` завершалась с 0x8007010B («неверное имя каталога»), без рабочего каталога — с кодом 2 (pythonw не нашел скрипт). Файлы при этом видны из сессии агента.
- Первопричина 1: подтверждена. Процессы, запущенные из MSIX-приложения Claude desktop, пишут в AppData через виртуализацию: файлы оказались в `%LOCALAPPDATA%\Packages\Claude_<id>\LocalCache\Local\botty-ollama`, а Планировщик видит настоящий AppData. Туда же попали логи и база трей-приложения Ollama (`…\LocalCache\Local\Ollama`). `%LOCALAPPDATA%\Programs\Ollama` (установщик) и диски вне AppData не затронуты.
- Решение 1: файлы задачи — в `%USERPROFILE%\botty-ollama` (вне AppData); виртуальную копию удалить. Предотвращение: из сессий Claude desktop не класть в AppData то, что должны видеть другие процессы (Планировщик, службы); проверять путь в `…\Packages\Claude_<id>\LocalCache`.
- Наблюдение 2: трей-приложение `ollama app.exe`, запущенное повторно (после остановки процессов), дважды писало «ollama server not ready after retries», `server.log` пустой; `ollama serve`, запущенный напрямую, работает. Первопричина — гипотеза (связано с виртуализацией его каталога или со способом запуска из сессии агента), не проверялась.
- Обход 2: сервер запускает задача «Botty Ollama» (`pythonw start_ollama.pyw` → `ollama serve`), ярлык трея убран из автозагрузки (`pc/ollama/install-ollama-task.ps1`, откат — `uninstall-ollama-task.ps1`). Ограничение: без трея Ollama не обновляется сама.
- Наблюдение 3: `conhost.exe --headless powershell …` из Планировщика сразу завершался с кодом 0, скрипт не выполнялся — поэтому используется `pythonw`.
- Проверка 2026-12-06: задача в состоянии Running, `/api/version` → 0.40.21, слушает 11434; доступ с berry и N02.
- Связи: S05, ADR-017, TS-005.

## TS-009 — S12: CRLF в файлах для Linux и json_attributes у rest binary_sensor
- Дата / статус: 2026-12-07, решена.
- Компонент: клон репозитория на Windows (`core.autocrlf=true`), nftables на N02 (Debian 13), HA 2026.12.0 (платформа `rest`).
- Наблюдение 1: `install-status-linux.sh` на N02 упал на `nft -c -f /etc/botty-status/fw.nft`: «syntax error, unexpected CRLF line terminators». В `.gitattributes` LF был закреплен только для `bridge/linux/**`, `*.sh`, `*.service`; `fw.nft.template`, `*.timer` и YAML HA пришли из Windows-клона с CRLF.
- Решение 1: `.gitattributes` дополнен (`monitoring/linux/**`, `monitoring/botty_status.py`, `ha/**` → eol=lf). На узле перед установкой: `find . -type f -exec sed -i 's/\r$//' {} +`. Повторный запуск установщика токен не меняет.
- Наблюдение 2: `check_config` HA: «'json_attributes_path' is an invalid option for 'rest' … binary_sensor». В HA 2026.12 у `binary_sensor` платформы `rest` нет `json_attributes` (есть только у `sensor`).
- Решение 2: генератор `ha/monitoring/make_host_package.py` создает для каждой проверки сенсор `sensor.botty_<узел>_check_<имя>_detail` (строка `detail`, до 250 символов), у `binary_sensor` — только `ok`. Дашборд: «Модель в памяти» берется из `sensor.botty_pc_check_ollama_model_detail`. Генератор пишет UTF-8 и LF и в консоли Windows.
- Предотвращение: `check_config` выводит секреты подставленными — фильтровать вывод (`grep -v -i bearer`) или смотреть только последние строки.
- Проверка 2026-12-07: `check_config` без ошибок, HA перезапущен, сущности созданы.
- Связи: S12, ADR-018.

## TS-010 — HA 2026.12: блок `http:` в YAML игнорируется, через `tailscale serve` ответ 400
- Дата / статус: 2026-12-07, **решена** (владелец включил reverse proxy в UI).
- Компонент: HA Container 2026.12.0 на berry, Tailscale 1.106.4 (`tailscale serve` → http://127.0.0.1:8123).
- Симптом: https-адрес ts.net отвечает 400; в логе HA: «A request from a reverse proxy was received from 127.0.0.1, but your HTTP integration is not set-up for reverse proxies». При этом `check_config` показывает `use_x_forwarded_for: True` из `configuration.yaml`.
- Первопричина: подтверждена по коду `homeassistant/components/http/config.py` установленной версии. С 2026.12 настройки HTTP хранятся в `.storage/http` (пара stable/pending); YAML импортируется один раз, флаг `yaml_migration_done` уже стоял (HA ставил его при первом запуске без `http:`), поэтому YAML больше не читается (с repair-предупреждением `yaml_still_present_after_migration`). Изменение — через UI (Настройки → Система → Сеть) или websocket `http/config/configure`; новая конфигурация пробная и откатывается через 5 минут, если не подтвердить (`http/config/promote`).
- Решение: блок `http:` убран из `configuration.yaml` и `ha/monitoring/configuration.s12.yaml`; владелец включает в UI X-Forwarded-For и доверенные прокси `127.0.0.1`, `::1`, затем подтверждает конфигурацию. `.storage/http` вручную не правится.
- Проверка: `curl --resolve <имя>:443:<адрес tailnet> https://<имя>/manifest.json` с berry → 200. Факт 2026-12-07: в `.storage/http` stable — `use_x_forwarded_for: true`, `trusted_proxies` 127.0.0.1/32, ::1/128, pending нет (конфигурация подтверждена); с berry `https://berry.<tailnet>.ts.net` → `/manifest.json`, `/`, `/botty-status/devices` — 200; в логе HA ошибок «not set-up for reverse proxies» после перезапуска нет; Funnel — tailnet only.
- Поисковые ключи: «not set-up for reverse proxies», yaml_migration_done, trusted_proxies ignored.
- Связи: S12 §4, B01, V11.

## TS-011 — HA 2026.12: установщик HACS отказывается ставить HACS
- Дата / статус: 2026-12-09, **обход** (HACS не ставим; Tuya Local установлен вручную из релиза GitHub).
- Компонент: HA Container 2026.12.0 на berry, официальный установщик `get.hacs.xyz` (запуск `docker exec homeassistant bash -c "wget -O - https://get.hacs.xyz | bash -"`).
- Симптом: скрипт находит `/config`, затем `ERROR: HACS does not work on Home Assistant 2026.11 and newer (found 2026.12.0), as it has been replaced by the native Marketplace integration`. Ничего не записывается, `custom_components/hacs` не создается.
- Диагностика: в образе есть встроенная интеграция `marketplace` (`homeassistant/components/marketplace/manifest.json`: `integration_type: system`, `config_flow: true`, `single_config_entry`, зависимость `aiogithubapi`). Первопричина подтверждена: HACS заменен встроенным Marketplace начиная с 2026.11 (по сообщению установщика и наличию компонента в образе; документацию Marketplace не читали).
- Рабочее решение: HACS не ставить и не обходить проверку установщика. Кастомные интеграции — либо через Marketplace (добавляет владелец в UI: Настройки → Устройства и службы → Добавить → Marketplace), либо вручную: исходники последнего релиза → `config/custom_components/<домен>`, владелец root:root, перезапуск контейнера HA. Откат — удалить каталог и перезапустить.
- Проверка 2026-12-09: Tuya Local 2026.11.2 (минимум HA 2026.11.0 по `hacs.json`) скопирован вручную; после перезапуска HA 200 за ~10 с, в логе только штатное предупреждение «custom integration tuya_local which has not been tested», ошибок нет.
- Наблюдение 2026-12-09 (Tuya Local): вариант «SmartLife cloud-assisted device setup» после входа ответил «Unable to find any unregistered devices for the account» (по коду `config_flow.py` — нет устройств с локальным ключом), хотя розетки в своем доме Smart Life. Повтор через «…with fresh login» с новым User Code — список пришел (3 розетки + Zigbee-кнопка M4 OFFLINE). Причину первой неудачи не выясняли (гипотеза: устаревшая сессия входа).
- Поисковые ключи: «Unable to find any unregistered devices», get.hacs.xyz, «replaced by the native Marketplace integration», HACS 2026.11.
- Источники: вывод установщика get.hacs.xyz (2026-12-09), https://www.home-assistant.io/integrations/marketplace (ссылка из вывода, не открывалась), https://github.com/make-all/tuya-local/releases (релиз 2026.11.2 от 2026-11-30).
- Связи: S03, inventory V12.

## TS-012 — Samba на berry: allowlist не пускает новых клиентов
- Дата / статус: 2026-12-19, известное ограничение (следствие временной защиты [SEC-01](docs/security.md#sec-01--samba-на-n01-временный-allowlist-вместо-патча)).
- Компонент: Samba 4.17.12 на berry, `hosts allow` / `hosts deny = ALL` в `[global]` `smb.conf`.
- Симптом: клиент, которого нет в списке, не подключается к общим папкам berry (`NT_STATUS_ACCESS_DENIED`, `Connection reset` или «нет доступа к сетевому ресурсу» в Windows), хотя раньше работал гостевой доступ. Первый случай — сборщик афиши S18 на N02 (AI-pie) не мог писать в общую папку.
- Поисковые ключи: smb hosts allow denied, Samba allowlist, AI-pie share access denied, smbclient NT_STATUS.
- Диагностика: на berry `testparm -s --parameter-name='hosts allow'` и `journalctl -u smbd` / `/var/log/samba/` — отказ по адресу клиента.
- Решение: только с согласия владельца — добавить адрес клиента в `hosts allow`, `testparm`, `sudo smbcontrol smbd reload-config`, проверить доступ с клиента. 2026-12-19 владелец решил добавить N02; изменение делает задача S18. Без DHCP-резервации адрес клиента может смениться — тогда снова отказ.
- Не делать: не снимать allowlist без решения владельца. Samba обновлена 2026-12-30 (deb12u5), но allowlist оставлен как дополнительная защита, поэтому ограничение действует.
- Связи: SEC-01, S18, inventory V13.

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

## TS-013 — HA: критическая уязвимость orjson, обновление до 2026.12.2
- Дата / статус: 2026-12-11, **решена** (berry обновлен до 2026.12.2).
- Компонент: HA Container 2026.12.0 на berry (уязвимы 2026.12.1 и старше).
- Источник: [блог HA, 2026-12-11](https://www.home-assistant.io/blog/2026/12/11/critical-security-update-in-home-assistant-2026-12-2/), [релизы core](https://github.com/home-assistant/core/releases) (прочитано 2026-12-11). Trail of Bits 2026-12-10 раскрыл критические уязвимости в библиотеке JSON orjson: выполнение кода при сериализации недоверенных данных и подмена разбора недоверенного JSON. CVE в блоге HA не указан. Признаков эксплуатации в HA нет. В 2026.12.2 orjson заменен форком meteorjson (#197772); Nabu Casa отключает удаленный доступ Link для 2026.12.1 и старше (у нас не используется, доступ через Tailscale).
- Действия: образ `2026.12.2` скачан заранее (простоя нет); HA остановлен (`docker compose stop`), полная копия `config` (с БД) — `~/botty-backups/20261211-2122-ha-2026.12.2/config.tgz` (25 МБ) + старый `docker-compose.yml` и ID образа 2026.12.0 (`image-before.txt`); тег в `docker-compose.yml` → 2026.12.2, `docker compose up -d homeassistant`. Остальные контейнеры не тронуты. Простой ~1 мин.
- Проверка 2026-12-11: `__version__` 2026.12.2; `import orjson` указывает на `meteorjson/__init__.py` 3.13.0; `/manifest.json` 200 сразу после старта, `/`, `/lovelace`, `/botty-status` — 200; все записи интеграций на месте (ZHA, SMLIGHT, 3× Tuya Local, Ollama, llama.cpp, mobile_app и др.); TCP-соединения HA к координатору SLZB-06MG24 (6638) и к трем Wi-Fi-розеткам (6668) установлены, `zigbee.db` пишется. Новых ошибок нет: в логе только таймауты `rest`/`llama_cpp` к ПК — на ПК не запущены «Botty Status» и мост (стек выключен), к обновлению не относится; предупреждение recorder о нечистом завершении БД после остановки — штатное.
- Проверка на компрометацию 2026-12-11 (после обновления): пользователи HA — только владелец и системный; 7 токенов, все последние входы из LAN; неудачных входов в журналах с 2026-12-09 нет (кроме тестового `curl` агента), `ip_bans.yaml` нет; файлы конфигурации за 7 дней изменены только в работах S06/S12/S03/S15; свой код — только `tuya_local` и quirk S60; в контейнере только HA и go2rtc; HA снаружи — только LAN и tailnet, Funnel выкл.; SSH на berry: 0 неудачных попыток за 7 дней, один ключ. Проброс портов на роутере: владелец не настраивал (со слов владельца, интерфейс роутера агенту недоступен); UPnP IGD роутер не объявляет (SSDP-поиск с berry видит только DLNA Plex), значит программы не могут открыть порты сами. Попутно: на berry в LAN открыты xrdp 3389, VNC 5900, Samba. Инструкция владельцу — документ «Ручное обновление Home Assistant на berry».
- Откат: в `~/homeassistant/docker-compose.yml` вернуть тег 2026.12.0 (образ остался локально), `docker compose up -d`; при порче конфигурации — остановить HA и распаковать `config.tgz` (файлы root, через `docker run --entrypoint tar`). Откат на уязвимую версию — только временно.
- Предотвращение: watchtower для HA выключен (тег закреплен) — обновления безопасности ставить вручную; следить за блогом HA. Старый образ 2026.12.0 (~0,7 ГБ) удалить после нескольких дней работы.
- Поисковые ключи: orjson, meteorjson, 2026.12.2, critical security update, Home Assistant Link disabled.
- Обновление 2026-12-30 (по решению владельца): 2026.12.2 → **2026.12.4** (выпуски 2026.12.3 и 2026.12.4 — только исправления ошибок, в т. ч. ZHA, SMLIGHT, бэкапы). Тот же порядок: образ скачан заранее, бэкап при остановленном HA `~/botty-backups/20261230-1319-ha-2026.12.4` (54 МБ, 4398 файлов), тег, `up -d`. Проверка: `__version__` 2026.12.4, orjson → meteorjson, 200 на `/`, `/lovelace`, `/botty-status`, соединение с координатором Zigbee и `zigbee.db` пишется, setup failures нет. В логе только известное: Tuya-розетка #3 недоступна (с 2026-12-21, ошибка 901) и таймаут llama_cpp к ПК. Остальные контейнеры не трогались. Образ 2026.12.0 удалить можно, 2026.12.2 оставлен для отката.
- Связи: S02, inventory V03, [security.md SEC-06](docs/security.md#sec-06--home-assistant-на-berry-orjson-20261202).

## TS-002 — Hailo-10H на Pi 5 (N02) недоступен после простоя
- Дата / статус: 2026-12-05, **решена** (S04). Применено с согласия владельца.
- Первопричина (S04): подтверждена. Сон наступает не после 40 мин простоя: драйвер hailo1x_pci при включенном режиме питания (`no_power_mode=N` по умолчанию) переводит плату в D3, пока ее никто не открыл, а на Pi 5 вернуть ее в D0 не может. До сбоя в S01 устройство ни разу не открывалось; первое же открытие (проверка S01 через ~41 мин после загрузки) получило `Failed waking up board -5`. runtime PM ядра тут ни при чем (`power/control` = on), политика ASPM — powersave. Описание параметра в `modinfo hailo1x_pci`: `no_power_mode: Disables automatic D0->D3 PCIe transactions`.
- Рабочее решение: файл `/etc/modprobe.d/hailo1x.conf` со строкой `options hailo1x_pci no_power_mode=Y`, затем перезагрузка (устройство в D3cold до перезагрузки не возвращается). Откат: удалить файл и перезагрузить.
- Проверка 2026-12-05: после перезагрузки `/sys/module/hailo1x_pci/parameters/no_power_mode` = Y, dmesg: `PCIe driver was compiled with power modes disabled`, `power_state` = D0, `hailortcli fw-control identify` → HAILO10H, FW 5.1.1. Повторная проверка через 1 ч 04 мин после загрузки (2026-12-05): `power_state` = D0, в dmesg нет `Unable`/`Failed`, identify → HAILO10H, `/api/chat` отвечает. Сбой в S01 был на 41-й минуте — теперь не повторяется.
- Обновления (2026-12-05): пакеты Hailo 5.1.1 — последние в apt Raspberry Pi; EEPROM актуален. Доступно ядро 6.18.65 (установлено 6.18.34): модуль Hailo собирается под ядро, обновлять отдельным шагом с проверкой Hailo после.
- Компонент: N02, Raspberry Pi 5 Rev 1.1, Debian 13, ядро 6.18.34+rpt-rpi-2712; AI HAT+ 2 (Hailo-10H); h10-hailort и h10-hailort-pcie-driver 5.1.1, модуль hailo1x_pci.
- Симптом: `hailortcli fw-control identify` → `Failed to open device file /dev/hailo0 with error 5`, `HAILO_DRIVER_OPERATION_FAILED(36)`.
- Поисковые ключи: hailo1x "Unable to change power state from D3hot to D0", "Failed waking up board -5", Hailo-10H runtime PM.
- Наблюдения: lspci видит Hailo-10H; /dev/hailo0 существует (crw-rw-rw-). dmesg: на 7 с прошивка загружена, плата добавлена; на ~2490 с (≈41 мин) `Unable to change power state from D3hot to D0, device inaccessible` / `Failed waking up board -5`, затем то же из D3cold. Питание в норме (throttled=0x0), 34 °C.
- (S01) Первопричина: гипотеза — PCIe runtime power management: устройство уходит в D3 и не просыпается. Не подтверждено.
- Возможные направления (не проверены, не применять без согласования): параметр модуля `hailo_pci` `no_power_mode` упоминается в обсуждении другой проблемы; проверить, есть ли аналог у hailo1x_pci 5.1.1. Перезагрузка, вероятно, временно вернет устройство (dmesg до сбоя).
- Источники (2026-12-05): [Hailo community: deadlock hailo_pci, no_power_mode](https://community.hailo.ai/t/bug-deadlock-in-hailo-pci-driver-on-raspberry-pi-5-kernel-6-12-x/15259); [Hailo-10H деградация, ASPM/D3hot](https://community.hailo.ai/t/hailo-10h-throughput-degrades-irreversibly-within-minutes-of-continuous-use-125-41-fps-only-host-reboot-recovers/19218); [Hailo-10H таймауты на AI HAT+ 2](https://community.hailo.ai/t/hailo-10h-on-raspberry-pi-ai-hat-2-times-out-during-inference-including-direct-hailortcli-run2/18868).
- Связи: S01, S04, N02, V04.

## TS-003 — watchtower на berry в цикле перезапуска
- Дата / статус: 2026-12-05, открыта. Ничего не менялось.
- Компонент: berry, контейнер watchtower (containrrr/watchtower:latest) в стеке telegrambotonsteroids; Docker 29.5.3.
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

## TS-004 — hailo-ollama отвечает 500 на запросы с `tools`
- Дата / статус: 2026-12-05, открыта; обход — не отправлять `tools`.
- Компонент: N02, hailo-ollama 0.5.1 (oatpp 1.4.0), пакет hailo-gen-ai-model-zoo 5.1.1; клиент — интеграция Ollama в HA 2026.12.0 (python-пакет ollama 0.6.2).
- Симптом: `POST /api/chat` → HTTP 500, `[oatpp::data::mapping::TreeToObjectMapper::mapString()]: Node is NOT a STRING`.
- Поисковые ключи: hailo-ollama tools 500, Node is NOT a STRING, Home Assistant Ollama hailo.
- Диагностика (curl на N02 и клиент ollama из контейнера HA): ломает любое поле `tools`, даже `[]`; `keep_alive` строкой (`"300s"`) → 500 `Value is NOT a Primitive type`; `keep_alive` числом (-1, -1.0), `options.num_ctx`, `think`, `stream` — работают. Клиент ollama 0.6.2 всегда добавляет `"tools":[]`, поэтому встроенная интеграция Ollama в HA с hailo-ollama не работает. Есть также `/v1/chat/completions` (OpenAI-совместимый); `/v1/models` → 404.
- Первопричина: подтверждена — hailo-ollama не поддерживает tools (запрос открыт у Hailo: [обсуждение](https://community.hailo.ai/t/hailo-ollama-tools-support/18624)).
- Решение: в архитектуре Hailo не подключается к HA через интеграцию Ollama (ADR-014); диспетчер вызывает `/api/chat` без `tools` и с числовым `keep_alive`. Прокси, вырезающий `tools`, был предложен и отклонен владельцем.
- Наблюдение по качеству (не ошибка): по-русски модели слабые — qwen2.5-instruct:1.5b: «Какая столица Франции?» → «Лондона», «Сколько минут в трех часах?» → «120»; llama3.2:3b: «Парис», «180 Minuten». Классификация DEVICE/SIMPLE/COMPLEX с английской инструкцией на qwen 1.5B — в целом верная за 1–2 с, но ответ нужно обрезать до первого слова.
- Связи: S04, ADR-014, N02, V04.
- Замер классификации (2026-12-05, 40 русских запросов: 15 устройств, 10 простых, 15 сложных; qwen2.5-instruct:1.5b): инструкция с описанием меток — 24/40; инструкция с примерами — 20/40 (модель отвечает на запрос, а не меткой: «Выключи розетку» → «Я не ро…»). `num_predict: 4` ускоряет до ~1 с. С `temperature: 0` один запрос завис больше 120 с. hailo-ollama пишет полный текст промпта в journald — учитывать для приватности.

## TS-014 — Windows сам блокирует pythonw.exe, и агент недоступен с berry
Симптом: после установки botty-status на Windows /status открывается локально, но berry получает тайм-аут, хотя правило «Botty Status (LAN, ... only)» на месте.
Причина: агент запустили раньше, чем добавили разрешающее правило. Windows при первом сетевом доступе pythonw.exe сам создал для него два запрещающих правила (TCP и UDP) для приватного/публичного профиля; они сильнее разрешающего.
Решение: удалить эти два авто-запрета для pythonw.exe (Get-NetFirewallRule | где DisplayName похоже на pythonw/Python, Action Block). Порядок на будущее: сначала firewall-status.ps1 (разрешение), потом install-status.ps1 (запуск). Порт 8300 остаётся открыт только для berry.

## TS-015 — «Учёт не работал» в ленте, хотя ПК был просто выключен
- Дата / статус: 2027-01-01, открыта; причина установлена, исправления нет.
- Компонент: N04, `monitoring/botty_activity.py` (botty-status 1.2), Windows 11 с быстрым запуском.
- Симптом: в ленте отрезок `stopped` («Учёт не работал») вместо «Сон или выключен».
- Поисковые ключи: Учёт не работал, stopped, быстрый запуск, Fast Startup, GetTickCount64, Kernel-Boot 27.
- Диагностика: в журнале System выключение (User32 1074), затем Kernel-Boot 27 «boot type 0x1»; `LastBootUpTime` не изменился. Агент запущен задачей сразу после входа.
- Первопричина: `_mark_restart` сравнивает время загрузки по `GetTickCount64` с концом последнего отрезка. При быстром запуске ядро гибернируется, счётчик не сбрасывается, и выключение неотличимо от остановки агента.
- Обход: сверять такие отрезки с журналом System; сама по себе запись не доказывает, что агент останавливали.
- Предложение (не проверено): отличать выключение по событиям System (1074, Kernel-Power 42, Kernel-Boot 27) или по времени входа пользователя.
- Связи: S21, ADR-023.
