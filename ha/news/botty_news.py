#!/usr/bin/env python3
"""Botty Home S16: дайджест новостей для Home Assistant.

Агенты кладут найденные новости в <root>/inbox/ (формат: AGENTS-NEWS.md, один или несколько
блоков "--- шапка YAML --- текст" в файле). Скрипт:
  1) проверяет файлы, плохие переносит в rejected/ с причиной;
  2) склеивает дубликаты по нормализованному url;
  3) хранит свежие новости в state/active.json, старые (keep-days) переносит в archive/ГГГГ-ММ.jsonl;
  4) исходные файлы переносит в processed/ГГГГ-ММ-ДД/, через raw-days удаляет (и rejected/ тоже);
  5) пишет digest.json и печатает его в stdout (для command_line сенсора HA);
  6) пишет archive_view.json — заголовки архива за 90 дней по неделям (вкладка «Архив»);
  7) картинки новостей (S19, школа): файлы из inbox/img/, названные в поле images, переносит в --www
     (config/www/botty-news, адрес /local/botty-news/), через raw-days удаляет.

Только стандартная библиотека Python 3.11+, работает внутри контейнера HA.
Запуск: python3 botty_news.py --root /config/botty/news [--keep-days 14] [--raw-days 30]
        [--www /config/www/botty-news] [--keep-days-school 7]
"""
from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import fcntl
import hashlib
import json
import os
import re
import shutil
import sys
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

FORMAT_VERSION = 1
CATEGORIES = ("security", "ai", "tech", "school", "other")
SEVERITIES = ("critical", "high", "medium", "low")
SEV_RANK = {s: i for i, s in enumerate(SEVERITIES)}
SECTIONS = ("ours", "security", "ai", "tech", "school", "other")
MAX_TITLE = 160
MAX_SUMMARY = 600
MAX_LIST = 10
MAX_FILE_BYTES = 512 * 1024
MIN_AGE_SECONDS = 10  # файл, который еще пишется по SMB, не трогаем
MAX_IMAGES = 8
IMAGE_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}\.(png|jpe?g|gif|webp)$")
WWW_PREFIX = "/local/botty-news/img/"
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,40}$")
KEY_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_-]*)\s*:(.*)$")
TRACKING_PARAMS = re.compile(r"^(utm_.*|fbclid|gclid|mc_cid|mc_eid|ref|ref_src|igshid|yclid)$", re.I)


class BlockError(ValueError):
    pass


# ---------------------------------------------------------------- разбор файлов

def _unquote(v: str) -> str:
    v = v.strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        inner = v[1:-1]
        return inner.replace('\\"', '"') if v[0] == '"' else inner.replace("''", "'")
    # комментарий YAML после значения: "high   # пояснение"
    m = re.search(r"\s+#", v)
    return v[: m.start()].rstrip() if m else v


def _split_flow_list(v: str) -> list[str]:
    inner = v.strip()[1:-1]
    items, cur, quote = [], "", None
    for ch in inner:
        if quote:
            if ch == quote:
                quote = None
            cur += ch
        elif ch in "\"'":
            quote = ch
            cur += ch
        elif ch == ",":
            items.append(cur)
            cur = ""
        else:
            cur += ch
    items.append(cur)
    return [_unquote(i) for i in items if i.strip()]


def parse_front_matter(lines: list[str]) -> dict:
    """Плоский YAML: key: value, key: [a, b], key:\n  - a\n  - b. Ничего не исполняет."""
    data: dict = {}
    key = None
    for raw in lines:
        line = raw.rstrip()
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        m = KEY_RE.match(line)
        if m and not raw[:1].isspace():
            key, val = m.group(1).strip().lower(), m.group(2).strip()
            v = _unquote(val)
            if v.startswith("[") and v.endswith("]"):
                data[key] = _split_flow_list(v)
            elif val == "":
                data[key] = []
            else:
                data[key] = v
            continue
        s = line.strip()
        if s.startswith("- ") and key is not None and isinstance(data.get(key), list):
            data[key].append(_unquote(s[2:]))
            continue
        raise BlockError(f"непонятная строка в шапке: {line.strip()[:60]!r}")
    return data


