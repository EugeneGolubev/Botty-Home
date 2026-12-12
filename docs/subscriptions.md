# Подписки: условия, лимиты, CLI (S01 §6)
Проверено 2026-12-05 по официальной документации провайдеров. Это не юридическое заключение: условия меняются часто (в 2026 году каждый из трех провайдеров менял их минимум раз), перед S06 и затем раз в квартал перепроверять ссылки ниже. Решение — [ADR-013](../DECISIONS.md#adr-013--подписки-через-официальные-cli-в-узком-bridge).

Подписки владельца: Claude Pro, ChatGPT Plus, Google AI Pro (все по $20/мес).

## Сводка
| | Claude Pro | ChatGPT Plus | Google AI Pro |
|---|---|---|---|
| Официальный CLI | Claude Code (`claude`) | Codex CLI (`codex`) | **Antigravity CLI (`agy`)** — Gemini CLI для подписчиков AI Pro отключен 2026-06-18 |
| Неинтерактивный режим | `claude -p` | `codex exec` | `agy -p` |
| Разрешено ли звать из своего скрипта | Да, unmodified Claude Code; `-p` расходует лимиты подписки | Да, `codex exec` и скриптовые сценарии входят в Plus | Да, unmodified `agy -p` «для скриптов и CI»; **нельзя** превращать в «raw model proxy / inference backend» |
| Что запрещено | Брать OAuth-токен подписки в свою программу или чужой инструмент; обслуживать других людей своей подпиской | Пулить/передавать подписку, ротация аккаунтов, обход лимитов | Использовать OAuth-токены Antigravity в сторонних программах; прокси для чужого агентского цикла; шаринг |
| Лимиты | Окно 5 ч + недельный лимит, общие с claude.ai; цифры не публикуются | Окно 5 ч, цифры по моделям (например, GPT-6 Luna 350–3000 локальных сообщений, GPT-6.2 Sol 17–180); возможен недельный лимит; общий пул с Codex cloud | «Высокая квота», обновляется каждые 5 ч до недельного лимита; считается по объему работы агента, а не по числу запросов |
| Платное сверх лимита (держать выключенным, ADR-010) | Usage credits / Console API credits | Покупка credits; API-ключ | AI credits |
| Вход без браузера на хосте | `claude setup-token` → `CLAUDE_CODE_OAUTH_TOKEN` (1 год) или разовый `claude auth login` | `codex login --device-auth` (бета, включить в настройках безопасности ChatGPT) или копия `~/.codex/auth.json`; токены обновляются сами | Один раз интерактивно `agy`, дальше кэш в хранилище ОС |
| Риск для проекта | Низкий | Низкий | **Средний**: формулировка про «inference backend» прямо описывает conversation agent HA; есть сообщения о блокировках (с апелляцией) |

## Claude Pro → Claude Code
- [Legal and compliance](https://code.claude.com/docs/en/legal-and-compliance): OAuth подписки предназначен для «ordinary use of Claude Code and other native Anthropic applications»; заявленные лимиты Pro рассчитаны на «ordinary, individual usage of Claude Code and the Agent SDK». Запрещено: сторонним разработчикам предлагать вход claude.ai в свои приложения, маршрутизировать запросы через Pro-аккаунт «on behalf of their users», собирать/хранить/проксировать токены claude.ai. Прямо разрешено: пользователю входить своей подпиской в **немодифицированный** бинарник Claude Code.
- [Authentication](https://code.claude.com/docs/en/authentication.md): `claude setup-token` выпускает OAuth-токен на год «for CI pipelines, scripts, or other environments where interactive browser login isn't available»; токен передается через `CLAUDE_CODE_OAUTH_TOKEN`. С `--bare` токен не читается. Если задан `ANTHROPIC_API_KEY`, в `-p` он используется всегда — это платный API, на хосте bridge этой переменной быть не должно. Срок входа: `claude auth status --text`.
- [Agent SDK with your Claude plan](https://support.claude.com/en/articles/15036540-use-the-claude-agent-sdk-with-your-claude-plan) (стр. от 2026-10-30): анонсированный перевод `claude -p`/Agent SDK на отдельный кредит с 2026-06-15 **приостановлен**; `claude -p` и Agent SDK по-прежнему тратят лимиты подписки.
- [Pro/Max и Claude Code](https://support.claude.com/en/articles/11145838-use-claude-code-with-your-pro-or-max-plan): 5-часовой и недельный лимиты общие для Claude и Claude Code; usage credits — платная опция, не включать.
- Фон: [The Register, 2026-02-20](https://www.theregister.com/software/2026/02/20/anthropic-clarifies-ban-on-third-party-tool-access-to-claude/5014546) — запрет на использование OAuth подписки в сторонних инструментах (OpenClaw и т. п.) и Consumer Terms §3.7 (автоматический доступ — только через API-ключ или где Anthropic явно разрешает; `-p` и `setup-token` — такое явное разрешение в документации).
- Вывод: **можно**, если bridge запускает сам `claude -p` (не читает и не пересылает токен), только для владельца.

## ChatGPT Plus → Codex CLI
- [Codex pricing](https://learn.chatgpt.com/docs/pricing.md): в Plus входят CLI, IDE, web, Codex SDK, `codex exec`, «scriptable workflows» и scheduled tasks. Лимиты — оценки на 5 часов по моделям, «weekly limits may also apply», локальные сообщения и облачные задачи делят один пул. Access tokens для автоматизации — только Business/Enterprise.
- [Authentication](https://learn.chatgpt.com/docs/auth.md): для headless — `codex login --device-auth` (бета) или перенос `auth.json`; «Codex refreshes tokens automatically»; `auth.json` хранить как пароль; для CI OpenAI по-прежнему рекомендует API-ключ (нам не подходит, ADR-010).
- [Sign in with ChatGPT Terms](https://openai.com/policies/sign-in-with-chatgpt-terms/) (вступили 2026-11-04; формально для сторонних приложений, но показывают позицию OpenAI): план можно использовать из локального рантайма под контролем самого пользователя, для его запросов и «expressly authorized automations»; нельзя давать general-purpose API для других инструментов, пулить/передавать подписку, ротировать аккаунты, обслуживать чужие запросы.
- Вывод: **можно**, самый свободный из трех.

## Google AI Pro → Antigravity CLI
- [Developers Blog, 2026-05-19](https://developers.googleblog.com/an-important-update-transitioning-gemini-cli-to-antigravity-cli/): Gemini CLI для подписчиков Google AI Pro/Ultra и бесплатных аккаунтов отключен **2026-06-18**; замена — Antigravity CLI. Gemini CLI остался только для лицензий Code Assist Standard/Enterprise и платных API-ключей. Поэтому C03 — `agy`, а не `gemini`.
- [Antigravity FAQ](https://antigravity.google/docs/faq/): разрешено запускать немодифицированный CLI в headless (`agy -p`), в том числе из другого harness. Запрещено: OAuth-токены/entitlements Antigravity внутри сторонних программ; «repurposing the Antigravity harness as a raw model proxy for an external agent loop or inference backend»; шаринг и пулинг. Нарушение — блокировка доступа к Antigravity с апелляцией (на весь Google-аккаунт не влияет).
- [Headless mode](https://antigravity.google/docs/cli/headless/): `agy -p "…" --output-format json`; использует кэшированный вход — сначала один раз войти интерактивно; инструменты, требующие подтверждения, в headless мягко отклоняются (не использовать `--dangerously-skip-permissions`).
- [Plans](https://antigravity.google/docs/plans.md): Pro — квота с обновлением каждые 5 ч до недельного лимита; сверх — платные AI credits.
- Сообщения о блокировках за обертки над `agy -p`: [разбор](https://convika.com/blog/antigravity-cli-agy-p-terms-suspension/) (вторичный источник).
- Вывод: **условно**. Разовые задачи «спроси Gemini» по явной команде — допустимо. Постоянный conversation agent HA, который на каждый ход Assist зовет `agy -p`, подпадает под «inference backend» — **не делать**.

## Схема интеграции (для S06)
```
HA (berry) --LAN, токен--> subs-bridge (ПК, Windows) --запуск процесса--> claude -p | codex exec | agy -p
                                                    <-- JSON-ответ / ошибка лимита
```
- Bridge — узкий сервис только для HA и только для владельца: фиксированный endpoint, один запрос за раз на провайдера, таймаут, без общего «OpenAI-совместимого API для любых программ».
- Bridge **не читает и не хранит** токены подписок: вход делает сам CLI под учетной записью Windows владельца.
- CLI запускается в пустом рабочем каталоге без прав на инструменты: Claude — `--tools ""` (нет встроенных инструментов); Codex — `--sandbox read-only` и выключенные shell/плагины/браузер; agy — без `--dangerously-skip-permissions`. Точные команды — [S06](stages/S06.md#как-запускаются-cli).
- Ответ лимита (5 ч/неделя) превращается в понятную ошибку в Assist; автоперехода на другого провайдера или в облако нет (R07).
- Где запускать: начать на ПК (CLI и вход там). Claude Code и Codex есть и под Linux arm64 — перенос на berry возможен позже, если нужен режим без включенного ПК.
- Кто пользуется: только владелец (Q07). Если ассистентом будет пользоваться семья, подписочный режим оставить только владельцу — обслуживать чужие запросы своей подпиской запрещают все трое.

## Установка на Windows (PowerShell, без прав администратора)
Перед установкой убедиться, что не заданы `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY` (иначе CLI уйдут в платный API).

1. Claude Code ([setup](https://code.claude.com/docs/en/setup.md)):
   ```powershell
   irm https://claude.ai/install.ps1 | iex   # или: winget install Anthropic.ClaudeCode
   claude --version
   claude auth login                          # вход Claude Pro в браузере
   claude -p "Ответь одним словом: работает?"
   ```
2. Codex CLI ([auth](https://learn.chatgpt.com/docs/auth.md); команда установки по [гайду](https://blakecrosley.com/blog/install-update-codex-cli)):
   ```powershell
   powershell -ExecutionPolicy ByPass -c "irm https://chatgpt.com/codex/install.ps1 | iex"   # или: winget install OpenAI.Codex
   codex --version
   codex login                                # «Sign in with ChatGPT»
   codex exec --sandbox read-only "Ответь одним словом: работает?"
   ```
3. Antigravity CLI ([установка и вход](https://antigravity.google/docs/cli/install); команда по [гайду](https://www.how2shout.com/how-to/how-to-install-antigravity-cli-on-windows-11.html), сверить с официальной страницей):
   ```powershell
   irm https://antigravity.google/cli/install.ps1 | iex
   agy --version                              # если не найден: добавить %LOCALAPPDATA%\agy\bin в PATH
   agy                                        # первый запуск: вход Google, вставить код
   agy -p "Ответь одним словом: работает?" --output-format json
   ```
4. Проверить, что ни в одном CLI не включены платные опции: Claude — usage credits выключены (`/status`); ChatGPT — credits не куплены; Google — AI credits не куплены.
