#!/usr/bin/env python3
"""Botty Home: вход «Hailo» (ADR-014, S04).

Маленький HTTP-сервис без внешних зависимостей (только стандартная библиотека).
Порядок маршрутизации запроса:
  1. явная просьба к подписке («спроси Claude …») -> мост подписок на ПК (S06);
  2. локальные шаблоны: приветствие, спасибо, время, дата, день недели, арифметика;
  3. Home Assistant conversation API (встроенные интенты HA, только exposed entities);
  4. остальное -> LLM на ПК (S05, Ollama, модель botty-pc), история в пределах conversation_id.

API:
  GET  /health                       -> {"ok": true}
  POST /ask  {"text": "...", "conversation_id": "..."}  (Authorization: Bearer <DISPATCHER_TOKEN>)
       -> {"answer": "...", "route": "template|ha|pc|cloud", "conversation_id": "..."}

Настройки (переменные окружения, файл вне git):
  DISPATCHER_TOKEN  обязательный токен клиентов (Telegram-бот и т.п.)
  DISPATCHER_BIND   адрес, по умолчанию 0.0.0.0
  DISPATCHER_PORT   порт, по умолчанию 8100
  HA_URL            например http://<HA-хост>:8123
  HA_TOKEN          long-lived access token HA (создает владелец)
  HA_AGENT_ID       по умолчанию conversation.home_assistant
  BRIDGE_URL        мост подписок, на N02 http://127.0.0.1:8200 (S06, ADR-016)
  BRIDGE_TOKEN      токен моста
  PC_URL            Ollama на ПК, например http://<ПК>:11434 (S05); пусто — понятный отказ
  PC_MODEL          модель Ollama, по умолчанию botty-pc (псевдоним, меняется на ПК)
  TZ                часовой пояс для времени и даты (как у системы)

Лог: только маршрут, код и длительность, без текста запросов.
"""
from __future__ import annotations

import datetime as _dt
import hmac
import json
import logging
import os
import re
import socket
import threading
import time
import uuid
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

log = logging.getLogger("botty-dispatcher")

MAX_BODY = 16 * 1024
HA_TIMEOUT = 10  # R04/R17: понятная ошибка не дольше 10 с

WEEKDAYS = ["понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье"]
MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля",
          "августа", "сентября", "октября", "ноября", "декабря"]

PC_UNAVAILABLE = ("Это вопрос для большой модели на ПК, а она не настроена в диспетчере (нет PC_URL). "
                  "Команды дому, время, дату и простые подсчеты я умею.")
PC_DOWN = ("ПК выключен или на нем не запущена Ollama, поэтому большая модель сейчас не ответит. "
           "Команды дому, время, дату и простые подсчеты я умею; подписку можно спросить явно: «спроси Claude …».")
PC_CONNECT_TIMEOUT = 3   # R04: выключенный ПК -> ответ за секунды, не зависание
PC_TIMEOUT = 120         # генерация, включая загрузку модели после простоя
PC_KEEP_ALIVE = "5m"     # R05: модель выгружается после простоя
PC_HISTORY_TURNS = 10    # R12: история в пределах разговора
PC_HISTORY_TTL = 3600
PC_SYSTEM = ("Ты домашний ассистент «ПК» на локальной модели. Отвечай по-русски, кратко и простым текстом "
             "без Markdown и эмодзи: ответ могут озвучить или прочитать в Telegram. Устройствами дома ты не "
             "управляешь — этим занимается Home Assistant; если просят управлять, скажи сформулировать команду "
             "проще, например «включи свет на кухне».")
CLOUD_UNAVAILABLE = "Подписки пока не настроены в диспетчере (нет BRIDGE_URL / BRIDGE_TOKEN)."
BRIDGE_DOWN = "Мост подписок недоступен: он не запущен или нет связи. Подписки сейчас не отвечают."
BRIDGE_CONNECT_TIMEOUT = 3
BRIDGE_TIMEOUT = 100
HA_UNAVAILABLE = "Home Assistant сейчас недоступен, команду выполнить не могу."

# HA отвечает этим кодом, когда запрос не про дом -> идем дальше по цепочке.
# no_valid_targets («Нет зоны кухне») — запрос про дом, но устройство не найдено: отдаем ответ HA.
HA_NOT_MINE = {"no_intent_match"}


def _norm(text: str) -> str:
    t = text.lower().replace("ё", "е").strip()
    return re.sub(r"\s+", " ", t)


def _plural(n: int, one: str, few: str, many: str) -> str:
    n = abs(n)
    if n % 10 == 1 and n % 100 != 11:
        return one
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return few
    return many


