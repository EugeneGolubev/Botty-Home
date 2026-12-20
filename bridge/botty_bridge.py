#!/usr/bin/env python3
"""Botty Home: мост к подпискам (ADR-013, ADR-014, ADR-016, S06). Хост: N02 (Linux) или ПК (Windows).

Принимает запросы только от Home Assistant и диспетчера Hailo и передает их
в официальные немодифицированные CLI подписок в неинтерактивном режиме:
  claude  -> `claude -p`    (Claude Pro)
  chatgpt -> `codex exec`   (ChatGPT Plus)
  gemini  -> `agy -p`       (Google AI Pro; только /ask, разовые запросы)

Мост не хранит токены подписок: вход делает сам CLI (Codex, Claude на Windows) или
владелец кладет токен `claude setup-token` в файл CLAUDE_TOKEN_FILE (Linux); мост читает
его на каждый запрос и передает только процессу claude. CLI запускаются в пустом каталоге, без файлов,
команд и MCP, только с поиском в интернете, с минимальным окружением (без *_API_KEY).
Рамки (ADR-020): только дом и быстрый чат; короткий вопрос, короткий ответ, лимит запросов в час.
Только стандартная библиотека Python.

API (все, кроме /health, с заголовком Authorization: Bearer <BRIDGE_TOKEN>):
  GET  /health
       -> {"ok": true, "providers": ["claude", ...]}
  POST /ask  {"provider": "claude|chatgpt|gemini", "text": "..."}
       -> 200 {"ok": true,  "provider": "...", "answer": "...", "ms": 1234}
       -> 4xx/5xx {"ok": false, "provider": "...", "error": "<код>", "answer": "<фраза для пользователя>"}
          коды: limit (429), rate (429, лимит моста в час), busy (503), timeout (504), cli_error (502), bad_request (400)
  GET  /v1/models                 (для встроенной интеграции HA llama.cpp)
  POST /v1/chat/completions       (только claude и chatgpt, без stream и tools)

Настройки — файл KEY=VALUE вне git (путь — первый аргумент; по умолчанию
%LOCALAPPDATA%\\botty-bridge\\bridge.env) или переменные окружения:
  BRIDGE_TOKEN    обязательный, не короче 24 символов
  BRIDGE_ALLOW    IP клиентов через запятую (Pi с HA и Pi с диспетчером); 127.0.0.1 разрешен всегда
  BRIDGE_BIND     по умолчанию 0.0.0.0
  BRIDGE_PORT     по умолчанию 8200
  BRIDGE_TIMEOUT  секунд на один ответ CLI, по умолчанию 45
  BRIDGE_RATE_PER_HOUR  запросов к одному провайдеру в час, по умолчанию 30 (0 = без лимита)
  CLAUDE_MODEL    по умолчанию haiku
  CODEX_MODEL     по умолчанию gpt-6-luna
  GEMINI_MODEL    пусто = модель agy по умолчанию
  BRIDGE_PROVIDERS по умолчанию claude,chatgpt,gemini
  BRIDGE_WORKDIR  пустой рабочий каталог CLI (по умолчанию <каталог моста>/work)
  BRIDGE_LOG      файл лога; на Linux по умолчанию пусто = только stderr (journald)
  CLAUDE_BIN, CODEX_BIN  явные пути к CLI (иначе поиск в PATH)
  CLAUDE_TOKEN_FILE  файл с токеном `claude setup-token` (Linux); пусто = вход самого CLI

Лог: провайдер, код, длительность; без текста запросов и ответов.
"""
from __future__ import annotations

import hmac
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

log = logging.getLogger("botty-bridge")

MAX_BODY = 64 * 1024
# ADR-020: из HA и диспетчера — только дом и быстрый чат. Длинный вопрос (код, документ) не принимаем.
MAX_PROMPT = 800           # символов в вопросе пользователя
MAX_HISTORY_CHARS = 2000   # история беседы из HA, последние сообщения
MAX_ANSWER = 700           # символов в ответе; длиннее — обрезаем по предложению
RATE_WINDOW = 3600         # окно лимита запросов, секунд
QUEUE_WAIT = 5             # секунд ждать, пока провайдер занят предыдущим запросом

