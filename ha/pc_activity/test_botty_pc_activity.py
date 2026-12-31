"""Тесты S21: python3 -m unittest -v test_botty_pc_activity (из каталога ha/pc_activity). Окна Windows подменены."""
import contextlib
import datetime as dt
import io
import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import zoneinfo
from http.server import ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).parent
sys.path[:0] = [str(HERE), str(HERE.parents[1] / "monitoring")]
import botty_activity as ba  # noqa: E402
import botty_pc_activity as pa  # noqa: E402
import botty_status as bs  # noqa: E402

TZ = zoneinfo.ZoneInfo("Europe/Warsaw")
CH = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
MC = r"C:\Games\Minecraft.Windows.exe"
CHESS = (CH, "Play Chess Online - Chess.com - Google Chrome")
TOKEN = "t" * 32


class Probe:
    fg, idle, boot, wins = CHESS, 0, 0, [CHESS, (MC, "Minecraft")]
    def foreground(self): return self.fg
    def idle_s(self): return self.idle
    def boot_ms(self): return self.boot
    def windows(self): return self.wins


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.now = int(dt.datetime(2027, 1, 5, 16, 0, tzinfo=TZ).timestamp() * 1000)
        self.p = Probe()
        self.tr = self.tracker()

    def tracker(self):
        t = ba.ActivityTracker({"db": str(self.root / "agent.db")}, self.p, lambda: self.now)
        self.addCleanup(t.db.close)
        return t

    def play(self, fg, minutes, idle=0):
        self.p.fg, self.p.idle = fg, idle
        for _ in range(round(minutes * 12)):
            self.tr.sample()
            self.now += 5000

    def rules(self, local=()):
        return pa.Rules(json.loads((HERE / "rules.json").read_text(encoding="utf-8")), list(local))


class Agent(Base):
    def test_segments_sleep_restart(self):
        self.play(CHESS, 2)
        self.play((MC, "Minecraft"), 1)
        self.now += 3600_000
        self.play(None, 1)
        self.now += 600_000
        self.tr = self.tracker()
        self.play(CHESS, 1)
        s = self.tr.query()["segments"]
        self.assertEqual([x["kind"] for x in s], ["window", "window", "sleep", "locked", "stopped", "window"])
        self.assertEqual(s[0]["end"] - s[0]["id"], 120_000)
        self.assertEqual(len(self.tr.query(s[-1]["id"])["segments"]), 1)

    def test_reboot_is_not_stopped(self):
        self.play(CHESS, 1)
        self.now += 600_000
        self.p.boot = self.now
        self.tr = self.tracker()
        self.play(CHESS, 1)
        self.assertNotIn("stopped", [x["kind"] for x in self.tr.query()["segments"]])

    def test_private_titles_and_game_dir(self):
        self.assertEqual(self.tr.describe(r"C:\x\Telegram.exe", "Имя"), ("telegram.exe", "", 0))
        self.assertEqual(self.tr.describe(r"D:\SteamLibrary\steamapps\common\Foo\foo.exe", "Foo")[2], 1)


class Classify(Base):
    def test_rules(self):
        r = self.rules()
        for exe, title, gd, want in [
            ("chrome.exe", "Play Chess Online - Chess.com - Google Chrome", 0, "chess"),
            ("msedge.exe", "lichess.org • Free Online Chess and 3 more pages - Personal - Microsoft\u200b Edge", 0, "chess"),
            ("chrome.exe", "Best chess openings - YouTube - Google Chrome", 0, "video"),
            ("chrome.exe", "(2) Roblox - Google Chrome", 0, "game"),
            ("chrome.exe", "Slither.io - Google Chrome", 0, "game"),
            ("foo.exe", "Foo", 1, "game"), ("foo.exe", "Foo", 0, "unknown"),
            ("explorer.exe", "Chess", 0, "system"),
        ]:
            self.assertEqual(r.classify(exe, title, gd), want, title)


