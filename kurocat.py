"""KuroCat 桌宠的驱动。

桌宠用的是开源的 KuroCat（https://github.com/qianyiai/KuroCat ，MIT 协议）：一只 3D/2D 的小猫，自己会呼吸、
眨眼、眼睛跟着鼠标走，用键盘时它也跟着敲。它运行时会在本机开一个 HTTP 接口（默认 127.0.0.1:27420，
只监听本机、拒绝带浏览器 Origin 的请求），这里通过这个接口让它做表情、冒气泡。

说话和做表情不用改它的源码。但它的右键菜单里那个「股票」页签要改源码才有：kurocat_custom/ 把官方 v5.2.2 的源码
打上补丁重新编译（多一个页签、关掉在线升级、/health 多一个 stocksTab 字段），装在这里的 EXE 上。
现在跑的是不是那一份，看 has_tab(health())；官方的那一份换之前备份在 OFFICIAL_BACKUP。

它说的话显示成猫头上方的小胶囊：最多同时 4 条，一条放得下多少字看它当时的大小（猫大时一行 24 个汉字左右，
猫小时它自己折成三行、只有 20 个上下），超了会被截成"…"。所以长的话在这里切成几条，超过 4 条就分几批显示。
先发的在下面、后发的在上面。

表情联动（「提醒」页里改）：来提醒的时候按方向做一个表情（建议买入开心、建议减仓打喷嚏……），平时跟着整体
情况走（有自选建议买入开心、大盘在下跌状态瞌睡、其余待机），情况变了才换。见 FACES 和 KuroCatPet。
"""
import ctypes
import hashlib
import json
import os
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
from ctypes import wintypes as wt

from PyQt5.QtCore import QObject, QPoint, QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QColor, QPainter, QPixmap, QPolygonF
from PyQt5.QtWidgets import QApplication

import narrative
import paths

SOURCE = "信号助手"            # 气泡左边的角标
EVENT_SOURCE = "指标提醒"      # 指标提醒（勾了要提醒的指标出了信号）的角标
AI_SOURCE = "AI 解读"          # AI 解读的角标
HOLDINGS_SOURCE = "模拟持仓"    # 模拟持仓盈亏提醒的角标
PORT = 27420                   # KuroCat 菜单里的「MCP 端口」，默认就是这个
PILL_CHARS = 24                # 一条气泡最多按几个汉字切（字母和数字按半个多算）；实际按小猫当前大小算，见 pill_limit
MIN_VIEW = 280                 # 小猫缩得很小时，它的窗口会临时撑宽到至少 280 像素来放气泡
LAUNCH_GRACE = 60              # 刚拉起它之后，这么久之内不再拉（免得它启动慢的时候被反复拉）
DEAF_SECONDS = 30              # 它开着、接口却一直不响应，过了这么久就请它重启
PILLS = 4                      # 它最多同时显示 4 条
BASE_KEY = 0xA11E7000            # 气泡"会话"号的起点
AI_SESSION = "%014x" % (BASE_KEY - 1)     # AI“思考中”那条气泡的“会话”号：和别的气泡不重样，也像机器 ID（角标才显示出来）
BREAK_AFTER = "，。；、！？,;!)）】"      # 可以在它后面断句的标点（不含英文的句点、冒号：别把 0.12%、09:35 切开）
EXE = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "KuroCat", "KuroCat.exe")
# 官方发布包（GitHub Actions 从源码构建）：装之前核对大小和 SHA-256
RELEASE = {"version": "5.2.2", "file": "KuroCat-5.2.2-x64-setup.exe", "size": 4412047,
           "sha256": "b44d26231bf96ca9d6e5a4b0d8031cbca136c40fd80884986e137dc48c811bc9"}
# 官方 v5.2.2 的安装包装出来的 KuroCat.exe。换成自己编译的那一份（kurocat_custom/，多一个「股票」页签）之前，
# 先把它存到 OFFICIAL_BACKUP，kurocat_custom/build.py restore 靠它换回去。
OFFICIAL_SHA256 = "b6934c615d0c0619e260b42068d2869f0dda4f1a48a79383900d6921f4eee0af"
OFFICIAL_BACKUP = os.path.join(os.path.dirname(EXE), "KuroCat.official-%s.exe" % RELEASE["version"])
CUSTOM_EXE = os.path.join(paths.base_dir(), "kurocat_custom", "dist", "KuroCat.exe")
TAB_HINT = ("现在运行的 KuroCat 是官方版，右键菜单里没有「股票」页签，菜单暂时在右下角托盘的小猫图标上。\n"
            "想把它加进去：从源码跑的话在项目目录里运行 python kurocat_custom/build.py install；"
            "安装包版的重装一遍就有了")

# 小猫会做的表情（KuroCat 的动作名 → 叫法）。"" 是不做表情，也就是待机
EXPRESSIONS = (("", "不做表情"), ("happy", "开心"), ("curious", "好奇"), ("think", "思考"), ("boop", "打喷嚏"),
               ("dizzy", "晃晕"), ("chin", "爱心"), ("angry", "生气"), ("sleep", "瞌睡"))
# 什么情况做哪个表情（「提醒」页里可以改）。前五个是来提醒的时候按方向挑一个，见 alert_face（代号就是行情里的档）；
# 后三个是没有提醒的时候跟整体情况走（Monitor._mood），情况变了才换一次
FACES = {"buy": "happy", "ready": "curious", "reduce": "boop", "drop": "dizzy", "event": "curious",
         "state_buy": "happy", "state_down": "sleep", "state_calm": ""}
LEGACY_FACES = {"sell": "reduce", "watch": "ready"}       # 老设置文件里的叫法：卖出 → 建议减仓，关注 → 准备入场
ALERT_KINDS = (("buy", "建议买入信号"), ("ready", "准备入场信号"), ("reduce", "建议减仓信号"), ("drop", "当日大跌"),
               ("event", "指标事件"))
