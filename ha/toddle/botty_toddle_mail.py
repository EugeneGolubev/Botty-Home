#!/usr/bin/env python3
"""Botty Home S19: письма Toddle → дайджест новостей HA (секция «Школа»).

Запускается на N02 под пользователем botty по systemd-таймеру:
  1. читает почтовый ящик владельца по IMAP только на чтение (Gmail, пароль приложения):
     письма Toddle (no-reply@toddleapp.com) — прямые и пересланные вручную;
  2. разбирает письмо: заголовок, автор, дата, класс, текст, ссылка «View … on Toddle», картинки объявления;
  3. сразу скачивает картинки (ссылки в письме подписаны и со временем перестают работать) —
     так же, как их показал бы почтовый клиент; сайт Toddle не открывается;
  4. по желанию (SUMMARY=claude) отдает текст и картинки `claude -p` по подписке с одним инструментом
     Read → короткий пересказ по-русски; иначе пересказ без модели;
  5. кладет картинки в `botty-news/inbox/img/`, затем блок новости в `botty-news/inbox/` (формат
     ha/news/AGENTS-NEWS.md, category: school) через smbclient. Неотправленное уходит при следующем запуске.

Запуск: botty_toddle_mail.py --config /etc/botty-toddle/toddle.env [--dry-run] [--days 14] [--eml файл.eml]
Только стандартная библиотека Python + smbclient (+ claude CLI для пересказа).
"""
from __future__ import annotations

import argparse
import datetime as dt
import email
import email.policy
import email.utils
import hashlib
import imaplib
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from email.message import EmailMessage
from html.parser import HTMLParser
from urllib.parse import urlsplit

log = logging.getLogger("botty-toddle")
UA = "Mozilla/5.0 (X11; Linux aarch64) BottyHome-Mail/1.0"
TODDLE_SENDER = "toddleapp.com"
MAX_IMAGES = 8
MAX_IMAGE_BYTES = 6 * 1024 * 1024
IMG_TYPES = {"image/png": "png", "image/jpeg": "jpg", "image/gif": "gif", "image/webp": "webp"}

DEFAULTS = {
    "IMAP_HOST": "imap.gmail.com",
    "IMAP_USER": "",
    "IMAP_PASSWORD_FILE": "/etc/botty-toddle/imap.password",
    "IMAP_FOLDER": "INBOX",
    "SMB_SHARE": "//192.168.18.161/botty-news",
    "SMB_DIR": "inbox",
    "STATE_DIR": "/var/lib/botty/toddle",
    "SUMMARY": "claude",          # claude | none
    "FOCUS": "",                  # классы/дети, на которых сосредоточить пересказ, например "Year 3"
    "CLAUDE_MODEL": "sonnet",
    "CLAUDE_TIMEOUT": "300",
    "CLAUDE_TOKEN_FILE": "/etc/botty-bridge/claude.token",
    "CLAUDE_BIN": "",
}

KIND_RU = {
    "school announcement": "Объявление школы",
    "class announcement": "Объявление класса",
    "announcement": "Объявление",
}
SUBJECT_PREFIX_RE = re.compile(r"^\s*((fw|fwd|re|aw|wg|odp|pd)\s*:\s*)+", re.I)
# Служебные классы Outlook/Toddle, прилипшие к тексту при пересылке: куски по 12 [a-z0-9] с цифрой
JUNK_TOKEN_RE = re.compile(r"\b(?=[a-z0-9]*\d)(?=[a-z0-9]*[a-z])[a-z0-9]{12,}\b")
JUNK_PREFIX_RE = re.compile(r"^(?:(?=[a-z0-9]{0,11}\d)[a-z0-9]{12})+")
SENT_BY_RE = re.compile(r"Sent by\s+(.+?)\s+(\d{1,2} [A-Z][a-z]{2},? \d{4} at \d{1,2}:\d{2}\s*[AP]M)")
CLASS_RE = re.compile(r"\b(Year|Grade|Class|Nursery|Reception|Kindergarten|KG|MYP|DP)\s*(\d{1,2}[A-Z]?)?\b")
FOOTER_MARKERS = ("Stay connected, informed and involved", "You are receiving this email",
                  "Unsubscribe", "Toddle, East Cheery Lynn Road")


