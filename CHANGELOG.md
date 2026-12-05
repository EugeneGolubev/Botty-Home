# История изменений

## S01 §6 (подписки) — 2026-12-05
- Добавлен docs/subscriptions.md: условия, лимиты, headless-вход и установка на Windows для Claude Code, Codex CLI, Antigravity CLI (Gemini CLI для AI Pro отключен 2026-06-18). Предложен ADR-013; обновлены inventory (C01–C03), architecture (§3–4), PROGRESS (Q03). На устройствах ничего не менялось.

## S01 (диагностика) — 2026-12-05
- docs/inventory.md заполнен проверенными данными ПК, N01, N02; TROUBLESHOOTING: TS-001 (решена), TS-002, TS-003; ADR-002: владелец выбрал хост HA — N01; docs/architecture.md уточнен; PROGRESS обновлен.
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
