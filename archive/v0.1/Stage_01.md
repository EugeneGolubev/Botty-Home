# S01 — безопасная диагностика
Цель: собрать исходные данные. Ничего не устанавливать, не перезапускать и не менять. Выполнять дома, по одному устройству. Если команда отсутствует, записать ошибку и продолжить. Не присылать токены, пароли, полные конфиги, публичные IP или MAC; локальные адреса можно заменить псевдонимами в репозитории.

## 1. Старый Raspberry Pi (Telegram/Plex)
Подключиться через существующий SSH. Выполнить:
```bash
cat /etc/os-release
uname -m
cat /proc/device-tree/model; echo
free -h
df -h
lsblk -o NAME,SIZE,TYPE,MOUNTPOINTS
uptime
hostname -I
docker --version
docker ps --format 'table {{.Names}}\t{{.Image}}\t{{.Status}}\t{{.Ports}}'
ss -lntup
systemctl --type=service --state=running --no-pager
```
Если Docker требует прав, использовать существующий разрешенный способ доступа; не менять группы пользователей. Проверить RAM, диск, занятость 8123 (HA), работающие сервисы. Не останавливать их. Записать версии и состояние в Inventory.

## 2. Raspberry Pi 5 (Hailo)
Повторить общие команды из шага 1, затем:
```bash
lspci
hailortcli scan
dpkg -l | grep -Ei 'hailo|ollama'
curl --max-time 5 -sS http://127.0.0.1:8000/api/tags
```
Порт 8000 известен из прежней конфигурации, но не гарантирован. Ошибка curl не означает поломку Hailo. Не обновлять драйверы и не запускать модель в ходе диагностики.

## 3. Windows (PowerShell, обычный пользователь)
```powershell
Get-CimInstance Win32_OperatingSystem | Select Caption,Version,OSArchitecture,TotalVisibleMemorySize,FreePhysicalMemory
Get-CimInstance Win32_Processor | Select Name,NumberOfCores
Get-CimInstance Win32_VideoController | Select Name,DriverVersion
Get-PSDrive -PSProvider FileSystem | Select Name,Used,Free
nvidia-smi
nvidia-smi --query-gpu=name,memory.total,memory.used,utilization.gpu --format=csv
Get-NetTCPConnection -State Listen | Select LocalAddress,LocalPort,OwningProcess
Get-Command lms,python,ollama -ErrorAction SilentlyContinue | Select Name,Source
powercfg /a
```
В LM Studio вручную записать версию, названия/квантизацию моделей, контекст, статус сервера и порт. В ComfyUI записать версию, checkpoint/UNet, workflow, путь установки (без персональных данных), порт и способ запуска. Не включать сервер только ради S01. Если уже запущены, проверить локально (подставить фактический порт):
```powershell
Invoke-RestMethod http://127.0.0.1:1234/v1/models
Invoke-RestMethod http://127.0.0.1:8188/system_stats
```
Не публиковать вывод с путями или идентификаторами без очистки. Отдельно записать, включен ли Wake-on-LAN в BIOS/сетевой карте, если известно; не менять настройки.

## 4. Сеть и облако
Записать способ подключения устройств (Ethernet/Wi-Fi), возможность DHCP reservation, доступность Pi по SSH. С Pi 5 проверить `ping -c 3 <IP_WINDOWS>` только после подстановки адреса; отсутствие ответа не доказывает выключение ПК. Проверить наличие аккаунтов разработчика OpenAI, Anthropic, Google AI и отдельного биллинга в браузере, не создавать платные ключи пока. Подписка на чат не равна API-доступу.

## 5. Zigbee
Записать марку и модель gateway, приложение, типы кнопок/розеток, способ привязки и наличие локального управления. Не сбрасывать и не перепривязывать устройства. HA еще не установлен.

## 6. Выход из S01
- Инвентаризация трех узлов, версий, ресурсов и портов заполнена; неизвестное помечено.
- Зафиксирован baseline работающих сервисов; ничего не изменено.
- Определены препятствия S02, список моделей и доступность API либо явно отмечены как неизвестные.
- Обновлены PROGRESS и, если выявлены реальные ошибки, TROUBLESHOOTING. Согласовать S02 отдельно. Команды установки HA будут подготовлены после результатов, а не заранее.
