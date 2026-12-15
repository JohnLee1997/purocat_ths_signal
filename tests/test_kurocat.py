"""KuroCat 气泡上的字：切完不能超宽、不能丢字，数字和括号别从中间劈开；每批不超过它同时能显示的条数。
还有说话的顺序（先气泡后表情）和表情联动。都不连真的 KuroCat。"""
import configparser
import re
import time
import unittest

import kurocat
import narrative

STRIPPED = kurocat.TRIM + " "


def core(text):
    return "".join(c for c in text if c not in STRIPPED)


class SplitPillTests(unittest.TestCase):
    LINES = [
        "建议买入：贵州茅台（5日两倍量+大盘资金进场 今天（盘中未确认））",
        "准备入场：平安银行（刚站上 5 日均线）",
        "大盘（上证指数）3635.07，跌 0.12%，在 5 日线下方",
        "入场时间：上午 10:00–11:00 可以找买点",
        "平安银行：买入股票（12-09）",
        "准备入场：徐工机械（准备现金 2 天前）、平安银行（刚站上 5 日均线）",
        "准备入场：徐工机械（准备现金 本周（盘中未确认））、罗欣药业（准备现金 2 周前）",
        "收盘确认的信号：贵州茅台：买入股票；东晶电子：KDJ·金叉",
        "目前没有建议买入的；准备入场：徐工机械；其余先观望。",
        "贵州茅台今天放出倍量，是 5 日均量的 2.4 倍，看方向再定。",
        "长江电力跌破了 5 日均线（-0.33%），还在 20 日均线上方，先看看。",
        "徐工机械：当日大跌 -5.2%",
    ]

    def test_every_pill_fits_and_nothing_is_lost(self):
        for line in self.LINES:
            for limit in range(8, 25):
                pills = kurocat.split_pill(line, limit)
                self.assertEqual(core("".join(pills)), core(line), (line, limit, pills))
                for pill in pills:
                    self.assertLessEqual(kurocat._width(pill), limit + 1e-9, (line, limit, pill))
                    self.assertNotIn(pill[0], STRIPPED + kurocat.CLOSE, (line, limit, pill))
                    self.assertNotIn(pill[-1], STRIPPED + kurocat.OPEN, (line, limit, pill))

    def test_numbers_and_words_stay_whole(self):
        run = re.compile(r"[A-Za-z0-9][A-Za-z0-9.\-/:%]*")
        for line in self.LINES:
            whole = set(run.findall(line))
            for limit in range(8, 25):
                for pill in kurocat.split_pill(line, limit):
                    for token in run.findall(pill):
                        self.assertIn(token, whole, (line, limit, pill))     # 切出来的都是原句里完整的数
        self.assertEqual(kurocat.split_pill("平安银行：买入股票（12-09）", 13), ["平安银行：买入股票", "（12-09）"])
        self.assertEqual(kurocat.split_pill("徐工机械：当日大跌 -5.2%", 10), ["徐工机械", "当日大跌 -5.2%"])

    def test_bracketed_note_moves_to_the_next_pill(self):
        self.assertEqual(kurocat.split_pill("贵州茅台：5日两倍量+大盘资金进场（盘中未确认）", 21),
                         ["贵州茅台：5日两倍量+大盘资金进场", "（盘中未确认）"])
        self.assertEqual(kurocat.split_pill("准备入场：平安银行（刚站上 5 日均线）", 13),
                         ["准备入场：平安银行", "（刚站上 5 日均线）"])
        self.assertEqual(kurocat.split_pill("准备入场：徐工机械（准备现金 2 天前）、平安银行（刚站上 5 日均线）", 21),
                         ["准备入场：徐工机械（准备现金 2 天前）", "平安银行（刚站上 5 日均线）"])
        # 盘后复盘里做中长线的写法（理由里还套着一层“盘中未确认”）：括号套括号时整个挪到下一条，不从两个右括号中间断开
        self.assertEqual(kurocat.split_pill("准备入场：徐工机械（准备现金 本周（盘中未确认））、罗欣药业（准备现金 2 周前）", 24),
                         ["准备入场：徐工机械", "（准备现金 本周（盘中未确认））", "罗欣药业（准备现金 2 周前）"])
        self.assertEqual(kurocat.split_pill("建议买入：金字火腿（买入股票 本周（盘中未确认））", 24),
                         ["建议买入：金字火腿", "（买入股票 本周（盘中未确认））"])

    def test_short_line_is_left_alone(self):
        self.assertEqual(kurocat.split_pill("监控已开启", 6), ["监控已开启"])
        self.assertEqual(kurocat.split_pill("  先观望：\n上证指数  ", 24), ["先观望： 上证指数"])   # 气泡只有一行，换行压成空格

    def test_last_pill_is_not_a_lone_tail(self):
        for line in self.LINES:
            for limit in range(11, 25):
                pills = kurocat.split_pill(line, limit)
                if len(pills) > 1:
                    self.assertGreaterEqual(kurocat._width(pills[-1]), 3, (line, limit, pills))


