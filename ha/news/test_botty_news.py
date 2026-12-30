"""Тесты S16: python3 -m unittest -v test_botty_news (из каталога ha/news)."""
import datetime as dt
import json
import os
import tempfile
import time
import unittest
from pathlib import Path

import botty_news as bn

NOW = dt.datetime(2026, 12, 12, 12, 0, tzinfo=dt.timezone.utc)

ITEM = """---
title: "Tailscale: исправлена уязвимость"
url: https://tailscale.com/security-bulletins/?utm_source=x#ts-2026-01
category: security
severity: high   # CVSS 8.1
affects: [tailscale, Linux Kernel]
source: chatgpt
published: 2026-12-11
tags:
  - cve
  - vpn
---
Затронуты версии до 1.106. Обновиться.
"""

AI = """---
title: Вышла новая модель
url: https://example.com/ai/model
category: ai
source: claude
---
Коротко о модели.
"""


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "inbox").mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def put(self, name, text, age=60):
        p = self.root / "inbox" / name
        p.write_text(text, encoding="utf-8")
        t = NOW.timestamp() - age
        os.utime(p, (t, t))
        return p

    def run_at(self, now=NOW, **kw):
        return bn.run(self.root, now=now, **kw)


class ParseTests(unittest.TestCase):
    def test_single_block(self):
        (fm, body), = bn.split_blocks(ITEM)
        self.assertEqual(fm["title"], "Tailscale: исправлена уязвимость")
        self.assertEqual(fm["severity"], "high")
        self.assertEqual(fm["affects"], ["tailscale", "Linux Kernel"])
        self.assertEqual(fm["tags"], ["cve", "vpn"])
        self.assertTrue(body.startswith("Затронуты"))

    def test_bundle_with_code_fence_and_crlf(self):
        text = "```markdown\r\n" + ITEM.replace("\n", "\r\n") + "\r\n" + AI + "```\r\n"
        blocks = bn.split_blocks(text)
        self.assertEqual(len(blocks), 2)
        self.assertEqual(blocks[1][0]["source"], "claude")

    def test_body_with_horizontal_rule_is_not_a_new_block(self):
        text = AI.rstrip() + "\n---\nещё текст\n"
        (fm, body), = bn.split_blocks(text)
        self.assertIn("ещё текст", body)

    def test_garbage(self):
        with self.assertRaises(bn.BlockError):
            bn.split_blocks("просто текст без шапки")

    def test_normalize_url(self):
        self.assertEqual(bn.normalize_url("HTTPS://Example.com/a/?utm_medium=x&id=5#frag"),
                         "https://example.com/a?id=5")

    def test_validate_errors(self):
        with self.assertRaises(bn.BlockError) as e:
            bn.validate({"title": "x", "url": "ftp://x", "category": "security",
                         "source": "Chat GPT"}, "")
        msg = str(e.exception)
        for part in ("url", "severity", "source", "текста"):
            self.assertIn(part, msg)

    def test_validate_normalizes(self):
        fm, body = bn.split_blocks(ITEM)[0]
        it = bn.validate(fm, body)
        self.assertEqual(it["affects"], ["tailscale", "linux-kernel"])
        self.assertEqual(it["published"], "2026-12-11")


