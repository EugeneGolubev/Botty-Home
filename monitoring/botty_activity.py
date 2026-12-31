"""Botty Home S21: учёт активного окна Windows для botty-status (ADR-023).

Поток ActivityTracker раз в interval_s смотрит, какое окно на переднем плане, и пишет отрезки в SQLite:
  id (начало, мс UTC), end (мс UTC), kind (window | locked | sleep | stopped), exe, title, idle, game_dir.
Меняется только последняя строка, поэтому сборщик дозапрашивает всё, начиная с последнего известного id:
  GET /activity?since=<id> -> {"now", "current", "windows", "segments", "more"} (с токеном агента).
Не собираем: снимки экрана, нажатия клавиш, адреса сайтов, содержимое окон.
Включается блоком "activity" в конфиге агента: interval_s, idle_s, keep_days, db, no_title.
Только стандартная библиотека; окна видны лишь из сеанса пользователя (задача «при входе», не служба).
"""
import ctypes
import os
import re
import sqlite3
import threading
import time

TITLE_MAX = 200
PAGE = 2000
GAP_MIN_MS = 120_000
# у этих программ в заголовке бывает личное (тема письма, имя собеседника): заголовок не записываем
NO_TITLE = ["outlook.exe", "olk.exe", "thunderbird.exe", "telegram.exe", "whatsapp.exe", "whatsapp.root.exe",
            "signal.exe", "viber.exe", "keepass.exe", "keepassxc.exe", "1password.exe", "bitwarden.exe"]
GAME_DIR = re.compile(r"\\(steamapps\\common|epic games\\(?!launcher)|riot games|xboxgames|gog galaxy\\games|"
                      r"roblox\\versions)\\", re.I)


class WindowsProbe:
    """Окно на переднем плане, видимые окна, время без ввода."""

    def __init__(self):
        from ctypes import wintypes as w
        self.w = w
        u, k = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
        self.u, self.k = u, k
        try:
            self.dwm = ctypes.WinDLL("dwmapi")
            self.dwm.DwmGetWindowAttribute.argtypes = [w.HWND, w.DWORD, ctypes.c_void_p, w.DWORD]
        except OSError:
            self.dwm = None
        u.GetForegroundWindow.restype = w.HWND
        u.GetWindowThreadProcessId.argtypes = [w.HWND, ctypes.POINTER(w.DWORD)]
        u.GetWindowTextW.argtypes = [w.HWND, w.LPWSTR, ctypes.c_int]
        u.IsWindowVisible.argtypes = [w.HWND]
        k.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
        k.OpenProcess.restype = w.HANDLE
        k.CloseHandle.argtypes = [w.HANDLE]
        k.QueryFullProcessImageNameW.argtypes = [w.HANDLE, w.DWORD, w.LPWSTR, ctypes.POINTER(w.DWORD)]
        k.GetTickCount64.restype = ctypes.c_ulonglong
        k.GetTickCount.restype = w.DWORD

        class LASTINPUT(ctypes.Structure):
            _fields_ = [("cbSize", w.UINT), ("dwTime", w.DWORD)]
        self._li = LASTINPUT
        self._enum_t = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
        u.EnumWindows.argtypes = [self._enum_t, w.LPARAM]

    def _window(self, hwnd):
        buf = ctypes.create_unicode_buffer(512)
        self.u.GetWindowTextW(hwnd, buf, 512)
        pid = self.w.DWORD()
        self.u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        path = ""
        h = self.k.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
        if h:
            try:
                p, n = ctypes.create_unicode_buffer(1024), self.w.DWORD(1024)
                if self.k.QueryFullProcessImageNameW(h, 0, p, ctypes.byref(n)):
                    path = p.value
            finally:
                self.k.CloseHandle(h)
        return path, buf.value

    def foreground(self):
        hwnd = self.u.GetForegroundWindow()
        return self._window(hwnd) if hwnd else None

    def idle_s(self):
        li = self._li()
        li.cbSize = ctypes.sizeof(li)
        if not self.u.GetLastInputInfo(ctypes.byref(li)):
            return 0
        return ((self.k.GetTickCount() - li.dwTime) & 0xFFFFFFFF) / 1000

    def boot_ms(self):
        return int(time.time() * 1000) - int(self.k.GetTickCount64())

    def windows(self):
        res = []

        def cb(hwnd, _):
            if self.u.IsWindowVisible(hwnd):
                cloaked = self.w.DWORD()
                if self.dwm:  # свёрнутые в фон UWP «видимы», но скрыты DWM
                    self.dwm.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(cloaked), 4)
                if not cloaked.value:
                    path, title = self._window(hwnd)
                    if title:
                        res.append((path, title))
            return True
        self.u.EnumWindows(self._enum_t(cb), 0)
        return res