class PillLimitTests(unittest.TestCase):
    def test_follows_the_cat_window_width(self):
        self.assertEqual(kurocat.pill_limit(147), 6)                # 猫缩得很小
        self.assertEqual(kurocat.pill_limit(280), 21)               # 撑到最小宽度，折三行
        self.assertEqual(kurocat.pill_limit(389), 23)               # 一行放得下
        self.assertEqual(kurocat.pill_limit(420), 24)
        self.assertEqual(kurocat.pill_limit(2000), 24)              # 再宽也不切得太长，读起来累

    def test_stays_readable_at_every_width(self):
        limits = [kurocat.pill_limit(w) for w in range(60, 3000)]
        self.assertGreaterEqual(min(limits), 6)
        self.assertLessEqual(max(limits), kurocat.PILL_CHARS)
        self.assertGreaterEqual(min(kurocat.pill_limit(w) for w in range(280, 700)), 18)   # 窄窗口里它自己折成三行


class ReportLinesTests(unittest.TestCase):
    def test_buckets_first_then_market_then_entry(self):
        lines = kurocat.report_lines([
            "【10:30 播报】", "入场时间：上午 10:00–11:00 可以找买点",
            "大盘（上证指数）3618.89，跌 0.57%，在 5 日线下方",
            "建议买入：贵州茅台（5日两倍量+大盘资金进场 今天（盘中未确认））",
            "准备入场：平安银行（刚站上 5 日均线）", "建议减仓：暂时没有", "先观望：上证指数"])
        self.assertEqual(lines, [
            "建议买入：贵州茅台（5日两倍量+大盘资金进场 今天（盘中未确认））",
            "准备入场：平安银行（刚站上 5 日均线）", "先观望：上证指数", "建议减仓：都没有",
            "大盘（上证指数）3618.89，跌 0.57%，在 5 日线下方", "入场时间：上午 10:00–11:00 可以找买点"])

    def test_empty_buckets_are_merged_into_one_line(self):
        self.assertEqual(kurocat.report_lines(["建议买入：暂时没有", "准备入场：徐工机械（刚站上 5 日均线）",
                                               "建议减仓：暂时没有", "先观望：长江电力"]),
                         ["准备入场：徐工机械（刚站上 5 日均线）", "先观望：长江电力", "建议买入、建议减仓：都没有"])

    def test_alerts_are_shortened(self):
        alerts = [{"side": "buy", "name": "贵州茅台", "rule": "5日两倍量+大盘资金进场", "stage": "盘中", "date": "2026-12-09",
                   "title": "贵州茅台：5日两倍量+大盘资金进场（2026-12-09）", "body": ""},
                  {"side": "ready", "name": "徐工机械", "rule": "大盘资金进场：准备现金", "stage": "收盘", "date": "2026-12-07",
                   "title": "徐工机械：大盘资金进场：准备现金（2026-12-07）", "body": ""},
                  {"side": "drop", "name": "长江电力", "rule": "当日大跌", "stage": "盘中", "date": "2026-12-09",
                   "title": "长江电力：当日大跌 -3.52%", "body": ""}]
        self.assertEqual(kurocat.alert_lines(alerts), ["贵州茅台：5日两倍量+大盘资金进场（盘中未确认）",
                                                       "徐工机械：准备现金（12-07）", "长江电力：当日大跌 -3.52%"])
        four = alerts * 2
        self.assertEqual(kurocat.alert_lines(four)[-1], "还有 3 条，见实时行情")

    def test_alerts_on_a_period_name_it(self):
        """周线、月线上成立的提醒，气泡里带上是哪根 K 线；做短线的和原来一样。"""
        def one(**fields):
            return dict({"side": "ready", "name": "长江电力", "rule": "超跌", "stage": "收盘", "date": "2026-12-07",
                         "title": "", "body": ""}, **fields)
        self.assertEqual(kurocat.alert_lines([one(scope="", when="12-07")]), ["长江电力：超跌（12-07）"])
        self.assertEqual(kurocat.alert_lines([one(scope="周线", when="12-07当周")]), ["长江电力：超跌（周线 12-07当周）"])
        self.assertEqual(kurocat.alert_lines([one(scope="月线", when="2026-11")]), ["长江电力：超跌（月线 2026-11）"])
        self.assertEqual(kurocat.alert_lines([one(scope="日线+周线", when="盘中未确认", stage="盘中")]),
                         ["长江电力：超跌（日线+周线 盘中未确认）"])