class PipelineTests(Base):
    def test_ingest_and_digest(self):
        self.put("a.md", ITEM)
        self.put("b.md", AI)
        d = self.run_at()
        self.assertEqual(d["total"], 2)
        self.assertEqual(d["counts"]["ours"], 1)
        self.assertEqual(d["counts"]["ai"], 1)
        self.assertEqual(d["ours"][0]["severity"], "high")
        self.assertEqual(list((self.root / "inbox").iterdir()), [])
        self.assertTrue((self.root / "processed" / "2026-12-12" / "a.md").exists())
        self.assertEqual(json.loads((self.root / "digest.json").read_text())["total"], 2)

    def test_fresh_and_tmp_files_wait(self):
        self.put("fresh.md", AI, age=1)
        self.put("x.md.tmp", AI)
        d = self.run_at()
        self.assertEqual(d["total"], 0)
        self.assertEqual(d["inbox_waiting"], 1)

    def test_duplicates_merge_sources_and_raise_severity(self):
        self.put("a.md", ITEM)
        self.put("b.md", ITEM.replace("chatgpt", "claude").replace("high   #", "critical #")
                 .replace("?utm_source=x#ts-2026-01", ""))
        d = self.run_at()
        self.assertEqual(d["total"], 1)
        self.assertEqual(d["ours"][0]["src"], "chatgpt, claude")
        self.assertEqual(d["ours"][0]["severity"], "critical")
        self.assertEqual(d["last_run"]["merged"], 1)

    def test_partial_reject_keeps_good_blocks(self):
        bad = AI.replace("category: ai", "category: weather")
        self.put("bundle.md", ITEM + bad)
        d = self.run_at()
        self.assertEqual(d["total"], 1)
        self.assertEqual(d["rejected_count"], 1)
        reason = (self.root / "rejected" / "bundle.md.reason.txt").read_text(encoding="utf-8")
        self.assertIn("Принято блоков: 1", reason)
        self.assertIn("category", reason)

    def test_archive_and_seen(self):
        self.put("a.md", AI)
        self.run_at()
        later = NOW + dt.timedelta(days=15)
        d = self.run_at(now=later)
        self.assertEqual(d["total"], 0)
        self.assertEqual(d["last_run"]["archived"], 1)
        line = (self.root / "archive" / "2026-12.jsonl").read_text(encoding="utf-8").strip()
        self.assertEqual(json.loads(line)["title"], "Вышла новая модель")
        # тот же url снова — дубликат архива; с update: true — возвращается
        self.put("again.md", AI, age=60 - 15 * 86400)
        d = self.run_at(now=later)
        self.assertEqual((d["total"], d["last_run"]["duplicates"]), (0, 1))
        self.put("upd.md", AI.replace("source: claude", "source: claude\nupdate: true")
                 .replace("Коротко о модели.", "Модель открыли."), age=60 - 15 * 86400)
        d = self.run_at(now=later)
        self.assertEqual(d["total"], 1)
        self.assertEqual(d["ai"][0]["summary"], "Модель открыли.")

    def test_archive_view_groups_by_week(self):
        for k, day in enumerate((2, 3, 9)):  # 02.11 (пн) и 03.11 — одна неделя, 09.11 — другая
            text = AI.replace("/model", f"/m{k}").replace("Вышла новая модель", f"Модель {k}")
            at = dt.datetime(2026, 11, day, 12, tzinfo=dt.timezone.utc)
            self.put(f"{k}.md", text, age=(NOW - at).total_seconds() + 60)
            self.run_at(now=at)
        # старая новость за пределами 90 дней
        at = dt.datetime(2026, 8, 1, 12, tzinfo=dt.timezone.utc)
        self.put("old.md", AI.replace("/model", "/old"), age=(NOW - at).total_seconds() + 60)
        self.run_at(now=at)
        self.run_at(now=dt.datetime(2026, 12, 20, 12, tzinfo=dt.timezone.utc))
        v = json.loads((self.root / "archive_view.json").read_text(encoding="utf-8"))
        self.assertEqual(v["total"], 3)
        self.assertEqual([w["w"] for w in v["weeks"]], ["09.11–15.11.2026", "02.11–08.11.2026"])
        self.assertEqual([w["n"] for w in v["weeks"]], [1, 2])
        self.assertEqual(v["weeks"][0]["items"][0]["t"], "Модель 2")
        self.assertEqual(v["weeks"][0]["items"][0]["i"], "🤖")

    def test_archive_view_limit(self):
        for k in range(5):
            self.put(f"{k}.md", AI.replace("/model", f"/m{k}"))
        self.run_at()
        bn.run(self.root, now=NOW + dt.timedelta(days=15), archive_limit=2)
        v = json.loads((self.root / "archive_view.json").read_text(encoding="utf-8"))
        self.assertEqual((v["total"], v["shown"]), (5, 2))

    def test_cleanup_raw(self):
        self.put("a.md", AI)
        self.run_at()
        p = self.root / "processed" / "2026-12-12" / "a.md"
        old = NOW.timestamp() - 31 * 86400
        os.utime(p, (old, old))
        d = self.run_at()
        self.assertFalse(p.exists())
        self.assertFalse(p.parent.exists())
        self.assertEqual(d["last_run"]["deleted_raw"], 1)

    def test_old_mtime_file_is_not_deleted_right_away(self):
        self.put("old.md", "мусор", age=100 * 86400)
        d = self.run_at(now=dt.datetime.now(dt.timezone.utc))
        self.assertEqual(d["rejected_count"], 1)
        self.assertEqual(d["last_run"]["deleted_raw"], 0)

    def test_security_sorted_by_severity(self):
        low = AI.replace("category: ai", "category: security\nseverity: low").replace("/model", "/low")
        crit = AI.replace("category: ai", "category: security\nseverity: critical").replace("/model", "/crit")
        self.put("1.md", low)
        self.put("2.md", crit)
        d = self.run_at()
        self.assertEqual([i["severity"] for i in d["security"]], ["critical", "low"])

    def test_cli_prints_json(self):
        self.put("a.md", AI, age=3600)
        import io, contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            bn.main(["--root", str(self.root)])
        self.assertEqual(json.loads(buf.getvalue())["total"], 1)