REST_KINDS = (("state_buy", "有自选建议买入"), ("state_down", "大盘在下跌状态"), ("state_calm", "其余时间"))
ALERT_ORDER = ("buy", "reduce", "drop", "event", "ready")        # 一批提醒里有好几种时，按这个先后挑表情
# 气泡的颜色。KuroCat 的气泡只有这几种固定的颜色字条，而且各带一个自己的图标：红色是 ❌、绿色是 ✅、黄色是 ⏳，白色没有。
TONES = (("", "白色"), ("error", "红色"), ("done", "绿色"), ("waiting", "黄色"))
# 每种提醒的气泡默认什么颜色（和行情页的方向一个颜色：买入红、减仓绿）；「提醒」页里每一档都能改，见 bubbles_from
BUBBLES = {"buy": "error", "ready": "error", "reduce": "done", "drop": "error", "event": "", "ai": ""}
NAP_SECONDS = 30                # 平时的神情是"瞌睡"的那段时间里，隔这么久再哄它睡一次（它会被鼠标碰醒）

_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))    # 本机地址不走代理
_user32, _kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
_kernel32.OpenProcess.restype, _kernel32.OpenProcess.argtypes = wt.HANDLE, [wt.DWORD, wt.BOOL, wt.DWORD]
_kernel32.QueryFullProcessImageNameW.restype = wt.BOOL
_kernel32.QueryFullProcessImageNameW.argtypes = [wt.HANDLE, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD)]
_kernel32.CloseHandle.argtypes = [wt.HANDLE]
_user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
_user32.GetWindowTextW.argtypes = _user32.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
_user32.GetWindowRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
_user32.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]


# ---------- 和 KuroCat 通信 ----------
def _url(path, port):
    return "http://127.0.0.1:%d%s" % (port, path)


def installed():
    return os.path.exists(EXE)


def has_tab(state):
    """这个 KuroCat 带不带「股票」页签（自己编译的那一份 /health 里多一个 stocksTab）。"""
    return isinstance(state, dict) and bool(state.get("stocksTab"))


def health(port=PORT):
    """KuroCat 的状态：接口能用返回它的版本信息；'disabled' 表示它开着、但菜单里的「MCP 扩展」没打开；
    None 表示没开着（或者还没起来）。"""
    try:
        req = urllib.request.Request(_url("/health", port), headers={"Accept": "application/json"})
        with _opener.open(req, timeout=1.5) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return "disabled" if e.code == 403 else None
    except (OSError, ValueError):            # 没开、还没起来、端口不对
        return None


def event(port=PORT, **fields):
    """发一个事件：做表情（kind=action）、换状态并带一条彩色气泡（kind=status）或者冒气泡（kind=bubble）。"""
    body = {"sound": False, "source": SOURCE}
    body.update(fields)
    req = urllib.request.Request(_url("/agent/event", port), data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                                 headers={"Content-Type": "application/json"})
    try:
        with _opener.open(req, timeout=2.5) as r:
            return r.status == 200 and json.loads(r.read().decode("utf-8")).get("dispatched", True)
    except (OSError, ValueError):
        return False


def launch():
    """把 KuroCat 拉起来。它自己有单实例锁，已经开着的话不会再出一只。"""
    if installed():
        subprocess.Popen([EXE], cwd=os.path.dirname(EXE), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, creationflags=0x00000008 | 0x00000200, close_fds=True)


def _main_window():
    """KuroCat 主窗口的句柄和位置（物理像素）：(hwnd, left, top, right, bottom)；没开着返回 None。"""
    found = []

    def is_kurocat(pid):
        handle = _kernel32.OpenProcess(0x1000, False, pid)           # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        try:
            size, buf = wt.DWORD(520), ctypes.create_unicode_buffer(520)
            ok = _kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size))
            return bool(ok) and buf.value.lower().endswith("\\kurocat.exe")
        finally:
            _kernel32.CloseHandle(handle)

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
    def visit(hwnd, _):
        pid = wt.DWORD()
        _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if is_kurocat(pid.value):
            title, cls = ctypes.create_unicode_buffer(64), ctypes.create_unicode_buffer(64)
            _user32.GetWindowTextW(hwnd, title, 64)
            _user32.GetClassNameW(hwnd, cls, 64)
            if title.value == "KuroCat" and cls.value == "Tauri Window" and _user32.IsWindowVisible(hwnd):
                rect = wt.RECT()
                _user32.GetWindowRect(hwnd, ctypes.byref(rect))
                found.append((hwnd, rect.left, rect.top, rect.right, rect.bottom))
        return True

    _user32.EnumWindows(visit, 0)
    return found[0] if found else None


def _gone(port, seconds):
    """等它的本机接口关掉（最多等 seconds 秒）。接口关了基本就是进程没了；缩在托盘里的时候接口还在。"""
    end = time.time() + seconds
    while True:
        if health(port) is None:
            return True
        if time.time() >= end:
            return False
        time.sleep(0.4)


def close_cat(port=PORT):
    """关掉 KuroCat：先请它自己关窗口，不肯再客气地结束进程，还不行就强杀。实测它第一步就听话，半秒内退出。"""
    win = _main_window()
    if win:
        _user32.PostMessageW(win[0], 0x0010, 0, 0)                   # WM_CLOSE
        if _gone(port, 5):
            return True
    for args in (["taskkill", "/IM", "KuroCat.exe"], ["taskkill", "/F", "/IM", "KuroCat.exe"]):
        subprocess.run(args, capture_output=True, creationflags=0x08000000)
        if _gone(port, 4):
            return True
    return False


# ---------- 把话切成气泡放得下的短句 ----------
def _width(text):
    return sum(1 if ord(c) > 0x2E7F else 0.55 for c in text)


TRIM = " ，,、；;：:"                  # 断句处两头的标点和空格都不要