# ---------- шаблоны ----------

_PROVIDERS = {
    "claude": r"claude|клод",
    "chatgpt": r"chat ?gpt|чат ?гпт|чат ?джипити|gpt|джипити",
}
_CLOUD_RE = re.compile(
    r"^\s*(?:спроси|спросить|узнай у|через)\s+(" + "|".join(_PROVIDERS.values()) + r")\b[\s,:.!?-]*")


def parse_cloud(text: str) -> tuple[str, str] | None:
    """«Спроси Claude, как …» -> ("claude", "как …")."""
    m = _CLOUD_RE.match(_norm(text))
    if not m:
        return None
    name = m.group(1)
    provider = next(p for p, rx in _PROVIDERS.items() if re.fullmatch(rx, name))
    rest = _norm(text)[m.end():].strip()
    return provider, rest
_GREET_RE = re.compile(r"^(привет|здравствуй|здравствуйте|добрый (день|вечер|утро)|доброе утро|хай|hello|hi)\b[ !.?,]*$")
_THANKS_RE = re.compile(r"^(спасибо|благодарю|спс|спасибочки)\b.*$")
_HOWAREYOU_RE = re.compile(r"^(как (дела|ты|жизнь))[ ?!.]*$")
_TIME_RE = re.compile(r"(который час|сколько (сейчас )?времени|какое (сейчас )?время)")
_DATE_RE = re.compile(r"(какое (сегодня )?число|какая (сегодня )?дата|какое сегодня число)")
_WEEKDAY_RE = re.compile(r"(какой (сегодня )?день недели|какой сегодня день)")

_NUM_WORDS = {
    "плюс": "+", "минус": "-", "умножить на": "*", "умножь на": "*", "помножить на": "*",
    "разделить на": "/", "делить на": "/", "поделить на": "/", "раздели на": "/", "на": "*",
    "x": "*", "х": "*", "×": "*", "÷": "/", ":": "/",
}
_ARITH_PREFIX = re.compile(r"^(сколько будет|сколько|посчитай|вычисли|реши)\s+")
_SQRT_RE = re.compile(r"^(сколько будет |чему равен )?(квадратный )?корень из (\d+(?:[.,]\d+)?)\s*\??$")


def _fmt_num(x: float) -> str:
    if abs(x - round(x)) < 1e-9:
        return str(int(round(x)))
    return f"{x:.4f}".rstrip("0").rstrip(".").replace(".", ",")


def _safe_arith(expr: str) -> float | None:
    """Только числа, + - * / и скобки; никакого eval произвольного кода."""
    tokens = re.findall(r"\d+(?:\.\d+)?|[-+*/()]", expr)
    if not tokens or "".join(tokens) != expr.replace(" ", ""):
        return None
    pos = 0

    def peek():
        return tokens[pos] if pos < len(tokens) else None

    def take():
        nonlocal pos
        pos += 1
        return tokens[pos - 1]

    def atom():
        t = peek()
        if t == "-":
            take()
            return -atom()
        if t == "(":
            take()
            v = add()
            if take() != ")":
                raise ValueError
            return v
        if t is None or not re.match(r"\d", t):
            raise ValueError
        return float(take())

    def mul():
        v = atom()
        while peek() in ("*", "/"):
            op = take()
            r = atom()
            v = v * r if op == "*" else v / r
        return v

    def add():
        v = mul()
        while peek() in ("+", "-"):
            op = take()
            r = mul()
            v = v + r if op == "+" else v - r
        return v

    try:
        v = add()
        if pos != len(tokens):
            return None
        return v
    except (ValueError, ZeroDivisionError, IndexError):
        return None


def try_arith(t: str) -> str | None:
    m = _SQRT_RE.match(t)
    if m:
        v = float(m.group(3).replace(",", "."))
        return f"Корень из {_fmt_num(v)} равен {_fmt_num(v ** 0.5)}."
    m = _ARITH_PREFIX.match(t)
    if not m:
        return None
    expr = t[m.end():].rstrip(" ?!.=")
    expr = re.sub(r"(\d),(\d)", r"\1.\2", expr)
    for w in sorted(_NUM_WORDS, key=len, reverse=True):
        expr = re.sub(rf"(?<=[\d)\s]){re.escape(w)}(?=[\s\d(])", f" {_NUM_WORDS[w]} ", expr)
    expr = re.sub(r"\s+", " ", expr).strip()
    if not re.search(r"\d", expr) or not re.search(r"[-+*/]", expr):
        return None
    v = _safe_arith(expr)
    if v is None:
        return None
    return f"{_fmt_num(v)}."


