#!/usr/bin/env python3
"""Botty Home: агент состояния узла для дашборда HA (S12, ADR-018).

Только стандартная библиотека Python 3.9+, Linux (Raspberry Pi) и Windows.
Запуск:  python3 botty_status.py <config.json>
API:
  GET /health  -> {"ok": true, "host": ...}            (без токена)
  GET /status  -> сводка узла (заголовок Authorization: Bearer <token>)
  GET /actions -> список действий {id: title} (с токеном)
  POST /action/<id> -> запуск действия из списка "actions" конфига (с токеном; S17).
    Произвольных команд нет: команда целиком берется из конфига, тело запроса не читается.
    Ответ: {"ok", "id", "rc"|"pid", "detail"}; 404 — нет такого действия, 429 — повтор раньше min_interval_s.
  GET /activity?since=<id> -> журнал активного окна (с токеном; только если в конфиге есть "activity", S21,
    модуль botty_activity.py рядом с этим файлом)
Контракт /status (ключи стабильны, новые добавляются, старые не переименовываются):
  host, agent_version, time, os, uptime_s, cpu_pct, cpu_count, load1, mem_pct, mem_used_mb,
  mem_total_mb, swap_pct, temp_c, throttled, temps{}, disks{name:{pct,free_gb,total_gb}},
  gpu{name,util_pct,mem_pct,mem_used_mb,mem_total_mb,temp_c,power_w} | null,
  checks{name:{ok,detail,ms}}, checks_ok, checks_total, warnings[], problems
Конфиг — monitoring/config/*.example.json; токен лежит в конфиге, файл вне git с правами 0640/только владелец.
"""
import concurrent.futures
import ctypes
import datetime as dt
import hmac
import json
import os
import platform
import shutil
import socket
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

AGENT_VERSION = "1.2"
WINDOWS = os.name == "nt"
NO_WINDOW = 0x08000000 if WINDOWS else 0  # CREATE_NO_WINDOW: под pythonw не мигать консолью
# отдельная группа процессов: запущенная программа живет после ответа и после перезапуска агента
DETACHED = (0x00000008 | 0x00000200) if WINDOWS else 0  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP


def _run(cmd, timeout=5):
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, creationflags=NO_WINDOW)
    return r.returncode, (r.stdout or "").strip(), (r.stderr or "").strip()


def _r1(x):
    return None if x is None else round(float(x), 1)


# ---------- метрики Linux ----------

def _linux_cpu_times():
    with open("/proc/stat") as f:
        v = [int(x) for x in f.readline().split()[1:]]
    idle = v[3] + (v[4] if len(v) > 4 else 0)
    return idle, sum(v)


def _linux_metrics(cfg):
    m = {}
    i1, t1 = _linux_cpu_times()
    time.sleep(0.5)
    i2, t2 = _linux_cpu_times()
    m["cpu_pct"] = _r1(100.0 * (1 - (i2 - i1) / max(t2 - t1, 1)))
    m["cpu_count"] = os.cpu_count()
    m["load1"] = _r1(os.getloadavg()[0])
    mi = {}
    with open("/proc/meminfo") as f:
        for line in f:
            k, v = line.split(":", 1)
            mi[k] = int(v.split()[0])  # кБ
    total, avail = mi["MemTotal"], mi.get("MemAvailable", mi["MemFree"])
    m["mem_total_mb"] = total // 1024
    m["mem_used_mb"] = (total - avail) // 1024
    m["mem_pct"] = _r1(100.0 * (total - avail) / total)
    st = mi.get("SwapTotal", 0)
    m["swap_pct"] = _r1(100.0 * (st - mi.get("SwapFree", 0)) / st) if st else 0.0
    with open("/proc/uptime") as f:
        m["uptime_s"] = int(float(f.read().split()[0]))
    try:
        with open("/sys/class/thermal/thermal_zone0/temp") as f:
            m["temp_c"] = _r1(int(f.read()) / 1000)
    except OSError:
        m["temp_c"] = None
    temps = {}
    base = "/sys/class/hwmon"
    for d in sorted(os.listdir(base)) if os.path.isdir(base) else []:
        try:
            with open(f"{base}/{d}/name") as f:
                name = f.read().strip()
            with open(f"{base}/{d}/temp1_input") as f:
                temps.setdefault(name, _r1(int(f.read()) / 1000))
        except OSError:
            continue
    m["temps"] = temps
    m["throttled"] = None
    if shutil.which("vcgencmd"):
        try:
            rc, out, _ = _run(["vcgencmd", "get_throttled"])
            if rc == 0 and "=" in out:
                m["throttled"] = out.split("=", 1)[1]
        except (OSError, subprocess.SubprocessError):
            pass
    osname = platform.system()
    try:
        with open("/etc/os-release") as f:
            for line in f:
                if line.startswith("PRETTY_NAME="):
                    osname = line.split("=", 1)[1].strip().strip('"')
    except OSError:
        pass
    m["os"] = f"{osname}, ядро {platform.release()}"
    return m