def _word_char(c):
    return c.isascii() and (c.isalnum() or c in ".-/:%")


def pill_limit(view_w):
    """KuroCat 的窗口现在有 view_w 个 CSS 像素宽时，一条气泡放得下几个字（汉字算 1，字母数字算半个多）。
    气泡里的角标和图标先占掉一截；窗口不到 340 像素时它会把一条气泡折成三行，每行只有窗口的一半宽。"""
    if view_w > 340:                                   # 一行放得下
        return _clamp(int((view_w - 108) / 11.5) - 1)
    half = view_w / 2 - 22                             # 一行里放字的宽度
    return _clamp(int((half - 80) / 11.5) + 2 * int(half / 11.5) - 2)


def _clamp(n):
    return max(6, min(PILL_CHARS, n))


OPEN, CLOSE = "（【([", "）】)]"


def _closer_index(rest, cut):
    """从 cut 往后找和它前面那个没闭合的左括号配对的右括号；没闭合的左括号是 rest[:cut] 里最后一个。返回 (左括号的位置, 右括号的位置或 None)。"""
    stack = []
    for i in range(cut):
        if rest[i] in OPEN:
            stack.append(i)
        elif rest[i] in CLOSE and stack:
            stack.pop()
    if not stack:
        return None, None
    depth = 0
    for j in range(cut, len(rest)):
        if rest[j] in OPEN:
            depth += 1
        elif rest[j] in CLOSE:
            if depth == 0:
                return stack[-1], j
            depth -= 1
    return stack[-1], None


def _opener_of(rest, close_at):
    """rest[close_at] 是个右括号，它配的左括号在哪个位置；配不上是 None。"""
    depth = 0
    for i in range(close_at, -1, -1):
        if rest[i] in CLOSE and i != close_at:
            depth += 1
        elif rest[i] in OPEN:
            if depth == 0:
                return i
            depth -= 1
    return None


def _soft_cut(rest, cut, limit):
    """没有标点可断时在哪断。断口落在一对括号里，而括号前面已经有小半句：括号整段挪到下一条（括号太长的话
    下一条再自己切）；括号只差一点就闭合了，就连右括号一起带上；不然退到后半段最后一个空格处；再不然硬切。"""
    cut = max(cut, 1)
    start, end = _closer_index(rest, cut)
    if start is not None:
        if _width(rest[:start]) >= limit * 0.3:
            return start
        if end is not None and _width(rest[:end + 1]) <= limit:
            return end + 1
    space = next((i for i in range(cut - 1, 0, -1)                  # 后半段里最后一个空格
                  if rest[i] == " " and _width(rest[:i]) >= limit * 0.5), 0)
    if space:
        cut = space
    else:
        while 0 < cut and (cut < len(rest) and rest[cut] in CLOSE or            # 右括号别孤零零地掉到下一条
                           rest[cut - 1] in OPEN or                               # 左括号别孤零零地留在上一条
                           _word_char(rest[cut - 1]) and _word_char(rest[cut])):  # 数字、英文单词别从中间切开
            cut -= 1
    if _width(rest[cut:].lstrip(TRIM)) < 3:           # 下一条只剩一两个字：退到前面最近的断句处
        for i in range(cut - 1, 1, -1):
            if _width(rest[:i]) >= 2 and (rest[i - 1] in BREAK_AFTER + "：:" or (rest[i] == " " and rest[i + 1] not in OPEN)):
                return i
    return cut or 1


def split_pill(text, limit=PILL_CHARS):
    """把一句话切成气泡放得下的几条：优先在后半段最后一个标点后面断；没有标点再按 _soft_cut 找地方。"""
    out, rest = [], " ".join(str(text).split())          # 气泡只有一行，换行和多余的空格都压掉
    while _width(rest) > limit:
        cut, best, width = 0, 0, 0.0
        for i, ch in enumerate(rest):
            width += 1 if ord(ch) > 0x2E7F else 0.55
            if width > limit:
                break
            cut = i + 1
            if ch in BREAK_AFTER and width >= limit * 0.5:
                best = i + 1                            # 记下最后一个能断的标点
        if best and _width(rest[best:]) >= 3:           # 标点后面只剩一两个字的话，换个断法（见 _soft_cut）
            cut = best
            if cut < len(rest) and rest[cut] in CLOSE:  # 刚断在一个右括号后面、紧跟的又是右括号：括号套着括号（“（准备现金 本周（盘中未确认））”）
                outer = _closer_index(rest, cut)[0]     # 后面那个右括号配的左括号（外面那一层）
                inner = _opener_of(rest, cut - 1)       # 刚断在它后面的那个右括号配的左括号（里面那一层）
                if outer is not None and inner is not None and outer < inner:
                    if _width(rest[:outer]) >= limit * 0.3 and _width(rest[outer:cut + 1]) <= limit:
                        cut = outer                     # 外面这一层整条气泡放得下：整个挪到下一条，别从两个右括号中间断开
                    elif _width(rest[:inner]) >= limit * 0.3:
                        cut = inner                     # 放不下：里面那一层连着外面的右括号一起挪过去
        else:
            cut = _soft_cut(rest, cut, limit)
        out.append(rest[:cut].rstrip(TRIM))
        rest = rest[cut:].lstrip(TRIM)
    if rest:
        out.append(rest)
    return out


def pills_by_line(lines, limit=PILL_CHARS):
    """几行话各自切成短句，一行一组：分批显示时不把一行的上下半句拆到两批里。"""
    return [split_pill(line, limit) for line in lines if str(line).strip()]