class ActivityTracker:
    def __init__(self, cfg, probe=None, clock=None):
        self.interval = float(cfg.get("interval_s", 5))
        self.idle_after = float(cfg.get("idle_s", 300))
        self.keep_ms = int(cfg.get("keep_days", 7)) * 86_400_000
        self.no_title = {x.lower() for x in cfg.get("no_title", NO_TITLE)}
        self.probe = probe or WindowsProbe()
        self.clock = clock or (lambda: int(time.time() * 1000))
        path = os.path.expandvars(cfg.get("db") or r"%USERPROFILE%\botty-status\activity.db")
        self.lock = threading.Lock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.execute("CREATE TABLE IF NOT EXISTS seg(id INTEGER PRIMARY KEY, fin INTEGER, kind TEXT, exe TEXT,"
                        " title TEXT, idle INTEGER, game_dir INTEGER)")
        self.cur = None      # (kind, exe, title, idle, game_dir)
        self.cur_id = None
        self.last = None     # время последнего замера
        self.saved = 0
        self.error = None
        self._mark_restart()

    def _insert(self, start, end, key):
        top_id = self.db.execute("SELECT max(id) FROM seg").fetchone()[0] or 0
        start = max(start, top_id + 1)  # часы перевели назад: id всё равно растут
        self.db.execute("INSERT INTO seg VALUES(?,?,?,?,?,?,?)", (start, max(end, start), *key))
        self.db.commit()
        return start

    def _mark_restart(self):
        """Агент не работал, хотя Windows не перезагружалась: пробел виден как stopped."""
        row = self.db.execute("SELECT max(fin) FROM seg").fetchone()[0]
        now = self.clock()
        if row and self.probe.boot_ms() < row and now - row > GAP_MIN_MS:
            self._insert(row, now, ("stopped", "", "", 0, 0))

    def describe(self, path, title):
        exe = path.rsplit("\\", 1)[-1].lower() or "?"
        t = "" if exe in self.no_title else " ".join(title.split())[:TITLE_MAX]
        return exe, t, int(bool(GAME_DIR.search(path)))

    def sample(self):
        now = self.clock()
        fg = self.probe.foreground()
        exe, title, game = self.describe(*fg) if fg else ("", "", 0)
        if not fg or exe in ("lockapp.exe", "logonui.exe"):
            key = ("locked", "", "", 0, 0)
        else:
            key = ("window", exe, title, int(self.probe.idle_s() >= self.idle_after), game)
        with self.lock:
            if self.last is not None and not 0 <= now - self.last <= max(self.interval * 6000, 30_000):
                self._save(self.last)
                if now - self.last > GAP_MIN_MS:
                    self._insert(self.last, now, ("sleep", "", "", 0, 0))
                self.cur = None
            if key != self.cur:
                if self.cur is not None:
                    self._save(now)
                self.cur, self.cur_id = key, self._insert(now, now, key)
                self.saved = now
            elif now - self.saved >= 30_000:
                self._save(now)
            self.last = now

    def _save(self, end):
        if self.cur_id:
            self.db.execute("UPDATE seg SET fin=max(id, ?) WHERE id=?", (end, self.cur_id))
            self.db.commit()
            self.saved = end

    def cleanup(self):
        with self.lock:
            self.db.execute("DELETE FROM seg WHERE fin<?", (self.clock() - self.keep_ms,))
            self.db.commit()

    def query(self, since=0):
        try:
            wins = sorted({self.describe(p, t) for p, t in self.probe.windows()})[:40]
        except OSError:
            wins = []
        with self.lock:
            if self.cur is not None and self.last:
                self._save(self.last)
            rows = self.db.execute("SELECT * FROM seg WHERE id>=? ORDER BY id LIMIT ?", (since, PAGE + 1)).fetchall()
            cur_id = self.cur_id
        cols = ("id", "end", "kind", "exe", "title", "idle", "game_dir")
        return {"now": self.clock(), "current": cur_id, "error": self.error,
                "windows": [dict(zip(("exe", "title", "game_dir"), x)) for x in wins],
                "segments": [dict(zip(cols, r)) for r in rows[:PAGE]], "more": len(rows) > PAGE}

    def run(self):
        n = 0
        while True:
            try:
                self.sample()
                if n % 720 == 0:
                    self.cleanup()
                self.error = None
            except Exception as e:  # учёт не должен ронять агента
                self.error = f"{type(e).__name__}: {e}"[:200]
            n += 1
            time.sleep(self.interval)

    def start(self):
        threading.Thread(target=self.run, daemon=True, name="activity").start()
        return self
