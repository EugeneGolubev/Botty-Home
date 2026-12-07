#!/usr/bin/env python3
"""Botty Home S12: генератор пакета HA для одного узла с агентом botty-status.

Новый узел:  python3 ha/monitoring/make_host_package.py hosts/<узел>.json > ha/monitoring/packages/botty_status_<slug>.yaml
Описание узла — ha/monitoring/hosts/*.json (slug, проверки, диски, gpu). Секреты в secrets.yaml HA:
  botty_status_url_<slug>:  http://<адрес>:8300/status
  botty_status_auth_<slug>: "Bearer <токен агента>"
Опрос раз в 10 минут (scan_interval 600) и по кнопке «Обновить» (script.botty_status_refresh).
"""
import json
import sys


def q(s):
    return json.dumps(s, ensure_ascii=False)


def main(path):
    h = json.load(open(path, encoding="utf-8"))
    s = h["slug"]
    p = f"botty_{s}"
    L = []
    a = L.append
    a(f"# Сгенерировано make_host_package.py из hosts/{path.split('/')[-1]}. Узел: {h['title']}.")
    a("rest:")
    a(f"  - resource: !secret botty_status_url_{s}")
    a("    headers:")
    a(f"      Authorization: !secret botty_status_auth_{s}")
    a("    scan_interval: 600")
    a("    timeout: 20")
    a("    sensor:")

    def sensor(key, name, tpl, unit=None, dc=None, sc="measurement", icon=None, attrs=None, attr_path=None):
        a(f"      - name: {q(f'{p} {key}')}")
        a(f"        unique_id: {p}_{key}")
        a(f"        value_template: {q(tpl)}")
        if unit:
            a(f"        unit_of_measurement: {q(unit)}")
        if dc:
            a(f"        device_class: {dc}")
        if sc and unit:
            a(f"        state_class: {sc}")
        if icon:
            a(f"        icon: {icon}")
        if attrs:
            if attr_path:
                a(f"        json_attributes_path: {q(attr_path)}")
            a("        json_attributes:")
            for x in attrs:
                a(f"          - {x}")

    sensor("cpu", "CPU", "{{ value_json.cpu_pct }}", "%", icon="mdi:cpu-64-bit")
    sensor("memory", "Память", "{{ value_json.mem_pct }}", "%", icon="mdi:memory",
           attrs=["mem_used_mb", "mem_total_mb", "swap_pct"])
    if h.get("load", True):
        sensor("load", "Нагрузка", "{{ value_json.load1 }}", icon="mdi:gauge", sc=None)
    for d in h.get("disks", ["root"]):
        sensor(f"disk_{d}", f"Диск {d}", f"{{{{ value_json.disks.{d}.pct }}}}", "%", icon="mdi:harddisk",
               attrs=["path", "free_gb", "total_gb"], attr_path=f"$.disks.{d}")
        sensor(f"disk_{d}_free", f"Свободно {d}", f"{{{{ value_json.disks.{d}.free_gb }}}}", "GB",
               dc="data_size", icon="mdi:harddisk")
    if h.get("temp", True):
        sensor("temperature", "Температура", "{{ value_json.temp_c }}", "°C", dc="temperature")
    for t in h.get("hwmon", []):
        sensor(f"temp_{t}", f"Температура {t}", f"{{{{ value_json.temps.{t} }}}}", "°C", dc="temperature")
    if h.get("gpu"):
        sensor("gpu_util", "GPU", "{{ value_json.gpu.util_pct if value_json.gpu else none }}", "%", icon="mdi:expansion-card")
        sensor("gpu_memory", "VRAM", "{{ value_json.gpu.mem_pct if value_json.gpu else none }}", "%",
               icon="mdi:expansion-card", attrs=["name", "mem_used_mb", "mem_total_mb", "power_w"], attr_path="$.gpu")
        sensor("gpu_temperature", "Температура GPU", "{{ value_json.gpu.temp_c if value_json.gpu else none }}", "°C",
               dc="temperature")
    sensor("uptime", "Аптайм", "{{ (value_json.uptime_s / 86400) | round(1) }}", "d", dc="duration", sc=None)
    sensor("problems", "Проблемы", "{{ value_json.problems }}", icon="mdi:alert-circle-outline", sc=None,
           attrs=["warnings", "os", "throttled", "checks_ok", "checks_total", "agent_version"])
    sensor("last_update", "Обновлено", "{{ value_json.time }}", dc="timestamp", sc=None)
    # Подробности проверки — отдельным сенсором: binary_sensor в rest не поддерживает json_attributes (HA 2026.12).
    for c in h.get("checks", []):
        sensor(f"check_{c}_detail", f"Проверка {c}",
               "{{ (value_json.checks." + c + ".detail or '—')[:250] }}", icon="mdi:information-outline", sc=None)
    if h.get("checks"):
        a("    binary_sensor:")
        for c in h["checks"]:
            a(f"      - name: {q(f'{p} check {c}')}")
            a(f"        unique_id: {p}_check_{c}")
            a(f"        value_template: {q('{{ value_json.checks.' + c + '.ok }}')}")
            a("        device_class: running")
    a("")
    a("template:")
    a("  - binary_sensor:")
    a(f"      - name: {q(f'{p} online')}")
    a(f"        unique_id: {p}_online")
    a("        device_class: connectivity")
    a(f"        state: \"{{{{ has_value('sensor.{p}_last_update') }}}}\"")
    print("\n".join(L))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")  # Windows-консоль: cp1252 и CRLF
    main(sys.argv[1])
