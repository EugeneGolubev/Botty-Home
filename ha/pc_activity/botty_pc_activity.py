#!/usr/bin/env python3
"""Botty Home S21: журнал активного окна ПК для Home Assistant (ADR-023).

Каждую минуту (command_line сенсор) забирает новые отрезки у botty-status (GET /activity), хранит их в
<root>/activity.db и печатает JSON: что сейчас, итоги дня, лента, «не разобрано», итоги прошлых дней.
ПК выключен — печатает то, что уже накоплено. Подробные отрезки живут keep_days, итоги дней — дольше.

<root>/config.json (0600, вне git): url, token, keep_days, tz. Правила: rules.json рядом со скриптом (общие)
и <root>/rules.local.json (выбор владельца из HA, важнее общих).
Запуск: botty_pc_activity.py --root DIR [--no-fetch]
        botty_pc_activity.py --root DIR --assign <id> --category <название>
Только стандартная библиотека Python 3.11+.
"""
import argparse
import contextlib
import datetime as dt
import hashlib
import json
import re
import sqlite3
import sys
import time
import urllib.request
import zoneinfo
from pathlib import Path

LABELS = {"chess": "Шахматы", "allowed": "Разрешённое", "game": "Игра", "video": "Видео", "study": "Учёба",
          "chat": "Общение", "system": "Система", "unknown": "Не разобрано"}
BY_LABEL = {v: k for k, v in LABELS.items()}
SPECIAL = {"locked": "Экран заблокирован", "sleep": "Сон или выключен", "stopped": "Нет данных"}
# "stopped" = пробел, когда агент не писал. Из-за быстрого запуска Windows его не отличить от обычного
# выключения (TS-015), поэтому подпись нейтральная «Нет данных», а не «учёт отключали».
PASSIVE_OK = ("game", "video")  # геймпад и просмотр не дают ввода мыши/клавиатуры: простоем не считаем
BROWSERS = ("chrome.exe", "msedge.exe", "firefox.exe", "opera.exe", "browser.exe", "brave.exe", "vivaldi.exe")
BROWSER_TAIL = re.compile(r"\s+[-–—]\s+(Google Chrome|(Личный|Personal|Рабочий|Work|Профиль \d+|Profile \d+)?\s*[-–—]?\s*"
                          r"Microsoft\S* Edge|Mozilla Firefox|Opera( GX)?|Brave|Vivaldi|Yandex\s?Browser|"
                          r"Яндекс[ .]?Браузер)( \([^)]*\)| Private Browsing)?$", re.I)
MIN = 60_000
SWITCH_GAP = 10 * MIN   # «ушёл из шахмат в игру», если между ними меньше 10 минут
ONLINE_AFTER = 180      # с без ответа агента


def site_title(title):
    t = BROWSER_TAIL.sub("", title.replace("\u200b", "")).strip()
    t = re.sub(r"\s+(and \d+ more pages?|и ещё \d+ страниц\w*|и еще \d+ страниц\w*)$", "", t, flags=re.I)
    return re.sub(r"^\(\d+\+?\)\s*", "", t)


def unknown_key(exe, title):
    """По чему запомнить выбор: для браузера — хвост заголовка (обычно имя сайта), иначе программа."""
    if exe not in BROWSERS:
        return "exe", exe
    return "title", re.split(r"\s+[-–—|·]\s+", site_title(title))[-1].strip().lower()


def key_id(key):
    return hashlib.sha1("\0".join(key).encode()).hexdigest()[:8]


class Rules:
    def __init__(self, shared, local):
        self.local = local
        self.shared = [(r["category"], {e.lower() for e in r.get("exe", [])},
                        re.compile("|".join(r["title"]), re.I) if r.get("title") else None,
                        r.get("where", "any")) for r in shared]

    def classify(self, exe, title, game_dir):
        browser = exe in BROWSERS
        t = site_title(title) if browser else title
        kind, val = unknown_key(exe, title)
        for r in self.local:
            if r["by"] == kind and r["value"] == val:
                return r["category"]
        for cat, exes, rx, where in self.shared:
            if exe in exes:
                return cat
            if rx and where in ("any", "browser" if browser else "app") and rx.search(t):
                return cat
        return "game" if game_dir else "unknown"


def md(s):
    """Заголовок окна — чужой текст: убрать разметку Markdown/HTML/шаблонов."""
    return re.sub(r"[\[\]<>`*_{}|\\]", " ", s).strip()[:80] or "без названия"


def name(exe, title, cat):
    if exe in BROWSERS:
        return md(site_title(title))
    app = exe.removesuffix(".exe")
    return md(title if cat in ("game", "chess") and title else app)


