import datetime as dt
import unittest
from unittest import mock

import botty_dispatcher as d

NOW = dt.datetime(2026, 12, 5, 23, 7)


class Templates(unittest.TestCase):
    def t(self, text):
        r = d.try_template(text, NOW)
        return r and r[1]

    def test_time_date(self):
        self.assertEqual(self.t("Который час?"), "Сейчас 23:07.")
        self.assertEqual(self.t("сколько сейчас времени"), "Сейчас 23:07.")
        self.assertEqual(self.t("Какое сегодня число?"), "Сегодня 5 декабря, суббота.")
        self.assertEqual(self.t("Какой сегодня день недели?"), "Сегодня суббота.")

    def test_arith(self):
        self.assertEqual(self.t("Сколько будет 15 умножить на 4?"), "60.")
        self.assertEqual(self.t("Сколько будет 250 плюс 375?"), "625.")
        self.assertEqual(self.t("сколько будет 7 на 8"), "56.")
        self.assertEqual(self.t("посчитай (2+3)*4"), "20.")
        self.assertEqual(self.t("Сколько будет 10 разделить на 4?"), "2,5.")
        self.assertEqual(self.t("Корень из 144?"), "Корень из 144 равен 12.")
        self.assertIsNone(self.t("Сколько будет 1 разделить на 0?"))
        self.assertIsNone(self.t("Сколько минут в трех часах?"))
        self.assertIsNone(self.t("сколько будет __import__('os')"))

    def test_small_talk_and_cloud(self):
        self.assertEqual(self.t("Привет"), "Привет! Чем помочь?")
        self.assertEqual(self.t("Спасибо большое"), "Пожалуйста!")

    def test_not_templates(self):
        for q in ["Включи свет на кухне", "Привет, напиши стих про кота", "Почему небо голубое?",
                  "Включи ночник через 10 минут", "Какая температура в спальне?"]:
            self.assertIsNone(d.try_template(q, NOW), q)


class Routing(unittest.TestCase):
    cfg = {"HA_URL": "http://ha:8123", "HA_TOKEN": "x", "HA_AGENT_ID": ""}

    def test_ha_handles_device(self):
        with mock.patch.object(d, "ask_ha", return_value=("Включил свет", "c1")):
            r = d.route("Включи свет на кухне", None, self.cfg)
        self.assertEqual((r["route"], r["answer"], r["conversation_id"]), ("ha", "Включил свет", "c1"))

    def test_not_device_goes_to_pc(self):
        with mock.patch.object(d, "ask_ha", return_value=(None, None)):
            self.assertEqual(d.route("Напиши стих", None, self.cfg)["route"], "pc")

    def test_ha_down(self):
        with mock.patch.object(d, "ask_ha", side_effect=d.HAError("URLError")):
            self.assertEqual(d.route("Включи свет", None, self.cfg)["answer"], d.HA_UNAVAILABLE)
            self.assertEqual(d.route("Напиши стих", None, self.cfg)["route"], "pc")

    def test_ha_not_configured(self):
        r = d.route("Включи свет", None, {"HA_URL": "", "HA_TOKEN": ""})
        self.assertEqual(r["answer"], d.HA_UNAVAILABLE)
        self.assertEqual(d.route("Напиши стих", None, {"HA_URL": "", "HA_TOKEN": ""})["route"], "pc")


class Cloud(unittest.TestCase):
    cfg = {"BRIDGE_URL": "http://pc:8200", "BRIDGE_TOKEN": "t"}

    def test_parse(self):
        self.assertEqual(d.parse_cloud("Спроси Claude, как дела у Марса?"), ("claude", "как дела у марса?"))
        self.assertEqual(d.parse_cloud("спроси чат джипити: что такое zigbee"), ("chatgpt", "что такое zigbee"))
        self.assertEqual(d.parse_cloud("через gpt переведи hello"), ("chatgpt", "переведи hello"))
        self.assertIsNone(d.parse_cloud("Спроси гемини про погоду"))  # Gemini не используется
        self.assertIsNone(d.parse_cloud("Включи свет"))

    def _resp(self, code, body):
        import io, json, urllib.error
        if code == 200:
            return mock.MagicMock(__enter__=lambda s: io.BytesIO(json.dumps(body).encode()), __exit__=lambda *a: None)
        return urllib.error.HTTPError("u", code, "x", {}, io.BytesIO(json.dumps(body).encode()))

    def _route(self, effect, connect_ok=True):
        conn = mock.MagicMock() if connect_ok else mock.MagicMock(side_effect=OSError)
        with mock.patch.object(d.socket, "create_connection", conn), \
             mock.patch.object(d.urllib.request, "urlopen", side_effect=effect) as uo:
            r = d.route("Спроси Claude, сколько лет Луне?", None, self.cfg)
        return r, uo

    def test_ok(self):
        r, uo = self._route([self._resp(200, {"answer": "4,5 млрд лет"})])
        self.assertEqual((r["route"], r["answer"]), ("cloud", "4,5 млрд лет"))
        body = __import__("json").loads(uo.call_args[0][0].data)
        self.assertEqual(body, {"provider": "claude", "text": "сколько лет луне?"})

    def test_limit_429(self):
        r, _ = self._route([self._resp(429, {"answer": "Лимит Claude исчерпан"})])
        self.assertEqual(r["answer"], "Лимит Claude исчерпан")

    def test_pc_off(self):
        r, uo = self._route([], connect_ok=False)
        self.assertEqual(r["answer"], d.BRIDGE_DOWN)
        uo.assert_not_called()

    def test_not_configured(self):
        self.assertEqual(d.route("спроси claude привет", None, {})["answer"], d.CLOUD_UNAVAILABLE)


