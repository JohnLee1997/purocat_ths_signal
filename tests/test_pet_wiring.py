"""pet.py 里把监控引擎、AI 解读和小猫连起来的那几个处理函数（不经 Qt 的信号，直接调）：
解读回来了先等提醒的气泡说完、说的这几秒引擎不安排别的话；“思考中”挂上和收掉；旧版贴图宠物没有这些动作也不出错。
不联网、不开 KuroCat、不用数据目录。"""
import configparser
import threading
import time
import unittest

import kurocat
import narrative
import pet as pet_mod


class Speaker:
    """记账的“说话线程”：busy 是不是正有一句在头顶上。"""

    def __init__(self, busy=False):
        self.busy, self.jobs, self.notes = busy, [], []

    def say(self, groups, seconds, status=None, action=None, after=None, tones=None, sources=None, source=None):
        self.jobs.append((groups, seconds, status, tones, sources, source))

    def note(self, key, text, tone="", source="信号助手", seconds=120):
        self.notes.append(("note", key, text, tone, source, seconds))
        return True

    def forget(self, key):
        self.notes.append(("forget", key))
        return True

    def release(self, seconds):
        """这么多秒以后小猫头顶空下来。"""

        def run():
            time.sleep(seconds)
            self.busy = False

        threading.Thread(target=run, daemon=True).start()


class Pet:
    """记下让它做了什么。"""

    def __init__(self, kind="kurocat", busy=False):
        self.kind, self.calls = kind, []
        if kind == "kurocat":
            self.speaker = Speaker(busy)
            self.ai_say = lambda lines, seconds: self.calls.append(("ai_say", list(lines), seconds))
            self.thinking = lambda text: self.calls.append(("thinking", text))
            self.forget_thinking = lambda: self.calls.append(("forget",))
        self.say = lambda lines, seconds: self.calls.append(("say", list(lines), seconds))


class Monitor:
    def __init__(self):
        self.held = []
        self._quiet_until = 0.0

    def hold_speech(self, seconds):
        self.held.append(seconds)
        self._quiet_until = max(self._quiet_until, time.time() + seconds)


class WiringTests(unittest.TestCase):
    def app(self, pet, monitor):
        app = pet_mod.PetApp.__new__(pet_mod.PetApp)         # 不跑 __init__（它要开托盘、起服务）：只挂上这两个
        app.pet, app.monitor = pet, monitor
        return app

    def test_ai_speech_holds_the_engine_and_waits_for_the_bubbles(self):
        """解读回来了：提醒的气泡还在头顶上就先等（等的这几秒里一直让引擎先别安排别的话），空下来一拍半以后才说；
        说的这几秒引擎也不播报、不唠嗑。"""
        pet, monitor = Pet(busy=True), Monitor()
        app = self.app(pet, monitor)
        pet.speaker.release(0.6)
        began = time.time()
        app._wait_quiet(10)
        waited = time.time() - began
        self.assertGreaterEqual(waited, 2.0)                  # 0.6 秒气泡 + 一拍半
        self.assertLess(waited, 4)
        self.assertGreaterEqual(len(monitor.held), 8)         # 等的时候每四分之一秒说一声“我等着呢”
        self.assertTrue(all(seconds == 3 for seconds in monitor.held))
        app.on_ai_speech(["AI 解读 长江电力：", "DIF 在 DEA 下方。", narrative.RISK], 40)
        self.assertEqual((monitor.held[-1], pet.calls), (40, [("ai_say", ["AI 解读 长江电力：", "DIF 在 DEA 下方。", narrative.RISK], 40)]))

    def test_waiting_gives_up_after_the_limit(self):
        """气泡一直不空：最多等这么久（提醒 45 秒、播报 120 秒都短于它），然后照说。"""
        pet, monitor = Pet(busy=True), Monitor()
        app = self.app(pet, monitor)
        began = time.time()
        app._wait_quiet(1.2)
        self.assertLess(time.time() - began, 3)
        self.assertGreaterEqual(len(monitor.held), 2)

    def test_thinking_pill_on_and_off(self):
        pet, monitor = Pet(), Monitor()
        app = self.app(pet, monitor)
        app.on_ai_thinking("AI 正在解读 长江电力…")
        app.on_ai_forget()
        self.assertEqual(pet.calls, [("thinking", "AI 正在解读 长江电力…"), ("forget",)])

    def test_the_classic_pet_just_talks(self):
        """旧版贴图宠物：没有“思考中”这些动作，解读来了照普通的话说。"""
        pet, monitor = Pet(kind="classic"), Monitor()
        app = self.app(pet, monitor)
        app.on_ai_thinking("AI 正在解读…")
        app.on_ai_forget()
        app._wait_quiet(1)                                    # 它没有后台说话的那条线程：不用等
        self.assertEqual((pet.calls, monitor.held), ([], []))
        app.on_ai_speech(["AI 解读：DIF 在 DEA 下方。", narrative.RISK], 30)
        self.assertEqual((pet.calls, monitor.held), ([("say", ["AI 解读：DIF 在 DEA 下方。", narrative.RISK], 30)], [30]))

    def test_the_real_cat_speech_is_white_and_badged(self):
        """真的 KuroCatPet（不调 start，说话的那条线程换成记账的）：解读那段话整句共用角标「AI 解读」、不上色，
        最后一组是风险提示；“思考中”是蓝色的一条，角标也是「AI 解读」；没成就把那条收掉。"""
        cat = kurocat.KuroCatPet(configparser.ConfigParser(), log=lambda text: None)
        cat.speaker = Speaker()
        app = self.app(cat, Monitor())
        lines = ["AI 解读 长江电力：", "DIF 在 DEA 下方。", narrative.RISK]
        app.on_ai_thinking("AI 正在解读 长江电力…")
        app.on_ai_speech(lines, 40)
        app.on_ai_forget()
        self.assertEqual(cat.speaker.notes, [("note", kurocat.AI_SESSION, "AI 正在解读 长江电力…", "thinking", kurocat.AI_SOURCE, 120),
                                             ("forget", kurocat.AI_SESSION)])
        self.assertEqual(cat.speaker.jobs, [(kurocat.pills_by_line(lines[:-1], cat._limit()) + [kurocat.risk_pills(cat._limit())], 40,
                                             None, None, None, kurocat.AI_SOURCE)])


if __name__ == "__main__":
    unittest.main()