class EndToEnd(Base):
    def setUp(self):
        super().setUp()
        cfg = {"host": "t", "token": TOKEN}
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), bs.make_handler(cfg, self.tr))
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)
        self.url = f"http://127.0.0.1:{self.srv.server_port}"
        self.cfg = {"url": self.url, "token": TOKEN, "tz": "Europe/Warsaw"}
        (self.root / "config.json").write_text(json.dumps(self.cfg))
        self.db = pa.open_db(self.root)
        self.addCleanup(self.db.close)

    def rep(self, fetch=True, rules=None):
        now = dt.datetime.fromtimestamp(self.now / 1000, TZ)
        ans = pa.fetch(self.db, self.cfg) if fetch else None
        self.db.execute("UPDATE meta SET v=?", (str(int(now.timestamp()) - (0 if fetch else 900)),))
        return pa.report(self.db, self.cfg, rules or self.rules(), ans, now)

    def test_day(self):
        self.play(CHESS, 10)
        self.play((MC, "Minecraft"), 15, idle=600)   # геймпад: игра засчитывается
        r = self.rep()
        self.assertEqual((r["category"], r["name"], r["minutes"]), ("game", "Minecraft", 15))
        self.assertEqual(r["background"], [{"c": "Шахматы", "n": "Play Chess Online - Chess.com"}])
        self.play(CHESS, 5)
        self.play(CHESS, 4, idle=400)                # шахматы без ввода — простой
        self.play((MC, "Minecraft"), 2)
        r = self.rep()
        self.assertEqual({x["c"]: x["min"] for x in r["today"]}, {"chess": 15, "game": 17})
        self.assertEqual(r["switches"], 2)
        self.assertEqual([b["c"] for b in r["timeline"]], ["game", "idle", "chess", "game", "chess"])
        self.assertEqual(self.rep(fetch=False)["category"], "offline")

    def test_midnight_and_retention(self):
        self.now = int(dt.datetime(2027, 1, 5, 23, 50, tzinfo=TZ).timestamp() * 1000)
        self.play(CHESS, 30)
        r = self.rep()
        self.assertEqual(r["today"][0]["min"], 20)
        self.assertEqual(r["days"], [{"d": "2027-01-05", "chess": 10.0, "switches": 0}])
        self.now += 20 * 86_400_000
        r = self.rep(fetch=False)
        self.assertEqual(self.db.execute("SELECT count(*) FROM seg").fetchone()[0], 0)
        self.assertIn("2027-01-05", [d["d"] for d in r["days"]])

    def test_assign(self):
        self.play((CH, "Level 3 - Супер Сайт - Google Chrome"), 2)
        r = self.rep()
        self.assertAlmostEqual(r["unknown"][0]["min"], 2, delta=0.2)
        ident = r["options"][0].split(" ")[0]
        pa.main(["--root", str(self.root), "--assign", ident, "--category", "Игра"])
        local = json.loads((self.root / "rules.local.json").read_text(encoding="utf-8"))
        self.play((CH, "Level 4 - Супер Сайт - Google Chrome"), 1)
        r = self.rep(rules=self.rules(local))
        self.assertEqual((r["category"], r["unknown"], r["options"]), ("game", [], ["—"]))
        with self.assertRaises(SystemExit):
            pa.main(["--root", str(self.root), "--assign", "zzz", "--category", "Игра"])

    def test_http_guards(self):
        for path, auth, code in [("/activity", "x", 401), ("/activity?since=1;2", TOKEN, 400)]:
            req = urllib.request.Request(self.url + path, headers={"Authorization": f"Bearer {auth}"})
            with self.assertRaises(urllib.error.HTTPError) as e:
                urllib.request.urlopen(req)
            self.assertEqual(e.exception.code, code)
            e.exception.close()

    def test_cli_and_markup(self):
        self.play((CH, "<b>[x](javascript:1)</b> {{ 1 }} - Google Chrome"), 1)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            pa.main(["--root", str(self.root)])
        self.assertNotRegex(json.dumps(json.loads(out.getvalue())["options"]), r"[<{]|\]\(")


if __name__ == "__main__":
    unittest.main()