def report_lines(lines, market_first=False):
    """定时播报的几行字整理成小猫头顶的短句：先说分档，再说大盘和入场时间；空着的档合成一句。
    market_first（盘后复盘）：大盘那一句放在最前面说。"""
    buckets, market, entry = [], [], []
    for line in lines:
        if line.startswith("【"):
            continue                                    # 标题不用单独占一条，时间通知和记录里都有
        elif line.startswith("入场时间："):
            entry = [line]
        elif line.startswith("大盘"):
            market = [line]
        else:
            buckets.append(line)
    full, empty = [], []
    for line in buckets:
        label, _, names = line.partition("：")
        (empty if names in ("暂时没有", "没有") else full).append(label)
    pills = [line for line in buckets if line.partition("：")[0] in full]
    if empty:
        pills.append("、".join(empty) + "：都没有")
    return (market + pills if market_first else pills + market) + entry


def alert_lines(alerts):
    """提醒的标题压短：徐工机械：准备现金（12-07）。周线、月线上成立的带上是哪根 K 线：超跌（周线 12-07当周）。"""
    lines = []
    for a in alerts[:3]:
        if a["side"] == "drop":
            lines.append(a["title"])
        else:
            when = a["stage"] == "盘中" and "盘中未确认" or a["date"][5:]
            parts = [a.get("scope"), a.get("when") or when]
            lines.append("%s：%s（%s）" % (a["name"], a["rule"].replace(":", "：").split("：")[-1], " ".join(p for p in parts if p)))
    if len(alerts) > 3:
        lines.append("还有 %d 条，见实时行情" % (len(alerts) - 3))
    return lines


def alert_face(alerts, custom=(), bubbles=None):
    """一批提醒用哪种神情：里面最重要的那种方向（表情按「表情联动」里给它选的做）。
    内置的方向按 ALERT_ORDER 挑；只有自己建的方向（custom 是它们的代号）时用它自己，没选就不做。
    第二个返回值是这种方向的气泡颜色（bubbles 是现在生效的颜色，见 bubbles_from）。"""
    sides = {a["side"] for a in alerts}
    side = next((s for s in ALERT_ORDER if s in sides), None) or next((s for s in custom if s in sides), "ready")
    return side, (bubbles or BUBBLES).get(side, "")


def risk_pills(limit=PILL_CHARS):
    """风险提示切成气泡：整句放得下就一条；放不下从中间的逗号处断开（两条都匀称，比“…股市有风险”“入市需谨慎”好看）。"""
    if _width(narrative.RISK) <= limit:
        return [narrative.RISK]
    out = []
    for half in narrative.RISK.split("，", 1):
        out += split_pill(half, limit)
    return out


def alert_rows(alerts, bubbles=None):
    """一批提醒头顶上的气泡，每行配它的颜色和角标：[(这行, 颜色, 角标)]，和 alert_lines 一行对一行。
    前 3 条提醒一行一条，各按自己的方向上色（买入红、减仓绿、指标提醒白，「提醒」页里能改），指标提醒标「指标提醒」，
    规则信号、当日大跌标「信号助手」；“还有 N 条”和最后的风险提示是白的、标「信号助手」。"""
    bubbles = bubbles or BUBBLES
    rows = [(line, bubbles.get(a["side"], ""), EVENT_SOURCE if a["side"] == "event" else SOURCE)
            for line, a in zip(alert_lines(alerts), alerts[:3])]
    if len(alerts) > 3:
        rows.append(("还有 %d 条，见实时行情" % (len(alerts) - 3), "", SOURCE))
    return rows + [(narrative.RISK, "", SOURCE)]


def bubbles_from(saved, custom=()):
    """现在生效的气泡颜色：「提醒」页里存过的（settings.json 的 bubbleColors）盖在默认值上。
    不认识的档、不认识的颜色不要；自己建的方向（custom）只在给它选过颜色时才有。"""
    tones = dict(BUBBLES)
    for kind, tone in (saved.items() if isinstance(saved, dict) else ()):
        if tone in dict(TONES) and (kind in tones or kind in custom):
            tones[kind] = tone
    return tones


def faces_from(saved, custom=()):
    """现在生效的表情联动：「提醒」页里存过的（settings.json 的 expressions）盖在默认值上。
    老设置里的叫法在这儿换成新的；改坏的（不认识的档、不认识的表情）不要。自己建的方向（custom）只在给它选过表情时才有。"""
    faces = dict(FACES)
    for kind, action in (saved.items() if isinstance(saved, dict) else ()):
        kind = LEGACY_FACES.get(kind, kind)
        if (kind in faces or kind in custom) and action in dict(EXPRESSIONS):
            faces[kind] = action
    return faces


def alert_kinds(dirs=None):
    """「表情联动」里的几行“来提醒的时候”：各个方向（名字是它现在叫的名字）+ 当日大跌 + 指标事件，自己建的方向排在最后。
    dirs 是现在有哪些方向（rules.Directions，.sides 里每一项有 id、name、builtin）；不说就是内置的三个、默认的名字。"""
    if dirs is None:
        return list(ALERT_KINDS[:3]) + [("drop", "当日大跌"), ("event", "指标事件")]
    rows = [(s["id"], s["name"]) for s in dirs.sides]
    return [(kind, "%s信号" % name) for kind, name in rows[:3]] + [("drop", "当日大跌"), ("event", "指标事件")] + \
        [(kind, "「%s」信号" % name) for kind, name in rows[3:]]


def rest_kinds(dirs=None):
    """「表情联动」里的三行“没有提醒的时候”：有自选归到建议买入（名字跟着它现在的叫法）、大盘在下跌状态、其余时间。"""
    buy = dirs.labels.get("buy", "建议买入") if dirs is not None else "建议买入"
    return (("state_buy", "有自选%s" % buy), ("state_down", "大盘在下跌状态"), ("state_calm", "其余时间"))


def batches(groups):
    """几行话分批：一批最多 4 条气泡，按整行装。"""
    out, cur = [], []
    for group in groups:
        if cur and len(cur) + len(group) > PILLS:
            out.append(cur)
            cur = []
        while len(group) > PILLS:                       # 一行本身就比一批还长：只能硬拆
            out.append(group[:PILLS])
            group = group[PILLS:]
        cur += group
    out.append(cur)
    return out