def open_db(root):
    db = sqlite3.connect(root / "activity.db", timeout=20)
    db.execute("CREATE TABLE IF NOT EXISTS seg(id INTEGER PRIMARY KEY, fin INTEGER, kind TEXT, exe TEXT, title TEXT,"
               " idle INTEGER, game_dir INTEGER)")
    db.execute("CREATE TABLE IF NOT EXISTS day(day TEXT PRIMARY KEY, totals TEXT)")
    db.execute("CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT)")
    return db


def fetch(db, cfg):
    since = db.execute("SELECT max(id) FROM seg").fetchone()[0] or 0
    ans = {}
    for _ in range(20):
        req = urllib.request.Request(f"{cfg['url']}/activity?since={since}",
                                     headers={"Authorization": f"Bearer {cfg['token']}"})
        with urllib.request.urlopen(req, timeout=8) as r:
            ans = json.load(r)
        rows = [(int(s["id"]), int(s["end"]), str(s["kind"]), str(s["exe"]), str(s["title"]), int(s["idle"]),
                 int(s["game_dir"])) for s in ans["segments"]]
        db.executemany("INSERT OR REPLACE INTO seg VALUES(?,?,?,?,?,?,?)", rows)
        db.commit()
        if not ans.get("more") or not rows:
            break
        since = rows[-1][0]
    db.execute("INSERT OR REPLACE INTO meta VALUES('last_ok', ?)", (str(int(time.time())),))
    db.commit()
    return ans


def day_bounds(day, tz):
    a = dt.datetime.combine(day, dt.time(), tz)
    b = dt.datetime.combine(day + dt.timedelta(days=1), dt.time(), tz)
    return int(a.timestamp() * 1000), int(b.timestamp() * 1000)


def segments(db, a, b, rules):
    """Отрезки дня с категорией; idle -> простой, кроме игр и видео."""
    for i, fin, kind, exe, title, idle, gd in db.execute(
            "SELECT * FROM seg WHERE fin>? AND id<? ORDER BY id", (a, b)):
        s, e = max(i, a), min(fin, b)
        if kind != "window":
            yield s, e, kind, SPECIAL.get(kind, kind), "", ""
            continue
        cat = rules.classify(exe, title, gd)
        if idle and cat not in PASSIVE_OK:
            yield s, e, "idle", "Нет за компьютером", "", ""
        else:
            yield s, e, cat, name(exe, title, cat), exe, title


def totals(segs):
    t = {}
    for s, e, cat, *_ in segs:
        if cat in LABELS:
            t[cat] = t.get(cat, 0) + e - s
    return {k: round(v / MIN, 1) for k, v in t.items()}


def switches(segs):
    n, chess_end = 0, None
    for s, e, cat, *_ in segs:
        if cat == "chess" and e - s >= 5000:
            chess_end = e
        elif cat == "game" and e - s >= 5000:
            if chess_end is not None and s - chess_end <= SWITCH_GAP:
                n += 1
            chess_end = None
    return n


def timeline(segs, limit=40):
    """Лента дня: подряд идущие отрезки одной категории склеены, мелочь короче 30 с внутри блока не рвёт его."""
    out = []
    for s, e, cat, nm, *_ in segs:
        if cat == "system" or e <= s:
            continue
        if out and out[-1]["c"] == cat and s - out[-1]["e"] < MIN:
            out[-1]["e"] = e
            out[-1]["n"][nm] = out[-1]["n"].get(nm, 0) + e - s
        elif e - s >= 30_000 or cat in ("chess", "game"):
            out.append({"s": s, "e": e, "c": cat, "n": {nm: e - s}})
    return out[-limit:]


