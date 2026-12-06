# Инвентаризация Botty Home
Фактический состав. Заполняется на S01 проверенными значениями; неизвестное помечается «?». Адреса — псевдонимами. Перенесено из Inventory.xlsx v0.1 (2026-12-05).

## Узлы
| ID | Узел | Известно (со слов, не проверено) | Проверить | Статус |
|---|---|---|---|---|
| N01 | «Старый» Pi (PI-OLD) | Проверено 2026-12-05: **Raspberry Pi 5 Model B Rev 1.0**, RAM 8 ГБ (доступно 6.2 ГБ); Debian 12 bookworm, ядро 6.12.87, **arm64 / 64 бит**; носитель **NVMe SSD Samsung 256 ГБ**, занято 199 ГБ, свободно 23 ГБ (90%) → после установки HA 20 ГБ (92%, 2026-12-05), из них 188 ГБ — медиатека Plex/qBittorrent в /var/lib/plexmediaserver; Docker: образы 3.4 ГБ, build cache 1.1 ГБ (0.9 ГБ можно освободить); 56 °C, throttled=0x0; аптайм 51 день, load 0.15; Docker 29.5.3, Compose v5.1.4; Ethernet и Wi-Fi подключены одновременно в одной подсети (два адреса) | Почему два интерфейса; освободить место до S02 | Проверено |
| N02 | Pi 5 с AI HAT+ 2 (PI-AI) | Проверено 2026-12-05: Raspberry Pi 5 Model B Rev 1.1, RAM 8 ГБ; **Debian 13 trixie**, ядро 6.18.34, arm64 / 64 бит; **microSD 117 ГБ**, свободно 95 ГБ; 34 °C, throttled=0x0; аптайм 41 мин (недавно перезагружен); **Docker не установлен**; только Wi-Fi (eth0 без кабеля); слушает только 22 и 111; Hailo-10H виден в lspci, HailoRT 5.1.1, но устройство недоступно — [TS-002](../TROUBLESHOOTING.md#ts-002); ПК пингуется. **S04 (2026-12-05):** `no_power_mode=Y` для hailo1x_pci (/etc/modprobe.d/hailo1x.conf), Hailo-10H работает (D0, FW 5.1.1); слушает также 8000 (hailo-ollama). В очереди apt 418 обновлений, включая ядро 6.18.65 — не применялись | Обновление ядра — отдельным шагом с проверкой Hailo | Проверено |
| N03 | Windows ПК | Проверено 2026-12-05: Windows 11 Pro 10.0.26300 x64; i7-12700KF (12 ядер / 20 потоков); RAM 32 ГБ; RTX 5070 Ti 16 ГБ VRAM, драйвер 621.24; диски C: 127 ГБ свободно, D: 45 ГБ свободно; Ethernet 1 Гбит/с (Realtek 2.5GbE), адрес по DHCP (псевдоним PC); сон S3, гибернация, быстрый запуск; WoL Magic Packet в драйвере включен, BIOS — ? | BIOS WoL, DHCP-резервация, версия ComfyUI | Частично проверено |
| N04 | Аудио | Покупки отложены | Микрофон, динамики (S10) | План |

## Модели
| ID | Узел | Модель | Backend | Проверить | Статус |
|---|---|---|---|---|---|
| M01 | Pi 5 | deepseek_r1_distill_qwen:1.5b | hailo-ollama | Русский | Установлена (в /usr/share/hailo-ollama, пакет hailo-gen-ai-model-zoo), не тестировалась; tools не поддерживаются ([TS-004](../TROUBLESHOOTING.md#ts-004)) |
| M02 | Pi 5 | llama3.2:3b | hailo-ollama | — | Проверено 2026-12-05: отвечает, первая загрузка ~50 с, далее 5–14 с; русский плохой (смешивает языки) |
| M03 | Pi 5 | qwen2.5-coder:1.5b | hailo-ollama | — | Установлена, не тестировалась |
| M04 | Pi 5 | qwen2.5-instruct:1.5b | hailo-ollama | Точность классификации на наборе запросов | Проверено 2026-12-05: 1–2 с на короткий ответ (первый запрос ~12 с); русские ответы неверные; как классификатор — пригодна. Кандидат для диспетчера |
| M05 | Pi 5 | qwen2:1.5b | hailo-ollama | — | Установлена, не тестировалась |
| M06 | ПК | `lms ls` 2026-12-05 (9 моделей, 83 ГБ): google/gemma-4-12b (7.6 ГБ); gemma-4-26b-a4b-it-ultra-uncensored-heretic (13.3 ГБ); microsoft/phi-4-reasoning-plus 15B (9.1 ГБ, есть дубль phi-4-reasoning-plus); qwen/qwen3.5-9b (6.6 ГБ, есть дубль qwen3.5-9b); qwen/qwen3.6-27b (17.5 ГБ — больше 16 ГБ VRAM); qwen3.8-27b-uncensored (13.5 ГБ); эмбеддинг text-embedding-nomic-embed-text-v1.5 | LM Studio | Квантизация, контекст, tools, русский; JIT/TTL | Частично проверено |
| M07 | ПК | модели изображений — ? | ComfyUI | Checkpoint, workflow, VRAM | Не проверено |

## Сервисы
| ID | Сервис | Узел | Известно | Проверить |
|---|---|---|---|---|
| V01 | Telegram-бот (TelegramBotOnSteroids) | **N01** | Проверено 2026-12-05: compose-проект telegrambotonsteroids (~/TelegramBotOnSteroids), restart unless-stopped. Контейнеры: telegram-bot (Up 6 дней), vpn/gluetun (healthy, публикует 8080 — qBittorrent WebUI), qbittorrent, prowlarr (9696), jackett (9117), flaresolverr (8191), **watchtower — цикл перезапуска** ([TS-003](../TROUBLESHOOTING.md#ts-003)); также остановленный контейнер eloquent_clarke | Нужен ли watchtower |
| V02 | Plex | **N01** | Проверено 2026-12-05: нативный пакет plexmediaserver 1.43.2.10687 (systemd), порт 32400 | Нагрузка при транскодировании |
| V03 | Home Assistant | **N01** | Установлен 2026-12-05 (S02): HA Container **2026.12.0** (тег закреплен), compose-проект homeassistant в ~/homeassistant, конфиг в ./config, host network, privileged, restart unless-stopped, метка watchtower.enable=false; порт 8123, ответ 302 → onboarding из LAN; RestartCount 0, ошибок в логах нет; ~5% CPU в простое. Порядок установки и отката — [S02](stages/S02.md) | Onboarding пройден владельцем (2026-12-05); место ≥40 ГБ |
| V04 | hailo-ollama | N02 | Запущен 2026-12-05 (S04): /usr/bin/hailo-ollama 0.5.1 из пакета hailo-gen-ai-model-zoo 5.1.1, systemd-сервис hailo-ollama.service (не root, WorkingDirectory /var/lib/hailo-ollama, автозапуск), порт 8000 на всех интерфейсах, доступен из LAN; конфиг /etc/xdg/hailo-ollama/hailo-ollama.json. API Ollama без tools ([TS-004](../TROUBLESHOOTING.md#ts-004)) | Ограничить доступ к 8000 только N02/N01 при появлении диспетчера |
| V07 | Диспетчер Hailo (botty-dispatcher) | N02 | Установлен 2026-12-05 (S04): /opt/botty-dispatcher/botty_dispatcher.py (код — `dispatcher/` в репозитории), systemd botty-dispatcher.service (не root, ProtectSystem=strict), порт 8100, токен в /etc/botty-dispatcher.env (600, вне git). Маршруты template / ha / pc / cloud проверены; HA_TOKEN вписан владельцем 2026-12-05, маршрут в HA проверен; 2026-12-06 подключен мост подписок (V08), «спроси Claude» отвечает за ~40 с | Маршрут в HA с токеном; ограничить доступ к 8000 |
| V05 | LM Studio | ПК | CLI `lms` установлен (commit 138dcff); сервер выключен (`lms status` → OFF, порт 1234 не слушается, 2026-12-05) | Версия приложения, порт при включении, JIT/TTL |
| V06 | ComfyUI | ПК | Comfy Desktop (папки D:\Comfy, D:\Comfy-Desktop); не запущен, порт 8188 не слушается (2026-12-05) | Версия, checkpoint, workflow |
| V08 | Мост подписок (botty-bridge) | N02 (с 2026-12-06; до этого ПК) | Перенесен 2026-12-06 (ADR-016, [S06 §6](stages/S06.md#6-мост-на-n02-adr-016)): пользователь `botty`, `/opt/botty-bridge`, настройки и токен Claude в `/etc/botty-bridge/` (root:botty 0640, вне git), systemd `botty-bridge.service` + `botty-bridge-fw.service` (nftables: TCP 8200 только N01 и lo), порт 8200, лог в journald. Проверено с N01: claude/chatgpt отвечают, 401 без токена, с ПК закрыто; диспетчер — по 127.0.0.1; фразы HA — через N02. Агенты llama.cpp в HA — на N02 (владелец, проверено). На ПК задача «Botty Bridge» удалена 2026-12-06 | Удалить правило брандмауэра ПК и старую запись llama.cpp (ПК) в HA — владелец |

## Подписки (без платных API, ADR-010)
| ID | Провайдер | Подписка | Официальный клиент/CLI | Условия для личной автоматизации (ссылка, дата) | Статус |
|---|---|---|---|---|---|
| C01 | Anthropic | Claude Pro ($20) | Claude Code, `claude -p` (winget, в PATH) | Разрешено для немодифицированного CLI, только владельцу; лимиты 5 ч + неделя, общие с claude.ai ([подробно](subscriptions.md#claude-pro--claude-code), 2026-12-05) | ПК: Claude Code 2.1.334 (2026-12-05). N02 с 2026-12-06: Claude Code 2.1.337 под `botty`, вход — токен `claude setup-token` (владелец), отвечает через мост (V08); `*_API_KEY` не заданы |
| C02 | OpenAI | ChatGPT Plus ($20) | Codex CLI, `codex exec` (npm, в PATH) | Разрешено, `codex exec` входит в Plus; лимиты 5 ч по моделям + возможен недельный ([подробно](subscriptions.md#chatgpt-plus--codex-cli), 2026-12-05) | ПК: Codex CLI 0.174.0 (2026-12-05). N02 с 2026-12-06: Codex CLI 0.174.0 (standalone) под `botty`, вход `codex login --device-auth` (владелец), отвечает через мост (V08); `*_API_KEY` не заданы |
| C03 | Google | Google AI Pro ($20) | **Antigravity CLI**, `agy -p` (Gemini CLI для AI Pro отключен 2026-06-18) | Условно: headless разрешен, но не как «inference backend» → только разовые задачи ([подробно](subscriptions.md#google-ai-pro--antigravity-cli), 2026-12-05) | Проверено агентом 2026-12-05: Antigravity CLI 1.5.25, вход в подписку есть, `agy -p` отвечает через мост (S06, V08); `*_API_KEY` не заданы |

## Zigbee
| ID | Устройство | Кол-во | Известно | Проверить |
|---|---|---|---|---|
| Z01 | Шлюз Tuya SmartLife Gateway Hub ZigBee 3.0 + BT + Wi-Fi | 1 | Приложение Smart Life, только облако, локального API нет | Заменяется своим координатором ([S03](stages/S03.md)) |
| Z02 | Кнопки | ? | Управляют розетками | Модели, прямые привязки |
| Z04 | Датчики SONOFF SNZB-02D (план) | ? | Владелец планирует купить (2026-12-06) | Количество, места установки |
| Z03 | Розетки Tuya Zigbee | несколько | Уже есть; от сети — роутеры Zigbee | Точные модели (вероятно TS011F), нагрузка |

## Журнал диагностики S01
- 2026-12-05, ПК: команды из S01 §4 выполнены из Claude Code на ПК, только чтение. Слушающих портов LM Studio/ComfyUI/Ollama нет; не найдены в PATH: node, ollama, claude, codex, gemini; python — только заглушка WindowsApps. Замечание: `lms ls` при вызове кратко запускает фоновый сервис LM Studio («Starting local model service...»); после команды процессов LM Studio нет, сервер не включался.
- 2026-12-05, оба Pi: SSH сначала заблокирован ([TS-001](../TROUBLESHOOTING.md#ts-001)); после ssh-agent + ssh-add доступ есть. Команды S01 §1–3 выполнены по SSH, только чтение (без sudo, кроме `sudo -n dmesg`). Ничего не устанавливалось и не перезапускалось.
- Слушающие порты N01 (LAN): 22, 139/445 (Samba), 1788, 3389 (xrdp), 5900 (wayvnc), 8080, 9117, 9696, 32400, 32469 (Plex DLNA). 8123 свободен. Прочие сервисы: cups, bluetooth, ModemManager, smbd/nmbd.
- Сеть: ПК — Ethernet; N01 — Ethernet + Wi-Fi одновременно; N02 — только Wi-Fi. DHCP-резервации — ?. Пинг N02 → ПК успешен.