def split_blocks(text: str) -> list[tuple[dict, str]]:
    """Делит файл на блоки (шапка, текст). Новый блок начинается со строки '---',
    за которой идет строка 'ключ: значение' и позже закрывающая '---'."""
    text = text.lstrip("﻿").replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")
    n = len(lines)

    def opens_block(i: int) -> int | None:
        """Если на строке i начинается шапка — индекс закрывающей '---', иначе None."""
        if lines[i].strip() != "---":
            return None
        j = i + 1
        while j < n and not lines[j].strip():
            j += 1
        if j >= n or not KEY_RE.match(lines[j]):
            return None
        for k in range(j, n):
            if lines[k].strip() == "---":
                return k
        return None

    blocks: list[tuple[dict, str]] = []
    i = 0
    while i < n and not lines[i].strip():
        i += 1
    if i < n and lines[i].strip().startswith("```"):  # агент обернул ответ в ```
        lines = [ln for ln in lines if not ln.strip().startswith("```")]
        n = len(lines)
        i = 0
        while i < n and not lines[i].strip():
            i += 1
    if i >= n:
        raise BlockError("пустой файл")
    while i < n:
        close = opens_block(i)
        if close is None:
            raise BlockError(f"строка {i + 1}: ожидалось начало блока '---' и шапка")
        fm = parse_front_matter(lines[i + 1 : close])
        j = close + 1
        body: list[str] = []
        while j < n and opens_block(j) is None:
            body.append(lines[j])
            j += 1
        blocks.append((fm, "\n".join(body).strip()))
        i = j
    return blocks


# ---------------------------------------------------------------- проверка

def normalize_url(url: str) -> str:
    p = urlsplit(url.strip())
    query = urlencode([(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True)
                       if not TRACKING_PARAMS.match(k)])
    path = p.path.rstrip("/") or "/"
    return urlunsplit((p.scheme.lower(), p.netloc.lower(), path, query, ""))


def _as_list(v) -> list[str]:
    if v is None or v == "":
        return []
    if isinstance(v, str):
        v = [x for x in re.split(r"[,\s]+", v) if x]
    return [str(x).strip().lower().replace(" ", "-") for x in v if str(x).strip()][:MAX_LIST]


def _clip(s: str, limit: int) -> str:
    s = re.sub(r"\s+", " ", s).strip()
    return s if len(s) <= limit else s[: limit - 1].rstrip() + "…"


def validate(fm: dict, body: str) -> dict:
    errors = []
    title = str(fm.get("title", "")).strip()
    url = str(fm.get("url", "")).strip()
    category = str(fm.get("category", "")).strip().lower()
    severity = str(fm.get("severity", "")).strip().lower()
    source = str(fm.get("source", "")).strip().lower()
    if not title:
        errors.append("нет title")
    if not re.match(r"^https?://[^\s/]+\.[^\s]+$", url):
        errors.append("url должен начинаться с http:// или https://")
    if category not in CATEGORIES:
        errors.append(f"category должна быть одной из: {', '.join(CATEGORIES)}")
    if category == "security" and severity not in SEVERITIES:
        errors.append(f"для security нужна severity: {', '.join(SEVERITIES)}")
    elif severity and severity not in SEVERITIES:
        errors.append(f"severity должна быть одной из: {', '.join(SEVERITIES)}")
    if not SLUG_RE.match(source):
        errors.append("source: короткое имя латиницей, например chatgpt")
    if not body:
        errors.append("нет текста после шапки")
    published = str(fm.get("published", "")).strip()
    if published:
        try:
            published = dt.date.fromisoformat(published[:10]).isoformat()
        except ValueError:
            errors.append("published: дата ГГГГ-ММ-ДД")
    if errors:
        raise BlockError("; ".join(errors))
    update = str(fm.get("update", "")).strip().lower() in ("true", "yes", "1", "да")
    images = fm.get("images") or []
    images = [images] if isinstance(images, str) else images
    images = [str(x).strip() for x in images if IMAGE_RE.match(str(x).strip())][:MAX_IMAGES]
    return {
        "title": _clip(title, MAX_TITLE),
        "url": url,
        "category": category,
        "severity": severity or None,
        "affects": _as_list(fm.get("affects")),
        "tags": _as_list(fm.get("tags")),
        "cve": [c.upper() for c in _as_list(fm.get("cve"))],
        "sources": [source],
        "published": published or None,
        "summary": _clip(body, MAX_SUMMARY),
        "update": update,
        "images": images,
    }


# ---------------------------------------------------------------- хранилище

def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0)


def _iso(t: dt.datetime) -> str:
    return t.isoformat().replace("+00:00", "Z")


def _parse_iso(s: str) -> dt.datetime:
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))


def _read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default


def _write_json(path: Path, data) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def _move(src: Path, dest: Path) -> Path:
    """Переносит файл и ставит текущее время: срок хранения считается от обработки."""
    shutil.move(str(src), dest)
    os.utime(dest, None)
    return dest