NAMES = {"claude": "Claude", "chatgpt": "ChatGPT", "gemini": "Gemini"}
ALIASES = {"claude": "claude", "клод": "claude", "chatgpt": "chatgpt", "gpt": "chatgpt", "codex": "chatgpt",
           "чатгпт": "chatgpt", "gemini": "gemini", "джемини": "gemini"}
# Gemini не отдается как conversation agent (условия Antigravity: не «inference backend»).
OPENAI_COMPAT = ("claude", "chatgpt")

SYSTEM_PROMPT = ("Ты домашний ассистент умного дома: отвечаешь владельцу через Home Assistant или голосом. "
                 "Твоя роль — только быстрый бытовой чат: погода, что идет в кино, новости, факты, справка, "
                 "рецепты, советы по дому, короткие подсчеты. Свежие сведения ищи поиском в интернете. "
                 "Не берись за программирование, код и скрипты, дизайн, длинные тексты и документы, "
                 "многошаговые проекты и настройку серверов: на такое вежливо откажи одной фразой и предложи "
                 "сделать это за компьютером. Отвечай по-русски, кратко (1–4 предложения), простым текстом "
                 "без markdown, списков и ссылок. Доступа к файлам и командам у тебя нет.")

# Переменные, которые передаются в CLI. Все остальное (в том числе *_API_KEY,
# ANTHROPIC_BASE_URL и переменные, которые оставляют другие программы) отбрасывается.
ENV_KEEP = ["SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "PATH", "PATHEXT", "COMSPEC", "USERPROFILE",
            "HOMEDRIVE", "HOMEPATH", "APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "PROGRAMFILES",
            "PROGRAMFILES(X86)", "COMMONPROGRAMFILES", "TEMP", "TMP", "USERNAME", "USERDOMAIN",
            "COMPUTERNAME", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "OS", "HOME", "LANG",
            "LC_ALL", "LC_CTYPE", "TMPDIR", "USER", "LOGNAME"]
WINDOWS = os.name == "nt"
PAID_KEYS = re.compile(r"^(ANTHROPIC_API_KEY|ANTHROPIC_AUTH_TOKEN|OPENAI_API_KEY|CODEX_API_KEY|"
                       r"GEMINI_API_KEY|GOOGLE_API_KEY|GOOGLE_GENAI_API_KEY)$", re.I)

# Признаки исчерпанного лимита в выводе CLI.
LIMIT_RE = re.compile(r"(usage limit|rate.?limit|limit reached|limit exceeded|quota|too many requests|"
                      r"\b429\b|resource.?exhausted|out of credits|try again (at|in|later))", re.I)

# Codex: выключаем все, что выполняет команды или ходит наружу.
CODEX_DISABLE = ["shell_tool", "unified_exec", "apps", "plugins", "remote_plugin", "browser_use",
                 "browser_use_external", "in_app_browser", "computer_use", "image_generation",
                 "view_image", "sleep_tool"]


TOO_LONG = ("Слишком длинный вопрос. Здесь только короткие вопросы и команды дому; "
            "большие задачи лучше делать за компьютером.")


class BridgeError(Exception):
    def __init__(self, code: str, status: int, answer: str):
        super().__init__(code)
        self.code, self.status, self.answer = code, status, answer


def read_claude_token(path: str) -> str:
    """Токен `claude setup-token` из файла: голая строка или CLAUDE_CODE_OAUTH_TOKEN=..."""
    if not path:
        return ""
    try:
        with open(path, encoding="utf-8-sig") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#"):
                    return line.split("=", 1)[1].strip().strip('"\'') if "=" in line else line
    except OSError:
        pass
    return ""