def alert(side, name="长江电力", rule="买入股票"):
    return {"side": side, "name": name, "rule": rule, "stage": "收盘", "date": "2026-12-09", "body": "",
            "title": "%s：当日大跌 -3.52%%" % name if side == "drop" else "%s：%s（2026-12-09）" % (name, rule)}


class FakeSpeaker:
    """替掉 KuroCatPet 里那个真会去连 KuroCat 的说话线程：只把要说的记下来。"""

    busy = False

    def __init__(self, jobs, notes=None):
        self.jobs, self.notes = jobs, [] if notes is None else notes

    def say(self, groups, seconds, status=None, action=None, after=None, tones=None, sources=None, source=None):
        self.jobs.append((status, action, after, tones, sources, source))

    def note(self, key, text, tone="", source="信号助手", seconds=120):
        self.notes.append((key, text, tone, source, seconds))
        return True

    def forget(self, key):
        self.notes.append(("forget", key))
        return True


class SpeakerTests(unittest.TestCase):
    """说话的顺序：先气泡、后表情；说完了再做后面的事。不连真的 KuroCat，把发事件的函数换掉。"""

    def setUp(self):
        self.sent, self.done = [], []
        self.old, kurocat.event = kurocat.event, lambda port=0, **fields: self.sent.append(fields) or True
        self.speaker = kurocat.Speaker()             # 不启动它的线程，直接调 _perform

    def tearDown(self):
        kurocat.event = self.old

    def perform(self, status, action, after=None):
        return self.speaker._perform(([["长江电力：买入股票（12-09）"]], 0.01, status, action, after, 0, None, None, None))

    def kinds(self):
        return [(f["kind"], f.get("status") or f.get("action")) for f in self.sent if f["kind"] != "bubble" or f["text"] == ""]

    def test_expression_comes_after_the_coloured_bubble(self):
        """带颜色的气泡在 KuroCat 那边自带一个表情（❌ 是生气脸）：表情要后发才不会被它盖掉。"""
        self.assertTrue(self.perform("error", "dizzy"))
        self.assertEqual(self.kinds(), [("status", "error"), ("action", "dizzy")])

    def test_after_runs_once_the_bubble_is_gone(self):
        self.assertTrue(self.perform("done", "happy", lambda: self.done.append("after")))
        self.assertEqual(self.kinds(), [("status", "done"), ("action", "happy")])
        self.assertEqual(self.done, ["after"])

    def test_no_expression_and_no_callback(self):
        self.assertTrue(self.perform("waiting", None))
        self.assertEqual(self.kinds(), [("status", "waiting")])

    def test_new_speech_cancels_the_callback(self):
        self.speaker.cancel.wait = lambda seconds: True            # 显示到一半来了新的一句话
        self.assertTrue(self.perform("error", "boop", lambda: self.done.append("after")))
        self.assertEqual(self.done, [])

    def test_nothing_happens_when_the_cat_is_away(self):
        kurocat.event = lambda port=0, **fields: False
        self.assertFalse(self.perform("done", "happy", lambda: self.done.append("after")))
        self.assertEqual(self.done, [])

    def test_clear_only_hides_bubbles(self):
        speaker = kurocat.Speaker()
        speaker.clear()
        self.assertEqual((speaker.pending[0], speaker.pending[1], speaker.pending[4]), ([[]], 3.0, None))

    def bubbles(self):
        return [(f["text"], f.get("status"), f["source"]) for f in self.sent if f["kind"] in ("bubble", "status")]

    def test_each_pill_can_have_its_own_colour_and_badge(self):
        """一批的每条气泡各自的颜色和角标（一条提醒一种颜色，指标提醒标「指标提醒」）。后发的在上面，所以记录是倒着的。"""
        groups = [["长江电力：买入股票"], ["长江电力：换手率过高", narrative.RISK[:10]], ["大盘 3618.89"]]
        tones, sources = ["error", "", "done"], ["信号助手", "指标提醒", ""]
        self.assertTrue(self.speaker._perform((groups, 0.01, None, None, None, 0, tones, sources, None)))
        self.assertEqual(self.bubbles(), [
            ("大盘 3618.89", None, "信号助手"),                      # 第四条：没给它单独的颜色和角标，白的、标「信号助手」
            (narrative.RISK[:10], "done", "信号助手"),                # 第三条：给了颜色，没给角标
            ("长江电力：换手率过高", None, "指标提醒"),
            ("长江电力：买入股票", "error", "信号助手")])

    def test_one_badge_for_the_whole_speech(self):
        """整句话共用的角标（AI 解读）；老式的 status 还是只给第一条上色（它在最上面，所以最后发）。"""
        self.assertTrue(self.speaker._perform(([["AI 解读第一段", "第二段"], ["第三段"]], 0.01, "error", None, None, 0, None, None, "AI 解读")))
        self.assertEqual(self.bubbles(), [("第三段", None, "AI 解读"), ("第二段", None, "AI 解读"), ("AI 解读第一段", "error", "AI 解读")])

    def test_a_single_pill_stays_until_the_next_speech(self):
        """“思考中”：单挂一条，不排队；下一句话来的时候和别的气泡一起收。"""
        self.assertTrue(self.speaker.note(kurocat.AI_SESSION, "AI 正在解读长江电力", tone="thinking", source=kurocat.AI_SOURCE))
        self.assertEqual([(f["kind"], f["status"], f["source"], f["session"]) for f in self.sent],
                         [("status", "thinking", "AI 解读", kurocat.AI_SESSION)])
        self.assertIn(kurocat.AI_SESSION, self.speaker.shown)
        self.speaker._show(["新的一句话"], 1)
        hide = next(f for f in self.sent if f["kind"] == "bubble" and f["text"] == "")
        self.assertEqual(hide["session"], kurocat.AI_SESSION)
        self.assertNotIn(kurocat.AI_SESSION, self.speaker.shown)


