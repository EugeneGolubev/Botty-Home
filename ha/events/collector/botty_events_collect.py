#!/usr/bin/env python3
"""Botty Home S18: сборщик афиши на N02 (пользователь botty, systemd-таймер).

Для каждого задания из runs.json:
  1. запускает `claude -p` (подписка Claude, ADR-010/013) только с инструментами WebSearch и WebFetch;
     инструкция = AGENTS-EVENTS.md + задание с сегодняшней датой;
  2. берет JSON с событиями из ответа;
  3. открывает каждую ссылку: 404/410 и несуществующие сайты отбрасывает, со страницы берет og:image;
  4. кладет файл в локальный outbox и отправляет его в SMB-шару berry `botty-events/inbox`
     (smbclient, гостевой вход). Неотправленное уходит при следующем запуске.

Запуск: botty_events_collect.py --config /etc/botty-events/events.env [--run lodz] [--dry-run] [--no-check]
Только стандартная библиотека Python + smbclient.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import datetime as dt
import html
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from urllib.parse import urljoin

HERE = os.path.dirname(os.path.abspath(__file__))
log = logging.getLogger("botty-events")
UA = "Mozilla/5.0 (X11; Linux aarch64) BottyHome-Events/1.0"
OG_RE = re.compile(r"<meta[^>]+(?:property|name)=[\"'](?:og:image|twitter:image)(?::src)?[\"'][^>]*>", re.I)
CONTENT_RE = re.compile(r"content=[\"']([^\"']+)[\"']", re.I)
FENCE_RE = re.compile(r"```(?:json)?\s*\n(.*?)```", re.S)

DEFAULTS = {
    "SMB_SHARE": "//192.168.18.161/botty-events",
    "SMB_DIR": "inbox",
    "OUTBOX": "/var/lib/botty/events/outbox",
    "CLAUDE_MODEL": "sonnet",
    "CLAUDE_TIMEOUT": "1500",
    "CLAUDE_TOKEN_FILE": "/etc/botty-bridge/claude.token",
    "CLAUDE_BIN": "",
    "WORKDIR": "/var/lib/botty/events/work",
    "RUNS_FILE": os.path.join(HERE, "runs.json"),
    # установлено: рядом со скриптом; в репозитории: на уровень выше
    "AGENTS_FILE": next((p for p in (os.path.join(HERE, "AGENTS-EVENTS.md"),
                                     os.path.join(HERE, "..", "AGENTS-EVENTS.md")) if os.path.exists(p)),
                        os.path.join(HERE, "AGENTS-EVENTS.md")),
}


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


def read_token(path: str) -> str:
    try:
        with open(path, encoding="utf-8") as f:
            t = f.read().strip()
    except OSError:
        return ""
    return t.split("=", 1)[1].strip() if t.startswith("CLAUDE_CODE_OAUTH_TOKEN=") else t


def fetch_sites(cfg: dict) -> list:
    """Сайты владельца (раздел «Мои сайты» на странице): sites.json в корне шары berry. Нет связи — прошлая копия."""
    local = os.path.join(cfg["WORKDIR"], "sites.json")
    os.makedirs(cfg["WORKDIR"], exist_ok=True)
    try:
        subprocess.run(["smbclient", cfg["SMB_SHARE"], "-N", "-c", f'get sites.json "{local}.new"'],
                       capture_output=True, text=True, timeout=60)
        if os.path.exists(local + ".new"):
            os.replace(local + ".new", local)
    except (OSError, subprocess.SubprocessError) as e:
        log.warning("sites.json не получен: %s", e)
    try:
        with open(local, encoding="utf-8") as f:
            items = json.load(f).get("sites") or []
    except (OSError, ValueError):
        return []
    return [x for x in items if isinstance(x, dict) and re.match(r"^https?://\S+$", str(x.get("url", "")))]


def sites_for(sites: list, run: dict) -> list:
    return [x["url"] for x in sites if x.get("scope", "all") in ("all", run.get("group"), run.get("id"))]


def build_prompt(agents_md: str, run: dict, today: dt.date, sites: list | None = None) -> str:
    horizon = today + dt.timedelta(days=int(run.get("days", 60)))
    target = int(run.get("max", 40))
    return (
        f"{agents_md}\n\n---\n## Задание «{run['id']}»\n"
        f"Сегодня {today.isoformat()} ({['пн','вт','ср','чт','пт','сб','вс'][today.weekday()]}). "
        f"Период: с {today.isoformat()} по {horizon.isoformat()}.\n"
        f"{run['task']}\n\n"
        + (("Сайты владельца — открой каждый (WebFetch) и возьми с них все подходящие события на период, "
            "это обязательно:\n" + "\n".join(f"- {u}" for u in sites) + "\n\n") if sites else "")
        + f"Как работать: сделай не меньше {max(8, target // 3)} разных поисковых запросов WebSearch "
        f"(по площадкам, темам, городам и месяцам, на польском, английском и немецком), открывай через WebFetch "
        f"страницы-списки (календари площадок, афиши, разделы ярмарок) и бери из них конкретные события. "
        f"Цель — {target} событий; если нашел меньше {target // 2}, продолжай искать в других источниках. "
        f"Не больше {target} событий. url — только адрес, который ты видел в результатах поиска или на открытой "
        f"странице; не составляй адреса сам. Многодневное событие — одна запись со start и end, не запись на каждый день. "
        f"Поле agent = \"claude-{run['id']}\". Ответ — только JSON-объект по формату из §3, без пояснений до и после."
    )


def call_claude(cfg: dict, prompt: str) -> str:
    exe = cfg.get("CLAUDE_BIN") or shutil.which("claude")
    if not exe:
        raise RuntimeError("claude CLI не найден")
    argv = [exe, "-p", "--tools", "WebSearch,WebFetch", "--allowedTools", "WebSearch", "WebFetch",
            "--strict-mcp-config", "--setting-sources", "", "--no-session-persistence",
            "--output-format", "json", "--model", cfg["CLAUDE_MODEL"]]
    env = {k: v for k, v in os.environ.items() if k in ("HOME", "PATH", "LANG", "TMPDIR", "USER")}
    tok = read_token(cfg["CLAUDE_TOKEN_FILE"]) if cfg.get("CLAUDE_TOKEN_FILE") else ""
    if tok:
        env["CLAUDE_CODE_OAUTH_TOKEN"] = tok
    os.makedirs(cfg["WORKDIR"], exist_ok=True)
    p = subprocess.run(argv, input=prompt, capture_output=True, text=True, cwd=cfg["WORKDIR"],
                       env=env, timeout=int(cfg["CLAUDE_TIMEOUT"]))
    try:
        data = json.loads(p.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        raise RuntimeError(f"claude rc={p.returncode}, нет JSON; stderr: {p.stderr[-300:]}") from None
    if data.get("is_error") or p.returncode != 0:
        raise RuntimeError(f"claude ошибка (status={data.get('api_error_status')}): {str(data.get('result'))[:300]}")
    usage = (data.get("usage") or {}).get("server_tool_use") or {}
    log.info("claude: %s ходов, поисков %s, %.0f с, модели %s", data.get("num_turns"),
             usage.get("web_search_requests"), (data.get("duration_ms") or 0) / 1000, ",".join(data.get("modelUsage") or {}))
    if data.get("permission_denials"):
        log.warning("claude: отказано в инструментах: %s", str(data["permission_denials"])[:400])
    return str(data.get("result") or "")


def extract_events(text: str) -> tuple[str, list]:
    m = FENCE_RE.search(text)
    body = m.group(1) if m else text[text.find("{"): text.rfind("}") + 1]
    data = json.loads(body)
    if isinstance(data, list):
        return "", data
    return str(data.get("agent") or ""), list(data.get("events") or [])


LD_RE = re.compile(r"<script[^>]+application/ld\+json[^>]*>(.*?)</script>", re.S | re.I)
IMG_RE = re.compile(r"<img[^>]+>", re.I)
SRC_RE = re.compile(r"(?:data-src|src)=[\"']([^\"']+)[\"']", re.I)
GENERIC_IMG_RE = re.compile(r"logo|favicon|default|placeholder|sprite|icon|avatar|blank|share[-_]?image|og[-_]?default", re.I)
EVENT_TYPES = ("Event", "MusicEvent", "TheaterEvent", "ExhibitionEvent", "Festival", "ScreeningEvent",
               "SportsEvent", "ChildrensEvent", "ComedyEvent", "DanceEvent", "BusinessEvent", "SocialEvent", "Movie")


def _ld_images(obj, out: list) -> None:
    """Картинки из schema.org-объектов типа Event/Movie (они относятся к самому событию)."""
    if isinstance(obj, list):
        for x in obj:
            _ld_images(x, out)
        return
    if not isinstance(obj, dict):
        return
    t = obj.get("@type")
    types = t if isinstance(t, list) else [t]
    if any(str(x) in EVENT_TYPES for x in types):
        img = obj.get("image")
        for x in (img if isinstance(img, list) else [img]):
            if isinstance(x, dict):
                x = x.get("url") or x.get("contentUrl")
            if isinstance(x, str):
                out.append(x)
    for k in ("@graph", "itemListElement", "item", "subEvent"):
        if k in obj:
            _ld_images(obj[k], out)


def image_candidates(body: str, base: str) -> list:
    """Кандидаты по убыванию надежности: JSON-LD события, og/twitter:image, крупные <img> страницы."""
    raw = []
    for blob in LD_RE.findall(body):
        try:
            _ld_images(json.loads(blob.strip()), raw)
        except ValueError:
            pass
    for tag in OG_RE.findall(body):
        m = CONTENT_RE.search(tag)
        if m:
            raw.append(m.group(1))
    for tag in IMG_RE.findall(body)[:60]:
        m = SRC_RE.search(tag)
        if not m:
            continue
        w = re.search(r"width=[\"']?(\d+)", tag)
        if w and int(w.group(1)) < 300:
            continue
        if re.search(r"\.(jpe?g|webp|png)(\?|$)", m.group(1), re.I):
            raw.append(m.group(1))
    out = []
    for u in raw:
        u = urljoin(base, html.unescape(u.strip()))
        if u.startswith("https://") and len(u) < 600 and not GENERIC_IMG_RE.search(u.split("?")[0].rsplit("/", 1)[-1]) \
                and not u.lower().split("?")[0].endswith((".svg", ".gif", ".ico")) and u not in out:
            out.append(u)
    return out[:8]


def check_link(url: str, timeout: int = 12) -> tuple[str, list, str]:
    """(статус, [картинки], конечный адрес). dead — 404/410 или сайта нет; moved — перенаправление на главную
    или раздел выше; unknown — 403/429/5xx/таймаут."""
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "pl,en;q=0.8,ru;q=0.6"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            final = r.geturl()
            ctype = r.headers.get("Content-Type", "")
            body = r.read(600_000).decode("utf-8", "replace") if "html" in ctype else ""
    except urllib.error.HTTPError as e:
        return ("dead" if e.code in (404, 410) else "unknown"), [], url
    except urllib.error.URLError as e:
        reason = str(e.reason)
        dead = any(s in reason for s in ("Name or service not known", "nodename nor servname", "No address"))
        return ("dead" if dead else "unknown"), [], url
    except Exception:  # noqa: BLE001 — любая сетевая ошибка = не знаем
        return "unknown", [], url
    if moved_away(url, final):
        return "moved", [], final
    return "ok", image_candidates(body, final), final


def _norm(u: str) -> tuple:
    p = urllib.parse.urlsplit(u)
    host = p.netloc.lower().removeprefix("www.")
    return host, p.path.rstrip("/").lower()


def moved_away(asked: str, final: str) -> bool:
    """Сайт перенаправил на главную или раздел выше — значит страницы события нет (адрес придуман или устарел)."""
    (h1, p1), (h2, p2) = _norm(asked), _norm(final)
    if (h1, p1) == (h2, p2) or not p1:
        return False
    return p2 == "" or (h1 == h2 and p1.startswith(p2 + "/"))


def pick_images(events: list, cands: dict) -> None:
    """Картинка каждому событию: первый кандидат, который не встречается у других событий.
    Общая картинка сайта (одна на много страниц) — не картинка события; лучше заглушка."""
    owners: dict = {}
    for e in events:
        for u in cands.get(id(e), []):
            owners.setdefault(u, set()).add(str(e.get("url")))
    for e in events:
        own = [u for u in cands.get(id(e), []) if len(owners.get(u, ())) == 1]
        if own:
            e["image"] = own[0]
        else:
            e.pop("image", None)


def enrich(events: list, check: bool) -> tuple[list, int]:
    """Проверка ссылок и картинки. Возвращает (события, сколько отброшено)."""
    if not check:
        return events, 0
    urls = sorted({str(e.get("url") or "") for e in events if isinstance(e, dict)})
    results = {}
    with cf.ThreadPoolExecutor(max_workers=6) as ex:
        for url, res in zip(urls, ex.map(check_link, urls)):
            results[url] = res
    asked = {_norm(u) for u in urls}
    out, dropped, cands = [], 0, {}
    for e in events:
        if not isinstance(e, dict):
            continue
        url = str(e.get("url") or "")
        status, imgs, final = results.get(url, ("unknown", [], url))
        if status == "ok" and _norm(final) != _norm(url) and _norm(final) in asked:
            status = "moved"  # перенаправило на страницу другого события из этого же ответа (придуманный адрес)
        if status in ("dead", "moved"):
            dropped += 1
            log.info("%s, событие отброшено: %s", "битая ссылка" if status == "dead" else "перенаправление", e.get("url"))
            continue
        e.pop("image", None)  # картинке от модели не доверяем: только со страницы события
        cands[id(e)] = imgs
        if status == "unknown":
            e["link_ok"] = False
        out.append(e)
    pick_images(out, cands)
    log.info("картинки: %d из %d событий", sum(1 for e in out if e.get("image")), len(out))
    return out, dropped


def smb_send(cfg: dict, path: str) -> bool:
    name = os.path.basename(path)
    cmd = (f'cd "{cfg["SMB_DIR"]}"; put "{path}" "{name}.tmp"; rename "{name}.tmp" "{name}"')
    p = subprocess.run(["smbclient", cfg["SMB_SHARE"], "-N", "-c", cmd], capture_output=True, text=True, timeout=60)
    ok = p.returncode == 0 and "NT_STATUS" not in (p.stdout + p.stderr)
    if not ok:
        log.warning("smbclient не отправил %s: %s", name, (p.stdout + p.stderr)[-300:].replace("\n", " | "))
    return ok


def flush_outbox(cfg: dict) -> int:
    outbox = cfg["OUTBOX"]
    sent_dir = os.path.join(outbox, "sent")
    os.makedirs(sent_dir, exist_ok=True)
    n = 0
    for name in sorted(os.listdir(outbox)):
        p = os.path.join(outbox, name)
        if name.endswith(".json") and os.path.isfile(p) and smb_send(cfg, p):
            shutil.move(p, os.path.join(sent_dir, name))
            n += 1
    old = sorted(os.listdir(sent_dir))
    for name in old[:-20]:  # храним последние 20 отправленных
        os.remove(os.path.join(sent_dir, name))
    return n


def write_outbox(cfg: dict, agent: str, events: list, run_id: str, now: dt.datetime) -> str:
    os.makedirs(cfg["OUTBOX"], exist_ok=True)
    path = os.path.join(cfg["OUTBOX"], f"{now:%Y%m%d-%H%M}-claude-{run_id}.json")
    fd, tmp = tempfile.mkstemp(dir=cfg["OUTBOX"], prefix=".tmp-")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump({"agent": agent or f"claude-{run_id}", "events": events}, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)
    return path


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="/etc/botty-events/events.env")
    ap.add_argument("--run", action="append", help="id задания из runs.json (можно несколько); all — все")
    ap.add_argument("--dry-run", action="store_true", help="не отправлять в шару, напечатать путь файла")
    ap.add_argument("--no-check", action="store_true", help="не проверять ссылки")
    ap.add_argument("--from-file", help="взять ответ агента из файла вместо вызова claude (отладка)")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s", stream=sys.stdout)
    cfg = load_env(a.config)
    with open(cfg["RUNS_FILE"], encoding="utf-8") as f:
        runs = json.load(f)["runs"]
    with open(cfg["AGENTS_FILE"], encoding="utf-8") as f:
        agents_md = f.read()
    wanted = set(a.run or ["all"])
    selected = [r for r in runs if "all" in wanted or r["id"] in wanted or r.get("group") in wanted]
    if not selected:
        log.error("нет заданий для %s; есть: %s", wanted, [r["id"] for r in runs])
        return 2
    sites = [] if a.from_file else fetch_sites(cfg)
    if sites:
        log.info("сайты владельца: %d", len(sites))
    if not a.dry_run:
        flush_outbox(cfg)
    rc = 0
    for run in selected:
        now = dt.datetime.now()
        try:
            text = open(a.from_file, encoding="utf-8").read() if a.from_file else \
                call_claude(cfg, build_prompt(agents_md, run, now.date(), sites_for(sites, run)))
            agent, events = extract_events(text)
            events, dropped = enrich(events, not a.no_check)
            path = write_outbox(cfg, agent, events, run["id"], now)
            log.info("%s: событий %d, отброшено по ссылкам %d → %s", run["id"], len(events), dropped, path)
        except Exception as e:  # noqa: BLE001 — одно задание не должно ронять остальные
            log.error("%s: %s", run["id"], str(e)[:400])
            rc = 1
    if not a.dry_run:
        sent = flush_outbox(cfg)
        log.info("отправлено в шару: %d", sent)
        if any(n.endswith(".json") for n in os.listdir(cfg["OUTBOX"])):
            rc = rc or 1  # что-то не ушло — отправится при следующем запуске
    return rc


if __name__ == "__main__":
    sys.exit(main())