def child_env(provider: str = "", cfg: dict | None = None) -> dict:
    env = {k: v for k, v in os.environ.items() if k.upper() in ENV_KEEP}
    env["NO_COLOR"] = "1"
    if provider == "claude" and cfg and cfg.get("CLAUDE_TOKEN_FILE"):
        tok = read_claude_token(cfg["CLAUDE_TOKEN_FILE"])
        if not tok:
            raise BridgeError("cli_error", 502, "Claude не настроен: нет токена входа в подписку на хосте моста.")
        env["CLAUDE_CODE_OAUTH_TOKEN"] = tok
    return env


def find_paid_keys(environ=None) -> list[str]:
    environ = os.environ if environ is None else environ
    return sorted(k for k, v in environ.items() if PAID_KEYS.match(k) and v)


def _codex_exe() -> str | None:
    """Windows: нативный codex.exe из npm-пакета, без cmd.exe-обертки (защита от разбора
    аргументов cmd). Linux: codex из PATH (аргументы передаются без оболочки)."""
    if not WINDOWS:
        return shutil.which("codex")
    base = os.path.expandvars(r"%APPDATA%\npm\node_modules\@openai\codex\node_modules")
    for arch in ("codex-win32-x64", "codex-win32-arm64"):
        for triple in ("x86_64-pc-windows-msvc", "aarch64-pc-windows-msvc"):
            p = os.path.join(base, "@openai", arch, "vendor", triple, "bin", "codex.exe")
            if os.path.isfile(p):
                return p
    p = shutil.which("codex")
    return p if p and p.lower().endswith(".exe") else None


def _agy_exe() -> str | None:
    p = os.path.expandvars(r"%LOCALAPPDATA%\agy\bin\agy.exe")
    return p if os.path.isfile(p) else shutil.which("agy")


def _claude_exe() -> str | None:
    p = shutil.which("claude")
    if not WINDOWS:
        return p
    return p if p and p.lower().endswith(".exe") else None


def build_command(provider: str, prompt: str, cfg: dict, out_file: str) -> tuple[list[str], str]:
    """Возвращает (argv, stdin). Запрос всегда начинается не с «/», чтобы не сработали slash-команды."""
    if provider == "claude":
        exe = cfg.get("CLAUDE_BIN") or _claude_exe()
        if not exe:
            raise BridgeError("cli_missing", 502, "Claude Code не найден на хосте моста.")
        # Из инструментов — только поиск в интернете (ADR-020); WebFetch, файлы и команды выключены.
        argv = [exe, "-p", "--tools", "WebSearch", "--allowedTools", "WebSearch",
                "--permission-prompts", "none", "--strict-mcp-config", "--setting-sources", "",
                "--no-session-persistence", "--output-format", "json",
                "--model", cfg["CLAUDE_MODEL"], "--system-prompt", SYSTEM_PROMPT]
        return argv, prompt
    if provider == "chatgpt":
        exe = cfg.get("CODEX_BIN") or _codex_exe()
        if not exe:
            raise BridgeError("cli_missing", 502, "Codex CLI не найден на хосте моста.")
        argv = [exe, "exec", "--sandbox", "read-only", "--skip-git-repo-check", "--ephemeral",
                "--ignore-user-config", "--ignore-rules", "--color", "never",
                "-m", cfg["CODEX_MODEL"], "-c", 'model_reasoning_effort="low"',
                "-c", 'approval_policy="never"', "-c", 'web_search="live"']
        for f in CODEX_DISABLE:
            argv += ["--disable", f]
        argv += ["-o", out_file, "-"]
        return argv, SYSTEM_PROMPT + "\n\n" + prompt
    if provider == "gemini":
        exe = _agy_exe()
        if not exe:
            raise BridgeError("cli_missing", 502, "Antigravity CLI не найден на хосте моста.")
        argv = [exe, "-p", SYSTEM_PROMPT + "\n\n" + prompt, "--output-format", "json",
                "--disable-slash-commands"]
        if cfg.get("GEMINI_MODEL"):
            argv += ["--model", cfg["GEMINI_MODEL"]]
        return argv, ""
    raise BridgeError("bad_request", 400, "Неизвестный провайдер.")