# ---------- 后台说话 ----------
class Speaker(threading.Thread):
    """在后台线程里把要说的话分批发给 KuroCat：接口调用不占界面线程；新的一句话会顶掉还没显示完的上一句。
    KuroCat 暂时没开着（正在启动）时，最近的一句话先留着，等它起来再说；放了太久的就不补了。"""

    def __init__(self, port=PORT):
        super().__init__(daemon=True, name="kurocat-speaker")
        self.port, self.lock, self.wake, self.cancel = port, threading.Lock(), threading.Event(), threading.Event()
        self.pending, self.shown, self.seq, self.warned = None, [], 0, False
        self.busy = False                  # 一句话正在显示（气泡收起来之前都算）：别在这时候打扰小猫
        self.log = lambda text: None
        self.warn = lambda text: None

    def say(self, groups, seconds, status=None, action=None, after=None, tones=None, sources=None, source=None):
        """groups: 几行话，每行已经切成了短句 [[…], […]]。status 给第一行的第一条上色（done / error / waiting）。
        action 是跟着做的表情；after 是这句话说完、气泡也收了之后要做的事（比如让小猫回到平时的神情）。
        tones、sources 是第一批每条气泡各自的颜色和角标（提醒用：一条提醒一种颜色，指标提醒标「指标提醒”），
        source 是整句话共用的角标（AI 解读）；都不说就是白色、标「信号助手」。
        新的一句话会顶掉还没显示完的上一句，上一句的 after 也就不做了。"""
        job = (list(groups), max(3.0, float(seconds)), status, action, after, time.time(), tones, sources, source)
        with self.lock:
            self.pending = job
        self.cancel.set()
        self.wake.set()

    def clear(self):
        self.say([[]], 0)

    def note(self, key, text, tone="", source=SOURCE, seconds=120):
        """单挂一条气泡，不排队也不顶掉正在说的话（AI 的“思考中”）：到 ttl、或者下一句话来的时候才收。"""
        with self.lock:
            self.shown = [k for k in self.shown if k != key] + [key]
        fields = {"kind": "bubble", "session": key, "text": split_pill(text, PILL_CHARS)[0], "source": source,
                  "ttlMs": int(seconds * 1000)}
        if tone:
            fields.update(kind="status", status=tone)
        return event(self.port, **fields)

    def forget(self, key):
        """把单挂着的那条气泡收掉（AI 的“思考中”）。"""
        with self.lock:
            self.shown = [k for k in self.shown if k != key]
        return event(self.port, kind="bubble", session=key, text="")

    def run(self):
        while True:
            self.wake.wait(3.0)
            self.wake.clear()
            self.cancel.clear()                         # 先清"取消"再取活：这之后来的新话才打断得了手里这句
            with self.lock:
                job, self.pending = self.pending, None
            if not job:
                continue
            self.busy = True
            try:
                done = self._perform(job)
            finally:
                self.busy = False
            if done:
                self.warned = False
            elif not self.cancel.is_set():
                if time.time() - job[5] < 120:
                    with self.lock:                     # 发不出去：它还没起来。先留着，过一会儿再试；放太久的就不补了
                        self.pending = self.pending or job
                self._note_down()

    def _note_down(self):
        """发不出去时在日志里说一声（连续失败只说一次）；是它把接口关了的话，托盘上也提示一下。"""
        if self.warned:
            return
        self.warned = True
        state = health(self.port)
        if state == "disabled":
            self.log("KuroCat 的「MCP 扩展」关着，宠物说不了话。")
            self.warn("KuroCat 的「MCP 扩展」关了，小猫听不到信号助手说话。\n"
                      "在它的小猫或者托盘图标上右键，打开「开启 MCP 扩展」就好。")
        else:
            self.log("KuroCat 没响应，宠物暂时说不了话。等它启动后自动接上。")

    def _perform(self, job):
        groups, seconds, status, action, after, _, tones, sources, source = job
        chunks = batches(groups)
        each = seconds / len(chunks)
        for n, chunk in enumerate(chunks):
            if self.cancel.is_set():
                return True
            first = n == 0
            if not self._show(chunk, each, status if first else None, tones if first else None, sources if first else None, source):
                return False
            # 表情跟在第一条气泡后面发。带颜色的气泡（done / error / waiting）在 KuroCat 那边自带一个表情，
            # 先发气泡再做表情，后发的才说了算——反过来做的话，"大跌→晃晕"会被红色气泡的生气脸盖掉
            if first and action and not event(self.port, kind="action", action=action):
                return False
            if n < len(chunks) - 1 and self.cancel.wait(each):
                return True
        if after and not self.cancel.wait(each):        # 说完、气泡也收了，再做后面的事
            after()
        return True

    def _show(self, chunk, seconds, status=None, tones=None, sources=None, source=None):
        ok = True
        for key in self.shown:                          # 上一批（和单挂着的“思考中”）先收起
            ok = event(self.port, kind="bubble", session=key, text="") and ok
        self.shown = []
        keys = []
        for n in reversed(range(len(chunk))):           # 先发下面的：第一行最后发，才会在最上面
            self.seq += 1                               # 每批都用新的"会话"号：旧的退场、新的按发送的顺序叠好
            key = "%014x" % (BASE_KEY + self.seq)       # 像机器 ID，气泡角标才会显示 SOURCE
            fields = {"kind": "bubble", "session": key, "text": chunk[n], "ttlMs": int(seconds * 1000 + 1500)}
            tone = tones[n] if tones and n < len(tones) else status if n == 0 else None
            if tone:
                fields.update(kind="status", status=tone)
            fields["source"] = (sources[n] if sources and n < len(sources) and sources[n] else None) or source or SOURCE
            if event(self.port, **fields):
                keys.append(key)
            else:
                ok = False
        self.shown = keys
        return ok


