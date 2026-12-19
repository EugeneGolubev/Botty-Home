"""Тесты обработчика афиши: cd ha/events && python3 -m unittest -v test_botty_events"""
import datetime as dt
import json
import os
import shutil
import tempfile
import time
import unittest

import botty_events as be

NOW = dt.datetime(2026, 12, 19, 12, 0, 0)


def ev(**kw):
    base = {"title": "Targi Testowe", "url": "https://example.pl/targi", "start": "2027-01-10",
            "city": "Łódź", "country": "PL", "category": "expo", "summary": "Тестовая выставка."}
    base.update(kw)
    return base


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.root = os.path.join(self.dir, "events")
        self.www = os.path.join(self.dir, "www")
        os.makedirs(os.path.join(self.root, "inbox"))

    def tearDown(self):
        shutil.rmtree(self.dir)

    def drop(self, name, content, age=60):
        p = os.path.join(self.root, "inbox", name)
        with open(p, "w", encoding="utf-8") as f:
            f.write(content if isinstance(content, str) else json.dumps(content, ensure_ascii=False))
        t = time.time() - age
        os.utime(p, (t, t))
        return p

    def run_(self, now=NOW):
        return be.run(self.root, self.www, now)

    def public(self):
        with open(os.path.join(self.www, "events.json"), encoding="utf-8") as f:
            return json.load(f)


class ValidateTests(unittest.TestCase):
    today = NOW.date()

    def test_ok_and_area(self):
        e, why = be.validate_event(ev(city="Lodz"), self.today)
        self.assertIsNone(why)
        self.assertEqual(e["area"], "lodz")
        e, _ = be.validate_event(ev(city="Warszawa"), self.today)
        self.assertEqual(e["area"], "pl")
        e, _ = be.validate_event(ev(city="Berlin", country="de"), self.today)
        self.assertEqual((e["area"], e["country"]), ("abroad", "DE"))

    def test_required(self):
        e, why = be.validate_event(ev(url="example.pl", start="10.01.2027", category="x"), self.today)
        self.assertIsNone(e)
        self.assertIn("url", why)
        self.assertIn("start", why)
        self.assertIn("category", why)

    def test_past_and_ongoing(self):
        self.assertEqual(be.validate_event(ev(start="2026-12-01"), self.today), (None, "past"))
        e, why = be.validate_event(ev(start="2026-12-01", end="2027-02-01"), self.today)
        self.assertIsNone(why)

    def test_aliases_and_cleanup(self):
        e, _ = be.validate_event(ev(category="Targi", topics=["Tourism", "guns", "bogus", "it"],
                                    title="<b>X</b>", time="25:00", image="http://x/y.jpg"), self.today)
        self.assertEqual(e["category"], "expo")
        self.assertEqual(e["topics"], ["outdoor", "weapons", "it"])
        self.assertNotIn("<", e["title"])
        self.assertIsNone(e["time"])
        self.assertIsNone(e["image"])

    def test_kids_category_sets_flag(self):
        e, _ = be.validate_event(ev(category="kids"), self.today)
        self.assertTrue(e["kids"])


class RunTests(Base):
    def test_ingest_and_public(self):
        self.drop("a.json", {"agent": "claude-weekly", "events": [ev(), ev(title="Koncert", url="https://e.pl/k",
                                                                            category="concert", city="Kraków")]})
        out = self.run_()
        self.assertEqual(out["total"], 2)
        self.assertEqual(out["added_now"], 2)
        self.assertEqual(out["counts"], {"lodz": 1, "pl": 1, "abroad": 0})
        pub = self.public()
        self.assertEqual(len(pub["events"]), 2)
        self.assertTrue(all(e["new"] for e in pub["events"]))
        self.assertIn("claude-weekly", out["agents"])
        self.assertTrue(os.path.exists(os.path.join(self.root, "processed", "2026-12-19", "a.json")))

    def test_dedupe_by_url_and_title(self):
        self.drop("a.json", {"events": [ev()]})
        self.run_()
        self.drop("b.json", {"agent": "gpt", "events": [
            ev(url="https://www.example.pl/targi/?utm_source=x", price="10 zł"),
            ev(url="https://other.pl/xyz", title="TARGI testowe!")]})
        out = self.run_()
        self.assertEqual(out["total"], 1)
        e = self.public()["events"][0]
        self.assertEqual(e["price"], "10 zł")
        self.assertEqual(e["sources"], ["a", "gpt"])

    def test_partial_reject(self):
        self.drop("a.json", {"events": [ev(), {"title": "bad"}]})
        out = self.run_()
        self.assertEqual(out["total"], 1)
        self.assertEqual(out["rejected_count"], 1)
        with open(os.path.join(self.root, "rejected", "a.json.reason.txt"), encoding="utf-8") as f:
            self.assertIn("принято событий: 1", f.read())

    def test_bad_file(self):
        self.drop("x.json", "{not json")
        self.drop("y.md", "просто текст")
        out = self.run_()
        self.assertEqual(out["total"], 0)
        self.assertEqual(out["rejected_count"], 2)

    def test_md_fence(self):
        self.drop("chat.md", "Вот список:\n```json\n" + json.dumps({"events": [ev()]}) + "\n```\nКонец")
        self.assertEqual(self.run_()["total"], 1)

    def test_fresh_file_waits(self):
        self.drop("a.json", {"events": [ev()]}, age=0)
        out = self.run_()
        self.assertEqual((out["total"], out["inbox_waiting"]), (0, 1))

    def test_archive_past(self):
        self.drop("a.json", {"events": [ev(start="2026-12-20")]})
        self.run_()
        out = self.run_(dt.datetime(2026, 12, 22, 8, 0))
        self.assertEqual(out["total"], 0)
        self.assertEqual(out["archived_now"], 1)
        self.assertTrue(os.path.exists(os.path.join(self.root, "archive", "2026-12.jsonl")))

    def test_new_flag_expires_and_stale(self):
        self.drop("a.json", {"events": [ev()]})
        self.run_()
        later = NOW + dt.timedelta(days=10)
        out = self.run_(later)
        self.assertFalse(self.public()["events"][0]["new"])
        self.assertTrue(out["stale"])

    def test_shared_image_hidden(self):
        self.drop("a.json", {"events": [ev(image="https://x.pl/logo.jpg"),
                                        ev(url="https://e.pl/2", title="Inne", image="https://x.pl/logo.jpg"),
                                        ev(url="https://e.pl/3", title="Trzecie", image="https://x.pl/own.jpg")]})
        self.run_()
        imgs = sorted(str(e.get("image")) for e in self.public()["events"])
        self.assertEqual(imgs, ["None", "None", "https://x.pl/own.jpg"])

    def test_lodz_week(self):
        self.drop("a.json", {"events": [ev(start="2026-12-21"), ev(start="2027-02-01", url="https://e.pl/2")]})
        out = self.run_()
        self.assertEqual(out["lodz_week"], 1)
        self.assertEqual(out["next_lodz"][0]["start"], "2026-12-21")

    def test_main_prints_json_on_error(self):
        import io
        import contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            be.main(["--root", "/proc/forbidden/x", "--www", self.www])
        self.assertIn("error", json.loads(buf.getvalue()))