def parse_output(provider: str, rc: int, stdout: str, stderr: str, out_file: str) -> str:
    name = NAMES[provider]
    text = ""
    is_error = rc != 0
    if provider == "claude":
        try:
            data = json.loads(stdout.strip().splitlines()[-1]) if stdout.strip() else {}
        except (ValueError, IndexError):
            data = {}
        text = str(data.get("result") or "")
        is_error = is_error or bool(data.get("is_error"))
        if data.get("api_error_status") == 429:
            raise BridgeError("limit", 429, f"Лимит подписки {name} сейчас исчерпан. Попробуйте позже.")
    elif provider == "chatgpt":
        try:
            with open(out_file, encoding="utf-8") as f:
                text = f.read()
        except OSError:
            text = ""
    elif provider == "gemini":
        try:
            data = json.loads(stdout.strip().splitlines()[-1]) if stdout.strip() else {}
        except (ValueError, IndexError):
            data = {}
        text = str(data.get("response") or "")
        is_error = is_error or (data.get("status") not in (None, "SUCCESS"))
    text = text.strip()
    if is_error or not text:
        blob = f"{stdout[-4000:]}\n{stderr[-4000:]}\n{text}"
        if LIMIT_RE.search(blob):
            raise BridgeError("limit", 429, f"Лимит подписки {name} сейчас исчерпан. Попробуйте позже.")
        log.warning("%s cli error rc=%s stderr_tail=%r", provider, rc, stderr[-300:].replace("\n", " | "))
        raise BridgeError("cli_error", 502, f"{name} не ответил: ошибка моста подписок. Подробности в логе моста.")
    return clip_answer(text)


def clip_answer(text: str, limit: int = MAX_ANSWER) -> str:
    """Обрезает длинный ответ по границе предложения (ADR-020)."""
    if len(text) <= limit:
        return text
    cut = text[:limit]
    end = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "), cut.rfind("\n"))
    if end >= limit // 2:
        return cut[:end + 1].rstrip()
    return cut.rstrip() + "…"


class RateLimiter:
    """Не больше N запросов к провайдеру за окно: подписки общие с работой владельца за ПК."""

    def __init__(self, per_window: int, window: int = RATE_WINDOW, clock=time.monotonic):
        self.n, self.window, self.clock = per_window, window, clock
        self.hits: dict[str, list[float]] = {}
        self.lock = threading.Lock()

    def check(self, provider: str) -> None:
        if self.n <= 0:
            return
        now = self.clock()
        with self.lock:
            hits = [t for t in self.hits.get(provider, []) if now - t < self.window]
            if len(hits) >= self.n:
                self.hits[provider] = hits
                raise BridgeError("rate", 429, f"Лимит моста: не больше {self.n} вопросов к "
                                  f"{NAMES[provider]} в час. Попробуйте позже.")
            hits.append(now)
            self.hits[provider] = hits


def detect_model(provider: str, stdout: str, stderr: str, cfg: dict) -> str:
    """Какая модель реально ответила (для лога): из вывода CLI, иначе из настроек."""
    try:
        if provider == "claude":
            usage = json.loads(stdout.strip().splitlines()[-1]).get("modelUsage") or {}
            if usage:
                return ",".join(usage)
        elif provider == "chatgpt":
            m = re.search(r"^model:\s*(\S+)", stderr, re.M)
            if m:
                return m.group(1)
    except (ValueError, IndexError, AttributeError):
        pass
    return {"claude": cfg.get("CLAUDE_MODEL"), "chatgpt": cfg.get("CODEX_MODEL")}.get(provider)         or cfg.get("GEMINI_MODEL") or "default"


