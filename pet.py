"""桌面宠物版信号助手。

    python pet.py                正常启动：桌宠（KuroCat 小猫，右键菜单里有「股票」页签）+ 后台监控
    python pet.py --demo         演示模式：不联网，把小猫要说的话打进控制台
    python pet.py --install-kurocat   安装桌宠 KuroCat（带「股票」页签的那一份），然后退出

桌宠是开源的 KuroCat（kurocat.py 负责驱动它），旧版的贴图宠物 2026-12-15 删掉了。监控引擎到点让它播报一次
（哪些自选建议买入、准备入场、先观望），中间隔几分钟唠一句（谁破了 5 日线、谁放量大涨、谁超跌）。
KuroCat 自己的右键菜单里多了一个第四页签「股票」（外观 ｜ 互动 ｜ 系统 ｜ 股票）：行情、自选、指标、信号、提醒、
设置六页，设置都在那儿。那一页由 webui.py 和 web/ 提供，KuroCat 要用 kurocat_custom/ 里编译的那一份。
说什么在 narrative.py，什么时候说在 monitor.py（一天的安排见 schedule.py，取数见 sources.py 和 quotes.py）。

要用 Anaconda 的 Python（自带 PyQt5 和 numpy），后台运行用 pythonw.exe；打包成 exe 的版本直接双击运行。
"""
import configparser
import datetime as dt
import itertools
import os
import shutil
import sys
import tempfile
import threading
import time
import winreg

if getattr(sys, "frozen", False):          # PyInstaller 打包以后：配置、日志挨着 exe 放（安装目录可写）
    BASE_DIR = os.path.dirname(sys.executable)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG = os.path.join(BASE_DIR, "config.ini")
LOG_FILE = os.path.join(BASE_DIR, "check.log")
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "THSSignalPet"

# 直接双击或被计划任务拉起时，Qt 依赖的 DLL 所在目录不在 PATH 里，先补上
_CONDA_BIN = os.path.join(os.path.dirname(sys.executable), "Library", "bin")
if os.path.isdir(_CONDA_BIN) and _CONDA_BIN.lower() not in os.environ.get("PATH", "").lower():
    os.environ["PATH"] = _CONDA_BIN + os.pathsep + os.environ.get("PATH", "")

from PyQt5.QtCore import QObject, Qt, QTimer, pyqtSignal  # noqa: E402
from PyQt5.QtWidgets import QApplication, QMessageBox, QProgressDialog  # noqa: E402

import ai  # noqa: E402
import kurocat  # noqa: E402

import narrative  # noqa: E402
import notify  # noqa: E402
import periods  # noqa: E402
import portfolio  # noqa: E402
import quotes  # noqa: E402
import rules  # noqa: E402
import schedule  # noqa: E402
from monitor import Monitor  # noqa: E402
from store import Store, first_run  # noqa: E402
from webui import WebUI  # noqa: E402

STYLE = """
QWidget { font-family: "Microsoft YaHei"; font-size: 10pt; }
QTableWidget { gridline-color: #d9dde5; }
QHeaderView::section { background: #eef1f6; border: none; border-bottom: 1px solid #c9cfda; padding: 6px; }
QPushButton { padding: 5px 14px; }
QLineEdit, QSpinBox, QComboBox, QPlainTextEdit { padding: 4px; }
QListWidget::item { padding: 4px; }
"""

# 演示、截图用的编好的数据：(代码, 名称, 现价, 昨收, 涨跌幅, 时间, 最新信号)
SAMPLE = [("sh600519", "贵州茅台", "1518.10", 1502.00, 1.07, "11:20:52", "量能·倍量 12-08、大盘资金进场·买入股票 12-08"),
          ("sz000001", "平安银行", "12.12", 12.19, -0.57, "11:20:54", "KDJ·金叉 12-08"),
          ("sh000001", "上证指数", "3618.89", 3639.59, -0.57, "11:20:54", "大盘资金进场·准备现金 11-17")]
DEMO_RULES = {"buy": "5日两倍量+大盘资金进场（盘中未确认）", "reduce": "大盘资金进场：见顶清仓（2026-12-09）",
              "drop": "当日大跌 -3.52%"}