class PC(unittest.TestCase):
    cfg = {"PC_URL": "http://pc:11434", "PC_MODEL": "botty-pc"}

    def _resp(self, body):
        import io, json
        return mock.MagicMock(__enter__=lambda s: io.BytesIO(json.dumps(body).encode()), __exit__=lambda *a: None)

    def _ask(self, text, cid, effect, connect_ok=True, cfg=None):
        conn = mock.MagicMock() if connect_ok else mock.MagicMock(side_effect=OSError)
        with mock.patch.object(d, "ask_ha", return_value=(None, None)),              mock.patch.object(d.socket, "create_connection", conn),              mock.patch.object(d.urllib.request, "urlopen", side_effect=effect) as uo:
            r = d.route(text, cid, cfg or self.cfg)
        return r, uo

    def test_answer_and_history(self):
        import json
        d._pc_hist.clear()
        r, uo = self._ask("Напиши стих", None, [self._resp({"message": {"content": "Кот на батарее."}})])
        self.assertEqual((r["route"], r["answer"]), ("pc", "Кот на батарее."))
        cid = r["conversation_id"]
        self.assertTrue(cid)
        body = json.loads(uo.call_args[0][0].data)
        self.assertEqual((body["model"], body["think"], body["stream"], body["keep_alive"]), ("botty-pc", False, False, "5m"))
        self.assertTrue(uo.call_args[0][0].full_url.endswith("/api/chat"))
        r, uo = self._ask("А еще один?", cid, [self._resp({"message": {"content": "Второй."}})])
        msgs = json.loads(uo.call_args[0][0].data)["messages"]
        self.assertEqual([m["role"] for m in msgs], ["system", "user", "assistant", "user"])
        self.assertEqual(r["conversation_id"], cid)

    def test_pc_off(self):
        r, uo = self._ask("Напиши стих", None, [], connect_ok=False)
        self.assertEqual((r["route"], r["answer"]), ("pc", d.PC_DOWN))
        uo.assert_not_called()

    def test_pc_error(self):
        r, _ = self._ask("Напиши стих", None, [TimeoutError()])
        self.assertEqual(r["answer"], d.PC_DOWN)

    def test_not_configured(self):
        r, uo = self._ask("Напиши стих", None, [], cfg={"PC_URL": ""})
        self.assertEqual(r["answer"], d.PC_UNAVAILABLE)
        uo.assert_not_called()


class HANotMine(unittest.TestCase):
    def _ha(self, text, code):
        import io, json
        body = {"response": {"response_type": "error", "data": {"code": code},
                             "speech": {"plain": {"speech": "Отсутствует объект"}}}, "conversation_id": "c"}
        resp = mock.MagicMock(__enter__=lambda s: io.BytesIO(json.dumps(body).encode()), __exit__=lambda *a: None)
        with mock.patch.object(d.urllib.request, "urlopen", return_value=resp):
            return d.ask_ha(text, None, {"HA_URL": "http://ha:8123", "HA_TOKEN": "t"})

    def test_question_with_false_area_goes_on(self):
        self.assertEqual(self._ha("Почему небо голубое? Ответь в двух предложениях.", "no_valid_targets"), (None, None))

    def test_device_without_target_stays_in_ha(self):
        self.assertEqual(self._ha("Включи свет на кухне", "no_valid_targets")[0], "Отсутствует объект")


if __name__ == "__main__":
    unittest.main()