SCHOOL = """---
title: Substitutions list - 17.12.2026
url: https://web.toddleapp.com/parent?locationContext=abc&source=email
category: school
source: toddle
published: 2026-12-16
tags: [announcement, year-3]
images: [aaa111.png, bbb222.png, ../evil.png]
---
Замены на 17.12: у Year 3 вместо английского — математика.
"""


class SchoolImagesTests(Base):
    def setUp(self):
        super().setUp()
        self.www = self.root / "www"
        img = self.root / "inbox" / "img"
        img.mkdir()
        for n in ("aaa111.png", "bbb222.png"):
            (img / n).write_bytes(b"\x89PNG")

    def test_school_section_and_images_moved(self):
        self.put("s.md", SCHOOL)
        d = self.run_at(www=self.www)
        self.assertEqual(d["counts"]["school"], 1)
        it = d["school"][0]
        self.assertEqual(it["images"], ["/local/botty-news/img/aaa111.png", "/local/botty-news/img/bbb222.png"])
        self.assertIn("year-3", it["tags"])
        self.assertTrue((self.www / "img" / "aaa111.png").exists())
        self.assertFalse((self.root / "inbox" / "img" / "aaa111.png").exists())

    def test_without_www_images_ignored(self):
        self.put("s.md", SCHOOL)
        d = self.run_at()
        self.assertNotIn("images", d["school"][0])

    def test_school_keep_days_and_image_cleanup(self):
        self.put("s.md", SCHOOL)
        self.run_at(www=self.www, keep_days=5, keep_days_school=7, raw_days=6)
        d = self.run_at(now=NOW + dt.timedelta(days=6), www=self.www, keep_days=5, keep_days_school=7, raw_days=6)
        self.assertEqual(d["counts"]["school"], 1)  # 6 дней < 7
        for p in (self.www / "img").iterdir():  # картинки старые, но новость жива — не удаляем
            t = NOW.timestamp() - 10 * 86400
            os.utime(p, (t, t))
        self.run_at(now=NOW + dt.timedelta(days=6), www=self.www, keep_days=5, keep_days_school=7, raw_days=6)
        self.assertTrue((self.www / "img" / "aaa111.png").exists())
        d = self.run_at(now=NOW + dt.timedelta(days=8), www=self.www, keep_days=5, keep_days_school=7, raw_days=6)
        self.assertEqual(d["counts"]["school"], 0)
        self.assertFalse((self.www / "img" / "aaa111.png").exists())


if __name__ == "__main__":
    unittest.main()
