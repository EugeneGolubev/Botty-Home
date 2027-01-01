# История изменений

## S21 — установка на N04 и HA — 2027-01-01
- HA на berry: датчики ПК 2 на «Состоянии», скрытая страница журнала (нет в меню, visible только владельцу, адрес со случайной строкой — не в git), скрытый переход со строки «Обновлено». В dashboard «Состояние» добавлен tap_action navigate (адрес подставляется при установке). Бэкап на berry. Доступ берётся с обоих адресов berry.
- N04 по SSH с N03: `botty-status` 1.2 с учётом окон, задача «Botty Status» (без прав администратора), брандмауэр 8300 только с berry. Проверено локально (health/status/activity, учёт окон); HA ещё не настроен. Железо: i5-10500, 48 ГБ, RTX 2060 SUPER, диски C/E. hosts/pc2.json обновлён (диски c,e, gpu). Адреса, имена учёток и токен в репозиторий не кладём.

## S21 (второй ПК и экранное время, код) — 2026-12-31
- `monitoring/`: `botty-status` 1.2 с модулем `botty_activity.py` и `GET /activity`, пример конфига N04, `enable-ssh.ps1`; `install-status.ps1` — параметр `-Template`, работа по SSH и на локализованной Windows (SID вместо имени SYSTEM).
- `ha/pc_activity/`: сборщик, правила, пакет, страница «Экранное время», 9 тестов; `ha/monitoring/`: пакет и секция ПК 2. Документы: S21, ADR-023, roadmap, PROGRESS. На устройствах ничего не менялось.

## Переименование N01 → berry — 2026-12-30
- Документы и комментарии в коде: «старый» Pi называется по имени хоста `berry` (решение владельца 2026-12-12). Имя правила брандмауэра ПК «Botty Status (LAN, N01 only)» не менялось — это реальное имя правила. archive/ не менялся.

## HA 2026.12.4 — 2026-12-30
- berry: HA Container 2026.12.2 → 2026.12.4 (исправления ошибок), бэкап `~/botty-backups/20261230-1319-ha-2026.12.4`. Документы: TS-013, SEC-06, inventory V03, PROGRESS.

## Обновление безопасности HA — 2026-12-11
- berry: HA Container 2026.12.0 → 2026.12.2 (orjson заменен meteorjson). Бэкап `~/botty-backups/20261211-2122-ha-2026.12.2`. Документы: TS-013, security.md SEC-06, inventory V03, PROGRESS.

## Системные пакеты на berry — 2026-12-30
- berry: обновлено 249 пакетов, добавлено 7 (ядро 6.12.119), узел перезагружен. `rpi-eeprom` отложен apt. Бэкап `~/botty-backups/20261230-1251-apt-full-upgrade`.
- berry: из `/etc/fstab` по решению владельца убрана запись давно отключенного внешнего диска S (2025 г.); из-за нее система при запуске 90 с ждала диск. Бэкап `~/botty-backups/fstab.20261230-1304-pre-disk-s`. Перезагрузка с новым fstab еще не проверялась (`findmnt --verify` без ошибок).
- Документы: security.md (SEC-05), PROGRESS.

## Samba на berry (B06) — 2026-12-30
- berry: 12 пакетов Samba 4.17.12 deb12u4 → deb12u5 (DLA-5016-1); `smb.conf` и allowlist не менялись, бэкап в `~/botty-backups/20261230-1240-samba-deb12u5-upgrade`.
- Документы: security.md (SEC-01), roadmap B06 — выполнен, inventory V13, TS-012, PROGRESS.

## S19 (школьные новости Toddle, код) — 2026-12-20
- `ha/toddle/`: сборщик писем Toddle для N02 (IMAP только чтение, картинки, пересказ `claude -p`), systemd-сервис и таймер, установщик, пример настроек, 6 тестов.
- `ha/news/`: категория `school`, поле `images` (картинки в `config/www/botty-news/img`), `--www`, `--keep-days-school`; секция «Школа» на дашборде; 21 тест. Документы: S19, ADR-022, roadmap, PROGRESS. На устройствах пока ничего не менялось.