class Runner:
    """Один запрос за раз на провайдера."""

    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.locks = {p: threading.Lock() for p in NAMES}
        self.workdir = cfg["WORKDIR"]
        os.makedirs(self.workdir, exist_ok=True)
        self.rate = RateLimiter(cfg.get("RATE_PER_HOUR", 30))

    def run(self, provider: str, prompt: str) -> str:
        name = NAMES[provider]
        self.rate.check(provider)
        lock = self.locks[provider]
        if not lock.acquire(timeout=QUEUE_WAIT):
            raise BridgeError("busy", 503, f"{name} еще отвечает на предыдущий вопрос. Повторите через минуту.")
        try:
            out_file = os.path.join(tempfile.gettempdir(), f"botty-bridge-{uuid.uuid4().hex}.txt")
            argv, stdin = build_command(provider, prompt, self.cfg, out_file)
            try:
                r = subprocess.run(argv, input=stdin, capture_output=True, text=True, encoding="utf-8",
                                   errors="replace", cwd=self.workdir, env=child_env(provider, self.cfg),
                                   timeout=self.cfg["TIMEOUT"],
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            except subprocess.TimeoutExpired:
                raise BridgeError("timeout", 504, f"{name} не успел ответить за {self.cfg['TIMEOUT']} с.")
            try:
                text = parse_output(provider, r.returncode, r.stdout or "", r.stderr or "", out_file)
                log.info("%s model=%s", provider, detect_model(provider, r.stdout or "", r.stderr or "", self.cfg))
                return text
            finally:
                try:
                    os.remove(out_file)
                except OSError:
                    pass
        finally:
            lock.release()


def resolve_provider(value, allowed) -> str:
    p = ALIASES.get(str(value or "").strip().lower())
    if not p or p not in allowed:
        raise BridgeError("bad_request", 400, "Неизвестный или выключенный провайдер.")
    return p


def history_to_prompt(messages: list) -> str:
    """Сжимает историю OpenAI-формата в один текст: system-сообщения HA отбрасываются
    (у моста свой системный промпт), tool-сообщения тоже; берутся последние реплики."""
    turns = []
    for m in messages:
        if not isinstance(m, dict):
            continue
        role = m.get("role")
        content = m.get("content")
        if isinstance(content, list):
            content = " ".join(str(c.get("text", "")) for c in content if isinstance(c, dict))
        content = str(content or "").strip()
        if role in ("user", "assistant") and content:
            turns.append((role, content))
    if not turns or turns[-1][0] != "user":
        raise BridgeError("bad_request", 400, "Нет вопроса пользователя.")
    question = turns[-1][1]
    if len(question) > MAX_PROMPT:
        raise BridgeError("bad_request", 400, TOO_LONG)
    hist, size = [], 0
    for role, content in reversed(turns[:-1]):
        line = ("Пользователь: " if role == "user" else "Ассистент: ") + content
        if size + len(line) > MAX_HISTORY_CHARS:
            break
        hist.append(line)
        size += len(line)
    if not hist:
        return "Вопрос: " + question
    return "Предыдущий разговор:\n" + "\n".join(reversed(hist)) + "\n\nНовый вопрос: " + question


# Проверочный запрос мастера настройки интеграции llama.cpp в HA (max_tokens=3, тестовый tool):
# отвечаем без вызова CLI, чтобы настройка не тратила лимит подписки.
def is_ha_probe(req: dict) -> bool:
    msgs = req.get("messages") or []
    return (req.get("max_tokens") == 3 and bool(req.get("tools")) and len(msgs) == 2
            and isinstance(msgs[-1], dict) and msgs[-1].get("content") == "What is the capital of France?")


def make_handler(cfg: dict, runner: Runner):
    token = cfg["BRIDGE_TOKEN"]
    allow = set(cfg["ALLOW"]) | {"127.0.0.1", "::1"}
    providers = cfg["PROVIDERS"]

    class Handler(BaseHTTPRequestHandler):
        server_version = "botty-bridge/0.1"
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):
            pass

        def _send(self, code: int, obj: dict):
            b = json.dumps(obj, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(b)))
            if code >= 400:
                # Клиент OpenAI в HA по умолчанию повторяет запрос при 429/5xx/таймауте:
                # это лишние вызовы CLI и расход лимита. Заголовок запрещает повтор.
                self.send_header("x-should-retry", "false")
            self.end_headers()
            self.wfile.write(b)

        def _client_ok(self) -> bool:
            ip = self.client_address[0]
            if ip.startswith("::ffff:"):
                ip = ip[7:]
            if ip not in allow:
                log.info("%s %s 403 (ip not allowed)", self.command, self.path)
                self._send(403, {"error": "forbidden"})
                return False
            return True

        def _auth_ok(self) -> bool:
            auth = self.headers.get("Authorization", "")
            if not hmac.compare_digest(auth.encode(), f"Bearer {token}".encode()):
                log.info("%s %s 401", self.command, self.path)
                self._send(401, {"error": {"message": "unauthorized"}})
                return False
            return True

        def _body(self) -> dict:
            n = int(self.headers.get("Content-Length", "0") or 0)
            if n <= 0 or n > MAX_BODY:
                raise BridgeError("bad_request", 400, "Пустой или слишком большой запрос.")
            try:
                data = json.loads(self.rfile.read(n))
            except (ValueError, UnicodeDecodeError):
                raise BridgeError("bad_request", 400, "Запрос не JSON.")
            if not isinstance(data, dict):
                raise BridgeError("bad_request", 400, "Запрос не JSON-объект.")
            return data

        def do_GET(self):
            if not self._client_ok():
                return
            if self.path == "/health":
                return self._send(200, {"ok": True, "providers": providers})
            if self.path == "/v1/models":
                if not self._auth_ok():
                    return
                data = [{"id": p, "object": "model", "owned_by": "botty-bridge"}
                        for p in providers if p in OPENAI_COMPAT]
                return self._send(200, {"object": "list", "data": data})
            self._send(404, {"error": "not found"})

        def do_POST(self):
            if not self._client_ok() or not self._auth_ok():
                return
            t0 = time.monotonic()
            provider = "?"
            try:
                if self.path == "/ask":
                    req = self._body()
                    provider = resolve_provider(req.get("provider"), providers)
                    text = str(req.get("text") or "").strip()
                    if not text:
                        raise BridgeError("bad_request", 400, "Пустой вопрос.")
                    if len(text) > MAX_PROMPT:
                        raise BridgeError("bad_request", 400, TOO_LONG)
                    answer = runner.run(provider, "Вопрос: " + text)
                    ms = int((time.monotonic() - t0) * 1000)
                    log.info("ask %s 200 %dms", provider, ms)
                    return self._send(200, {"ok": True, "provider": provider, "answer": answer, "ms": ms})
                if self.path == "/v1/chat/completions":
                    req = self._body()
                    if req.get("stream"):
                        return self._send(400, {"error": {"message": "stream is not supported", "code": "no_stream"}})
                    provider = resolve_provider(req.get("model"), [p for p in providers if p in OPENAI_COMPAT])
                    if is_ha_probe(req):
                        answer = "Paris"
                    else:
                        answer = runner.run(provider, history_to_prompt(req.get("messages") or []))
                    ms = int((time.monotonic() - t0) * 1000)
                    log.info("chat %s 200 %dms", provider, ms)
                    return self._send(200, {
                        "id": "chatcmpl-" + uuid.uuid4().hex, "object": "chat.completion",
                        "created": int(time.time()), "model": provider,
                        "choices": [{"index": 0, "finish_reason": "stop",
                                     "message": {"role": "assistant", "content": answer}}],
                        "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
                    })
                return self._send(404, {"error": "not found"})
            except BridgeError as e:
                log.info("%s %s %d %s %dms", self.path, provider, e.status, e.code,
                         (time.monotonic() - t0) * 1000)
                if self.path.startswith("/v1/"):
                    # HA показывает текст ошибки пользователю.
                    return self._send(e.status, {"error": {"message": e.answer, "code": e.code}})
                return self._send(e.status, {"ok": False, "provider": provider, "error": e.code, "answer": e.answer})

    return Handler