# 演示用的分档和台词。为什么那句带指标；此刻成立的只列指标自己的信号
DEMO_CLASSES = {
    "sh600519": {"side": "buy", "reason": "5日两倍量+大盘资金进场（量能·倍量、大盘资金进场·买入股票） 今天（盘中未确认）",
                 "states": ["量能·倍量"]},
    "sz000001": {"side": "ready", "reason": "站上5日均线 今天", "states": []},
    "sh000001": {"side": "watch", "reason": "当前没有任何信号", "states": []},
}
DEMO_CHAT = ["平安银行的 KDJ：K 72.4、D 61.8、J 93.6，K 在 D 上方。", "贵州茅台这根日线的量是 5 日均量的 2.4 倍，指标上算倍量。",
             "上证指数的 5 日线在 10 日线下方，10 日线在 20 日线下方，空头排列。", "盯了半天没什么大动静，先喝口水。"]
DEMO_REPORT = ["【10:30 播报】", "大盘（上证指数）3618.89，跌 0.57%，在 5 日线下方", "入场时间：上午 10:00–11:00 可以找买点",
               "建议买入：贵州茅台（5日两倍量+大盘资金进场（量能·倍量、大盘资金进场·买入股票） 今天（盘中未确认））",
               "准备入场：平安银行（站上5日均线 今天）", "建议卖出：暂时没有"]


def log(msg):
    line = "[%s] %s" % (dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), msg)
    if sys.stdout:
        print(line)
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


class Bridge(QObject):
    """监控引擎在后台线程里跑，它发出的事件经过这里转到界面线程。AI 解读那条线程也一样（ai_* 那几个）。"""
    quotes = pyqtSignal(dict)
    signals = pyqtSignal(dict)
    alerts = pyqtSignal(list)
    error = pyqtSignal(str)
    status = pyqtSignal(str)
    classes = pyqtSignal(dict)
    speech = pyqtSignal(list, int, str)
    mood = pyqtSignal(str)
    ai_speech = pyqtSignal(list, int)
    ai_thinking = pyqtSignal(str)
    ai_forget = pyqtSignal()
    holdings = pyqtSignal(bool)     # 模拟持仓的收盘总结说完了（True）：该让 AI 分析一遍持仓


def sample_quotes():
    return {s: quotes.Quote(symbol=s, name=name, price=float(price), prev_close=prev, pct=pct, time=t,
                            price_text=price) for s, name, price, prev, pct, t, _ in SAMPLE}


def sample_alerts(side):
    symbol, name = SAMPLE[0][:2]
    return [{"side": side, "title": "%s：%s" % (name, DEMO_RULES[side]), "body": "演示数据"}]