## S20 (двери и охрана, установка) — 2026-12-20
- berry: `config/botty/packages/doors_alarm.yaml`, `config/botty/dashboards/botty_doors.yaml`, ключ `botty-doors` в `lovelace: dashboards:` `configuration.yaml`; HA перезапущен. Бэкап `~/botty-backups/configuration.yaml.20261220-1657-pre-doors`.
- Исправлено в черновике пакета: запятая в описании поля скрипта валила check_config; `wait_for_trigger` с шаблоном в `entity_id` заменен на `wait_template`; `input_boolean` «оповещать» (новый стартует выключенным) заменен на «Не оповещать»; понятные имена дверей через `customize`; уведомление о смене режима не срабатывает после рестарта (`not_from`).

## Docker на berry (B05) — 2026-12-20
- berry: Docker Engine 29.5.3 → 29.10.2, containerd 2.4.3, Compose 5.8.1, Buildx 0.39.1; перед обновлением архив конфига HA. Все контейнеры поднялись, HA и бот проверены.
- Документы: security.md (SEC-04), roadmap B05 — выполнен, PROGRESS, inventory berry.

## S17 (удаленный запуск компонентов ПК) — 2026-12-19
- ПК: botty-status 1.1 с действиями из `status.json`, `actions\ollama-stop.ps1`; «Выгрузить всё» (stack-power AllOff) больше не останавливает Botty Status.
- berry (HA): пакет `pc_control.yaml` (WoL + действия ПК), секция «Управление ПК» на дашборде «Состояние», проверки Claude и пульта; `secrets.yaml` 600. Бэкапы `~/botty-backups/20261219-s17/`. Подробно — [S17 §8](docs/stages/S17.md).

## Безопасность berry (Samba, Plex) — 2026-12-19
- berry: Samba — временный allowlist клиентов в `smb.conf` (смягчено, не исправлено: CVE-2026-120972, CVE-2026-125632, фикса для Bookworm нет); N02 добавляется в список задачей S18 по решению владельца.
- berry: Plex 1.43.2 → 1.43.6 (уязвимость 1.43.2 и ниже); перед обновлением архив данных Plex на berry и ПК.
- Документы: новый [docs/security.md](docs/security.md) (SEC-01…03), TS-012, inventory V02/V13, roadmap B05 (Docker 29.10.2), B06 (Samba).

## ADR-020 (агенты HA: дом и быстрый чат, без ПК) — 2026-12-19
- Мост: системный промпт с рамками (дом и быстрый чат, отказ на код/дизайн/длинные задачи); Claude `--tools WebSearch` (без WebFetch), Codex `web_search="live"`; вопрос ≤800, история ≤2000, ответ ≤700 символов; лимит 30 запросов в час на провайдера (`BRIDGE_RATE_PER_HOUR`, код `rate`); таймаут 45 с; Claude по умолчанию `haiku`. Тесты: 19 OK.
- Диспетчер: маршрут `pc` (Ollama на ПК) удален; вопросы не про дом → подписка `DISPATCHER_FALLBACK` (claude). Тесты: 16 OK.
- N02: мост и диспетчер выкачены 2026-12-19 (бэкапы `.bak-20261219`), проверки S06 §7 пройдены.
- HA: `rest_command.botty_bridge_ask` timeout 60. Документы: ADR-020, R02/R07, architecture, S05, S06 §7, PROGRESS.

## S18 (скрыть навсегда, «Мои сайты», новый сборщик — установка) — 2026-12-19
- berry: обновлены `botty_events.py`, страница, пакет (`shell_command`/`script` `botty_events_hide` и `botty_events_site`), `sites.json`; в allowlist Samba (`[global] hosts allow`) добавлен N02 по решению владельца. N02: сборщик из 089a056.