def _express(port, action):
    """让小猫做一个表情。做"思考"之前先把它扶正：不然刚被红色气泡惹生气的小猫会皱着眉思考。"""
    if action == "think":
        event(port, kind="action", action="wake")
    return event(port, kind="action", action=action)


# ---------- 界面这一边 ----------
class KuroCatPet(QObject):
    """主程序眼里的"桌宠"：会说话、会做表情。真正显示的是 KuroCat，这里只负责驱动它。
    菜单就是小猫自己的右键菜单里的「股票」页签（要我们自己编译的那一份 KuroCat 才有，见 webui.py）。"""
    problem = pyqtSignal(str)        # 小猫出了状况（比如它把接口关了），主程序在托盘上提示
    closed = pyqtSignal()            # 小猫被关掉了（不是我们关的）：整个软件跟着退出，别再把它拉起来

    def __init__(self, cfg, log=print):
        super().__init__()
        self.cfg, self.log = cfg, log
        self.port = cfg.getint("kurocat", "port", fallback=PORT)
        self.speaker = Speaker(self.port)
        self.speaker.log = log
        self.speaker.warn = self.problem.emit
        self.owns = False                 # 这只猫是不是我们拉起来的：是的话，退出时顺手关掉
        self.on = True
        self.faces = dict(FACES)          # 什么情况做哪个表情，「提醒」页里改，见 set_faces
        self.bubbles = dict(BUBBLES)      # 哪种提醒的气泡是什么颜色，「提醒」页里改，见 set_faces
        self.custom = ()                  # 自己建的方向的代号：来这种提醒时按「表情联动」里给它选的做，见 alert_face
        self.mood = "state_calm"          # 平时的神情：监控引擎算出来的整体情况，见 set_mood
        self._slept = False               # 是我们让它睡下的：不该睡的时候要由我们叫醒
        self._tab_hinted = False          # "现在的 KuroCat 没有股票页签"只提醒一次
        self.view_w = float(MIN_VIEW)     # 它的窗口现在的宽度（CSS 像素），follow 里随时更新
        self._launched_at = 0.0
        self._deaf_since = 0.0
        self._closing = False         # 是我们请它关的（不响应时重启、退出）：这不算被用户关掉
        self.timer = QTimer(self, interval=500, timeout=self.follow)
        self.watch = QTimer(self, interval=15000, timeout=self.check)
        self.nap = QTimer(self, interval=NAP_SECONDS * 1000, timeout=self._nap_tick)
        self.speaker.start()

    def start(self):
        """启动时调用：装了 KuroCat 就保证它开着。没装返回 False；它把「MCP 扩展」关着的话抛 RuntimeError。"""
        if not installed():
            return False
        state = health(self.port)
        if state == "disabled":
            raise RuntimeError("KuroCat 开着，但它菜单里的「MCP 扩展」没打开，它听不到我们说话。")
        self.timer.start()
        self.watch.start()
        self.nap.start()
        self.follow()                     # 先量一下它窗口现在的宽度，第一句话就按它切
        if state is None:
            self._launch()
        return True

    def icon(self):
        """托盘用的小头像。"""
        return cat_icon()

    def _launch(self):
        launch()
        self.owns, self._launched_at = True, time.time()
        self.log("正在启动 KuroCat…")

    def follow(self):
        """每半秒量一次它窗口现在的宽度：有气泡时它会把窗口撑宽，这正是放气泡的宽度。"""
        win = _main_window()
        if win is None:
            return
        center = QPoint((win[1] + win[3]) // 2, (win[2] + win[4]) // 2)
        ratio = (QApplication.screenAt(center) or QApplication.primaryScreen()).devicePixelRatio()
        self.view_w = max(MIN_VIEW, (win[3] - win[1]) / ratio)

    def _limit(self):
        return pill_limit(self.view_w)

    def check(self):
        """每 15 秒看一眼。小猫不在了（被关掉、崩了、没能启动）——不是我们关的——就是你要退出这个软件：
        整个助手跟着退，不再把它拉起来（拉起来就成了“退出以后过一会又自己启动”）。开着但接口一直不响应
        （有窗口、却听不到我们说话），过了半分钟还是请它重启，监控关着的时候不打扰。"""
        if not installed() or self._closing:
            return
        state = health(self.port)
        self._check_tab(state)
        if state is not None:
            self._deaf_since = 0.0
            return
        if _main_window() is None:
            if time.time() - self._launched_at > LAUNCH_GRACE:
                self.log("KuroCat 关掉了，信号助手跟着退出。要用的时候再启动它。")
                self._closing = True
                self.closed.emit()
            return
        if not self.on:
            return
        if not self._deaf_since:
            self._deaf_since = time.time()
        elif time.time() - self._deaf_since > DEAF_SECONDS:
            self._deaf_since = 0.0
            threading.Thread(target=self._restart, daemon=True).start()

    def _check_tab(self, state):
        """跑着的是官方版 KuroCat 的话，右键菜单里没有「股票」页签：在托盘上说一次怎么办。"""
        if self._tab_hinted or not isinstance(state, dict):
            return                      # 接口关着（"disabled"）的时候先不说，那是另一回事
        self._tab_hinted = True
        if not has_tab(state):
            self.log(TAB_HINT)
            self.problem.emit(TAB_HINT)

    def _restart(self):
        self.log("KuroCat 开着但一直不响应，请它重启一下…")
        self._closing = True          # 这一下是我们关的，别当成被用户关掉
        close_cat(self.port)
        self._launch()
        self._closing = False

    def _missing(self):
        """小猫不在（关掉了、崩了），而且最近没刚拉起过：免得它启动慢的时候被反复拉。"""
        return installed() and health(self.port) is None and time.time() - self._launched_at > LAUNCH_GRACE

    # ---------- 和旧版宠物一样的几个动作 ----------
    def say(self, lines, seconds=6):
        self.speaker.say(pills_by_line(lines, self._limit()), seconds, after=self._settle)

    def report(self, lines, seconds, market_first=False):
        """定时播报、盘前提醒、盘后复盘那几段：气泡短，要另外排一下（见 report_lines）。"""
        self.speaker.say(pills_by_line(report_lines(lines, market_first), self._limit()), seconds, action="curious",
                         after=self._settle)

    def show_alerts(self, alerts, seconds):
        """有新提醒：每条提醒的气泡按它的方向上色（买入红、减仓绿、指标提醒白，「提醒」页里能改），角标分开「信号助手」
        和「指标提醒」，最后是风险提示（两条短句算一组，尽量和提醒排在同一批）；表情按这一批里最重要的方向的联动来做；
        气泡收了以后回到平时该有的神情。"""
        if not alerts:
            return
        rows = alert_rows(alerts, self.bubbles)[:-1]    # 最后那条是风险提示：自己一组（见 risk_pills）
        limit = self._limit()
        groups = pills_by_line([row[0] for row in rows], limit) + [risk_pills(limit)]
        # 一行可能切成几条气泡：颜色和角标落在这一行的第一条上（它排在最上面）；风险提示是白的、标「信号助手」
        flat = lambda at, last: [v for group, v in zip(groups, [row[at] for row in rows] + [last] * (len(groups) - len(rows)))  # noqa: E731
                                 for v in [v] + [""] * (len(group) - 1)]
        side = alert_face(alerts, self.custom)[0]
        self.speaker.say(groups, seconds, tones=flat(1, ""), sources=flat(2, SOURCE), action=self.faces.get(side), after=self._settle)

    def thinking(self, text):
        """AI 解读还没回来：小猫头顶挂一条蓝色的“思考中”，角标「AI 解读」。解读来了（ai_say）或者有别的话时收掉。"""
        return self.speaker.note(AI_SESSION, text, tone="thinking", source=AI_SOURCE)

    def forget_thinking(self):
        """现在就把“思考中”收掉：解读没成，或者这一段只在页面上看。"""
        return self.speaker.forget(AI_SESSION)

    def _plain_say(self, lines, seconds, source):
        """一段白气泡、整段共用一个角标（AI 解读、模拟持仓盈亏提醒）：几行话，最后一行是风险提示。"""
        groups = pills_by_line(lines, self._limit())
        if lines and lines[-1] == narrative.RISK:              # 风险提示放不下的时候从中间的逗号处断开（两条匀称），和提醒里一样
            groups = groups[:-1] + [risk_pills(self._limit())]
        self.speaker.say(groups, seconds, source=source, after=self._settle)

    def ai_say(self, lines, seconds):
        """AI 解读回来了：说这一段（几行，最后一行是风险提示），角标「AI 解读」，气泡是白的。"""
        self._plain_say(lines, seconds, AI_SOURCE)

    def holdings_say(self, lines, seconds):
        """模拟持仓的盈亏提醒：说这一段，角标「模拟持仓」，气泡是白的。"""
        self._plain_say(lines, seconds, HOLDINGS_SOURCE)

    def dismiss(self):
        self.speaker.clear()

    # ---------- 表情联动：平时跟着整体情况走 ----------
    @property
    def napping(self):
        """这段时间小猫该一直瞌睡：监控开着，整体情况是"大盘在下跌状态"，而且那一档选的表情就是瞌睡。"""
        return self.on and self.mood == "state_down" and self.faces.get("state_down") == "sleep"

    def set_mood(self, mood):
        """监控引擎说整体情况变了（state_buy / state_down / state_calm）。情况不变它不会说，所以这儿要换一次神情。"""
        changed = mood != self.mood
        self.mood = mood
        self._look(changed)

    def set_faces(self, faces, play=True, custom=(), bubbles=None):
        """「提醒」页里改了联动。play=True 的话现在就把平时的神情示范一遍；刚启动时只是同步设置，不示范。
        custom 是自己建的方向的代号：给它们选过表情的才算数。bubbles 是每种提醒的气泡颜色（bubbles_from 的结果），一起同步。"""
        self.custom = tuple(custom)
        self.faces = faces_from(faces, self.custom)
        if bubbles is not None:
            self.bubbles = dict(bubbles)
        self._look(play)

    def _settle(self):
        """一句话说完、气泡也收了：只把睡和醒安排对，不重做平时的表情。"""
        self._look(False)

    def _look(self, play):
        """小猫平时的神情。play=True 是情况变了（或者刚改了联动）：把现在该做的表情做一遍，情况不变不会重做。
        否则只管睡和醒：该瞌睡的哄它睡；是我们哄睡过、现在不该睡了，就叫醒。
        监控关着的时候它一直在睡，说什么都不改变这一点。"""
        if not self.on or self.napping:
            action = "sleep"
        elif play:
            action = self.faces.get(self.mood) or ("wake" if self._slept else "")
        else:
            action = "wake" if self._slept else ""
        self._slept = action == "sleep"
        if action:
            _express(self.port, action)

    def _nap_tick(self):
        """每 NAP_SECONDS 一次。KuroCat 闲置半分钟左右会自己打盹、鼠标一碰就醒，所以下跌状态期间
        得隔一会儿再哄一次。它正在说话、做提醒的表情时先不打扰，等那句说完 _settle 会接着哄。"""
        if self.napping and not self.speaker.busy:
            self._slept = True
            event(self.port, kind="action", action="sleep")

    def preview(self, action):
        """「提醒」页里选表情时示范一下。示范的是瞌睡的话，过几秒再让它回到平时该有的样子。"""
        if not action:
            return
        threading.Thread(target=_express, args=(self.port, action), daemon=True).start()
        if action == "sleep":
            QTimer.singleShot(6000, lambda: self._look(False))

    def set_monitoring(self, on):
        self.on = bool(on)
        self._slept = not self.on
        threading.Thread(target=self._wake_sleep, args=(self.on,), daemon=True).start()

    def _wake_sleep(self, on):
        if on and self._missing():                   # 关着监控的时候小猫没了：一开监控就把它叫回来
            self._launch()
        else:
            event(self.port, kind="action", action="wake" if on else "sleep")

    def quit(self):
        self._closing = True          # 退出路上它消失是应该的，别再触发 closed
        self.timer.stop()
        self.watch.stop()
        self.nap.stop()
        self.speaker.clear()
        time.sleep(0.3)                    # 让"收起气泡"发出去再关
        if self.owns:
            close_cat(self.port)


def cat_icon(size=64):
    """托盘图标：一只简笔小黑猫的头。"""
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("#15171c"))
    p.drawEllipse(QRectF(size * 0.10, size * 0.30, size * 0.80, size * 0.64))
    p.drawPolygon(QPolygonF([QPointF(size * 0.16, size * 0.44), QPointF(size * 0.20, size * 0.08),
                             QPointF(size * 0.46, size * 0.30)]))
    p.drawPolygon(QPolygonF([QPointF(size * 0.54, size * 0.30), QPointF(size * 0.80, size * 0.08),
                             QPointF(size * 0.84, size * 0.44)]))
    p.setBrush(QColor("#c9f24b"))
    p.drawEllipse(QRectF(size * 0.27, size * 0.50, size * 0.17, size * 0.20))
    p.drawEllipse(QRectF(size * 0.56, size * 0.50, size * 0.17, size * 0.20))
    p.end()
    return pm


