"""Тесты моста без вызова настоящих CLI: python -m unittest bridge/test_botty_bridge.py"""
import json
import os
import sys
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(__file__))
import botty_bridge as b  # noqa: E402

TOKEN = "t" * 32


class FakeRunner:
    def __init__(self):
        self.calls = []
        self.fail = None

    def run(self, provider, prompt):
        self.calls.append((provider, prompt))
        if self.fail:
            raise self.fail
        return f"ответ {provider}"


class Helpers(unittest.TestCase):
    def test_child_env_drops_keys(self):
        os.environ["OPENAI_API_KEY"] = "x"
        os.environ["ANTHROPIC_BASE_URL"] = "http://evil"
        try:
            env = b.child_env()
            self.assertNotIn("OPENAI_API_KEY", env)
            self.assertNotIn("ANTHROPIC_BASE_URL", env)
            self.assertIn("OPENAI_API_KEY", b.find_paid_keys())
        finally:
            del os.environ["OPENAI_API_KEY"], os.environ["ANTHROPIC_BASE_URL"]

    def test_claude_token_only_for_claude(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "claude.token")
            with open(path, "w", encoding="utf-8") as f:
                f.write("# setup-token\nCLAUDE_CODE_OAUTH_TOKEN=sk-ant-oat-test\n")
            cfg = {"CLAUDE_TOKEN_FILE": path}
            self.assertEqual(b.child_env("claude", cfg)["CLAUDE_CODE_OAUTH_TOKEN"], "sk-ant-oat-test")
            self.assertNotIn("CLAUDE_CODE_OAUTH_TOKEN", b.child_env("chatgpt", cfg))
            with open(path, "w", encoding="utf-8") as f:
                f.write("sk-ant-oat-raw\n")
            self.assertEqual(b.child_env("claude", cfg)["CLAUDE_CODE_OAUTH_TOKEN"], "sk-ant-oat-raw")
            with self.assertRaises(b.BridgeError):
                b.child_env("claude", {"CLAUDE_TOKEN_FILE": os.path.join(d, "missing")})
        self.assertNotIn("CLAUDE_CODE_OAUTH_TOKEN", b.child_env("claude", {}))

    def test_history(self):
        p = b.history_to_prompt([
            {"role": "system", "content": "HA prompt"},
            {"role": "user", "content": "привет"},
            {"role": "assistant", "content": "здравствуйте"},
            {"role": "user", "content": "/help сколько?"},
        ])
        self.assertNotIn("HA prompt", p)
        self.assertIn("Пользователь: привет", p)
        self.assertTrue(p.endswith("Новый вопрос: /help сколько?"))
        self.assertFalse(p.startswith("/"))
        with self.assertRaises(b.BridgeError):
            b.history_to_prompt([{"role": "assistant", "content": "x"}])

    def test_limit_detection(self):
        with self.assertRaises(b.BridgeError) as c:
            b.parse_output("chatgpt", 1, "", "ERROR: You've hit your usage limit. Try again at 18:00", "nofile")
        self.assertEqual(c.exception.code, "limit")
        with self.assertRaises(b.BridgeError) as c:
            b.parse_output("claude", 1, json.dumps({"is_error": True, "api_error_status": 429}), "", "")
        self.assertEqual(c.exception.status, 429)
        with self.assertRaises(b.BridgeError) as c:
            b.parse_output("gemini", 1, "", "boom", "")
        self.assertEqual(c.exception.code, "cli_error")
        self.assertEqual(b.parse_output("claude", 0, json.dumps({"result": " Париж. "}), "", ""), "Париж.")
        self.assertEqual(b.parse_output("gemini", 0, json.dumps({"status": "SUCCESS", "response": "Да\n"}), "", ""), "Да")

    def test_claude_argv_only_websearch(self):
        argv, stdin = b.build_command("claude", "Вопрос: x", {"CLAUDE_MODEL": "haiku", "CLAUDE_BIN": "claude"}, "o")
        self.assertEqual(argv[argv.index("--tools") + 1], "WebSearch")
        self.assertEqual(argv[argv.index("--allowedTools") + 1], "WebSearch")
        self.assertEqual(argv[argv.index("--permission-prompts") + 1], "none")
        self.assertIn("--strict-mcp-config", argv)
        self.assertNotIn("WebFetch", " ".join(argv))
        self.assertIn("программирование", argv[argv.index("--system-prompt") + 1])
        self.assertEqual(stdin, "Вопрос: x")

    def test_codex_argv_read_only_with_search(self):
        argv, stdin = b.build_command("chatgpt", "Вопрос: x", {"CODEX_MODEL": "m", "CODEX_BIN": "codex"}, "o")
        self.assertEqual(argv[argv.index("--sandbox") + 1], "read-only")
        self.assertIn('web_search="live"', argv)
        self.assertIn("shell_tool", argv)
        self.assertTrue(stdin.startswith(b.SYSTEM_PROMPT))

    def test_history_rejects_long_question(self):
        with self.assertRaises(b.BridgeError) as c:
            b.history_to_prompt([{"role": "user", "content": "x" * (b.MAX_PROMPT + 1)}])
        self.assertEqual(c.exception.status, 400)

    def test_clip_answer(self):
        self.assertEqual(b.clip_answer("Коротко."), "Коротко.")
        long = ("Первое предложение довольно длинное. " * 30).strip()
        out = b.clip_answer(long, 100)
        self.assertLessEqual(len(out), 100)
        self.assertTrue(out.endswith("."))
        self.assertTrue(b.clip_answer("а" * 200, 100).endswith("…"))

    def test_rate_limiter(self):
        now = [0.0]
        r = b.RateLimiter(2, window=3600, clock=lambda: now[0])
        r.check("claude")
        r.check("claude")
        r.check("chatgpt")
        with self.assertRaises(b.BridgeError) as c:
            r.check("claude")
        self.assertEqual((c.exception.status, c.exception.code), (429, "rate"))
        now[0] = 3601
        r.check("claude")
        b.RateLimiter(0).check("claude")