def try_template(text: str, now: _dt.datetime | None = None) -> tuple[str, str] | None:
    """Возвращает (route, answer) или None."""
    t = _norm(text)
    now = now or _dt.datetime.now()
    if _GREET_RE.match(t):
        return "template", "Привет! Чем помочь?"
    if _THANKS_RE.match(t):
        return "template", "Пожалуйста!"
    if _HOWAREYOU_RE.match(t):
        return "template", "Все работает. Чем помочь?"
    if _TIME_RE.search(t):
        return "template", f"Сейчас {now.hour}:{now.minute:02d}."
    if _WEEKDAY_RE.search(t):
        return "template", f"Сегодня {WEEKDAYS[now.weekday()]}."
    if _DATE_RE.search(t):
        return "template", f"Сегодня {now.day} {MONTHS[now.month - 1]}, {WEEKDAYS[now.weekday()]}."
    a = try_arith(t)
    if a:
        return "template", a
    return None


# ---------- Home Assistant ----------

class HAError(Exception):
    pass


def ask_ha(text: str, conversation_id: str | None, cfg: dict) -> tuple[str | None, str | None]:
    """Возвращает (ответ, conversation_id) или (None, None), если запрос не про дом."""
    if not cfg.get("HA_URL") or not cfg.get("HA_TOKEN"):
        raise HAError("not configured")
    body = {"text": text, "language": "ru", "agent_id": cfg.get("HA_AGENT_ID") or "conversation.home_assistant"}
    if conversation_id:
        body["conversation_id"] = conversation_id
    req = urllib.request.Request(
        cfg["HA_URL"].rstrip("/") + "/api/conversation/process",
        data=json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {cfg['HA_TOKEN']}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=HA_TIMEOUT) as r:
            data = json.load(r)
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
        raise HAError(type(e).__name__) from e
    resp = data.get("response") or {}
    if resp.get("response_type") == "error":
        code = (resp.get("data") or {}).get("code")
        if code in HA_NOT_MINE:
            return None, None
        # «Почему небо голубое? Ответь в двух предложениях» HA принимает за команду с несуществующей
        # областью («Отсутствует объект …»). Если в тексте нет слов про устройства — это вопрос для ПК (S05).
        if code == "no_valid_targets" and not _looks_like_device(text):
            return None, None
    speech = ((resp.get("speech") or {}).get("plain") or {}).get("speech") or ""
    return speech or "Готово.", data.get("conversation_id")


def ask_bridge(provider: str, text: str, cfg: dict) -> str:
    """Мост подписок на ПК (S06, ADR-013/015). Ответ всегда из поля answer."""
    url, token = cfg.get("BRIDGE_URL"), cfg.get("BRIDGE_TOKEN")
    if not url or not token:
        return CLOUD_UNAVAILABLE
    if not text:
        return "Что спросить?"
    u = urllib.parse.urlsplit(url)
    try:
        socket.create_connection((u.hostname, u.port or 80), timeout=BRIDGE_CONNECT_TIMEOUT).close()
    except OSError:
        return BRIDGE_DOWN
    req = urllib.request.Request(
        url.rstrip("/") + "/ask",
        data=json.dumps({"provider": provider, "text": text}).encode(),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=BRIDGE_TIMEOUT) as r:
            data = json.load(r)
    except urllib.error.HTTPError as e:  # 4xx/5xx: в теле готовая фраза (лимит и т.п.)
        try:
            data = json.load(e)
        except ValueError:
            return BRIDGE_DOWN
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return BRIDGE_DOWN
    return str(data.get("answer") or BRIDGE_DOWN)


_pc_hist: dict[str, tuple[float, list]] = {}
_pc_lock = threading.Lock()


def ask_pc(text: str, conversation_id: str | None, cfg: dict) -> tuple[str, str | None]:
    """LLM на ПК через Ollama /api/chat (S05, ADR-017). Возвращает (ответ, conversation_id)."""
    url = cfg.get("PC_URL")
    if not url:
        return PC_UNAVAILABLE, conversation_id
    cid = conversation_id or uuid.uuid4().hex
    u = urllib.parse.urlsplit(url)
    try:
        socket.create_connection((u.hostname, u.port or 80), timeout=PC_CONNECT_TIMEOUT).close()
    except OSError:
        return PC_DOWN, cid
    now = time.time()
    with _pc_lock:
        for k in [k for k, (t, _) in _pc_hist.items() if now - t > PC_HISTORY_TTL]:
            del _pc_hist[k]
        hist = list(_pc_hist.get(cid, (now, []))[1])
    msgs = [{"role": "system", "content": PC_SYSTEM}] + hist + [{"role": "user", "content": text}]
    body = {"model": cfg.get("PC_MODEL") or "botty-pc", "messages": msgs, "stream": False,
            "think": False, "keep_alive": PC_KEEP_ALIVE}
    req = urllib.request.Request(url.rstrip("/") + "/api/chat", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=PC_TIMEOUT) as r:
            data = json.load(r)
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
        log.warning("pc error: %s", type(e).__name__)
        return PC_DOWN, cid
    answer = str(((data.get("message") or {}).get("content") or "")).strip()
    if not answer:
        return PC_DOWN, cid
    with _pc_lock:
        hist += [{"role": "user", "content": text}, {"role": "assistant", "content": answer}]
        _pc_hist[cid] = (now, hist[-2 * PC_HISTORY_TURNS:])
    return answer, cid