def _sha256(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def _matches(path):
    try:
        return os.path.getsize(path) == RELEASE["size"] and _sha256(path) == RELEASE["sha256"]
    except OSError:
        return False


def _same(a, b):
    try:
        return os.path.getsize(a) == os.path.getsize(b) and _sha256(a) == _sha256(b)
    except OSError:
        return False


def swap_exe(new_exe, backup=None):
    """把 KuroCat.exe 换成 new_exe：先请小猫退出，再换文件。信号助手的看门狗会把小猫拉回来，所以多试几次。
    backup 给了的话，第一次换之前把原来那一份留在旁边：认得出是官方版才用这个名字，别的版本另起一个名字。
    换不成抛 OSError。"""
    target = EXE
    for _ in range(8):
        close_cat()
        try:
            if health() is None and not _main_window():
                if backup and not os.path.exists(backup) and not _same(target, new_exe):
                    keep = backup if _sha256(target) == OFFICIAL_SHA256 else os.path.join(
                        os.path.dirname(target), "KuroCat.before-%s.exe" % _sha256(target)[:8])
                    if not os.path.exists(keep):
                        shutil.copy2(target, keep)
                shutil.copy2(new_exe, target)
                return
        except PermissionError:           # 小猫又被拉起来了，文件还占着
            pass
        time.sleep(1.5)
    raise OSError("KuroCat 一直被占用，换不了。先退出信号助手（托盘菜单里的「退出」），再运行一次。")


def _await_health(seconds=20):
    """等小猫起来、接口能用（最多 seconds 秒）。返回它的状态，见 health()。"""
    end = time.time() + seconds
    while True:
        state = health()
        if isinstance(state, dict) or state == "disabled" or time.time() > end:
            return state
        time.sleep(0.5)


def install(log=print):
    """装桌宠。没装过的话先用官方安装包装上（它登记卸载项、检查运行库）；项目里编好了带「股票」页签的 KuroCat
    （python kurocat_custom/build.py）的话，再把它换上去。装好了返回 True。"""
    if not installed() and not _install_official(log):
        return False
    if os.path.exists(CUSTOM_EXE):
        return _install_custom(log)
    launch()
    return True


def _install_official(log):
    """下载官方安装包（核对大小和 SHA-256），静默安装到当前用户。装好了返回 True。"""
    folder = os.path.join(os.path.expanduser("~"), "Downloads", "KuroCat-%s-official" % RELEASE["version"])
    os.makedirs(folder, exist_ok=True)
    target = os.path.join(folder, RELEASE["file"])
    url = "https://github.com/qianyiai/KuroCat/releases/download/v%s/%s" % (RELEASE["version"], RELEASE["file"])
    if not (os.path.exists(target) and _matches(target)):
        log("正在下载 KuroCat %s 的官方安装包…" % RELEASE["version"])
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}),
                                     timeout=120) as r, open(target + ".part", "wb") as f:
            shutil.copyfileobj(r, f)
        os.replace(target + ".part", target)
    if not _matches(target):
        log("下载下来的安装包和官方发布的对不上（大小或 SHA-256），不安装：%s" % target)
        return False
    log("安装中…")
    try:
        subprocess.run([target, "/S"], timeout=600, check=True)
    except (OSError, subprocess.SubprocessError) as e:  # noqa: BLE001
        log("安装程序没有正常结束：%s" % e)
    if installed():
        log("KuroCat %s 已安装：%s" % (RELEASE["version"], EXE))
        return True
    log("没找到 KuroCat.exe，安装可能失败了。")
    return False


def _install_custom(log):
    """把 kurocat_custom/dist/KuroCat.exe 换到 KuroCat 的位置上（已经是它了就只把小猫拉起来）。"""
    if _same(EXE, CUSTOM_EXE):
        launch()
        log("带「股票」页签的 KuroCat 已经装着了：%s" % EXE)
        return True
    try:
        swap_exe(CUSTOM_EXE, OFFICIAL_BACKUP)
    except OSError as e:
        log(str(e))
        return False
    launch()
    state = _await_health()
    log("已装上带「股票」页签的 KuroCat %s。它现在：%s" % (RELEASE["version"], state))
    log("官方的那一份留在 %s\n想换回去：python kurocat_custom/build.py restore" % OFFICIAL_BACKUP)
    return True
