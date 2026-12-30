"""Тесты S19: python3 -m unittest -v test_botty_toddle_mail (из каталога ha/toddle).
Письмо — выдуманное, по структуре настоящего уведомления Toddle, пересланного из Outlook (2026-12-20)."""
import email
import email.policy
import os
import sys
import tempfile
import unittest
from email.message import EmailMessage
from pathlib import Path
from unittest import mock

import botty_toddle_mail as tm

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "news"))
import botty_news as bn  # noqa: E402

UP = "https://cloud.toddleapp.com/thumber/fit-in/514x615/https:/cloud.toddleapp.com/eu-west-1/p/ORG/content/rt/uploads/{0}/img{0}.png?iat=1&amp;sig=ab{0}"
HTML = f"""<html><head><style>.x{{color:red}}</style></head><body>
<p>BR,<br>Sender</p>
<div><b>From:</b> Jane Teacher via Toddle &lt;no-reply@toddleapp.com&gt;<br>
<b>Sent:</b> Wednesday, December 16, 2026 7:12 PM<br><b>To:</b> Parent, Some<br>
<b>Subject:</b> School announcement: Substitutions list - 17.12.2026</div>
<p>WARNING: This is an EXTERNAL email. Do not open attachments.</p>
<table><tr><td class="phxfwkt5cvxxf7b1fee9b643">Example Int. School of Somewhere</td></tr>
<tr><td>f7b1fee9b643</td></tr>
<tr><td>phxfwkt5cvxxf7b1fee9b643Substitutions list - 17.12.2026</td></tr>
<tr><td>Teachers please note the changes below.</td></tr>
<tr><td><img src="{UP.format(1)}"><img src="{UP.format(2)}"></td></tr>
<tr><td>Sent by</td></tr>
<tr><td><img src="https://cloud.toddleapp.com/eu-west-1/p/ORG/content/abc/Avatar.png?iat=1&amp;sig=x"></td></tr>
<tr><td>Jane Teacher</td></tr><tr><td>16 Dec, 2026 at 7:11 PM</td></tr>
<tr><td>Related students</td></tr><tr><td>KD</td></tr><tr><td>Kid Doe... + 2 more</td></tr><tr><td>Year 3</td></tr>
<tr><td><a href="https://web.toddleapp.com/parent?locationContext=QUJD&amp;source=email&amp;region=eu-west-1">View announcement on Toddle</a></td></tr>
<tr><td>Stay connected, informed and involved, everywhere!</td></tr>
<tr><td><img src="https://cloud.toddleapp.com/assets/email_templates/logos/toddle.png?sig=1"></td></tr>
</table></body></html>"""


def make_msg(html=HTML, subject="FW: School announcement: Substitutions list - 17.12.2026",
             frm="Parent <parent@work.example>"):
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = frm, "me@example.com", subject
    m["Date"] = "Sun, 20 Dec 2026 17:37:58 +0100"
    m["Message-ID"] = "<abc123@example.com>"
    m.set_content("plain fallback")
    m.add_alternative(html, subtype="html")
    return email.message_from_bytes(m.as_bytes(), policy=email.policy.default)


class ParseTests(unittest.TestCase):
    def test_forwarded_announcement(self):
        it = tm.parse_message(make_msg())
        self.assertEqual(it["kind"], "Объявление школы")
        self.assertEqual(it["title"], "Substitutions list - 17.12.2026")
        self.assertEqual(it["author"], "Jane Teacher")
        self.assertEqual(it["published"], "2026-12-16")
        self.assertEqual(it["classes"], ["Year 3"])
        self.assertEqual(len(it["images"]), 2)  # без аватара и логотипа
        self.assertTrue(all("/uploads/" in u and "&amp;" not in u for u in it["images"]))
        self.assertTrue(it["link"].startswith("https://web.toddleapp.com/parent?locationContext=QUJD&source=email"))
        self.assertEqual(it["body"], "Teachers please note the changes below.")
        self.assertNotIn("Kid Doe", it["body"])

    def test_not_toddle_ignored(self):
        self.assertIsNone(tm.parse_message(make_msg(html="<p>Hello</p>", subject="Lunch", frm="a@b.c")))

    def test_direct_email_without_forward_header(self):
        html = HTML.split("<p>WARNING")[1].split("</p>", 1)[1]
        it = tm.parse_message(make_msg(html="<html><body>" + html, subject="School announcement: Trip",
                                       frm="Jane Teacher via Toddle <no-reply@toddleapp.com>"))
        self.assertEqual(it["title"], "Trip")
        self.assertEqual(it["published"], "2026-12-16")

    def test_strip_subject(self):
        self.assertEqual(tm.strip_subject("Fwd: RE: School announcement: X"), ("Объявление школы", "X"))
        self.assertEqual(tm.strip_subject("Something plain"), ("", "Something plain"))

    def test_summary_parse_and_fallback(self):
        self.assertEqual(tm.parse_summary('ok {"summary": "Замены  на 17.12"} '), "Замены на 17.12")
        it = {"body": "", "title": "t"}
        self.assertIn("картинками (2", tm.fallback_summary(it, 2))


class PipelineTests(unittest.TestCase):
    """Письмо → outbox → обработчик S16: новость в секции «Школа» с картинками."""

    def test_end_to_end_with_news_handler(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            cfg = dict(tm.DEFAULTS, STATE_DIR=str(tmp / "state"))
            state = tm.State(str(tmp / "state" / "seen.json"))

            def fake_download(urls, dest, timeout=20):
                names = []
                for u in urls:
                    n = tm.image_name(u, "png")
                    Path(dest, n).write_bytes(b"\x89PNG")
                    names.append(n)
                return names

            with mock.patch.object(tm, "download_images", fake_download), \
                    mock.patch.object(tm, "call_claude", return_value='{"summary": "Замены на 17.12 для Year 3: нет изменений."}'):
                path = tm.handle(cfg, make_msg(), state, summarize=True)
                self.assertIsNone(tm.handle(cfg, make_msg(), state, summarize=True))  # повтор
            # имитируем доставку в шару: картинки в inbox/img, .md в inbox
            news = tmp / "news"
            (news / "inbox" / "img").mkdir(parents=True)
            d = Path(path).parent
            for p in (d / "img").iterdir():
                p.rename(news / "inbox" / "img" / p.name)
            md = news / "inbox" / Path(path).name
            Path(path).rename(md)
            os.utime(md, (0, 0))
            digest = bn.run(news, www=tmp / "www")
            self.assertEqual(digest["counts"]["school"], 1, (news / "rejected").exists() and list((news / "rejected").iterdir()))
            item = digest["school"][0]
            self.assertEqual(item["title"], "Substitutions list - 17.12.2026")
            self.assertTrue(item["summary"].startswith("Объявление школы · Jane Teacher. Замены"))
            self.assertEqual(len(item["images"]), 2)
            self.assertIn("year-3", item["tags"])
            self.assertEqual(len(list((tmp / "www" / "img").iterdir())), 2)


if __name__ == "__main__":
    unittest.main()