## S18 (афиша событий, установка) — 2026-12-19
- berry: `config/botty/events/`, `config/www/botty-events/`, пакет и дашборд «Афиша», `lovelace`/`recorder` в `configuration.yaml`, шара `[botty-events]` в `smb.conf`; HA перезапущен. Бэкапы `~/botty-backups/*.20261219-1501-pre-events`.
- N02: smbclient, `/opt/botty-events/`, `/etc/botty-events/events.env`, `botty-events@.service`, таймеры `botty-events-weekly`, `botty-events-lodz`.

## S18 (афиша событий, код) — 2026-12-19
- `ha/events/`: формат для агентов, сборщик для N02 (systemd-таймеры, установщик), обработчик для HA, страница афиши, пакет и дашборд; тесты. Документы: S18, ADR-021, roadmap, PROGRESS. На устройствах пока ничего не менялось.

## Безопасность: проверка Django — 2026-12-12
- Повод: релизы Django 6.1.4 / 6.0.11 / 5.2.20 от 2026-12-02 (7 CVE, в т.ч. CVE-2026-124827 «Django4Shell» — запись файла/RCE через GeoDjango `RasterField`, CVE-2026-132092 — SQL-инъекция в лукапах `range`/`in`).
- Итог: **не затронуто.** Django нет ни в этом репозитории (код bridge/dispatcher/monitoring — только стандартная библиотека Python и zigpy/zhaquirks для quirk), ни в TelegramBotOnSteroids (`requirements.txt`: python-telegram-bot, requests, psutil, python-dotenv). Сервисы на узлах (Home Assistant — aiohttp, Plex, qBittorrent, Ollama, hailo-ollama) Django не используют. Обновлять нечего.

## S16 (срок до архива) — 2026-12-19
- Новости уходят в архив через 5 дней вместо 14 (`--keep-days 5` в пакете HA, решение владельца); подписи на вкладке «Архив» берут срок из данных.

## S16 (дайджест новостей) — 2026-12-12
- Репозиторий: `ha/news/` — обработчик `botty_news.py` + 16 тестов, пакет HA, дашборд «Новости», `configuration.news.yaml`, инструкция для агентов `AGENTS-NEWS.md`; S16, ADR-019, roadmap, inventory V14.
- berry: `config/botty/news/` (root, кроме `inbox/` и `rejected/`), пакет и дашборд в `config/botty/`, `lovelace` + `recorder` в `configuration.yaml`, шара `[botty-news]` в `smb.conf`, HA перезапущен. Бэкапы `~/botty-backups/*.20261212-120[56]-pre-news`.
- Вкладка «Архив» на дашборде «Новости»: `archive_view.json`, сенсор `sensor.botty_news_archive` (исключен из recorder), 18 тестов.

## S15 (перезагрузка роутера) — 2026-12-09
- berry (HA): свой ZHA quirk `config/custom_zha_quirks/sonoff_s60_inching.py` (inching для SONOFF S60ZBTPF), `zha: custom_quirks_path` в `configuration.yaml`; пакет `router_reboot.yaml` (скрипт `botty_router_reboot`); секция «Роутер и розетки S60» на дашборде «Состояние». Бэкапы в `~/botty-backups`. Авто-включение проверено владельцем на S60 #1.

## S03 (установка) — 2026-12-09
- berry/HA: ZHA с SLZB-06MG24; Tuya Local (3 Wi-Fi-розетки); кнопка M4 в ZHA; 2 автоматизации кнопка → розетки (проверены владельцем). Обновлены S03 §9, PROGRESS, inventory Z01–Z06.

