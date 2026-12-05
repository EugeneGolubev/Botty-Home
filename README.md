# Botty Home v0.2

Дата: 2026-12-05 | Статус: проектирование, ничего не развернуто.

Домашний AI-ассистент. Ядро — Home Assistant в Docker на Raspberry Pi. Ассистент отвечает через Assist (приложение и веб-интерфейс HA, позже голос). Для ответов можно выбрать один из режимов:

- **Hailo** — быстрая локальная модель на Raspberry Pi 5 (AI HAT+ 2), работает всегда;
- **ПК** — локальные LLM в LM Studio на Windows-компьютере, когда он включен;
- **Подписка** — агенты по подписке (Claude, ChatGPT, Gemini), без платных API.

Telegram подключается позже, как ещё один клиент.

## Начало работы
1. Прочитать [AGENTS.md](AGENTS.md) и [PROGRESS.md](PROGRESS.md).
2. Выполнить текущий этап из [docs/roadmap.md](docs/roadmap.md) (сейчас [docs/stages/S01.md](docs/stages/S01.md)).
3. Записать результаты в [docs/inventory.md](docs/inventory.md) и обновить PROGRESS.

## Карта документации
| Файл | Единственный источник для |
|---|---|
| [docs/architecture.md](docs/architecture.md) | Устройство системы, узлы, потоки, контракты |
| [docs/requirements.md](docs/requirements.md) | Требования и критерии приемки (Rxx) |
| [docs/roadmap.md](docs/roadmap.md) | План этапов и зависимости (Sxx), без статусов |
| [docs/inventory.md](docs/inventory.md) | Фактический состав оборудования, моделей и сервисов |
| [docs/stages/](docs/stages/) | Пошаговые инструкции этапов |
| [PROGRESS.md](PROGRESS.md) | Текущие статусы и ближайшие действия |
| [DECISIONS.md](DECISIONS.md) | Архитектурные решения (ADR) |
| [CHANGELOG.md](CHANGELOG.md) | История фактических изменений |
| [TROUBLESHOOTING.md](TROUBLESHOOTING.md) | Инциденты и проверенные способы устранения |
| [AGENTS.md](AGENTS.md) | Правила работы агентов |

Вся документация — Markdown. Оригиналы v0.1 (docx, xlsx, pdf) лежат в `archive/v0.1/` только для истории; не обновлять их.

## Репозиторий
Публичный GitHub-репозиторий [Botty-Home](https://github.com/EugeneGolubev/Botty-Home). Секреты, `.env`, токены HA, логи, БД, веса моделей и локальные конфиги с паролями в git не попадают (см. `.gitignore`). Репозиторий публичный: реальные IP, MAC, серийные номера, имена домашних сетей и персональные данные не публикуются, только псевдонимы.