class HideTests(Base):
    def ids(self):
        return [e["id"] for e in self.public()["events"]]

    def test_hide_survives_new_collection(self):
        self.drop("a.json", {"events": [ev(), ev(url="https://e.pl/2", title="Inne")]})
        self.run_()
        eid = next(e["id"] for e in self.public()["events"] if e["title"] == "Targi Testowe")
        out = be.set_hidden(self.root, self.www, NOW, eid, True)
        self.assertEqual(out["total"], 1)
        self.assertEqual(out["hidden_count"], 1)
        self.assertEqual(self.public()["hidden"][0]["id"], eid)
        # следующий сбор приносит то же событие: по ссылке, и с другой датой — по названию и городу
        self.drop("b.json", {"events": [ev(), ev(url="https://other.pl/x", start="2027-01-11")]})
        out = self.run_()
        self.assertEqual((out["total"], out["skipped_hidden_now"]), (1, 2))
        self.assertNotIn(eid, self.ids())
        self.assertEqual(os.listdir(os.path.join(self.root, "rejected")), [])

    def test_unhide_restores(self):
        self.drop("a.json", {"events": [ev()]})
        self.run_()
        eid = self.ids()[0]
        be.set_hidden(self.root, self.www, NOW, eid, True)
        self.assertEqual(self.ids(), [])
        out = be.set_hidden(self.root, self.www, NOW, eid, False)
        self.assertEqual((out["total"], out["hidden_count"]), (1, 0))
        self.assertEqual(self.ids(), [eid])

    def test_bad_and_unknown_id(self):
        with self.assertRaises(ValueError):
            be.set_hidden(self.root, self.www, NOW, "../x; rm", True)
        with self.assertRaises(ValueError):
            be.set_hidden(self.root, self.www, NOW, "0123456789ab", True)

    def test_hidden_forgotten_after_keep_days(self):
        self.drop("a.json", {"events": [ev()]})
        self.run_()
        be.set_hidden(self.root, self.www, NOW, self.ids()[0], True)
        later = NOW + dt.timedelta(days=be.HIDE_KEEP_DAYS + 1)
        # то же название и город через год — скрытие уже забыто
        self.drop("b.json", {"events": [ev(start=(later + dt.timedelta(days=10)).date().isoformat())]})
        out = self.run_(later)
        self.assertEqual((out["hidden_count"], out["total"]), (0, 1))

    def test_main_hide_exit_code(self):
        import io
        import contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = be.main(["--root", self.root, "--www", self.www, "--now", NOW.isoformat(), "--hide", "zz"])
        self.assertEqual(rc, 1)
        self.assertIn("error", json.loads(buf.getvalue()))


class SitesTests(Base):
    def test_add_remove_and_validation(self):
        out = be.set_site(self.root, self.www, NOW, "https://expo-lodz.pl/kalendarz", "lodz", True)
        self.assertIn("добавлен", out["note"])
        be.set_site(self.root, self.www, NOW, "https://www.expo-lodz.pl/kalendarz/", "all", True)  # тот же адрес
        sites = self.public()["meta"]["sites"]
        self.assertEqual(len(sites), 1)
        self.assertEqual(sites[0]["scope"], "all")
        with self.assertRaises(ValueError):
            be.set_site(self.root, self.www, NOW, "https://x.pl/a b", "all", True)
        with self.assertRaises(ValueError):
            be.set_site(self.root, self.www, NOW, "javascript:alert(1)", "all", True)
        be.set_site(self.root, self.www, NOW, "https://expo-lodz.pl/kalendarz", "all", False)
        self.assertEqual(self.public()["meta"]["sites"], [])


if __name__ == "__main__":
    unittest.main()