## S03 (Tuya Local для Wi-Fi-розеток) — 2026-12-09
- berry (HA): бэкап конфигурации `~/botty-backups/20261209-tuya-local/config.tgz`; установлена кастомная интеграция Tuya Local 2026.11.2 (`config/custom_components/tuya_local`, из релиза GitHub), перезапущен только контейнер HA; остальные контейнеры не тронуты (имена и ID совпадают).
- HACS не установлен: установщик отказывает на HA 2026.11+, его заменил встроенный Marketplace ([TS-011](TROUBLESHOOTING.md#ts-011)).
- Документы: TS-011, inventory V12, PROGRESS (S03).
- Владелец добавил 3 Wi-Fi-розетки в Tuya Local. berry (HA): `automations.yaml` (был пуст; копия в том же бэкапе) — 2 автоматизации кнопки TS0044 → розетки 1/2; `check_config` без ошибок, перезапуск только HA. Inventory Z02, Z04, Z06.

## S12 (дашборд состояния, установка) — 2026-12-07
- ПК: «Botty Status» добавлен в ярлыки 12/13 и `check-stack.ps1` проекта Local LLM (остановка/запуск со стеком, проверка задач и `/health`); S12 §7.4. Ярлык 12 теперь останавливает и Ollama целиком (задача «Botty Ollama»), 13 — запускает; inventory V09.
- HA: reverse proxy включен владельцем в UI, доступ через `tailscale serve` проверен (200); TS-010 решена; S12 — выполнен; B01 выполнен (с iPhone работает, проверил владелец).
- S12 §7: сводка «что и где настроено» по узлам (berry, HA, N02, ПК, репозиторий) и что осталось владельцу; журнал — §8.
- Дашборд: сводка и сервисы списком, кнопка обновления, аптайм в днях, 4 колонки.
- berry, N02, ПК: установлен агент `botty-status` (V10); N02 — правило nftables для 8300; ПК — задача «Botty Status» (правило брандмауэра — владелец).
- berry (HA): бэкап `config/backups-botty/20261207-s12/`, пакеты и дашборд «Состояние» в `config/botty/`, блок S12 в `configuration.yaml`, секреты агентов; `check_config`, перезапуск.
- berry: установлен Tailscale (V11, B01), вход владельцем, `tailscale serve` для HA (tailnet only), DNS не изменен. Блок `http:` убран из YAML HA — в 2026.12 он игнорируется, reverse proxy задается в UI ([TS-010](TROUBLESHOOTING.md#ts-010)).
- Код: процент диска как в `df`; генератор пакетов — подробности проверок отдельными сенсорами (у `rest` `binary_sensor` нет `json_attributes`), UTF-8/LF на Windows; пакеты и дашборд перегенерированы; `.gitattributes` — LF для `monitoring/` и `ha/` ([TS-009](TROUBLESHOOTING.md#ts-009)).

## Бэклог — 2026-12-06
- roadmap: раздел «Бэклог (отложено владельцем)» — B01 удаленный доступ к HA с телефона через Tailscale (Proton VPN не дает входящий доступ, Nabu Casa — платная альтернатива), B02 HailoRT 5.3 + Qwen3, B03 Zigbee после покупки координатора, B04 Telegram. PROGRESS: строка «Бэклог».

## S05 (локальные LLM на ПК) — 2026-12-06
- ПК: установлена Ollama 0.40.21 (согласовано владельцем); модели LM Studio подключены жесткими ссылками (`pc/ollama/import-gguf.ps1`, 0 МБ сверху); задача Планировщика «Botty Ollama» (`pc/ollama/install-ollama-task.ps1`, `pythonw`), трей убран из автозагрузки; модель «ПК» — псевдоним `botty-pc` = Qwen3.5-9B (`set-pc-model.ps1`); скрипт брандмауэра `firewall-ollama.ps1` (запускает владелец).
- Замер LM Studio vs Ollama на 5 моделях (русский, скорость, VRAM, вызов инструментов HA) — [S05 §2](docs/stages/S05.md).
- Диспетчер: маршрут `pc` → Ollama `/api/chat` с историей разговора; вопросы, которые HA ошибочно принимал за команду без цели (`no_valid_targets` без слов про устройства), уходят на ПК. Развернут на N02 (бэкапы `.py` и env), в env добавлены `PC_URL`, `PC_MODEL`. Тесты: 19 OK. Пример env: `BRIDGE_URL` → 127.0.0.1 (как на N02).
- berry (HA): бэкап `.storage` перед настройкой агента «ПК» (агента добавляет владелец).
- Документы: docs/stages/S05.md, ADR-017, TS-008, TS-006 (повтор с ollama.exe), inventory (N03, M06, M08, V05, V07, V09), architecture, roadmap, PROGRESS.

## S06 (мост на N02) — 2026-12-06
- Мост подписок работает под Linux: пути, рабочий каталог и лог из настроек, явные пути к CLI, токен `claude setup-token` из файла только для процесса `claude`; `bridge/linux/` — установка, откат, systemd-юниты, правило nftables для порта 8200, скрипт ввода токена. Тесты: 14 OK.
- N02: пользователь `botty`, Claude Code 2.1.337 и Codex CLI 0.174.0 под ним, службы `botty-bridge` и `botty-bridge-fw`; вход в подписки сделал владелец. Диспетчер: `BRIDGE_URL` → 127.0.0.1 (бэкап env). berry (HA): секрет `botty_bridge_ask_url` → N02 (бэкап, check_config, перезапуск).
- ПК: мост удален (`bridge/uninstall-bridge.ps1`), подписки работают через N02.
- Тексты «мост недоступен» без упоминания ПК: диспетчер (развернут на N02, бэкап `.py`) и шаблон HA (применен на berry, бэкап `configuration.yaml`, HA перезапущен).
- Документы: ADR-016, TS-007, S06 §6, inventory (V08, C01, C02), architecture §4, roadmap, PROGRESS.

## S03 (Zigbee, исследование) — 2026-12-05
- Добавлен docs/stages/S03.md: выбор координатора (сетевой vs USB), цены Botland, список покупок, ZHA vs Zigbee2MQTT, перенос розеток Tuya. Обновлены PROGRESS (S03, Q04), inventory (Z01, Z03). Ничего не куплено, на устройствах ничего не менялось.

## S04 (диспетчер ↔ мост подписок) — 2026-12-06
- Диспетчер: «Спроси Claude / ChatGPT» → мост подписок на ПК (S06 §4), Gemini исключен. На N02 обновлен код, в env добавлены BRIDGE_URL/BRIDGE_TOKEN, сделаны .bak-копии. Проверка: Claude ответил через диспетчер за 41 с. Тесты: 13 OK.

## S06 (подписки) — 2026-12-05
- ПК: установлен мост подписок `bridge/botty_bridge.py` (задача Планировщика «Botty Bridge», порт 8200, токен и список адресов Pi вне git). Проверка: три CLI отвечают через `/ask`, отказываются читать файлы и выполнять команды; `/v1/chat/completions` держит контекст; доступ с berry (200, без токена 401); 13 юнит-тестов.
- berry (HA): бэкап конфига, добавлены rest_command, intent_script и custom sentences «спроси Claude/ChatGPT/Gemini …», HA перезапущен, ошибок нет.
- 2026-12-06: Gemini выключен в мосте и убран из фраз HA (решение владельца), HA перезапущен; вариант «мост на berry» записан в roadmap.
- Документы: docs/stages/S06.md, ADR-013 принят, ADR-015, TS-005, TS-006, inventory (V08, C01–C03), architecture §4, subscriptions, PROGRESS.

## S04 (диспетчер Hailo) — 2026-12-05
- Замер классификации на Hailo (24/40) → маршрут без LLM (уточнение ADR-014, R17). Добавлен `dispatcher/` (Python, только стандартная библиотека, тесты unittest), установлен на N02 как botty-dispatcher.service, порт 8100, токен в /etc/botty-dispatcher.env. Проверка: /health, 401 без токена, маршруты template / ha (HA не настроен → понятная ошибка) / pc / cloud. Обновлены architecture, requirements, inventory (V07), TS-004, PROGRESS, S04.

## S04 (Hailo, часть 1) — 2026-12-05
- N02: `/etc/modprobe.d/hailo1x.conf` (`no_power_mode=Y`) и перезагрузка — Hailo-10H больше не засыпает ([TS-002](TROUBLESHOOTING.md#ts-002) решена). Создан systemd-сервис hailo-ollama (порт 8000, каталог /var/lib/hailo-ollama). Проверка: identify → HAILO10H, `/api/chat` отвечает, доступ с berry.
- Найдено: hailo-ollama не принимает `tools`, поэтому интеграция Ollama в HA не работает ([TS-004](TROUBLESHOOTING.md#ts-004)); русские ответы моделей Hailo слабые.
- Решение владельца: два входа — диспетчер Hailo и HA (ADR-014; ADR-009 частично заменено, уточнены ADR-012, ADR-013). Обновлены architecture, requirements (R01, R02, R11, R12, R16; новые R17, R18), roadmap (S04 — диспетчер Hailo, новый S11 — голос Hailo), inventory (N02, V04, M01–M05), PROGRESS; добавлен docs/stages/S04.md.

## S02 (Home Assistant) — 2026-12-05
- berry: создан compose-проект homeassistant (~/homeassistant), запущен HA Container 2026.12.0 (host network, тег закреплен, watchtower отключен меткой). Проверка: контейнер Up, RestartCount 0, HTTP 302 на 8123 с berry и с ПК, ошибок в логах нет; бот (V01) и Plex (V02) работают, их контейнеры не трогались. Свободное место на SSD berry: 23 → 20 ГБ.
- Владелец прошел onboarding (проверено через `/api/onboarding`).
- Добавлен docs/stages/S02.md; обновлены inventory (berry, V03) и PROGRESS.

## S01 §6 (подписки, установка) — 2026-12-05
- Владелец установил на ПК Claude Code, Codex CLI и Antigravity CLI и вошел в подписки. Обновлены inventory (C01–C03) и PROGRESS. Агентом не проверялось: доступа к ПК в этот момент не было.

## S01 §6 (подписки) — 2026-12-05
- Добавлен docs/subscriptions.md: условия, лимиты, headless-вход и установка на Windows для Claude Code, Codex CLI, Antigravity CLI (Gemini CLI для AI Pro отключен 2026-06-18). Предложен ADR-013; обновлены inventory (C01–C03), architecture (§3–4), PROGRESS (Q03). На устройствах ничего не менялось.

## S01 (диагностика) — 2026-12-05
- docs/inventory.md заполнен проверенными данными ПК, berry, N02; TROUBLESHOOTING: TS-001 (решена), TS-002, TS-003; ADR-002: владелец выбрал хост HA — berry; docs/architecture.md уточнен; PROGRESS обновлен.
- На ПК для доступа к Pi владелец включил службу ssh-agent (Manual) и добавил ключ (TS-001). На Pi ничего не менялось.

## v0.2 — 2026-12-05
- Документация переведена в Markdown (ADR-011): Architecture.pdf → docs/architecture.md, Requirements.docx → docs/requirements.md, Roadmap.xlsx → docs/roadmap.md, Inventory.xlsx → docs/inventory.md, Stage_01.md → docs/stages/S01.md. Оригиналы перенесены в archive/v0.1.
- План пересобран под решения владельца: HA как ядро (ADR-009, заменяет ADR-003), подписки вместо платных API (ADR-010, заменяет ADR-006), Telegram позже (ADR-012); ADR-008 отложен.
- Этапы S00–S10: добавлены S00 (репозиторий), S03 (устройства в HA), S04 (Hailo в Assist), S06 (подписки); Telegram перенесен в S09.
- S01 дополнен проверками разрядности ОС, питания/температуры, Docker Compose, места работы бота, подписок и локального API Zigbee.
- Добавлен .gitignore. На устройствах ничего не менялось.

## v0.1 — 2026-12-05
- Создан стартовый комплект из 11 документов. Исходного кода и развертывания нет.

Формат записи: дата, версия или commit, измененные компоненты, фактическое изменение, результат проверки, ссылки на ADR/TS. Не записывать планы как выполненные изменения.