# ---------------------------------------------------------------- настройки

def load_env(path: str | None) -> dict:
    cfg = dict(DEFAULTS)
    if path and os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    cfg[k.strip()] = v.strip()
    return cfg


def read_secret(path: str) -> str:
    try:
        with open(path, encoding="utf-8") as f:
            t = f.read().strip()
    except OSError:
        return ""
    return t.split("=", 1)[1].strip() if t.startswith("CLAUDE_CODE_OAUTH_TOKEN=") else t


# ---------------------------------------------------------------- разбор письма

class _HTML(HTMLParser):
    """Текст, картинки и ссылки из HTML письма."""
    BLOCK = {"p", "div", "br", "tr", "li", "h1", "h2", "h3", "h4", "table", "td", "hr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.images: list[str] = []
        self.links: list[tuple[str, str]] = []
        self._skip = 0
        self._href: str | None = None
        self._atext: list[str] = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("style", "script", "head"):
            self._skip += 1
        elif tag == "img" and a.get("src"):
            self.images.append(a["src"])
        elif tag == "a" and a.get("href"):
            self._href, self._atext = a["href"], []
        if tag in self.BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("style", "script", "head") and self._skip:
            self._skip -= 1
        elif tag == "a" and self._href:
            self.links.append((self._href, " ".join("".join(self._atext).split())))
            self._href = None
        if tag in self.BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if self._skip:
            return
        self.parts.append(data)
        if self._href is not None:
            self._atext.append(data)

    def text(self) -> str:
        return "".join(self.parts)


def _body_parts(msg: EmailMessage) -> tuple[str, str]:
    plain, htm = "", ""
    for part in msg.walk():
        if part.is_multipart() or part.get_content_disposition() == "attachment":
            continue
        ctype = part.get_content_type()
        try:
            content = part.get_content()
        except (LookupError, ValueError):
            content = (part.get_payload(decode=True) or b"").decode("utf-8", "replace")
        if ctype == "text/html" and not htm:
            htm = content
        elif ctype == "text/plain" and not plain:
            plain = content
    return plain, htm


def clean_lines(text: str) -> list[str]:
    out = []
    for line in text.replace("\r", "").split("\n"):
        line = JUNK_PREFIX_RE.sub("", line.strip())
        line = JUNK_TOKEN_RE.sub(" ", line).replace("\u00a0", " ")
        line = " ".join(line.split())
        if line and not re.fullmatch(r"[\[\]<>()|·•\-_ ]+", line):
            out.append(line)
    return out


def is_toddle(msg: EmailMessage, text: str) -> bool:
    frm = str(msg.get("From", "")).lower()
    return TODDLE_SENDER in frm or "via toddle" in text.lower() or "no-reply@toddleapp.com" in text.lower()


def strip_subject(subject: str) -> tuple[str, str]:
    """'FW: School announcement: X' → ('Объявление школы', 'X')."""
    s = SUBJECT_PREFIX_RE.sub("", " ".join(str(subject).split()))
    kind, sep, rest = s.partition(":")
    if sep and kind.strip().lower() in KIND_RU:
        return KIND_RU[kind.strip().lower()], rest.strip()
    if sep and len(kind) <= 40 and rest.strip():
        return kind.strip(), rest.strip()
    return "", s


def _parse_toddle_date(s: str) -> str | None:
    s = re.sub(r"\s+", " ", s.replace(",", "")).strip()
    for fmt in ("%d %b %Y at %I:%M %p", "%A %B %d %Y %I:%M %p", "%B %d %Y %I:%M %p"):
        try:
            return dt.datetime.strptime(s, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def content_images(srcs: list[str]) -> list[str]:
    """Картинки самого объявления: загрузки на cloud.toddleapp.com (не логотипы, значки и аватары)."""
    out = []
    for src in srcs:
        u = src.strip()  # HTMLParser уже раскодировал &amp;
        p = urlsplit(u)
        if p.scheme != "https" or not p.netloc.endswith("toddleapp.com"):
            continue
        if "/uploads/" not in p.path or "/email_templates/" in p.path:
            continue
        if u not in out:
            out.append(u)
    return out[:MAX_IMAGES]


def toddle_link(links: list[tuple[str, str]], plain: str) -> str:
    cands = [h for h, t in links if "web.toddleapp.com" in h and t.lower().startswith("view")]
    cands += [h for h, _ in links if "web.toddleapp.com" in h]
    cands += re.findall(r"https://web\.toddleapp\.com/[^\s<>\]\"]+", plain)
    return cands[0] if cands else ""


def parse_message(msg: EmailMessage) -> dict | None:
    plain, htm = _body_parts(msg)
    hp = _HTML()
    if htm:
        hp.feed(htm)
    raw_text = hp.text() if htm else plain
    if not is_toddle(msg, raw_text + "\n" + plain):
        return None
    lines = clean_lines(raw_text)
    # пересланное письмо: всё до строки "Subject:" — шапка пересылки и предупреждения почты работодателя
    fwd_date = None
    for i, ln in enumerate(lines):
        if ln.lower().startswith("sent:"):
            fwd_date = _parse_toddle_date(ln[5:])
        if ln.lower().startswith(("subject:", "temat:")):
            lines = lines[i + 1:]
            break
    lines = [ln for ln in lines if not ln.upper().startswith(("WARNING:", "CAUTION:", "EXTERNAL"))]
    for i, ln in enumerate(lines):
        if any(m in ln for m in FOOTER_MARKERS):
            lines = lines[:i]
            break
    kind, title = strip_subject(msg.get("Subject", ""))
    flat = " ".join(lines)
    author, published = "", None
    m = SENT_BY_RE.search(flat)
    if m:
        author, published = m.group(1).strip(), _parse_toddle_date(m.group(2))
    if not author:
        fm = re.search(r"From:\s*(.+?)\s+via Toddle", flat) or re.search(r"(.+?)\s+via Toddle", str(msg.get("From", "")))
        author = fm.group(1).strip() if fm else ""
    if not published:
        published = fwd_date
    if not published and msg.get("Date"):
        try:
            published = email.utils.parsedate_to_datetime(msg["Date"]).date().isoformat()
        except (TypeError, ValueError):
            published = None
    classes = []
    rel = flat.rsplit("Related students", 1)
    if len(rel) == 2:
        for cm in CLASS_RE.finditer(rel[1][:300]):
            c = " ".join(x for x in cm.groups() if x)
            if c not in classes:
                classes.append(c)
    body = extract_body(lines, title)
    images = content_images(hp.images + re.findall(r"\[(https://cloud\.toddleapp\.com/[^\]\s]+)\]", plain))
    link = toddle_link(hp.links, plain)
    mid = str(msg.get("Message-ID", "")).strip() or hashlib.sha1((title + str(published)).encode()).hexdigest()
    return {"message_id": mid, "kind": kind, "title": title, "author": author, "published": published,
            "classes": classes, "body": body, "images": images, "link": link}


def extract_body(lines: list[str], title: str) -> str:
    """Текст объявления: строки после последнего повтора заголовка и до 'Sent by'."""
    stop = next((i for i, ln in enumerate(lines) if ln.startswith("Sent by")), len(lines))
    head = lines[:stop]
    start = 0
    for i, ln in enumerate(head):
        if title and title in ln:
            start = i + 1
    body = [ln for ln in head[start:] if not ln.startswith(("[http", "<http", "http"))
            and not re.fullmatch(r"\S+ Int\. School.*|.*Related students.*", ln)]
    text = "\n".join(body).strip()
    return text[:4000]


# ---------------------------------------------------------------- картинки и пересказ

def image_name(url: str, ext: str) -> str:
    p = urlsplit(url)
    return hashlib.sha1((p.netloc + p.path).encode()).hexdigest()[:20] + "." + ext


def download_images(urls: list[str], dest: str, timeout: int = 20) -> list[str]:
    os.makedirs(dest, exist_ok=True)
    names = []
    for url in urls:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                ctype = (r.headers.get("Content-Type") or "").split(";")[0].strip().lower()
                if ctype not in IMG_TYPES:
                    log.warning("не картинка (%s): %s", ctype, urlsplit(url).path[-60:])
                    continue
                data = r.read(MAX_IMAGE_BYTES + 1)
            if len(data) > MAX_IMAGE_BYTES:
                log.warning("картинка больше %d МБ, пропущена", MAX_IMAGE_BYTES // 2**20)
                continue
            name = image_name(url, IMG_TYPES[ctype])
            with open(os.path.join(dest, name), "wb") as f:
                f.write(data)
            names.append(name)
        except (urllib.error.URLError, OSError, ValueError) as e:
            log.warning("картинка не скачалась (%s): %s", e, urlsplit(url).path[-60:])
    return names


def build_prompt(item: dict, image_names: list[str], focus: str) -> str:
    parts = [
        "Ты помогаешь родителю быстро понять школьное объявление из Toddle.",
        "Прочитай текст ниже и картинки (инструментом Read, файлы в текущей папке: "
        + (", ".join(image_names) if image_names else "картинок нет") + ").",
        "Ответь ТОЛЬКО JSON без пояснений: {\"summary\": \"...\"}.",
        "summary — по-русски, 1–3 предложения, до 450 символов: что случилось, что нужно сделать родителю "
        "и к какой дате. Без выдумок: чего нет в объявлении, не пиши. Имена детей не повторяй.",
    ]
    if focus:
        parts.append(f"Семью касается: {focus}. Если это таблица/список (замены, расписание), выпиши только "
                     f"строки для этого, а если их нет — так и скажи.")
    parts += ["", f"Тип: {item['kind'] or '—'}", f"Заголовок: {item['title']}",
              f"Автор: {item['author'] or '—'}", f"Дата: {item['published'] or '—'}",
              f"Классы: {', '.join(item['classes']) or '—'}", "Текст:", item["body"] or "(текста нет, всё на картинках)"]
    return "\n".join(parts)


def call_claude(cfg: dict, prompt: str, workdir: str) -> str:
    exe = cfg.get("CLAUDE_BIN") or shutil.which("claude")
    if not exe:
        raise RuntimeError("claude CLI не найден")
    argv = [exe, "-p", "--tools", "Read", "--allowedTools", "Read",
            "--strict-mcp-config", "--setting-sources", "", "--no-session-persistence",
            "--output-format", "json", "--model", cfg["CLAUDE_MODEL"]]
    env = {k: v for k, v in os.environ.items() if k in ("HOME", "PATH", "LANG", "TMPDIR", "USER")}
    tok = read_secret(cfg["CLAUDE_TOKEN_FILE"]) if cfg.get("CLAUDE_TOKEN_FILE") else ""
    if tok:
        env["CLAUDE_CODE_OAUTH_TOKEN"] = tok
    p = subprocess.run(argv, input=prompt, capture_output=True, text=True, cwd=workdir,
                       env=env, timeout=int(cfg["CLAUDE_TIMEOUT"]))
    try:
        data = json.loads(p.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        raise RuntimeError(f"claude rc={p.returncode}, нет JSON; stderr: {p.stderr[-300:]}") from None
    if data.get("is_error") or p.returncode != 0:
        raise RuntimeError(f"claude ошибка: {str(data.get('result'))[:300]}")
    return str(data.get("result") or "")


def parse_summary(text: str) -> str:
    m = re.search(r"\{.*\}", text, re.S)
    if m:
        try:
            return " ".join(str(json.loads(m.group(0)).get("summary", "")).split())
        except ValueError:
            pass
    return ""


def fallback_summary(item: dict, n_images: int) -> str:
    if item["body"]:
        s = " ".join(item["body"].split())
        return s if len(s) <= 450 else s[:449].rstrip() + "…"
    if n_images:
        return f"Объявление картинками ({n_images} шт.), см. ниже или в Toddle."
    return "Текста в письме нет, откройте объявление в Toddle."


# ---------------------------------------------------------------- блок новости

def _yaml_str(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def slug(s: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")
    return s[:40].strip("-") or "toddle"


def news_block(item: dict, summary: str, images: list[str]) -> str:
    url = item["link"] or ("https://web.toddleapp.com/parent?botty=" +
                           hashlib.sha1(item["message_id"].encode()).hexdigest()[:16])
    title = item["title"] or item["kind"] or "Toddle"
    tags = ["announcement"] + [slug(c) for c in item["classes"]]
    meta = " · ".join(x for x in (item["kind"], item["author"]) if x)
    lines = ["---", f"title: {_yaml_str(title[:150])}", f"url: {url}", "category: school", "source: toddle"]
    if item["published"]:
        lines.append(f"published: {item['published']}")
    lines.append("tags: [" + ", ".join(dict.fromkeys(tags)) + "]")
    if images:
        lines.append("images: [" + ", ".join(images) + "]")
    lines += ["---", (f"{meta}. " if meta else "") + summary.replace("\n", " ")]
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- почта, состояние, доставка

def fetch_messages(cfg: dict, days: int) -> list[EmailMessage]:
    pwd = read_secret(cfg["IMAP_PASSWORD_FILE"])
    if not cfg["IMAP_USER"] or not pwd:
        raise RuntimeError("нет IMAP_USER или пароля приложения (IMAP_PASSWORD_FILE)")
    since = (dt.date.today() - dt.timedelta(days=days)).strftime("%d-%b-%Y")
    out = []
    with imaplib.IMAP4_SSL(cfg["IMAP_HOST"], timeout=60) as im:
        im.login(cfg["IMAP_USER"], pwd)
        typ, _ = im.select(f'"{cfg["IMAP_FOLDER"]}"', readonly=True)
        if typ != "OK":
            raise RuntimeError(f"нет папки {cfg['IMAP_FOLDER']}")
        typ, data = im.search(None, "SINCE", since, "TEXT", '"toddleapp.com"')
        ids = data[0].split() if typ == "OK" and data and data[0] else []
        for num in ids[-100:]:
            typ, parts = im.fetch(num, "(BODY.PEEK[])")  # PEEK — письмо остается непрочитанным
            for p in parts or []:
                if isinstance(p, tuple):
                    out.append(email.message_from_bytes(p[1], policy=email.policy.default))
    return out


class State:
    def __init__(self, path: str, keep_days: int = 90):
        self.path, self.keep_days = path, keep_days
        try:
            with open(path, encoding="utf-8") as f:
                self.seen: dict[str, str] = json.load(f)
        except (OSError, ValueError):
            self.seen = {}

    def key(self, item: dict) -> str:
        return hashlib.sha1((item["link"] or item["message_id"]).encode()).hexdigest()[:20]

    def has(self, item: dict) -> bool:
        return self.key(item) in self.seen

    def add(self, item: dict) -> None:
        self.seen[self.key(item)] = dt.date.today().isoformat()

    def save(self) -> None:
        limit = (dt.date.today() - dt.timedelta(days=self.keep_days)).isoformat()
        self.seen = {k: v for k, v in self.seen.items() if v >= limit}
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.seen, f)
        os.replace(tmp, self.path)


def smb(cfg: dict, cmd: str) -> bool:
    p = subprocess.run(["smbclient", cfg["SMB_SHARE"], "-N", "-c", cmd], capture_output=True, text=True, timeout=120)
    out = p.stdout + p.stderr
    ok = p.returncode == 0 and "NT_STATUS" not in out
    if not ok:
        log.warning("smbclient: %s", out[-300:].replace("\n", " | "))
    return ok


def flush_outbox(cfg: dict) -> int:
    """outbox/<id>/{news.md, img/*} → шара: сначала картинки, потом .md (.tmp + rename)."""
    outbox = os.path.join(cfg["STATE_DIR"], "outbox")
    os.makedirs(outbox, exist_ok=True)
    sent = 0
    for name in sorted(os.listdir(outbox)):
        d = os.path.join(outbox, name)
        md = os.path.join(d, name + ".md")
        if not os.path.isfile(md):
            continue
        img_dir = os.path.join(d, "img")
        imgs = sorted(os.listdir(img_dir)) if os.path.isdir(img_dir) else []
        if imgs:
            subprocess.run(["smbclient", cfg["SMB_SHARE"], "-N", "-c", f'cd "{cfg["SMB_DIR"]}"; mkdir img'],
                           capture_output=True, text=True, timeout=60)  # уже есть — не ошибка
            put = "; ".join(f'put "{os.path.join(img_dir, i)}" "{i}"' for i in imgs)
            if not smb(cfg, f'cd "{cfg["SMB_DIR"]}/img"; {put}'):
                continue
        if smb(cfg, f'cd "{cfg["SMB_DIR"]}"; put "{md}" "{name}.md.tmp"; rename "{name}.md.tmp" "{name}.md"'):
            shutil.rmtree(d)
            sent += 1
    return sent


def stage(cfg: dict, item: dict, block: str, img_src: str, images: list[str]) -> str:
    outbox = os.path.join(cfg["STATE_DIR"], "outbox")
    name = f"{item['published'] or dt.date.today().isoformat()}-toddle-{slug(item['title'])}-{hashlib.sha1(item['message_id'].encode()).hexdigest()[:6]}"
    d = os.path.join(outbox, name)
    os.makedirs(os.path.join(d, "img"), exist_ok=True)
    for n in images:
        shutil.copy(os.path.join(img_src, n), os.path.join(d, "img", n))
    tmp = os.path.join(d, ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(block)
    os.replace(tmp, os.path.join(d, name + ".md"))
    return os.path.join(d, name + ".md")


def handle(cfg: dict, msg: EmailMessage, state: State, summarize: bool) -> str | None:
    item = parse_message(msg)
    if item is None or state.has(item):
        return None
    with tempfile.TemporaryDirectory(prefix="toddle-") as work:
        images = download_images(item["images"], work)
        summary = ""
        if summarize and (item["body"] or images):
            try:
                summary = parse_summary(call_claude(cfg, build_prompt(item, images, cfg.get("FOCUS", "")), work))
            except (RuntimeError, OSError, subprocess.SubprocessError) as e:
                log.warning("пересказ не получился: %s", str(e)[:300])
        summary = summary or fallback_summary(item, len(images))
        path = stage(cfg, item, news_block(item, summary, images), work, images)
    state.add(item)
    log.info("новость: %s (картинок %d) → %s", item["title"][:80], len(images), path)
    return path


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="/etc/botty-toddle/toddle.env")
    ap.add_argument("--days", type=int, default=14, help="за сколько дней смотреть почту")
    ap.add_argument("--eml", action="append", help="разобрать файл .eml вместо почты (отладка)")
    ap.add_argument("--dry-run", action="store_true", help="не отправлять в шару")
    ap.add_argument("--no-summary", action="store_true", help="не вызывать claude")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s", stream=sys.stdout)
    cfg = load_env(a.config)
    if a.dry_run:  # пробный запуск: всё во временный каталог, рабочее состояние и outbox не трогаем
        cfg["STATE_DIR"] = tempfile.mkdtemp(prefix="toddle-dry-")
        log.info("пробный запуск, результат в %s", cfg["STATE_DIR"])
    os.makedirs(cfg["STATE_DIR"], exist_ok=True)
    state = State(os.path.join(cfg["STATE_DIR"], "seen.json"))
    summarize = cfg["SUMMARY"].lower() == "claude" and not a.no_summary
    rc = 0
    try:
        if a.eml:
            msgs = []
            for p in a.eml:
                with open(p, "rb") as f:
                    msgs.append(email.message_from_binary_file(f, policy=email.policy.default))
        else:
            msgs = fetch_messages(cfg, a.days)
        log.info("писем с toddleapp.com: %d", len(msgs))
        for msg in msgs:
            try:
                handle(cfg, msg, state, summarize)
            except Exception as e:  # noqa: BLE001 — одно письмо не должно ронять остальные
                log.error("письмо %s: %s", str(msg.get("Subject", ""))[:60], str(e)[:300])
                rc = 1
    except (imaplib.IMAP4.error, OSError, RuntimeError) as e:
        log.error("почта: %s", str(e)[:300])
        rc = 1
    finally:
        state.save()
    if not a.dry_run:
        log.info("отправлено в шару: %d", flush_outbox(cfg))
        if os.listdir(os.path.join(cfg["STATE_DIR"], "outbox")):
            rc = rc or 1
    return rc


if __name__ == "__main__":
    sys.exit(main())