def route(text: str, conversation_id: str | None, cfg: dict) -> dict:
    cloud = parse_cloud(text)
    if cloud:
        return {"route": "cloud", "answer": ask_bridge(cloud[0], cloud[1], cfg), "conversation_id": conversation_id}
    tpl = try_template(text)
    if tpl:
        return {"route": tpl[0], "answer": tpl[1], "conversation_id": conversation_id}
    try:
        ans, cid = ask_ha(text, conversation_id, cfg)
        if ans is not None:
            return {"route": "ha", "answer": ans, "conversation_id": cid or conversation_id}
    except HAError as e:
        log.warning("ha unavailable: %s", e)
        if _looks_like_device(text):
            return {"route": "ha", "answer": HA_UNAVAILABLE, "conversation_id": conversation_id}
    ans, cid = ask_pc(text, conversation_id, cfg)
    return {"route": "pc", "answer": ans, "conversation_id": cid}


_DEVICE_HINT = re.compile(r"\b(включи|выключи|погаси|зажги|открой|закрой|поставь|сделай|убавь|прибавь|свет|розетк|лампа|чайник|шторы|температур|влажност)")


def _looks_like_device(text: str) -> bool:
    return bool(_DEVICE_HINT.search(_norm(text)))


# ---------- HTTP ----------

def make_handler(cfg: dict):
    token = cfg["DISPATCHER_TOKEN"]

    class Handler(BaseHTTPRequestHandler):
        server_version = "botty-dispatcher/0.1"

        def log_message(self, fmt, *args):  # без текста запросов и адресов в логе
            pass

        def _send(self, code: int, obj: dict):
            b = json.dumps(obj, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def do_GET(self):
            if self.path == "/health":
                self._send(200, {"ok": True})
            else:
                self._send(404, {"error": "not found"})

        def do_POST(self):
            t0 = time.monotonic()
            if self.path != "/ask":
                return self._send(404, {"error": "not found"})
            auth = self.headers.get("Authorization", "")
            if not hmac.compare_digest(auth.encode(), f"Bearer {token}".encode()):
                log.info("ask 401")
                return self._send(401, {"error": "unauthorized"})
            try:
                n = int(self.headers.get("Content-Length", "0"))
                if n <= 0 or n > MAX_BODY:
                    raise ValueError
                req = json.loads(self.rfile.read(n))
                text = str(req["text"]).strip()
                cid = req.get("conversation_id")
                cid = str(cid) if cid else None
                if not text or len(text) > 2000:
                    raise ValueError
            except (ValueError, KeyError, TypeError, json.JSONDecodeError):
                return self._send(400, {"error": "bad request: need JSON {\"text\": ...}"})
            res = route(text, cid, cfg)
            log.info("ask route=%s %.0fms", res["route"], (time.monotonic() - t0) * 1000)
            self._send(200, res)

    return Handler


def load_cfg() -> dict:
    keys = ["DISPATCHER_TOKEN", "DISPATCHER_BIND", "DISPATCHER_PORT", "HA_URL", "HA_TOKEN", "HA_AGENT_ID",
            "BRIDGE_URL", "BRIDGE_TOKEN", "PC_URL", "PC_MODEL"]
    cfg = {k: os.environ.get(k, "").strip() for k in keys}
    if len(cfg["DISPATCHER_TOKEN"]) < 24:
        raise SystemExit("DISPATCHER_TOKEN не задан или короче 24 символов")
    return cfg


def main():
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    cfg = load_cfg()
    bind = cfg["DISPATCHER_BIND"] or "0.0.0.0"
    port = int(cfg["DISPATCHER_PORT"] or 8100)
    log.info("listening on %s:%d, HA %s", bind, port, "configured" if cfg["HA_TOKEN"] else "NOT configured")
    ThreadingHTTPServer((bind, port), make_handler(cfg)).serve_forever()


if __name__ == "__main__":
    main()
