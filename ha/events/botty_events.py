#!/usr/bin/env python3
"""Botty Home S18: обработчик афиши событий (работает в контейнере HA на berry).

Раз в 10 минут (command_line-сенсор HA) или кнопкой:
  1. берет файлы из inbox/ (*.json или *.md с блоком ```json), формат — AGENTS-EVENTS.md;
  2. проверяет события, склеивает дубликаты с уже известными (state/events.json);
  3. прошедшие события уносит в archive/ГГГГ-ММ.jsonl;
  4. пишет <www>/events.json для страницы афиши (/local/botty-events/index.html);
  5. печатает короткую сводку JSON для sensor.botty_events.

Только стандартная библиотека, без сети: ссылки проверяет сборщик на N02.
Ключи: --root, --www, --raw-days, --max-events, --now (для тестов).
Скрыть/вернуть событие (кнопка на странице → script.botty_events_hide → shell_command):
  --hide <id>, --unhide <id>. Скрытое лежит в state/hidden.json и не возвращается при новых сборах:
  совпадение по ссылке + дате или по названию + городу (без даты — повтор события тоже скрыт).
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import time
import unicodedata
try:
    import fcntl
except ImportError:  # Windows (тесты)
    fcntl = None
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

CATEGORIES = ("cinema", "concert", "expo", "festival", "theatre", "kids", "sport", "activity", "other")
TOPICS = ("it", "electronics", "games", "boardgames", "weapons", "knives", "outdoor", "fishing",
          "minerals", "diy", "science", "auto", "fantasy", "music", "food", "art", "history", "hobby")
CATEGORY_ALIASES = {
    "movie": "cinema", "film": "cinema", "kino": "cinema", "exhibition": "expo", "fair": "expo",
    "targi": "expo", "convention": "expo", "museum": "expo", "theater": "theatre", "standup": "theatre",
    "stand-up": "theatre", "children": "kids", "family": "kids", "workshop": "activity",
}
TOPIC_ALIASES = {"tourism": "outdoor", "travel": "outdoor", "videogames": "games", "gaming": "games",
                 "board_games": "boardgames", "guns": "weapons", "shooting": "weapons", "maker": "diy",
                 "comics": "fantasy", "cosplay": "fantasy", "cars": "auto", "minerals_gems": "minerals"}
LODZ_NAMES = {"lodz", "łódź", "лодзь"}
MIN_AGE_S = 10           # файл берется не раньше 10 с после последней записи
MAX_FILE_BYTES = 1_000_000
MAX_PER_FILE = 400
MAX_AHEAD_DAYS = 400
NEW_DAYS = 7
STALE_DAYS = 9           # нет новых данных дольше — предупреждение в сводке
HIDE_KEEP_DAYS = 400     # скрытое помнится столько дней
ID_RE = re.compile(r"^[0-9a-f]{12}$")

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
COUNTRY_RE = re.compile(r"^[A-Z]{2}$")
FENCE_RE = re.compile(r"```(?:json)?\s*\n(.*?)```", re.S)


# ---------- утилиты ----------

def fold(s: str) -> str:
    """Нижний регистр без диакритики (Łódź -> lodz)."""
    s = (s or "").strip().lower().replace("ł", "l")
    s = unicodedata.normalize("NFKD", s)
    return "".join(c for c in s if not unicodedata.combining(c))


def norm_title(s: str) -> str:
    return re.sub(r"[^0-9a-zа-яё]+", "", fold(s))


def norm_url(u: str) -> str:
    p = urlsplit(u.strip())
    q = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True)
         if not k.lower().startswith(("utm_", "fbclid", "gclid"))]
    path = p.path.rstrip("/") or "/"
    host = p.netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    return urlunsplit(("https", host, path, urlencode(q), ""))


def clean_text(v, limit: int) -> str:
    s = re.sub(r"\s+", " ", str(v or "")).strip()
    s = s.replace("<", "‹").replace(">", "›")
    return s if len(s) <= limit else s[: limit - 1].rstrip() + "…"


def parse_date(v) -> dt.date | None:
    if not isinstance(v, str) or not DATE_RE.match(v.strip()):
        return None
    try:
        return dt.date.fromisoformat(v.strip())
    except ValueError:
        return None


def area_of(city: str, country: str) -> str:
    if fold(city) in {fold(n) for n in LODZ_NAMES}:
        return "lodz"
    return "pl" if country == "PL" else "abroad"


def write_json_atomic(path: str, data) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".tmp-")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)


# ---------- проверка события ----------

def validate_event(raw, today: dt.date) -> tuple[dict | None, str | None]:
    """(событие, None) или (None, причина). Прошедшее событие — (None, 'past')."""
    if not isinstance(raw, dict):
        return None, "событие не объект"
    errs = []
    title = clean_text(raw.get("title"), 140)
    if not title:
        errs.append("нет title")
    url = str(raw.get("url") or "").strip()
    if not re.match(r"^https?://[^\s/]+\.[^\s]+$", url):
        errs.append("url должен начинаться с http:// или https://")
    start = parse_date(raw.get("start"))
    if not start:
        errs.append("start должен быть ГГГГ-ММ-ДД")
    end = parse_date(raw.get("end")) if raw.get("end") else None
    if raw.get("end") and not end:
        errs.append("end должен быть ГГГГ-ММ-ДД")
    city = clean_text(raw.get("city"), 60)
    if not city:
        errs.append("нет city")
    country = str(raw.get("country") or "").strip().upper()
    if not COUNTRY_RE.match(country):
        errs.append("country — код из 2 букв (PL, DE, CZ…)")
    cat = fold(str(raw.get("category") or ""))
    cat = CATEGORY_ALIASES.get(cat, cat)
    if cat not in CATEGORIES:
        errs.append("category: " + "/".join(CATEGORIES))
    summary = clean_text(raw.get("summary"), 300)
    if not summary:
        errs.append("нет summary")
    if errs:
        return None, f"«{title or '?'}»: " + "; ".join(errs)
    if end and end < start:
        end = None
    last_day = end or start
    if last_day < today:
        return None, "past"
    if start > today + dt.timedelta(days=MAX_AHEAD_DAYS):
        return None, f"«{title}»: дата дальше {MAX_AHEAD_DAYS} дней"
    topics = []
    for t in raw.get("topics") or []:
        t = fold(str(t))
        t = TOPIC_ALIASES.get(t, t)
        if t in TOPICS and t not in topics:
            topics.append(t)
    time_s = str(raw.get("time") or "").strip()
    image = str(raw.get("image") or "").strip()
    ev = {
        "title": title,
        "url": url,
        "start": start.isoformat(),
        "end": end.isoformat() if end and end != start else None,
        "time": time_s if TIME_RE.match(time_s) else None,
        "city": city,
        "country": country,
        "area": area_of(city, country),
        "venue": clean_text(raw.get("venue"), 80) or None,
        "category": cat,
        "topics": topics,
        "kids": bool(raw.get("kids")) or cat == "kids",
        "price": clean_text(raw.get("price"), 40) or None,
        "summary": summary,
        "image": image if image.startswith("https://") and len(image) < 600 else None,
        "link_ok": raw.get("link_ok") is not False,
    }
    return ev, None


# ---------- разбор файла ----------

def parse_file(path: str) -> tuple[str, list]:
    """(имя агента, список сырых событий). Исключение ValueError — файл целиком ошибочный."""
    if os.path.getsize(path) > MAX_FILE_BYTES:
        raise ValueError("файл больше 1 МБ")
    with open(path, encoding="utf-8-sig") as f:
        text = f.read()
    if path.endswith(".md"):
        m = FENCE_RE.search(text)
        if not m:
            raise ValueError("в .md нет блока ```json")
        text = m.group(1)
    try:
        data = json.loads(text)
    except ValueError as e:
        raise ValueError(f"не JSON: {e}") from None
    agent = ""
    if isinstance(data, dict):
        agent = str(data.get("agent") or "")
        data = data.get("events")
    if not isinstance(data, list):
        raise ValueError("нужен список events")
    if not data:
        raise ValueError("список events пуст")
    agent = clean_text(agent, 40) or os.path.splitext(os.path.basename(path))[0][:40]
    return agent, data[:MAX_PER_FILE]


# ---------- состояние ----------

class Store:
    def __init__(self, events: list[dict]):
        self.events = events
        self.by_url: dict[str, dict] = {}
        self.by_title: dict[str, dict] = {}
        for ev in events:
            self._index(ev)

    @staticmethod
    def keys(ev: dict) -> tuple[str, str]:
        return (norm_url(ev["url"]) + "|" + ev["start"],
                norm_title(ev["title"]) + "|" + ev["start"] + "|" + fold(ev["city"]))

    def _index(self, ev: dict) -> None:
        ku, kt = self.keys(ev)
        self.by_url[ku] = ev
        self.by_title[kt] = ev

    def merge(self, ev: dict, agent: str, now_iso: str) -> str:
        """'added' или 'updated'."""
        ku, kt = self.keys(ev)
        old = self.by_url.get(ku) or self.by_title.get(kt)
        if old is None:
            ev["id"] = stable_id(ev)
            ev["sources"] = [agent]
            ev["first_seen"] = now_iso
            ev["last_seen"] = now_iso
            self.events.append(ev)
            self._index(ev)
            return "added"
        for k, v in ev.items():
            if k in ("title", "url", "start"):
                continue
            if v not in (None, "", []):
                old[k] = v
        if not old.get("image") and ev.get("image"):
            old["image"] = ev["image"]
        if agent not in old["sources"]:
            old["sources"].append(agent)
        old["last_seen"] = now_iso
        self._index(old)
        return "updated"


def stable_id(ev: dict) -> str:
    return hashlib.sha1(Store.keys(ev)[0].encode()).hexdigest()[:12]


def hide_keys(ev: dict) -> list[str]:
    """Ключи, по которым новое событие считается скрытым владельцем."""
    return [Store.keys(ev)[0], "t:" + norm_title(ev["title"]) + "|" + fold(ev["city"])]


def hidden_path(root: str) -> str:
    return os.path.join(root, "state", "hidden.json")


def load_hidden(root: str) -> list[dict]:
    items = load_json(hidden_path(root), {}).get("items")
    return items if isinstance(items, list) else []


def load_json(path: str, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


# ---------- основной цикл ----------

def run(root: str, www: str, now: dt.datetime, raw_days: int = 30, max_events: int = 1500) -> dict:
    today = now.date()
    now_iso = now.replace(microsecond=0).isoformat()
    for d in ("inbox", "rejected", "processed", "archive", "state"):
        os.makedirs(os.path.join(root, d), exist_ok=True)
    state_path = os.path.join(root, "state", "events.json")
    state = load_json(state_path, {"events": [], "agents": {}, "last_added": None})
    store = Store(state.get("events") or [])
    agents = state.get("agents") or {}
    hidden = [h for h in load_hidden(root)
              if h.get("hidden_at", "") >= (now - dt.timedelta(days=HIDE_KEEP_DAYS)).isoformat()]
    hidden_keys = {k for h in hidden for k in h.get("keys") or []}
    added = updated = skipped_hidden = 0
    rejected_now = []
    inbox = os.path.join(root, "inbox")
    waiting = 0
    for name in sorted(os.listdir(inbox)):
        path = os.path.join(inbox, name)
        if name.startswith(".") or not os.path.isfile(path) or not name.endswith((".json", ".md")):
            continue
        if time.time() - os.path.getmtime(path) < MIN_AGE_S:
            waiting += 1
            continue
        reasons = []
        good = 0
        try:
            agent, raws = parse_file(path)
            for raw in raws:
                ev, why = validate_event(raw, today)
                if why == "past":
                    continue
                if why:
                    reasons.append(why)
                    continue
                if hidden_keys.intersection(hide_keys(ev)):
                    skipped_hidden += 1
                    good += 1
                    continue
                if store.merge(ev, agent, now_iso) == "added":
                    added += 1
                else:
                    updated += 1
                good += 1
            agents[agent] = {"last_file": now_iso, "events": good}
        except (ValueError, OSError, UnicodeDecodeError) as e:
            reasons.insert(0, str(e))
        day_dir = os.path.join(root, "processed", today.isoformat())
        if reasons:
            rej = os.path.join(root, "rejected", name)
            shutil.move(path, rej)
            with open(rej + ".reason.txt", "w", encoding="utf-8") as f:
                f.write(f"{now_iso}\nпринято событий: {good}\n" + "\n".join(reasons[:200]) + "\n")
            rejected_now.append({"file": name, "accepted": good, "reason": reasons[0][:200]})
            if good:
                os.makedirs(day_dir, exist_ok=True)
                shutil.copy2(rej, os.path.join(day_dir, name))
        else:
            os.makedirs(day_dir, exist_ok=True)
            shutil.move(path, os.path.join(day_dir, name))
    if added:
        state["last_added"] = now_iso

    # прошедшие → архив
    keep, gone = [], []
    for ev in store.events:
        last_day = parse_date(ev.get("end") or ev["start"]) or today
        (gone if last_day < today else keep).append(ev)
    for ev in gone:
        month = ev["start"][:7]
        with open(os.path.join(root, "archive", f"{month}.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps(ev, ensure_ascii=False) + "\n")
    keep.sort(key=lambda e: (e["start"], e.get("time") or "", e["title"]))
    if len(keep) > max_events:
        keep = keep[:max_events]

    # уборка старых сырых файлов
    cutoff = time.time() - raw_days * 86400
    for sub in ("processed", "rejected"):
        base = os.path.join(root, sub)
        for dirpath, dirnames, filenames in os.walk(base, topdown=False):
            for fn in filenames:
                p = os.path.join(dirpath, fn)
                try:
                    if os.path.getmtime(p) < cutoff:
                        os.remove(p)
                except OSError:
                    pass
            if dirpath != base and not os.listdir(dirpath):
                os.rmdir(dirpath)

    state = {"events": keep, "agents": agents, "last_added": state.get("last_added")}
    write_json_atomic(state_path, state)
    write_json_atomic(hidden_path(root), {"items": hidden})

    new_cut = (now - dt.timedelta(days=NEW_DAYS)).replace(microsecond=0).isoformat()
    week_end = today + dt.timedelta(days=7)
    img_use: dict = {}
    for ev in keep:
        if ev.get("image"):
            img_use[ev["image"]] = img_use.get(ev["image"], 0) + 1
    public = []
    for ev in keep:
        e = {k: v for k, v in ev.items() if k not in ("last_seen",) and v not in (None, [], False)}
        if ev.get("link_ok") is False:
            e["link_ok"] = False
        if img_use.get(ev.get("image"), 0) > 1:  # одна картинка на разных событиях — это логотип сайта
            e.pop("image", None)
        e["new"] = ev.get("first_seen", "") >= new_cut
        public.append(e)
    counts = {"lodz": 0, "pl": 0, "abroad": 0}
    for ev in keep:
        counts[ev["area"]] = counts.get(ev["area"], 0) + 1
    lodz_week = [e for e in keep if e["area"] == "lodz" and parse_date(e["start"]) <= week_end]
    rejected_files = sorted(f for f in os.listdir(os.path.join(root, "rejected")) if not f.endswith(".reason.txt"))
    last_added = state.get("last_added")
    stale = (not last_added) or last_added < (now - dt.timedelta(days=STALE_DAYS)).isoformat()
    meta = {"updated": now_iso, "last_added": last_added, "total": len(keep), "counts": counts,
            "agents": agents, "stale": stale, "sites": load_sites(root)}
    hidden_public = [{k: h.get(k) for k in ("id", "title", "start", "end", "city", "url", "hidden_at")}
                     for h in sorted(hidden, key=lambda h: h.get("hidden_at", ""), reverse=True)]
    write_json_atomic(os.path.join(www, "events.json"),
                      {"meta": meta, "events": public, "hidden": hidden_public})
    return {
        "total": len(keep),
        "updated": now_iso,
        "last_added": last_added,
        "stale": stale,
        "counts": counts,
        "lodz_week": len(lodz_week),
        "new": sum(1 for e in public if e["new"]),
        "added_now": added,
        "updated_now": updated,
        "archived_now": len(gone),
        "hidden_count": len(hidden),
        "skipped_hidden_now": skipped_hidden,
        "inbox_waiting": waiting,
        "rejected_now": rejected_now,
        "rejected_files": rejected_files[-10:],
        "rejected_count": len(rejected_files),
        "agents": agents,
        "next_lodz": [{"title": e["title"], "start": e["start"], "time": e.get("time"),
                       "venue": e.get("venue"), "url": e["url"]} for e in lodz_week[:8]],
    }


def set_hidden(root: str, www: str, now: dt.datetime, event_id: str, hide: bool) -> dict:
    """Скрыть (hide=True) или вернуть событие по id, затем обычный проход run()."""
    if not ID_RE.match(event_id or ""):
        raise ValueError("id события — 12 символов 0-9a-f")
    os.makedirs(os.path.join(root, "state"), exist_ok=True)
    state_path = os.path.join(root, "state", "events.json")
    state = load_json(state_path, {"events": [], "agents": {}, "last_added": None})
    events = state.get("events") or []
    hidden = load_hidden(root)
    now_iso = now.replace(microsecond=0).isoformat()
    if hide:
        ev = next((e for e in events if e.get("id") == event_id), None)
        if ev is None:
            if any(h.get("id") == event_id for h in hidden):
                return run(root, www, now)
            raise ValueError(f"нет события {event_id}")
        events.remove(ev)
        hidden.append({"id": event_id, "keys": hide_keys(ev), "title": ev["title"], "start": ev["start"],
                       "end": ev.get("end"), "city": ev["city"], "url": ev["url"], "hidden_at": now_iso,
                       "event": ev})
        note = f"скрыто: {ev['title']}"
    else:
        h = next((x for x in hidden if x.get("id") == event_id), None)
        if h is None:
            raise ValueError(f"нет скрытого события {event_id}")
        hidden.remove(h)
        ev = h.get("event")
        if isinstance(ev, dict) and not any(e.get("id") == event_id for e in events):
            events.append(ev)  # прошедшее run() сразу унесет в архив
        note = f"возвращено: {h.get('title')}"
    state["events"] = events
    write_json_atomic(state_path, state)
    write_json_atomic(hidden_path(root), {"items": hidden})
    out = run(root, www, now)
    out["note"] = note
    return out


SITE_RE = re.compile(r"^https?://[A-Za-z0-9.-]+\.[A-Za-z]{2,}(/[^\s\"'<>`]*)?$")
SCOPES = ("all", "lodz", "weekly")
MAX_SITES = 60


def sites_path(root: str) -> str:
    # в корне шары: сборщик на N02 читает его гостем (писать туда по шаре нельзя, только через HA)
    return os.path.join(root, "sites.json")


def load_sites(root: str) -> list[dict]:
    items = load_json(sites_path(root), {}).get("sites")
    return items if isinstance(items, list) else []


def set_site(root: str, www: str, now: dt.datetime, url: str, scope: str, add: bool) -> dict:
    """Добавить или убрать сайт, который сборщик обязательно просматривает."""
    url = (url or "").strip()
    if len(url) > 300 or not SITE_RE.match(url):
        raise ValueError("адрес сайта: http(s)://домен/путь, без пробелов и кавычек")
    scope = scope if scope in SCOPES else "all"
    sites = [x for x in load_sites(root) if norm_url(x.get("url", "")) != norm_url(url)]
    if add:
        if len(sites) >= MAX_SITES:
            raise ValueError(f"не больше {MAX_SITES} сайтов")
        sites.append({"url": url, "scope": scope, "added_at": now.replace(microsecond=0).isoformat()})
    write_json_atomic(sites_path(root), {"sites": sites})
    out = run(root, www, now)
    out["note"] = ("добавлен: " if add else "убран: ") + url
    return out


class Lock:
    """Один проход за раз: сенсор HA и кнопка «скрыть» могут сработать одновременно."""
    def __init__(self, root: str):
        self.path = os.path.join(root, "state", ".lock")
        self.f = None

    def __enter__(self):
        if fcntl:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            self.f = open(self.path, "a")
            fcntl.flock(self.f, fcntl.LOCK_EX)
        return self

    def __exit__(self, *exc):
        if self.f:
            fcntl.flock(self.f, fcntl.LOCK_UN)
            self.f.close()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default="/config/botty/events")
    ap.add_argument("--www", default="/config/www/botty-events")
    ap.add_argument("--raw-days", type=int, default=30)
    ap.add_argument("--max-events", type=int, default=1500)
    ap.add_argument("--now", help="ISO-время для тестов")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--hide", metavar="ID", help="скрыть событие (id из events.json)")
    g.add_argument("--unhide", metavar="ID", help="вернуть скрытое событие")
    g.add_argument("--add-site", metavar="URL", help="добавить сайт для сборщика")
    g.add_argument("--remove-site", metavar="URL", help="убрать сайт")
    ap.add_argument("--scope", default="all", help="для --add-site: all, lodz (задания Лодзи), weekly (выставки и концерты)")
    a = ap.parse_args(argv)
    now = dt.datetime.fromisoformat(a.now) if a.now else dt.datetime.now()
    rc = 0
    try:
        with Lock(a.root):
            if a.hide or a.unhide:
                out = set_hidden(a.root, a.www, now, a.hide or a.unhide, bool(a.hide))
            elif a.add_site or a.remove_site:
                out = set_site(a.root, a.www, now, a.add_site or a.remove_site, a.scope, bool(a.add_site))
            else:
                out = run(a.root, a.www, now, a.raw_days, a.max_events)
    except Exception as e:  # сенсор должен получить JSON даже при сбое
        out = {"total": 0, "error": f"{type(e).__name__}: {e}"[:300], "updated": now.isoformat()}
        rc = 1 if (a.hide or a.unhide or a.add_site or a.remove_site) else 0
    print(json.dumps(out, ensure_ascii=False))
    return rc


if __name__ == "__main__":
    sys.exit(main())