class FakeMonitor:
    """演示模式用的假监控：不联网，定时发几条编好的行情和信号。对外接口和 Monitor 一样。"""

    def __init__(self):
        self.listeners, self.need_quotes, self._stop = {}, False, threading.Event()
        self.last_quotes, self.last_signals, self.classes = {}, {}, dict(DEMO_CLASSES)

    def on(self, event, fn):
        self.listeners.setdefault(event, []).append(fn)

    def _emit(self, event, *args):
        for fn in self.listeners.get(event, []):
            fn(*args)

    def is_on(self):
        return True

    def set_on(self, on):
        self._emit("state", bool(on))

    def touch(self):
        pass

    def context(self, symbol, now=None, period="day"):
        raise RuntimeError("演示模式不联网。正常启动后就能试算了。")

    def signal_mode(self):
        return periods.DEFAULT_MODE

    def set_mode(self, mode, refresh=False):
        raise RuntimeError("演示模式不联网。正常启动后就能换做法了。")

    def trial_rule(self, rule, symbol, count=8, now=None):
        raise RuntimeError("演示模式不联网。正常启动后就能试算了。")

    def trial_indicator(self, name, symbol, now=None):
        raise RuntimeError("演示模式不联网。正常启动后就能试算了。")

    def status_text(self, now=None):
        return "演示模式"

    # 「提醒」页要的几样：演示模式用默认的时段，一直当作在盯盘（行情是编的，一直在变）
    def schedule(self):
        return schedule.load({})

    def set_schedule(self, fields):
        raise RuntimeError("演示模式不存设置。正常启动以后就能改了。")

    def fetch_new(self, symbols):
        return {}

    def data_time(self):
        return ""

    def next_fetch(self, now=None):
        return ""

    def watching(self, now=None):
        return True

    def start(self):
        threading.Thread(target=self._loop, daemon=True).start()

    def stop(self):
        self._stop.set()

    def _loop(self):
        chat, n = itertools.cycle(DEMO_CHAT), 1
        while not self._stop.wait(6):
            self._emit("quotes", sample_quotes())
            self._emit("signals", {s: note for s, *_, note in SAMPLE})
            self._emit("classes", dict(self.classes))
            if n % 4 == 1:
                self._emit("alerts", sample_alerts(("buy", "reduce", "drop")[(n // 4) % 3]))
            elif n % 4 == 3:
                self._emit("speech", [next(chat)], 14, "chat")
            if n % 8 == 0:
                self._emit("speech", list(DEMO_REPORT), 60, "report")
            n += 1


def autostart_enabled():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            winreg.QueryValueEx(key, RUN_NAME)
            return True
    except OSError:
        return False


def set_autostart(on):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            if on:
                if getattr(sys, "frozen", False):                 # 打包成 exe 的：直接写 exe 的路径
                    target = '"%s"' % sys.executable
                else:
                    pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
                    target = '"%s" "%s"' % (pythonw, os.path.abspath(__file__))
                winreg.SetValueEx(key, RUN_NAME, 0, winreg.REG_SZ, target)
            else:
                winreg.DeleteValue(key, RUN_NAME)
    except OSError as e:
        log("设置开机自启失败：%s" % e)


class SilentPet:
    """KuroCat 没装上、或者它的接口关着时先用这个顶着：不出声，监控、系统通知、推送照常。
    装好 KuroCat（pet.py --install-kurocat）重启以后才有小猫。"""

    speaker = None                # 没有头顶的气泡：AI 解读不用等它

    def say(self, lines, seconds=8):
        log("小猫没在（KuroCat 没装上或接口关着）：" + " / ".join(lines))

    report = holdings_say = say

    def show_alerts(self, alerts, seconds):
        self.say(["、".join(a["title"] for a in alerts)], seconds)

    def thinking(self, text):
        pass

    def ai_say(self, lines, seconds):
        self.say(lines, seconds)

    def forget_thinking(self):
        pass

    def set_faces(self, *args, **kwargs):
        pass

    def set_monitoring(self, on):
        pass

    def set_mood(self, mood):
        pass

    def preview(self, action):
        pass

    def quit(self):
        pass


class PetApp:
    def __init__(self, demo=False):
        self.demo = demo
        self.web = None             # KuroCat 右键菜单里「股票」页签用的本机网页服务，见 webui.py
        self.cfg = configparser.ConfigParser()
        self.cfg.read(CONFIG, encoding="utf-8")
        if demo:                                 # 演示模式用临时目录，不动真实的自选库和规则
            self.store = Store(tempfile.mkdtemp(prefix="ths_demo_"))
            self.store.save_rules(rules.DEFAULT_RULES)
            self.store.add_symbols([(s, name) for s, name, *_ in SAMPLE])
            self.monitor = FakeMonitor()
            self.portfolio = None
        else:
            self.store = Store()
            first_run(self.store, CONFIG)
            self.monitor = Monitor(self.store, self.cfg, log=log)
            # 模拟持仓：引擎取行情的代码要带上它（持仓、挂单里的），每回行情来了它对一遍挂单，持仓盈亏提醒也读它
            self.portfolio = portfolio.Portfolio(self.store, self.monitor, log=log)
            self.monitor.portfolio = self.portfolio
            self.monitor.on("quotes", self.portfolio.on_quotes)

        self.bridge = Bridge()
        for event in ("quotes", "signals", "alerts", "error", "status", "classes", "speech", "mood", "holdings"):
            self.monitor.on(event, getattr(self.bridge, event).emit)
        self.bridge.alerts.connect(self.on_alerts)
        self.bridge.speech.connect(self.on_speech)
        self.bridge.mood.connect(self.on_mood)
        self.bridge.error.connect(lambda text: log("监控出错：" + text))
        self.bridge.ai_speech.connect(self.on_ai_speech)
        self.bridge.ai_thinking.connect(self.on_ai_thinking)
        self.bridge.ai_forget.connect(self.on_ai_forget)
        self.bridge.holdings.connect(self.on_holdings)

        if not demo and not kurocat.installed():
            self._ask_install()
        self.pet = self._make_pet()
        if hasattr(self.pet, "set_faces"):          # 「提醒」页里设的表情联动和气泡颜色
            self.pet.set_faces(self.store.settings().get("expressions"), play=False, custom=self._custom_sides(),
                               bubbles=kurocat.bubbles_from(self.store.settings().get("bubbleColors"), self._custom_sides()))
        self.pet.set_monitoring(self.monitor.is_on())
        if hasattr(self.pet, "problem"):           # KuroCat 出了状况（接口没开之类）
            self.pet.problem.connect(self.on_pet_problem)
        if hasattr(self.pet, "closed"):            # 小猫被关掉了：退出整个软件（而不是把它再拉起来）
            self.pet.closed.connect(self.quit)
        self.ai = None
        if not demo:                               # AI 解读：默认关着，「设置」页里填了密钥、打开开关才生效
            self.ai = ai.Assistant(self.store, self.monitor, self.cfg, log=log)
            self.ai.hooks.update(thinking=self.bridge.ai_thinking.emit, say=self.bridge.ai_speech.emit,
                                 quiet=self._wait_quiet, forget=self.bridge.ai_forget.emit)
            self.ai.start()
            self.web = WebUI(self.store, self.monitor, log=log, autostart=autostart_enabled, ai=self.ai, portfolio=self.portfolio)
            self.web.changed.connect(self.on_changed)
            self.web.toggle_monitor.connect(self.set_monitoring)
            self.web.faces_changed.connect(self.push_faces)
            self.web.face.connect(self.preview_face)
            self.web.autostart.connect(set_autostart)
            self.web.quit_app.connect(self.quit)
            self.web.holdings_now.connect(self.say_holdings)
            self.web.save_file.connect(self.on_save_file)
            try:                                        # 昨天收盘后没开机：现在把本机的 K 线存档补到最新
                self.monitor.archive.maybe_daily()      # （盘中会等收盘再补；今天的已经齐了就不动）
            except Exception as e:  # noqa: BLE001
                log("K 线存档没启动：%s" % e)
            try:                                        # 每次启动都把买卖信号的历史按现行规则整个重算一遍：
                self.web.rebuild_signals(("buy", "reduce"))   # 已删规则的旧信号全部清掉，盈亏/胜率按新账走
            except Exception as e:  # noqa: BLE001
                log("启动时回算信号历史没成：%s" % e)
        if not demo:
            state = kurocat.health()
            pet_text = "（KuroCat %s%s）" % (state["version"], "，带「股票」页签" if kurocat.has_tab(state) else "") \
                if isinstance(state, dict) else ""
            log("桌面宠物已启动%s：%s" % (pet_text, self.monitor.status_text()))

    def _ask_install(self):
        """KuroCat 没装：问一声要不要现在装。"""
        answer = QMessageBox.question(
            None, "安装桌宠",
            "桌宠用的是开源的 KuroCat（一只 3D 小猫，github.com/qianyiai/KuroCat，MIT 协议），这台电脑上还没装。\n\n"
            "现在自动下载官方安装包并安装吗？\n"
            "（按当前用户安装，不需要管理员权限；它默认会跟着开机启动，可以在它的托盘菜单里关掉。）",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
        if answer == QMessageBox.Yes:
            _wait_dialog("正在下载并安装 KuroCat…", lambda: kurocat.install(log))

    def _make_pet(self):
        """桌宠只有 KuroCat 一种（旧版贴图宠物删了）。它没装上、接口关着，先用不出声的 SilentPet 顶着。"""
        pet = kurocat.KuroCatPet(self.cfg, log)
        try:
            if pet.start():
                return pet
            log("没有安装 KuroCat，这次先不出声地跑着。运行 pet.py --install-kurocat 装上它。")
        except RuntimeError as e:
            log(str(e))
            QMessageBox.information(None, "KuroCat 听不到", "%s\n\n在它的小猫或者托盘图标（股票版）上右键，打开「MCP 扩展」就好。\n"
                                          "这次先不出声地跑着。" % e)
        return SilentPet()

    # ---------- 监控事件 ----------
    def on_speech(self, lines, seconds, kind):
        """宠物说话：冒气泡。定时播报、盘前提醒、盘后复盘另外弹一次系统通知、走一遍推送，人不在电脑前也能看到。
        模拟持仓的盈亏提醒（holdings）是白气泡、角标「模拟持仓」，不弹通知。"""
        if self.demo:                              # 演示模式没有小猫：把要说的话打进控制台
            print("小猫：" + " / ".join(lines))
            return
        if kind in ("report", "pre", "post"):      # 小猫头顶的气泡短，这几段要另外排一下
            self.pet.report(lines, seconds, market_first=kind == "post")
        elif kind == "holdings":
            self.pet.holdings_say(lines, seconds)
        else:
            self.pet.say(lines, seconds)
        if kind in ("report", "pre", "post") and not self.demo and self.windows_notify() \
                and self.cfg.getboolean("report", "popup", fallback=True):
            threading.Thread(target=self._notify_report, args=(lines,), daemon=True).start()

    def on_holdings(self, final):
        """引擎说完了模拟持仓的盈亏；是收盘总结的话（final），让 AI 分析一遍持仓（「设置」页的分开关「持仓」、总开关管着）。"""
        if final and self.ai:
            try:
                self.ai.holdings("收盘总结以后", auto=True)
            except ValueError:                    # 开关没开、没配好、今天的次数用完了：不分析
                pass

    def say_holdings(self):
        """模拟持仓板块上的「让小猫说一遍」。空仓的话引擎什么都不说。"""
        self.monitor.say_holdings()

    def windows_notify(self):
        """「提醒」页的 Windows 通知开关（默认开着）：关了就不弹系统通知、不响提示音。"""
        return bool(self.store.settings().get("windowsNotify", True))

    def on_save_file(self, name, blob):
        """「导出（zip）」打包完成：弹系统保存窗口，选哪儿存哪儿（小猫窗口里网页那套下载会被拦）。"""
        from PyQt5.QtWidgets import QFileDialog
        path, _ = QFileDialog.getSaveFileName(None, "保存 " + name,
                                              os.path.join(os.path.expanduser("~"), name), "zip (*.zip)")
        if not path:
            self.web.note_export(None)
            return
        try:
            with open(path, "wb") as f:
                f.write(blob)
        except OSError as e:
            log("K 线数据没保存成：%s" % e)
            self.web.note_export(None)
            return
        log("K 线数据导出到 %s" % path)
        self.web.note_export(path)

    def _notify_report(self, lines):
        title = lines[0].strip("【】") if lines else "播报"
        ok, summary = notify.send(self.cfg, title, "\n".join(lines[1:]))
        log("播报已通知 → %s" % summary)

    def on_alerts(self, alerts):
        self.pet.show_alerts(alerts, self.cfg.getint("pet", "alert_seconds", fallback=45))
        for a in alerts:
            log("信号 %s｜%s" % (a["title"], a["body"].replace("\n", " ")))
        if not self.demo and self.windows_notify():   # 通知、响铃、网络推送都比较慢，放到后台去
            threading.Thread(target=self._notify, args=(alerts,), daemon=True).start()
        if self.ai:                              # 出了信号、勾着的指标有异动：让 AI 解读这一只（开关没开就什么都不做）
            self.ai.alerts(alerts)

    def _notify(self, alerts):
        title = alerts[0]["title"] if len(alerts) == 1 else "信号提醒：%d 条" % len(alerts)
        ok, summary = notify.send(self.cfg, title, "\n".join(a["title"] for a in alerts[:4]) + "\n" + narrative.RISK)
        log("已提醒 → %s" % summary)

    # ---------- AI 解读（ai.Assistant 在后台线程里做事，这几样经 Bridge 回到界面线程）----------
    def on_ai_thinking(self, text):
        """解读还没回来：小猫头顶挂一条“思考中”。"""
        if hasattr(self.pet, "thinking"):
            self.pet.thinking(text)

    def on_ai_speech(self, lines, seconds):
        """解读回来了：说这一段（几行，最后一行是风险提示）。KuroCat 的气泡角标是「AI 解读」、白的；旧版宠物照普通的话说。
        这一段时间里引擎不再安排播报和唠嗑（它们随时会把这段话顶掉）。"""
        hold = getattr(self.monitor, "hold_speech", None)
        if hold:
            hold(seconds)
        if hasattr(self.pet, "ai_say"):
            self.pet.ai_say(lines, seconds)
        else:
            self.pet.say(lines, seconds)

    def on_ai_forget(self):
        """收掉“思考中”：没成，或者这一段只在页面上看。"""
        if hasattr(self.pet, "forget_thinking"):
            self.pet.forget_thinking()

    def _wait_quiet(self, seconds):
        """解读回来了、提醒的气泡还在头顶上：先等它说完（最多等这么久），别把提醒顶掉。这条在 AI 的线程里等。
        等的这几秒里一直跟引擎说一声“我等着呢”，它就不会趁机安排播报、唠嗑把位置占住；
        刚空下来的时候再多等一拍，看引擎是不是正好有话要接上。"""
        speaker, hold = getattr(self.pet, "speaker", None), getattr(self.monitor, "hold_speech", None)
        end, idle = time.time() + seconds, None
        while speaker is not None and time.time() < end:
            if hold:
                hold(3)
            if speaker.busy:
                idle = None
            else:
                idle = idle or time.time()
                if time.time() - idle >= 1.5:
                    return
            time.sleep(0.25)

    def on_pet_problem(self, text):
        """小猫出了状况：记一条日志（没装上它也不会说话，原因写在这儿）。"""
        log("桌宠出了状况：" + text)

    # ---------- 「提醒」页里的表情联动 ----------
    def on_mood(self, mood):
        """监控引擎说整体情况变了：小猫换成平时该有的神情。"""
        self.pet.set_mood(mood)

    def _custom_sides(self):
        """自己建的方向的代号：「表情联动」里给它们选过表情的才算数。"""
        return getattr(getattr(self.monitor, "directions", None), "custom", ())

    def push_faces(self):
        """「提醒」页里改了哪一档做哪个表情、气泡是什么颜色：小猫马上换成平时该有的样子。"""
        if hasattr(self.pet, "set_faces"):
            self.pet.set_faces(self.store.settings().get("expressions"), custom=self._custom_sides(),
                               bubbles=kurocat.bubbles_from(self.store.settings().get("bubbleColors"), self._custom_sides()))

    def preview_face(self, action):
        """「提醒」页里选表情：小猫示范一下。"""
        if hasattr(self.pet, "preview"):
            self.pet.preview(action)

    def on_changed(self):
        """自选库、指标或规则改了：让引擎马上重算一遍。"""
        self.monitor.touch()
        self.pet.say(["设置已更新，马上重算一遍"], 4)

    def set_monitoring(self, on):
        self.monitor.set_on(on)
        self.pet.set_monitoring(on)
        self.pet.say(["监控已开启"] if on else ["监控已关闭，我睡了"], 4)

    # ---------- 退出 ----------
    def quit(self):
        if self.web:
            self.web.stop()
        if self.ai:
            self.ai.stop()
        self.pet.quit()
        self.monitor.stop()
        if self.demo:
            shutil.rmtree(self.store.root, ignore_errors=True)
        QApplication.quit()


def _wait_dialog(text, fn):
    """弹一个"请稍候"的小窗，在后台跑 fn，跑完关掉。返回 fn 的结果。"""
    done, result = threading.Event(), []
    box = QProgressDialog(text, None, 0, 0)
    box.setWindowModality(Qt.ApplicationModal)
    box.setMinimumDuration(0)

    def run():
        try:
            result.append(fn())
        except Exception as e:  # noqa: BLE001 - 装不上就按没装处理，原因记在日志里
            log("出错：%r" % e)
        finally:
            done.set()

    threading.Thread(target=run, daemon=True).start()
    poll = QTimer()
    poll.timeout.connect(lambda: box.cancel() if done.is_set() else None)
    poll.start(200)
    box.canceled.connect(lambda: (poll.stop(), box.close()))
    box.exec_()
    return result[0] if result else False


def main():
    import argparse
    ap = argparse.ArgumentParser(description="桌面宠物版信号助手")
    ap.add_argument("--demo", action="store_true", help="演示模式：不联网，把小猫要说的话打进控制台")
    ap.add_argument("--install-kurocat", action="store_true", help="安装桌宠 KuroCat（带「股票」页签的那一份），然后退出")
    args = ap.parse_args()
    if args.install_kurocat:
        sys.exit(0 if kurocat.install(log) else 1)

    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps)
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName("KuroCat股票版")
    app.setStyleSheet(STYLE)
    pet = PetApp(demo=args.demo)
    pet.pet.start()
    pet.monitor.start()
    if pet.web:
        pet.web.start()
    if args.demo:
        print("演示模式：不联网。小猫要说的话都会打在这儿（没有别的小猫界面）。按 Ctrl+C 退出。")
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