class FaceTests(unittest.TestCase):
    """表情联动：来提醒时按方向做，平时跟着整体情况走，情况变了才换。"""

    def setUp(self):
        self.actions = []
        self.old, kurocat.event = kurocat.event, lambda port=0, **fields: self.actions.append(fields.get("action")) or True
        self.jobs, self.notes = [], []
        self.pet = kurocat.KuroCatPet(configparser.ConfigParser(), log=lambda text: None)
        self.pet.speaker = FakeSpeaker(self.jobs, self.notes)      # 它自己的说话线程没活干，在一边等着

    def tearDown(self):
        kurocat.event = self.old

    def test_alert_face_follows_the_most_important_side(self):
        """表情按这一批里最重要的方向挑；第二个返回值是这种方向的气泡颜色（买入红、减仓绿、指标提醒白）。"""
        self.assertEqual(kurocat.alert_face([alert("reduce"), alert("buy")]), ("buy", "error"))
        self.assertEqual(kurocat.alert_face([alert("ready"), alert("reduce")]), ("reduce", "done"))
        self.assertEqual(kurocat.alert_face([alert("event"), alert("drop")]), ("drop", "error"))
        self.assertEqual(kurocat.alert_face([alert("event")]), ("event", ""))           # 指标提醒：白色
        self.assertEqual(kurocat.alert_face([alert("ready")]), ("ready", "error"))
        self.assertEqual(kurocat.alert_face([alert("没见过的方向")]), ("ready", "error"))
        self.assertEqual(dict(kurocat.TONES), {"": "白色", "error": "红色", "done": "绿色", "waiting": "黄色"})

    def test_alerts_use_the_mapped_expression(self):
        self.pet.show_alerts([alert("reduce")], 45)
        self.assertEqual(self.jobs[-1][1:3], ("boop", self.pet._settle))
        self.assertEqual((self.jobs[-1][3][0], self.jobs[-1][4][0]), ("done", "信号助手"))       # 建议减仓：绿
        self.assertEqual(self.actions, [])                # 提醒本身不碰平时的神情，等气泡收了再说
        self.pet.show_alerts([alert("buy"), alert("drop")], 45)
        self.assertEqual(self.jobs[-1][1], "happy")
        self.assertEqual((self.jobs[-1][3][:2], self.jobs[-1][4][:2]), (["error", "error"], ["信号助手", "信号助手"]))   # 买入、大跌：都红

    def test_alert_bubbles_carry_colour_badge_and_the_risk_line(self):
        """每条提醒一行、各按方向上色；指标提醒的角标是「指标提醒」；最后一条是风险提示（白的）；超过三条并成一行。"""
        event = dict(alert("event", name="罗欣药业", rule="换手率·换手率过高"), scope="日线", when="12-09")
        self.pet.show_alerts([alert("buy"), event, alert("reduce", name="徐工机械")], 45)
        tones, sources = self.jobs[-1][3], self.jobs[-1][4]
        self.assertEqual((tones[:3], sources[:3]), (["error", "", "done"], ["信号助手", "指标提醒", "信号助手"]))
        self.assertEqual((tones[3:], sources[3]), ([""] * (len(tones) - 3), "信号助手"))   # 后面只剩风险提示：白的、标「信号助手」
        self.assertEqual(kurocat.alert_rows([alert("buy")] * 5 + [event]), [
            ("长江电力：买入股票（12-09）", "error", "信号助手")] * 3 + [
            ("还有 3 条，见实时行情", "", "信号助手"), (narrative.RISK, "", "信号助手")])

    def test_the_risk_line_splits_at_the_comma_and_stays_with_the_alerts(self):
        """小猫窄的时候（一条气泡 21 个字）风险提示从中间的逗号处断成两条、算一组：一两条提醒时和提醒排在同一批；
        宽的时候（放得下 24 个字）就是一整条。没有提醒就没有可说的。"""
        self.assertEqual(kurocat.risk_pills(21), ["技术分析不代表未来收益", "股市有风险，入市需谨慎"])
        self.assertEqual(kurocat.risk_pills(24), [narrative.RISK])
        lines = ["长江电力：买入股票（12-09）", "徐工机械：买入股票（12-09）"]
        self.assertEqual(kurocat.batches(kurocat.pills_by_line(lines, 21) + [kurocat.risk_pills(21)]),
                         [lines + kurocat.risk_pills(21)])                                 # 四条，同一批
        self.pet.show_alerts([alert("buy"), alert("reduce", name="徐工机械")], 45)      # 这只猫默认 280 像素宽：一条气泡 21 个字
        self.assertEqual((self.jobs[-1][3], self.jobs[-1][4]), (["error", "done", "", ""], ["信号助手"] * 3 + [""]))   # 四条同一批；角标落在头一条上
        self.pet.view_w = 400                                                            # 宽一点：整句放得下
        self.pet.show_alerts([alert("buy")], 45)
        self.assertEqual((self.jobs[-1][3], self.jobs[-1][4]), (["error", ""], ["信号助手"] * 2))
        count = len(self.jobs)
        self.pet.show_alerts([], 45)
        self.assertEqual(len(self.jobs), count)

    def test_bubble_colours_can_be_changed_from_the_remind_page(self):
        self.pet.set_faces({}, play=False, bubbles=dict(kurocat.BUBBLES, buy="", event="done"))
        self.pet.show_alerts([alert("buy")], 45)
        self.assertEqual(self.jobs[-1][3][0], "")                                        # 买入选了白色
        self.pet.show_alerts([alert("event")], 45)
        self.assertEqual(self.jobs[-1][3][0], "done")                                    # 指标提醒选了绿色

    def test_ai_speech_is_badged_and_white(self):
        """AI 解读：先挂一条“思考中”（角标「AI 解读」），结果回来了说一段，气泡是白的、角标「AI 解读」。"""
        self.assertTrue(self.pet.thinking("AI 正在解读长江电力"))
        self.assertEqual(self.notes, [(kurocat.AI_SESSION, "AI 正在解读长江电力", "thinking", kurocat.AI_SOURCE, 120)])
        self.pet.ai_say(["AI 解读：DIF 在 DEA 下方。", narrative.RISK], 30)
        self.assertEqual((self.jobs[-1][2], self.jobs[-1][3], self.jobs[-1][5]), (self.pet._settle, None, "AI 解读"))
        self.pet.forget_thinking()                                                   # 没成、或者只在页面上看：把“思考中”收掉
        self.assertEqual(self.notes[-1], ("forget", kurocat.AI_SESSION))

    def test_mood_change_plays_the_resting_expression_once(self):
        self.pet.set_mood("state_buy")
        self.assertEqual(self.actions, ["happy"])
        self.pet._settle()
        self.assertEqual(self.actions, ["happy"])         # 说完一句话：不重做
        self.pet.set_mood("state_down")
        self.assertEqual(self.actions[-1], "sleep")
        self.pet._settle()
        self.assertEqual(self.actions[-2:], ["sleep", "sleep"])       # 下跌状态里：说完了接着睡
        self.pet.set_mood("state_calm")
        self.assertEqual(self.actions[-1], "wake")        # 是我们哄睡的，现在不该睡了：叫醒

    def test_nap_tick_waits_while_the_cat_is_busy(self):
        self.pet.set_mood("state_down")
        self.actions.clear()
        self.pet.speaker.busy = True
        self.pet._nap_tick()
        self.assertEqual(self.actions, [])
        self.pet.speaker.busy = False
        self.pet._nap_tick()
        self.assertEqual(self.actions, ["sleep"])
        self.pet.set_mood("state_calm")
        self.actions.clear()
        self.pet._nap_tick()
        self.assertEqual(self.actions, [])                # 不在下跌状态：不动它

    def test_monitoring_off_keeps_the_cat_asleep(self):
        self.pet.set_monitoring(False)
        deadline = time.time() + 2
        while "sleep" not in self.actions and time.time() < deadline:
            time.sleep(0.02)
        self.actions.clear()
        self.pet.set_mood("state_buy")                   # 监控关着：整体情况变了也不叫醒它
        self.assertEqual(self.actions, ["sleep"])
        self.pet.set_monitoring(True)
        deadline = time.time() + 2
        while "wake" not in self.actions and time.time() < deadline:
            time.sleep(0.02)
        self.assertIn("wake", self.actions)

    def test_settings_from_the_remind_page_win(self):
        self.pet.set_faces({"reduce": "angry", "state_down": ""})
        self.assertEqual((self.jobs, self.actions), ([], []))
        self.pet.show_alerts([alert("reduce")], 45)
        self.assertEqual((self.jobs[-1][1], self.jobs[-1][3][0]), ("angry", "done"))
        self.pet.set_mood("state_down")
        self.assertEqual(self.actions, [])                # 那一档选了"不做表情"：不哄它睡
        self.assertFalse(self.pet.napping)
        self.pet.set_faces({"reduce": "angry"})           # 改回默认：下跌状态，现在就该睡了
        self.assertEqual(self.actions, ["sleep"])
        self.pet.set_mood("state_buy")                   # 情况变了：醒来、开心
        self.assertEqual(self.actions[-1], "happy")
        self.actions.clear()
        self.pet.set_faces({}, play=False)               # 启动时只是同步设置：不示范
        self.assertEqual(self.actions, [])
        self.pet.set_faces({"state_buy": "curious"})     # 页签里改了联动：马上示范一遍
        self.assertEqual(self.actions, ["curious"])

    def test_old_names_in_saved_settings_still_count(self):
        """老版本的设置里，建议减仓叫 sell、准备入场叫 watch（用户当时选的表情不能丢）；不认识的档和表情不要。"""
        self.pet.set_faces({"sell": "angry", "watch": "think", "buy": "chin", "nope": "happy", "drop": "睡岗"}, play=False)
        self.assertEqual(self.pet.faces, dict(kurocat.FACES, reduce="angry", ready="think", buy="chin"))
        self.pet.show_alerts([alert("buy"), alert("ready")], 45)
        self.assertEqual((self.jobs[-1][1], self.jobs[-1][3][0]), ("chin", "error"))

    def test_thinking_starts_with_a_clear_face(self):
        self.assertEqual((kurocat._express(0, "think"), self.actions), (True, ["wake", "think"]))

    def test_there_is_no_menu_button_any_more(self):
        """菜单在 KuroCat 自己的右键菜单里，小猫旁边那个 ☰ 小按钮去掉了。"""
        self.assertFalse(hasattr(kurocat, "MenuHandle"))
        self.assertFalse(hasattr(self.pet, "clicked"))