def read_env_file(path: str) -> dict:
    out = {}
    if not path or not os.path.isfile(path):
        return out
    with open(path, encoding="utf-8-sig") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def load_cfg(argv: list[str]) -> dict:
    base = os.path.join(os.environ.get("LOCALAPPDATA", tempfile.gettempdir()), "botty-bridge")
    env_path = argv[1] if len(argv) > 1 else os.path.join(base, "bridge.env")
    fileenv = read_env_file(env_path)

    def get(k, default=""):
        return (fileenv.get(k) or os.environ.get(k) or default).strip()

    cfg = {
        "BRIDGE_TOKEN": get("BRIDGE_TOKEN"),
        "BIND": get("BRIDGE_BIND", "0.0.0.0"),
        "PORT": int(get("BRIDGE_PORT", "8200")),
        "TIMEOUT": int(get("BRIDGE_TIMEOUT", "45")),
        "RATE_PER_HOUR": int(get("BRIDGE_RATE_PER_HOUR", "30")),
        "ALLOW": [x.strip() for x in get("BRIDGE_ALLOW").split(",") if x.strip()],
        "CLAUDE_MODEL": get("CLAUDE_MODEL", "haiku"),
        "CODEX_MODEL": get("CODEX_MODEL", "gpt-6-luna"),
        "GEMINI_MODEL": get("GEMINI_MODEL"),
        "PROVIDERS": [p for p in (x.strip().lower() for x in get("BRIDGE_PROVIDERS", "claude,chatgpt,gemini").split(","))
                      if p in NAMES],
        "WORKDIR": get("BRIDGE_WORKDIR") or os.path.join(base, "work"),
        "LOG_FILE": get("BRIDGE_LOG", os.path.join(base, "bridge.log") if WINDOWS else ""),
        "CLAUDE_BIN": get("CLAUDE_BIN"),
        "CODEX_BIN": get("CODEX_BIN"),
        "CLAUDE_TOKEN_FILE": get("CLAUDE_TOKEN_FILE"),
        "ENV_PATH": env_path,
    }
    if len(cfg["BRIDGE_TOKEN"]) < 24:
        raise SystemExit(f"BRIDGE_TOKEN не задан или короче 24 символов ({env_path})")
    return cfg