def report(db, cfg, rules, ans, now=None):
    try:
        tz = zoneinfo.ZoneInfo(cfg.get("tz", "Europe/Warsaw"))
    except zoneinfo.ZoneInfoNotFoundError:
        tz = dt.datetime.now().astimezone().tzinfo
    now = now or dt.datetime.now(tz)
    today = now.astimezone(tz).date()
    hm = lambda ms: dt.datetime.fromtimestamp(ms / 1000, tz).strftime("%H:%M")
    keep = int(cfg.get("keep_days", 14))

    # итоги вчерашнего дня и раньше: пересчитываем, пока есть отрезки, потом они остаются в таблице day
    first = db.execute("SELECT min(id) FROM seg").fetchone()[0]
    if first:
        d = max(dt.datetime.fromtimestamp(first / 1000, tz).date(), today - dt.timedelta(days=keep - 1))
        while d < today:
            segs = list(segments(db, *day_bounds(d, tz), rules))
            if segs:
                t = totals(segs) | {"switches": switches(segs)}
                db.execute("INSERT OR REPLACE INTO day VALUES(?,?)", (d.isoformat(), json.dumps(t)))
            d += dt.timedelta(days=1)
        db.execute("DELETE FROM seg WHERE fin<?", (day_bounds(today - dt.timedelta(days=keep - 1), tz)[0],))
        db.commit()

    segs = list(segments(db, *day_bounds(today, tz), rules))
    last_ok = db.execute("SELECT v FROM meta WHERE k='last_ok'").fetchone()
    last_ok = int(last_ok[0]) if last_ok else None
    online = last_ok is not None and now.timestamp() - last_ok < ONLINE_AFTER
    line = timeline(segs)
    cur = {"category": "offline", "label": "Не в сети", "name": "", "minutes": 0}
    if online and segs:
        s, e, cat, nm, *_ = segs[-1]
        fresh = now.timestamp() * 1000 - e < ONLINE_AFTER * 1000
        if not fresh:
            cat, nm = "stopped", SPECIAL["stopped"]
        since = line[-1]["s"] if line and line[-1]["c"] == cat and line[-1]["e"] == e else s
        cur = {"category": cat, "label": LABELS.get(cat, nm), "name": nm, "minutes": round((e - since) / MIN)}

    back, seen = [], set()
    for w in (ans or {}).get("windows", []):
        cat = rules.classify(w["exe"], w["title"], w["game_dir"])
        nm = name(w["exe"], w["title"], cat)
        if cat != "system" and nm not in seen and nm != cur["name"]:
            seen.add(nm)
            back.append({"c": LABELS[cat], "n": nm})

    unk = {}
    a = day_bounds(today - dt.timedelta(days=2), tz)[0]
    for s, e, cat, nm, exe, title in segments(db, a, day_bounds(today, tz)[1], rules):
        key = unknown_key(exe, title) if cat == "unknown" else None
        if key and key[1]:
            u = unk.setdefault(key_id(key), {"id": key_id(key), "n": nm, "app": exe, "ms": 0})
            u["ms"] += e - s
    unk = [{**u, "min": round(u.pop("ms") / MIN, 1)} for u in sorted(unk.values(), key=lambda x: -x["ms"])
           if u["ms"] >= 30_000][:15]

    t = totals(segs)
    days = [{"d": d, **json.loads(v)} for d, v in
            db.execute("SELECT * FROM day WHERE day<? ORDER BY day DESC LIMIT 14", (today.isoformat(),))]
    return {
        "category": cur["category"], "label": cur["label"], "name": cur["name"], "minutes": cur["minutes"],
        "online": online, "last_ok": last_ok, "agent_error": (ans or {}).get("error"),
        "background": back[:15], "switches": switches(segs),
        "today": [{"c": k, "n": LABELS[k], "min": round(v)} for k, v in sorted(t.items(), key=lambda x: -x[1])
                  if v >= 0.5],
        "timeline": [{"s": hm(b["s"]), "e": hm(b["e"]), "min": round((b["e"] - b["s"]) / MIN), "c": b["c"],
                      "l": LABELS.get(b["c"], ""), "n": ", ".join(sorted(b["n"], key=lambda x: -b["n"][x])[:3])}
                     for b in reversed(line)],
        "unknown": unk, "days": days,
        "options": [f"{u['id']} · {u['n']}"[:120] for u in unk] or ["—"],
    }


def assign(db, root, rules, ident, category):
    if category not in LABELS or category == "unknown":
        raise SystemExit("нет такой категории")
    for exe, title in db.execute("SELECT DISTINCT exe, title FROM seg WHERE kind='window'"):
        key = unknown_key(exe, title)
        if key[1] and key_id(key) == ident:
            local = [r for r in rules.local if (r["by"], r["value"]) != key]
            local.append({"by": key[0], "value": key[1], "category": category})
            tmp = root / "rules.local.tmp"
            tmp.write_text(json.dumps(local, ensure_ascii=False, indent=1), encoding="utf-8")
            tmp.replace(root / "rules.local.json")
            return
    raise SystemExit("нет такой записи")


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--no-fetch", action="store_true")
    p.add_argument("--assign")
    p.add_argument("--category")
    a = p.parse_args(argv)
    cfg = json.loads((a.root / "config.json").read_text(encoding="utf-8"))
    shared = json.loads((Path(__file__).parent / "rules.json").read_text(encoding="utf-8"))
    lp = a.root / "rules.local.json"
    rules = Rules(shared, json.loads(lp.read_text(encoding="utf-8")) if lp.exists() else [])
    with contextlib.closing(open_db(a.root)) as db:
        if a.assign:
            assign(db, a.root, rules, a.assign, BY_LABEL.get(a.category, a.category))
            return
        ans = None
        if not a.no_fetch:
            try:
                ans = fetch(db, cfg)
            except (OSError, ValueError, KeyError) as e:  # ПК выключен — это обычное дело
                print(f"{type(e).__name__}: {e}", file=sys.stderr)
        print(json.dumps(report(db, cfg, rules, ans), ensure_ascii=False))


if __name__ == "__main__":
    main()