class Http(unittest.TestCase):
    def setUp(self):
        self.runner = FakeRunner()
        cfg = {"BRIDGE_TOKEN": TOKEN, "ALLOW": [], "PROVIDERS": ["claude", "chatgpt", "gemini"]}
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), b.make_handler(cfg, self.runner))
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()

    def req(self, path, body=None, token=TOKEN):
        data = json.dumps(body).encode() if body is not None else None
        r = urllib.request.Request(self.base + path, data=data, headers={"Content-Type": "application/json"})
        if token:
            r.add_header("Authorization", f"Bearer {token}")
        try:
            with urllib.request.urlopen(r, timeout=5) as resp:
                return resp.status, json.load(resp)
        except urllib.error.HTTPError as e:
            return e.code, json.load(e)

    def test_health_no_auth(self):
        self.assertEqual(self.req("/health", token=None)[0], 200)

    def test_auth(self):
        self.assertEqual(self.req("/ask", {"provider": "claude", "text": "x"}, token="bad")[0], 401)
        self.assertEqual(self.runner.calls, [])

    def test_ask(self):
        code, data = self.req("/ask", {"provider": "Клод", "text": "столица Франции?"})
        self.assertEqual(code, 200)
        self.assertEqual(data["answer"], "ответ claude")
        self.assertEqual(self.runner.calls[0][1], "Вопрос: столица Франции?")

    def test_ask_too_long(self):
        code, body = self.req("/ask", {"provider": "claude", "text": "x" * (b.MAX_PROMPT + 1)})
        self.assertEqual(code, 400)
        self.assertIn("компьютером", body["answer"])
        self.assertEqual(self.runner.calls, [])

    def test_ask_error_has_phrase(self):
        self.runner.fail = b.BridgeError("limit", 429, "Лимит подписки Claude сейчас исчерпан.")
        code, data = self.req("/ask", {"provider": "claude", "text": "x"})
        self.assertEqual((code, data["error"]), (429, "limit"))
        self.assertIn("Лимит", data["answer"])

    def test_models_no_gemini(self):
        code, data = self.req("/v1/models")
        self.assertEqual([m["id"] for m in data["data"]], ["claude", "chatgpt"])
        code, _ = self.req("/v1/chat/completions", {"model": "gemini", "messages": [{"role": "user", "content": "x"}]})
        self.assertEqual(code, 400)

    def test_chat_completions(self):
        code, data = self.req("/v1/chat/completions", {
            "model": "chatgpt", "tools": [{"type": "function"}],
            "messages": [{"role": "system", "content": "s"}, {"role": "user", "content": "привет"}]})
        self.assertEqual(code, 200)
        self.assertEqual(data["choices"][0]["message"]["content"], "ответ chatgpt")

    def test_ha_probe_skips_cli(self):
        code, data = self.req("/v1/chat/completions", {
            "model": "claude", "max_tokens": 3, "tools": [{"type": "function"}],
            "messages": [{"role": "system", "content": "You are a helpful assistant."},
                         {"role": "user", "content": "What is the capital of France?"}]})
        self.assertEqual(code, 200)
        self.assertEqual(self.runner.calls, [])

    def test_errors_forbid_retry(self):
        self.runner.fail = b.BridgeError("timeout", 504, "не успел")
        r = urllib.request.Request(self.base + "/v1/chat/completions",
                                   data=json.dumps({"model": "claude", "messages": [{"role": "user", "content": "x"}]}).encode(),
                                   headers={"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"})
        with self.assertRaises(urllib.error.HTTPError) as c:
            urllib.request.urlopen(r, timeout=5)
        self.assertEqual(c.exception.code, 504)
        self.assertEqual(c.exception.headers.get("x-should-retry"), "false")
        self.assertEqual(json.load(c.exception)["error"]["message"], "не успел")

    def test_stream_refused(self):
        code, _ = self.req("/v1/chat/completions", {"model": "claude", "stream": True,
                                                    "messages": [{"role": "user", "content": "x"}]})
        self.assertEqual(code, 400)


if __name__ == "__main__":
    unittest.main()