def _unique_dest(dest_dir: Path, name: str) -> Path:
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / name
    k = 2
    while dest.exists():
        stem, dot, ext = name.partition(".")
        dest = dest_dir / f"{stem}-{k}{dot}{ext}"
        k += 1
    return dest


class Store:
    def __init__(self, root: Path, keep_days: int, raw_days: int, seen_days: int,
                 www: Path | None = None, keep_days_school: int | None = None):
        self.root = root
        self.www = www
        self.keep_days_school = keep_days if keep_days_school is None else keep_days_school
        self.keep_days, self.raw_days, self.seen_days = keep_days, raw_days, seen_days
        for d in ("inbox", "rejected", "processed", "archive", "state"):
            (root / d).mkdir(parents=True, exist_ok=True)
        self.active_path = root / "state" / "active.json"
        self.seen_path = root / "state" / "seen.json"
        self.log_path = root / "state" / "log.json"
        self.active: dict[str, dict] = {i["id"]: i for i in _read_json(self.active_path, [])}
        self.seen: dict[str, str] = _read_json(self.seen_path, {})  # id -> found_at (уже в архиве)
        self.log: list[dict] = _read_json(self.log_path, [])
        self.stats = {"files": 0, "added": 0, "merged": 0, "updated": 0, "duplicates": 0,
                      "rejected_files": 0, "rejected_blocks": 0, "archived": 0, "deleted_raw": 0}

    # --- приём одной новости
    def ingest(self, item: dict, now: dt.datetime) -> str:
        key = normalize_url(item["url"])
        item_id = hashlib.sha1(key.encode()).hexdigest()[:16]
        is_update = item.pop("update")
        item["images"] = self._place_images(item.get("images") or [])
        cur = self.active.get(item_id)
        if cur is None and item_id in self.seen and not is_update:
            self.stats["duplicates"] += 1
            return "duplicate"
        if cur is None:
            item.update(id=item_id, found_at=_iso(now), updated_at=None)
            self.active[item_id] = item
            self.stats["added"] += 1
            return "added"
        for s in item["sources"]:
            if s not in cur["sources"]:
                cur["sources"].append(s)
        for f in ("affects", "tags", "cve"):
            cur[f] = list(dict.fromkeys(cur[f] + item[f]))[:MAX_LIST]
        cur["images"] = list(dict.fromkeys(cur.get("images", []) + item["images"]))[:MAX_IMAGES]
        if is_update:
            for f in ("title", "summary", "severity", "category", "published"):
                if item.get(f):
                    cur[f] = item[f]
            cur["updated_at"] = _iso(now)
            self.stats["updated"] += 1
            return "updated"
        if cur.get("severity") and item.get("severity") and \
                SEV_RANK[item["severity"]] < SEV_RANK[cur["severity"]]:
            cur["severity"] = item["severity"]  # берём более высокую критичность
        self.stats["merged"] += 1
        return "merged"

    # --- картинки (S19)
    def _place_images(self, names: list[str]) -> list[str]:
        """Переносит inbox/img/<name> в www/img/. Возвращает имена, которые там есть."""
        if self.www is None:
            return []
        dest_dir = self.www / "img"
        dest_dir.mkdir(parents=True, exist_ok=True)
        out = []
        for name in names:
            src, dest = self.root / "inbox" / "img" / name, dest_dir / name
            if src.is_file() and not dest.exists():
                shutil.move(str(src), dest)
                os.utime(dest, None)
            elif src.is_file():
                src.unlink()
            if dest.is_file():
                out.append(name)
        return out

    # --- обработка inbox
    def process_inbox(self, now: dt.datetime) -> None:
        inbox = self.root / "inbox"
        day_dir = self.root / "processed" / now.date().isoformat()
        for path in sorted(inbox.iterdir()):
            if not path.is_file() or path.name.startswith(".") or path.suffix.lower() != ".md":
                continue
            if now.timestamp() - path.stat().st_mtime < MIN_AGE_SECONDS:
                continue
            self.stats["files"] += 1
            try:
                if path.stat().st_size > MAX_FILE_BYTES:
                    raise BlockError(f"файл больше {MAX_FILE_BYTES // 1024} КБ")
                text = path.read_text(encoding="utf-8")
                blocks = split_blocks(text)
            except (BlockError, UnicodeDecodeError) as e:
                self._reject(path, [f"файл: {e}"], now)
                continue
            good, bad = [], []
            for n, (fm, body) in enumerate(blocks, 1):
                try:
                    good.append(validate(fm, body))
                except BlockError as e:
                    title = str(fm.get("title", ""))[:60]
                    bad.append(f"блок {n} ({title!r}): {e}")
            for item in good:
                self.ingest(item, now)
            if bad:
                self.stats["rejected_blocks"] += len(bad)
                self._reject(path, bad, now, partial=len(good))
            else:
                _move(path, _unique_dest(day_dir, path.name))

    def _reject(self, path: Path, reasons: list[str], now: dt.datetime, partial: int = 0) -> None:
        dest = _move(path, _unique_dest(self.root / "rejected", path.name))
        head = f"Принято блоков: {partial}. Отклонено:" if partial else "Файл отклонен:"
        dest.with_name(dest.name + ".reason.txt").write_text(
            head + "\n" + "\n".join(f"- {r}" for r in reasons) + "\n", encoding="utf-8")
        if not partial:
            self.stats["rejected_files"] += 1
        self.log.append({"at": _iso(now), "file": dest.name, "reasons": reasons[:5]})
        self.log = self.log[-30:]

    # --- архив и уборка
    def archive_old(self, now: dt.datetime) -> None:
        def expired(it: dict) -> bool:
            days = self.keep_days_school if it.get("category") == "school" else self.keep_days
            return _parse_iso(it["found_at"]) < now - dt.timedelta(days=days)

        for item_id in [i for i, it in self.active.items() if expired(it)]:
            item = self.active.pop(item_id)
            month = item["found_at"][:7]
            with open(self.root / "archive" / f"{month}.jsonl", "a", encoding="utf-8") as f:
                f.write(json.dumps(item, ensure_ascii=False) + "\n")
            self.seen[item_id] = item["found_at"]
            self.stats["archived"] += 1
        seen_limit = now - dt.timedelta(days=self.seen_days)
        self.seen = {k: v for k, v in self.seen.items() if _parse_iso(v) >= seen_limit}

    def cleanup_raw(self, now: dt.datetime) -> None:
        limit = now.timestamp() - self.raw_days * 86400
        bases = [self.root / "processed", self.root / "rejected", self.root / "inbox" / "img"]
        if self.www is not None:
            bases.append(self.www / "img")
        for base in bases:
            if not base.exists():
                continue
            for p in sorted(base.rglob("*"), reverse=True):
                if p.is_file() and p.stat().st_mtime < limit:
                    if self.www is not None and base == self.www / "img" and self._image_in_use(p.name):
                        continue
                    p.unlink()
                    self.stats["deleted_raw"] += 1
                elif p.is_dir() and not any(p.iterdir()):
                    p.rmdir()

    def _image_in_use(self, name: str) -> bool:
        return any(name in it.get("images", []) for it in self.active.values())

    def save(self) -> None:
        _write_json(self.active_path, list(self.active.values()))
        _write_json(self.seen_path, self.seen)
        _write_json(self.log_path, self.log)

    # --- дайджест для HA
    def digest(self, now: dt.datetime, per_section: int) -> dict:
        def sort_key(it):
            sev = SEV_RANK.get(it.get("severity") or "", len(SEVERITIES))
            fresh = it.get("updated_at") or it["found_at"]
            return (sev, _neg_ts(fresh))

        sections: dict[str, list] = {s: [] for s in SECTIONS}
        for it in self.active.values():
            sec = "ours" if it["affects"] else it["category"]
            sections[sec].append(it)
        out = {}
        for sec, items in sections.items():
            if sec in ("ours", "security"):
                items.sort(key=sort_key)
            else:
                items.sort(key=lambda it: _neg_ts(it.get("updated_at") or it["found_at"]))
            out[sec] = [_compact(it) for it in items[:per_section]]
        rejected = sorted(p.name for p in (self.root / "rejected").glob("*.md"))
        return {
            "format": FORMAT_VERSION,
            "updated": _iso(now),
            "keep_days": self.keep_days,
            "total": len(self.active),
            "counts": {s: len(sections[s]) for s in SECTIONS},
            "inbox_waiting": sum(1 for p in (self.root / "inbox").glob("*.md")),
            "rejected": rejected[-10:],
            "rejected_count": len(rejected),
            "last_run": self.stats,
            **out,
        }


