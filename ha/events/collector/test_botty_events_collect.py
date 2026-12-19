"""Тесты сборщика афиши: cd ha/events/collector && python3 -m unittest -v test_botty_events_collect"""
import datetime as dt
import unittest
from unittest import mock

import botty_events_collect as c


class Tests(unittest.TestCase):
    def test_extract_fenced_and_raw(self):
        a, ev = c.extract_events('Вот:\n```json\n{"agent":"x","events":[{"title":"A"}]}\n```')
        self.assertEqual((a, len(ev)), ("x", 1))
        a, ev = c.extract_events('прочее {"events":[{"title":"B"},{"title":"C"}]} конец')
        self.assertEqual(len(ev), 2)

    def test_prompt_has_dates_and_task(self):
        p = c.build_prompt("FORMAT", {"id": "lodz", "days": 10, "task": "ЗАДАНИЕ"}, dt.date(2026, 12, 19))
        self.assertIn("2026-12-29", p)
        self.assertIn("ЗАДАНИЕ", p)
        self.assertIn("claude-lodz", p)

    def test_enrich_drops_dead_and_sets_image(self):
        res = {"https://a.pl/1": ("ok", ["https://a.pl/img.jpg"], "https://a.pl/1"),
               "https://b.pl/2": ("dead", [], "https://b.pl/2"), "https://c.pl/3": ("unknown", [], "https://c.pl/3")}
        with mock.patch.object(c, "check_link", side_effect=lambda u: res[u]):
            out, dropped = c.enrich([{"url": u} for u in res], True)
        self.assertEqual(dropped, 1)
        self.assertEqual(out[0]["image"], "https://a.pl/img.jpg")
        self.assertIs(out[1]["link_ok"], False)

    def test_candidates_order_and_filters(self):
        body = ('<script type="application/ld+json">{"@context":"https://schema.org","@type":"MusicEvent",'
                '"image":["https://cdn.x.pl/ev/band.jpg"]}</script>'
                '<meta property="og:image" content="/img/poster.jpg">'
                '<meta property="og:image" content="/static/logo.png">'
                '<img src="/i/icon.png" width="32"><img src="/i/hall-photo.webp">')
        self.assertEqual(c.image_candidates(body, "https://x.pl/e/1"),
                         ["https://cdn.x.pl/ev/band.jpg", "https://x.pl/img/poster.jpg", "https://x.pl/i/hall-photo.webp"])

    def test_shared_site_image_is_skipped(self):
        evs = [{"url": "https://arena.pl/a"}, {"url": "https://arena.pl/b"}, {"url": "https://arena.pl/c"}]
        cands = {id(evs[0]): ["https://arena.pl/og.jpg", "https://arena.pl/a.jpg"],
                 id(evs[1]): ["https://arena.pl/og.jpg", "https://arena.pl/b.jpg"],
                 id(evs[2]): ["https://arena.pl/og.jpg"]}
        c.pick_images(evs, cands)
        self.assertEqual([e.get("image") for e in evs], ["https://arena.pl/a.jpg", "https://arena.pl/b.jpg", None])

    def test_owner_sites_in_prompt(self):
        sites = [{"url": "https://expo-lodz.pl/kalendarz", "scope": "lodz"}, {"url": "https://x.de/messe", "scope": "all"},
                 {"url": "https://y.cz/", "scope": "weekly"}]
        run = {"id": "lodz-scena", "group": "lodz", "task": "T"}
        urls = c.sites_for(sites, run)
        self.assertEqual(urls, ["https://expo-lodz.pl/kalendarz", "https://x.de/messe"])
        p = c.build_prompt("F", run, dt.date(2026, 12, 19), urls)
        self.assertIn("- https://x.de/messe", p)
        self.assertNotIn("Сайты владельца", c.build_prompt("F", run, dt.date(2026, 12, 19), []))

    def test_redirects(self):
        self.assertTrue(c.moved_away("https://arena.pl/wydarzenia/taize-2", "https://arena.pl/"))
        self.assertTrue(c.moved_away("https://arena.pl/wydarzenia/taize-2", "https://www.arena.pl/wydarzenia/"))
        self.assertFalse(c.moved_away("http://arena.pl/e/x/", "https://www.arena.pl/e/x"))
        self.assertFalse(c.moved_away("https://bit.ly/abc", "https://arena.pl/e/x"))
        res = {"https://arena.pl/e/day-1": ("ok", ["https://arena.pl/1.jpg"], "https://arena.pl/e/day-1"),
               "https://arena.pl/e/day-2": ("ok", ["https://arena.pl/1.jpg"], "https://arena.pl/e/day-1")}
        with mock.patch.object(c, "check_link", side_effect=lambda u: res[u]):
            out, dropped = c.enrich([{"url": u} for u in res], True)
        self.assertEqual((len(out), dropped), (1, 1))
        self.assertEqual(out[0]["image"], "https://arena.pl/1.jpg")

    def test_model_image_ignored(self):
        with mock.patch.object(c, "check_link", return_value=("ok", [], "https://a.pl/1")):
            out, _ = c.enrich([{"url": "https://a.pl/1", "image": "https://made-up.pl/x.jpg"}], True)
        self.assertNotIn("image", out[0])


if __name__ == "__main__":
    unittest.main()