class BatchTests(unittest.TestCase):
    def test_at_most_four_pills_per_batch_and_lines_stay_together(self):
        groups = kurocat.pills_by_line(["建议买入：贵州茅台（5日两倍量+大盘资金进场 今天（盘中未确认））",
                                        "准备入场：平安银行（刚站上 5 日均线）", "大盘（上证指数）3635.07，跌 0.12%，在 5 日线下方",
                                        "入场时间：上午 10:00–11:00 可以找买点"], 21)
        chunks = kurocat.batches(groups)
        for chunk in chunks:
            self.assertLessEqual(len(chunk), kurocat.PILLS)
            for group in groups:
                self.assertTrue(not group or all(pill in chunk for pill in group) or not any(pill in chunk for pill in group))
        self.assertEqual(sum(len(c) for c in chunks), sum(len(g) for g in groups))

    def test_one_very_long_line_is_split_across_batches(self):
        line = ["这是第%d句" % n for n in range(9)]
        self.assertEqual(kurocat.batches([line]), [line[:4], line[4:8], line[8:]])


class WatchdogTests(unittest.TestCase):
    """小猫被关掉（不是我们关的）：整个软件跟着退出，不再把它拉起来（拉起来就成了"退出以后过一会又自己启动"）。
    我们自己请它重启（不响应时）不算被关；刚拉起的 60 秒内也不算。"""

    def setUp(self):
        self.saved = {name: getattr(kurocat, name) for name in ("installed", "health", "_main_window", "launch", "close_cat")}
        self.calls = []
        kurocat.launch = lambda: self.calls.append("launch")
        kurocat.close_cat = lambda port=0: self.calls.append("close")
        kurocat.installed = lambda: True
        kurocat.health = lambda port=0: {"ok": True}          # 默认：猫好好开着
        kurocat._main_window = lambda: (0, 0, 0, 100, 100)
        self.closed = []
        self.pet = kurocat.KuroCatPet(configparser.ConfigParser(), log=lambda text: None)
        self.pet.speaker = FakeSpeaker([])
        self.pet.closed.connect(lambda: self.closed.append(True))

    def tearDown(self):
        for name, fn in self.saved.items():
            setattr(kurocat, name, fn)

    def gone(self, monitoring=True):
        kurocat.health = lambda port=0: None
        kurocat._main_window = lambda: None
        self.pet.on = monitoring
        self.pet._launched_at = time.time() - kurocat.LAUNCH_GRACE - 1

    def test_a_closed_cat_quits_the_app_instead_of_relaunching(self):
        self.gone()
        self.pet.check()
        self.assertEqual(self.closed, [True])                 # 退出整个软件
        self.assertEqual(self.calls, [])                      # 不再把它拉起来
        self.pet.check()                                       # 第二轮不会又来一遍
        self.assertEqual(self.closed, [True])

    def test_a_closed_cat_quits_even_with_monitoring_off(self):
        """监控关着也一样：猫没了就没有设置入口了，助手别变成看不见的僵尸。"""
        self.gone(monitoring=False)
        self.pet.check()
        self.assertEqual((self.closed, self.calls), ([True], []))

    def test_within_the_launch_grace_nothing_happens(self):
        """刚拉起 60 秒内猫还没冒头不算被关（它启动慢的时候）。"""
        self.gone()
        self.pet._launched_at = time.time()
        self.pet.check()
        self.assertEqual((self.closed, self.calls), ([], []))

    def test_turning_monitoring_on_brings_a_missing_cat_back(self):
        """开监控的时候猫不在：这回是你要它回来，拉起来（老行为，留着）。"""
        self.gone()
        self.pet._wake_sleep(True)
        self.assertEqual(self.calls, ["launch"])

    def test_a_deaf_cat_is_restarted_by_us_without_quitting(self):
        """猫开着但一直不响应：我们自己关它再拉它，不算被用户关掉，也不退出。"""
        kurocat.health = lambda port=0: None
        self.pet.on = True
        self.pet._deaf_since = time.time() - kurocat.DEAF_SECONDS - 1
        restarts = []
        self.pet._restart = lambda: restarts.append(True)
        self.pet.check()
        for _ in range(40):                                    # check 把重启丢到线程里去，等它一下
            if restarts:
                break
            time.sleep(0.05)
        self.assertEqual((restarts, self.closed), ([True], []))

    def test_a_deaf_cat_is_left_alone_when_monitoring_off(self):
        kurocat.health = lambda port=0: None
        self.pet.on = False
        self.pet._deaf_since = time.time() - kurocat.DEAF_SECONDS - 1
        restarts = []
        self.pet._restart = lambda: restarts.append(True)
        self.pet.check()
        time.sleep(0.2)
        self.assertEqual((restarts, self.closed), ([], []))


if __name__ == "__main__":
    unittest.main()