def _neg_ts(s: str) -> float:
    return -_parse_iso(s).timestamp()


def _compact(it: dict) -> dict:
    d = {k: it[k] for k in ("title", "url", "category", "summary") if it.get(k)}
    d["date"] = (it.get("published") or it["found_at"][:10])
    d["src"] = ", ".join(it["sources"])
    for k in ("severity", "affects", "cve", "updated_at"):
        if it.get(k):
            d[k] = it[k]
    if it.get("images"):
        d["images"] = [WWW_PREFIX + n for n in it["images"]]
    if it.get("category") == "school" and it.get("tags"):
        d["tags"] = it["tags"]
    return d


CAT_ICON = {"security": "🛡️", "ai": "🤖", "tech": "💻", "school": "🏫", "other": "📰"}


def archive_view(root: Path, now: dt.datetime, days: int = 90, limit: int = 300,
                 keep_days: int = 14) -> dict:
    """Заголовки из archive/ за `days` дней по неделям (новые сверху) для вкладки «Архив»."""
    since = now - dt.timedelta(days=days)
    months = set()
    m = dt.date(since.year, since.month, 1)
    while m <= now.date():
        months.add(m.strftime("%Y-%m"))
        m = (m.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
    items = []
    for month in sorted(months):
        path = root / "archive" / f"{month}.jsonl"
        if not path.exists():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                it = json.loads(line)
                if _parse_iso(it["found_at"]) >= since:
                    items.append(it)
            except (ValueError, KeyError):
                continue
    items.sort(key=lambda it: it["found_at"], reverse=True)
    total = len(items)
    weeks: list[dict] = []
    for it in items[:limit]:
        day = _parse_iso(it["found_at"]).date()
        start = day - dt.timedelta(days=day.weekday())
        label = f"{start:%d.%m}–{start + dt.timedelta(days=6):%d.%m.%Y}"
        if not weeks or weeks[-1]["w"] != label:
            weeks.append({"w": label, "items": []})
        weeks[-1]["items"].append({
            "t": _clip(it["title"], 110),
            "u": it["url"],
            "i": CAT_ICON.get(it.get("category"), "📰"),
            "d": f"{dt.date.fromisoformat(it.get('published') or str(day)):%d.%m}",
            **({"s": it["severity"]} if it.get("severity") else {}),
        })
    for w in weeks:
        w["n"] = len(w["items"])
    return {"updated": _iso(now), "days": days, "keep_days": keep_days, "total": total,
            "shown": min(total, limit), "weeks": weeks}


@contextlib.contextmanager
def locked(root: Path):
    root.mkdir(parents=True, exist_ok=True)
    with open(root / ".lock", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def run(root: Path, keep_days=14, raw_days=30, seen_days=90, per_section=30,
        now: dt.datetime | None = None, archive_days=90, archive_limit=300,
        www: Path | None = None, keep_days_school: int | None = None) -> dict:
    now = now or _now()
    with locked(root):
        store = Store(root, keep_days, raw_days, seen_days, www, keep_days_school)
        store.process_inbox(now)
        store.archive_old(now)
        store.cleanup_raw(now)
        store.save()
        digest = store.digest(now, per_section)
        _write_json(root / "digest.json", digest)
        _write_json(root / "archive_view.json", archive_view(root, now, archive_days, archive_limit, keep_days))
    return digest


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", type=Path, required=True)
    ap.add_argument("--keep-days", type=int, default=14, help="сколько дней новость на дашборде")
    ap.add_argument("--raw-days", type=int, default=30, help="сколько дней хранить исходные файлы")
    ap.add_argument("--seen-days", type=int, default=90, help="сколько помнить url из архива")
    ap.add_argument("--per-section", type=int, default=30, help="новостей на раздел в HA")
    ap.add_argument("--archive-days", type=int, default=90, help="за сколько дней заголовки во вкладке «Архив»")
    ap.add_argument("--archive-limit", type=int, default=300, help="максимум заголовков во вкладке «Архив»")
    ap.add_argument("--www", type=Path, help="куда класть картинки (config/www/botty-news); без него картинки не берутся")
    ap.add_argument("--keep-days-school", type=int, help="сколько дней школьная новость на дашборде (по умолчанию = --keep-days)")
    ap.add_argument("--quiet", action="store_true", help="не печатать дайджест")
    a = ap.parse_args(argv)
    digest = run(a.root, a.keep_days, a.raw_days, a.seen_days, a.per_section,
                 archive_days=a.archive_days, archive_limit=a.archive_limit,
                 www=a.www, keep_days_school=a.keep_days_school)
    if not a.quiet:
        json.dump(digest, sys.stdout, ensure_ascii=False, separators=(",", ":"))
        sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