def main(argv=None):
    argv = sys.argv if argv is None else argv
    cfg = load_cfg(argv)
    os.makedirs(cfg["WORKDIR"], exist_ok=True)
    handlers = [logging.StreamHandler()] if sys.stderr else []
    if cfg["LOG_FILE"]:
        from logging.handlers import RotatingFileHandler
        handlers.append(RotatingFileHandler(cfg["LOG_FILE"], maxBytes=1_000_000, backupCount=3, encoding="utf-8"))
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", handlers=handlers)
    paid = find_paid_keys()
    if paid:
        # ADR-010: на хосте моста не должно быть ключей платных API. CLI их и так не получат
        # (окружение фильтруется), но наличие ключа — повод остановиться и разобраться.
        raise SystemExit("На хосте заданы ключи платных API: " + ", ".join(paid) + ". Мост не запущен (ADR-010).")
    runner = Runner(cfg)
    log.info("listening on %s:%d, providers=%s, allow=%d ip(s), env=%s", cfg["BIND"], cfg["PORT"],
             ",".join(cfg["PROVIDERS"]), len(cfg["ALLOW"]), cfg["ENV_PATH"])
    ThreadingHTTPServer((cfg["BIND"], cfg["PORT"]), make_handler(cfg, runner)).serve_forever()


if __name__ == "__main__":
    main()
