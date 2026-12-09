# Ссылки на ресурсы домашней сети

Один список всех веб-адресов с портами (HA, Plex, торрент-стек, hailo-ollama, диспетчер, мост, Ollama, LM Studio, Zigbee-координатор, роутер, общие папки berry) в двух видах:
- HTML-файл с фильтром и кликабельными ссылками — лежит **локально** у владельца, не в git;
- дашборд HA «Ссылки» (`/botty-links/links`) — ровная сетка кнопок по группам (только то, что открывается из браузера) и таблица адресов и общих папок. Кнопки задаются полем `ha` в `catalog.json`, группы — `ha_groups`.

Репозиторий публичный, поэтому в git только каталог с псевдонимами адресов (`catalog.json`) и генератор. Реальные адреса, имена общих папок и сгенерированные файлы — в `links/hosts.local.json` и `links/out/` (в `.gitignore`).

У владельца HTML и копия `hosts.local.json` лежат в папке `Booty Home Links` рядом с папкой проекта (2026-12-09).

## Обновить список
```
cp links/hosts.example.json links/hosts.local.json   # один раз, вписать адреса и общие папки
python links/make_links.py --hosts links/hosts.local.json --probe --here pc \
  --html "<папка проекта>/home-links.html" --ha links/out/botty_links.yaml
scp links/out/botty_links.yaml pi-user@<berry>:~/homeassistant/config/botty/dashboards/
```
Дашборд YAML перечитывается при открытии страницы (обновить браузер); перезапуск HA нужен только один раз — после добавления блока из `ha/links/configuration.links.yaml`.

- Новый сервис — строка в `catalog.json` (адрес через `{berry}`, `{ai_pie}`, `{pc}`, `{router}`, `{slzb}`, `{tailnet}`); общая папка — в `extra` локального файла.
- `--probe` проверяет TCP-порт каждого адреса с той машины, где запущен скрипт; `--here pc` добавляет проверку адресов 127.0.0.1 этого узла. Порты с ограничением «только с berry» с ПК покажут «нет ответа» — это ожидаемо.
- Общие папки: в HTML ссылка `file://` (Проводник Windows) и `smb://` (Mac/iPhone); в HA — текстом, для копирования.