# ---------- метрики Windows ----------

def _windows_metrics(cfg):
    from ctypes import wintypes
    k32 = ctypes.windll.kernel32
    m = {}

    def times():
        idle, kern, user = wintypes.FILETIME(), wintypes.FILETIME(), wintypes.FILETIME()
        k32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kern), ctypes.byref(user))
        f = lambda t: (t.dwHighDateTime << 32) | t.dwLowDateTime
        return f(idle), f(kern) + f(user)  # kernel включает idle

    i1, t1 = times()
    time.sleep(0.5)
    i2, t2 = times()
    m["cpu_pct"] = _r1(100.0 * (1 - (i2 - i1) / max(t2 - t1, 1)))
    m["cpu_count"] = os.cpu_count()
    m["load1"] = None

    class MEMSTAT(ctypes.Structure):
        _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

    ms = MEMSTAT()
    ms.dwLength = ctypes.sizeof(MEMSTAT)
    k32.GlobalMemoryStatusEx(ctypes.byref(ms))
    m["mem_total_mb"] = ms.ullTotalPhys // 2**20
    m["mem_used_mb"] = (ms.ullTotalPhys - ms.ullAvailPhys) // 2**20
    m["mem_pct"] = _r1(100.0 * (ms.ullTotalPhys - ms.ullAvailPhys) / ms.ullTotalPhys)
    m["swap_pct"] = None
    k32.GetTickCount64.restype = ctypes.c_ulonglong
    m["uptime_s"] = int(k32.GetTickCount64() // 1000)
    m["temp_c"] = None  # температура CPU в Windows без драйверов/прав администратора недоступна
    m["temps"] = {}
    m["throttled"] = None
    m["os"] = f"Windows {platform.release()} ({platform.version()})"
    return m


def _nvidia_gpu():
    exe = shutil.which("nvidia-smi") or r"C:\Windows\System32\nvidia-smi.exe"
    if not (shutil.which("nvidia-smi") or os.path.exists(exe)):
        return None
    try:
        rc, out, _ = _run([exe, "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu,power.draw",
                           "--format=csv,noheader,nounits"])
    except (OSError, subprocess.SubprocessError):
        return None
    if rc != 0 or not out:
        return None
    p = [x.strip() for x in out.splitlines()[0].split(",")]

    def num(s):
        try:
            return float(s)
        except ValueError:
            return None

    used, total = num(p[2]), num(p[3])
    return {"name": p[0], "util_pct": num(p[1]), "mem_used_mb": used, "mem_total_mb": total,
            "mem_pct": _r1(100.0 * used / total) if used is not None and total else None,
            "temp_c": num(p[4]), "power_w": _r1(num(p[5]))}


def _disks(cfg):
    res = {}
    for name, path in (cfg.get("disks") or {}).items():
        try:
            u = shutil.disk_usage(path)
            res[name] = {"path": path, "pct": _r1(100.0 * u.used / max(u.used + u.free, 1)),  # как df: резерв root не считается свободным
                         "free_gb": _r1(u.free / 1e9), "total_gb": _r1(u.total / 1e9)}
        except OSError as e:
            res[name] = {"path": path, "pct": None, "free_gb": None, "total_gb": None, "error": str(e)[:80]}
    return res


# ---------- проверки сервисов ----------

def _dig(obj, path):
    for part in path.split("."):
        if isinstance(obj, list):
            idx = int(part)
            obj = obj[idx] if idx < len(obj) else None
        elif isinstance(obj, dict):
            obj = obj.get(part)
        else:
            return None
        if obj is None:
            return None
    return obj


def _check_http(c):
    req = urllib.request.Request(c["url"], headers={"User-Agent": "botty-status"})
    with urllib.request.urlopen(req, timeout=c.get("timeout", 3)) as r:
        body = r.read(65536)
        detail = ""
        if c.get("json_field"):
            v = _dig(json.loads(body), c["json_field"])
            detail = "" if v is None else str(v)
            if v is None and c.get("empty_detail"):
                detail = c["empty_detail"]
        return r.status < 400, detail


def _check_tcp(c):
    with socket.create_connection((c.get("host", "127.0.0.1"), int(c["port"])), timeout=c.get("timeout", 3)):
        return True, ""


def _check_systemd(c):
    rc, out, _ = _run(["systemctl", "is-active", c["unit"]])
    return out == "active", out


def _docker_states(cfg):
    """Состояния контейнеров. На berry агент не в группе docker: файл пишет root-таймер (botty-status-docker)."""
    f = cfg.get("docker_state_file")
    lines = []
    if f and os.path.exists(f):
        age = time.time() - os.path.getmtime(f)
        if age > 1800:
            raise RuntimeError(f"файл состояния Docker устарел ({int(age // 60)} мин)")
        with open(f) as fh:
            lines = fh.read().splitlines()
    else:
        rc, out, err = _run(["docker", "ps", "-a", "--format", "{{.Names}}\t{{.State}}\t{{.Status}}"])
        if rc != 0:
            raise RuntimeError(err[:80] or "docker недоступен")
        lines = out.splitlines()
    st = {}
    for line in lines:
        p = line.split("\t")
        if len(p) >= 3:
            st[p[0]] = (p[1], p[2])
    return st


def _check_docker(c, cfg, cache):
    if "docker" not in cache:
        cache["docker"] = _docker_states(cfg)
    s = cache["docker"].get(c["container"])
    if not s:
        return False, "нет контейнера"
    state, status = s
    ok = state == "running" and "unhealthy" not in status and "Restarting" not in status
    return ok, status


def _check_hailo(c):
    """Hailo-8/10 в PCIe: устройство найдено, питание D0, /dev/hailo* есть. Ускоритель не открывается (занят hailo-ollama)."""
    base = "/sys/bus/pci/devices"
    for d in os.listdir(base):
        try:
            with open(f"{base}/{d}/vendor") as f:
                if f.read().strip() != "0x1e60":
                    continue
            ps = ""
            if os.path.exists(f"{base}/{d}/power_state"):
                with open(f"{base}/{d}/power_state") as f:
                    ps = f.read().strip()
            dev = [x for x in os.listdir("/dev") if x.startswith("hailo")]
            ok = bool(dev) and ps in ("", "D0")
            return ok, f"{ps or '?'}, {','.join(dev) or 'нет /dev/hailo*'}"
        except OSError:
            continue
    return False, "устройство не найдено"


def _check_command(c):
    rc, out, err = _run(c["cmd"], timeout=c.get("timeout", 5))
    return rc == 0, (out or err).splitlines()[0][:80] if (out or err) else f"rc={rc}"


def _check_process(c):
    """Запущен ли процесс: image — имя exe на Windows (claude.exe), имя процесса на Linux."""
    img = c["image"]
    if WINDOWS:
        rc, out, _ = _run(["tasklist", "/FI", f"IMAGENAME eq {img}", "/FO", "CSV", "/NH"])
        n = sum(1 for line in out.splitlines() if line.lower().startswith(f'"{img.lower()}"'))
    else:
        rc, out, _ = _run(["pgrep", "-x", img])
        n = len(out.split())
    return n > 0, (f"запущен ({n})" if n else c.get("empty_detail", "не запущен"))


def _one_check(c, cfg, cache):
    t0 = time.monotonic()
    try:
        kind = c["type"]
        if kind == "http":
            ok, detail = _check_http(c)
        elif kind == "tcp":
            ok, detail = _check_tcp(c)
        elif kind == "systemd":
            ok, detail = _check_systemd(c)
        elif kind == "docker":
            ok, detail = _check_docker(c, cfg, cache)
        elif kind == "hailo":
            ok, detail = _check_hailo(c)
        elif kind == "command":
            ok, detail = _check_command(c)
        elif kind == "process":
            ok, detail = _check_process(c)
        else:
            ok, detail = False, f"неизвестный тип {kind}"
    except Exception as e:  # проверка не должна ронять агента
        ok, detail = False, f"{type(e).__name__}: {e}"[:100]
    return {"ok": bool(ok), "detail": str(detail)[:100], "ms": int((time.monotonic() - t0) * 1000)}


def collect(cfg):
    checks = cfg.get("checks") or []
    cache = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
        fut = {c["name"]: ex.submit(_one_check, c, cfg, cache) for c in checks if c["type"] != "docker"}
        m = _windows_metrics(cfg) if WINDOWS else _linux_metrics(cfg)
        res_checks = {n: f.result() for n, f in fut.items()}
    for c in checks:  # docker — последовательно, один вызов на все контейнеры
        if c["type"] == "docker":
            res_checks[c["name"]] = _one_check(c, cfg, cache)
    res_checks = {c["name"]: res_checks[c["name"]] for c in checks}  # порядок как в конфиге
    m["disks"] = _disks(cfg)
    m["gpu"] = _nvidia_gpu() if cfg.get("gpu") == "nvidia" else None
    w = cfg.get("warn") or {}
    warnings = []
    for name, d in m["disks"].items():
        if d["pct"] is not None and d["pct"] >= w.get("disk_pct", 90):
            warnings.append(f"диск {name}: {d['pct']:.0f}%")
    if m.get("temp_c") is not None and m["temp_c"] >= w.get("temp_c", 75):
        warnings.append(f"температура {m['temp_c']:.0f} °C")
    if m["mem_pct"] >= w.get("mem_pct", 90):
        warnings.append(f"память {m['mem_pct']:.0f}%")
    if m.get("throttled") not in (None, "0x0"):
        warnings.append(f"троттлинг/питание {m['throttled']}")
    g = m["gpu"]
    if g and g.get("temp_c") is not None and g["temp_c"] >= w.get("gpu_temp_c", 83):
        warnings.append(f"GPU {g['temp_c']:.0f} °C")
    failed = [n for n, r in res_checks.items() if not r["ok"]]
    warnings += [f"не работает: {n}" for n in failed]
    m.update({
        "host": cfg["host"], "agent_version": AGENT_VERSION,
        "time": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "checks": res_checks, "checks_total": len(res_checks),
        "checks_ok": len(res_checks) - len(failed),
        "warnings": warnings, "problems": len(warnings),
    })
    return m


# ---------- действия (S17) ----------

_last_action = {}


def _log_action(cfg, ip, aid, res):
    path = cfg.get("action_log")
    if not path:
        return
    path = os.path.expandvars(path)
    try:
        line = json.dumps({"time": dt.datetime.now().isoformat(timespec="seconds"), "ip": ip,
                           "id": aid, **res}, ensure_ascii=False)
        with open(path, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


def run_action(cfg, aid):
    """Выполнить действие из конфига. Возвращает (http_code, ответ)."""
    a = (cfg.get("actions") or {}).get(aid)
    if not a:
        return 404, {"ok": False, "id": aid, "detail": "нет такого действия"}
    now = time.monotonic()
    gap = float(a.get("min_interval_s", 10))
    if now - _last_action.get(aid, -1e9) < gap:
        return 429, {"ok": False, "id": aid, "detail": f"повтор не раньше чем через {gap:.0f} с"}
    _last_action[aid] = now
    cmd = [os.path.expandvars(x) for x in a["cmd"]]
    cwd = os.path.expandvars(a["cwd"]) if a.get("cwd") else None
    try:
        if a.get("detached"):  # окна и долгие программы: запустить и не ждать
            p = subprocess.Popen(cmd, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, close_fds=True,
                                 creationflags=DETACHED | (NO_WINDOW if a.get("hide_window") else 0),
                                 start_new_session=not WINDOWS)
            return 200, {"ok": True, "id": aid, "pid": p.pid, "detail": "запущено"}
        r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                           timeout=a.get("timeout", 60), creationflags=NO_WINDOW)
        out = ((r.stdout or "") + (r.stderr or "")).strip().splitlines()
        return 200, {"ok": r.returncode == 0, "id": aid, "rc": r.returncode,
                     "detail": (out[-1] if out else "")[:200]}
    except subprocess.TimeoutExpired:
        return 200, {"ok": False, "id": aid, "detail": "таймаут"}
    except OSError as e:
        return 200, {"ok": False, "id": aid, "detail": f"{type(e).__name__}: {e}"[:200]}


# ---------- HTTP ----------

def make_handler(cfg, activity=None):
    token = cfg["token"]
    allow = set(cfg.get("allow") or [])

    class Handler(BaseHTTPRequestHandler):
        server_version = "botty-status/" + AGENT_VERSION

        def log_message(self, fmt, *args):
            pass

        def _send(self, code, obj):
            b = json.dumps(obj, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def _allowed(self):
            ip = self.client_address[0]
            return not allow or ip in allow or ip.startswith("127.") or ip == "::1"

        def _authed(self):
            auth = self.headers.get("Authorization", "")
            return hmac.compare_digest(auth.encode(), f"Bearer {token}".encode())

        def do_GET(self):
            if not self._allowed():
                return self._send(403, {"error": "forbidden"})
            if self.path == "/health":
                return self._send(200, {"ok": True, "host": cfg["host"]})
            url = urllib.parse.urlsplit(self.path)
            if activity and url.path == "/activity":
                if not self._authed():
                    return self._send(401, {"error": "unauthorized"})
                since = urllib.parse.parse_qs(url.query).get("since", ["0"])[0]
                if not (since.isascii() and since.isdigit() and len(since) < 16):
                    return self._send(400, {"error": "since"})
                return self._send(200, activity.query(int(since)))
            if self.path not in ("/status", "/actions"):
                return self._send(404, {"error": "not found"})
            if not self._authed():
                return self._send(401, {"error": "unauthorized"})
            if self.path == "/actions":
                acts = cfg.get("actions") or {}
                return self._send(200, {k: v.get("title", k) for k, v in acts.items()})
            self._send(200, collect(cfg))

        def do_POST(self):
            if not self._allowed():
                return self._send(403, {"error": "forbidden"})
            if not self.path.startswith("/action/"):
                return self._send(404, {"error": "not found"})
            if not self._authed():
                return self._send(401, {"error": "unauthorized"})
            aid = self.path[len("/action/"):]
            code, res = run_action(cfg, aid)
            _log_action(cfg, self.client_address[0], aid, res)
            self._send(code, res)

    return Handler


def load_cfg(path):
    with open(path, encoding="utf-8-sig") as f:
        cfg = json.load(f)
    if len(str(cfg.get("token", ""))) < 24:
        raise SystemExit("token в конфиге короче 24 символов")
    for k in ("host",):
        if not cfg.get(k):
            raise SystemExit(f"нет {k} в конфиге")
    return cfg


def main():
    if len(sys.argv) < 2:
        raise SystemExit("usage: botty_status.py <config.json> [--once]")
    cfg = load_cfg(sys.argv[1])
    if "--once" in sys.argv:  # для проверки: печать сводки и выход
        print(json.dumps(collect(cfg), ensure_ascii=False, indent=2))
        return
    activity = None
    if WINDOWS and cfg.get("activity"):
        from botty_activity import ActivityTracker  # отдельный файл: нужен только на ПК с учётом окон
        activity = ActivityTracker(cfg["activity"]).start()
    srv = ThreadingHTTPServer((cfg.get("bind", "0.0.0.0"), int(cfg.get("port", 8300))), make_handler(cfg, activity))
    srv.daemon_threads = True
    srv.serve_forever()


if __name__ == "__main__":
    main()
