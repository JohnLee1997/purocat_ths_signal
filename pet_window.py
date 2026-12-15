"""旧版的贴图宠物（设计图里那两个小人），现在留作备用：config.ini 的 [pet] kind = classic 就用它，
演示模式和截图模式也用它（不依赖别的程序）。

手头每个动作只有一张图，没有逐帧的动画素材，所以动作是程序做出来的：
呼吸（以脚底为基准上下伸缩）、摇摆（贴图按行横移，越靠上摆得越多）、说话时蹦一下、换动作时小跳一下、
兴奋冒星星、出招抖一下、受伤哆嗦、休息冒 Zzz，气泡里的字逐个冒出来。

落脚点 self.pos 是"宠物脚底的中点"在屏幕上的坐标。有气泡时窗口向上长出一截，脚底不动。
"""
import ctypes
import math
import os
import time
from ctypes import wintypes

from PyQt5.QtCore import QPoint, QPointF, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainter, QPen, QPixmap, QPolygonF
from PyQt5.QtWidgets import QApplication, QWidget

import narrative

ASSETS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pet_gui", "assets")
POSE_FILES = {"idle": "idle", "excited": "excited", "attack": "attack", "hurt": "hurt", "rest": "rest"}
ALERT_POSES = {"buy": "excited", "reduce": "attack", "drop": "hurt", "ready": "idle", "event": "excited"}   # 同时出现时按这个顺序挑
BUBBLE_FONT = QFont("Microsoft YaHei", 10)
BUBBLE_PAD, BUBBLE_TAIL, BUBBLE_MAX_W = 12, 9, 300
DRAG_THRESHOLD = 6          # 鼠标移动超过这么多像素才算拖动
STAR = [(math.cos(i * math.pi / 4) * (1 if i % 2 == 0 else 0.38),
         math.sin(i * math.pi / 4) * (1 if i % 2 == 0 else 0.38)) for i in range(8)]     # 四角星


class PetWindow(QWidget):
    clicked = pyqtSignal()                       # 点了一下（不是拖动）
    moved = pyqtSignal(float, float)             # 拖动之后新的落脚点（屏幕坐标）

    FPS = 24                                     # 每秒画几帧
    TYPE_SPEED = 24                              # 说话时每秒冒出几个字
    HOP = 0.36                                   # 换动作时小跳一下的时长（秒）
    STRIP = 4                                    # 摇摆时把贴图切成多高的横条
    OVERLAP = 2                                  # 相邻两条重叠的像素，用来盖住交界处采不准的那一两行
    PAD_X, PAD_TOP = 10, 40                      # 贴图四周的留白：摇摆、小跳、星星、Zzz 都画在这里面
    # 各动作的呼吸（缩放的幅度、角频率）和摇摆幅度（头顶处，像素）
    MOTION = {"idle": (0.010, 1.6, 2.4), "rest": (0.022, 0.9, 2.6), "excited": (0.028, 7.0, 3.0),
              "attack": (0.004, 2.0, 0.6), "hurt": (0.008, 3.0, 0.4)}

    def __init__(self, height=170, pos=None):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setCursor(Qt.PointingHandCursor)
        self.sprites = {name: QPixmap(os.path.join(ASSETS, file + ".png")) for name, file in POSE_FILES.items()}
        self.height_px = height
        self.base_pose = "idle"                  # 没有提醒时的动作：idle 或 rest
        self.pose, self.pose_since = "idle", time.time()
        self.bubble, self.alert_until = None, 0
        self.dragging, self._press, self._press_pos = False, None, None
        self._images, self._content, self._layers, self._canvas = {}, {}, {}, None     # 贴图、贴图尺寸、中间层、点击判定用的画布
        screen = QApplication.primaryScreen().availableGeometry()
        self.pos = QPointF(pos[0], pos[1]) if pos else QPointF(screen.right() - 260, screen.bottom() + 1)
        self._timer = QTimer(self)
        self._timer.setInterval(1000 // self.FPS)
        self._timer.timeout.connect(self._tick)
        self._relayout()

    def showEvent(self, _):
        self._timer.start()

    def hideEvent(self, _):
        self._timer.stop()

    # ---------- 对外 ----------
    def start(self):
        """开始显示（和 KuroCatPet 的对外接口保持一致）。"""
        self.show()

    def icon(self):
        """托盘用的小头像。"""
        return self.sprites["idle"].scaled(64, 64, Qt.KeepAspectRatio, Qt.SmoothTransformation)

    def quit(self):
        self._timer.stop()

    def set_monitoring(self, on):
        self.base_pose = "idle" if on else "rest"
        if not self.alert_until:
            self._set_pose(self.base_pose)

    def say(self, lines, seconds=6):
        """冒一个气泡，字逐个冒出来，seconds 秒后自己消失。"""
        lines = [str(x) for x in lines][:8]
        self.bubble = {"lines": lines, "total": sum(len(x) for x in lines),
                       "start": time.time(), "until": time.time() + seconds}
        self._relayout()

    def show_alerts(self, alerts, seconds):
        """有新信号：换动作 + 冒气泡，seconds 秒后自己恢复；点它一下也恢复。"""
        self._set_pose(next((ALERT_POSES[side] for side in ALERT_POSES if any(a["side"] == side for a in alerts)), "excited"))
        titles = [a["title"] for a in alerts[:3]]
        if len(alerts) > 3:
            titles.append("还有 %d 条，见实时行情" % (len(alerts) - 3))
        self.say(titles + [narrative.RISK], seconds)       # 最后一条是风险提示（这个宠物的气泡只有白色）
        self.alert_until = time.time() + seconds

    def dismiss(self):
        self.bubble, self.alert_until = None, 0
        self._set_pose(self.base_pose)
        self._relayout()

    # ---------- 动作 ----------
    def _set_pose(self, name):
        if name != self.pose:
            self.pose, self.pose_since = name, time.time()
            self._relayout()

    def _talking(self, now):
        return bool(self.bubble) and self._revealed(now) < self.bubble["total"]

    def _revealed(self, now):
        return int((now - self.bubble["start"]) * self.TYPE_SPEED)

    def _shown(self, now):
        """气泡里此刻已经"说出口"的文字。"""
        left, out = self._revealed(now), []
        for line in self.bubble["lines"]:
            out.append(line[:max(0, left)])
            left -= len(line)
        return out

    # ---------- 尺寸 ----------
    def _screen(self):
        """宠物所在那块屏幕去掉任务栏之后的区域。"""
        return self.screen().availableGeometry()

    def _frame_size(self, name=None):
        """贴图缩放到 height_px 之后的宽高。"""
        pm = self.sprites[name or self.pose]
        return int(math.ceil(pm.width() * self.height_px / pm.height())), int(math.ceil(self.height_px))

    def _bubble_blocks(self):
        """气泡里每段文字折行之后占的矩形。"""
        fm = QFontMetricsF(BUBBLE_FONT)
        return [fm.boundingRect(QRectF(0, 0, BUBBLE_MAX_W, 2000), Qt.TextWordWrap, text) for text in self.bubble["lines"]]

    def _bubble_size(self):
        if not self.bubble:
            return 0, 0
        blocks = self._bubble_blocks()
        return (max(110, max(b.width() for b in blocks) + 2 * BUBBLE_PAD),
                sum(b.height() for b in blocks) + 5 * (len(blocks) - 1) + 2 * BUBBLE_PAD)

    def _relayout(self):
        """按当前的动作和气泡重设窗口大小，脚底（self.pos）保持不动。"""
        sw, _ = self._frame_size()
        bw, bh = self._bubble_size()
        w = int(max(sw + 2 * self.PAD_X, bw))
        h = int(self.PAD_TOP + self.height_px + (bh + BUBBLE_TAIL + 8 if self.bubble else 0))
        if self.size() != QSize(w, h):
            self.resize(w, h)
        self.move(round(self.pos.x() - w / 2), round(self.pos.y() - h))
        self.update()

    # ---------- 绘制 ----------
    def paintEvent(self, _):
        # 先画到一张图上再贴到窗口：这张图同时用来判断鼠标点下去的位置是不是透明的
        canvas = QImage(self.size(), QImage.Format_ARGB32_Premultiplied)
        canvas.fill(Qt.transparent)
        painter = QPainter(canvas)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        self._draw(painter, time.time())
        painter.end()
        self._canvas = canvas
        painter = QPainter(self)
        painter.drawImage(0, 0, canvas)

    def _draw(self, p, now):
        w, h = self.width(), self.height()
        top = h - self.height_px - self.PAD_TOP            # 贴图这一块的上沿（上面那截是留白）
        if self.bubble:
            _, bh = self._bubble_size()
            self._draw_bubble(p, w, top - 8 - BUBBLE_TAIL - bh, now)

        name, age = self.pose, now - self.pose_since
        amp, freq, sway = self.MOTION[name]
        sy = 1 + amp * math.sin(age * freq)                # 呼吸：以脚底为基准上下伸缩
        dx = dy = 0.0
        if age < self.HOP:                                 # 刚换动作时小跳一下
            dy -= 10 * math.sin(math.pi * age / self.HOP)
        if self._talking(now):                             # 说话时轻轻蹦，身子也晃得大一点
            dy -= 3 * abs(math.sin(now * 11))
            sway += 1.5
        if name == "attack" and age < 0.6:                 # 出招时抖一下
            dx += 9 * math.sin(age * 45) * (1 - age / 0.6)
        if name == "hurt":                                 # 受伤后一直哆嗦
            dx += 1.3 * math.sin(now * 50)
        if self.dragging:                                  # 被拎起来
            dy -= 6

        img = self._image(name)
        x, bottom = (w - self._content[name][0]) / 2 + dx, h + dy      # 脚底中线的横坐标、脚底的纵坐标
        self._layer(name, sy, sway, now)
        p.setOpacity(min(1.0, max(0.0, age) / 0.2))                    # 新动作淡入
        p.drawImage(QRectF(x - self.PAD_X - 1, bottom - img.height() + 1, img.width(), img.height()),
                    self._layers[name])
        p.setOpacity(1.0)
        if name == "excited":
            self._sparkles(p, x, bottom, self._content[name][0], now)
        elif name == "rest":
            self._zzz(p, x, bottom, self._content[name][0], now)

    def _image(self, name):
        """缩放到 height_px 的贴图，四周多留一圈透明边：贴图自己的边上一行采样时用得上。"""
        if name not in self._images:
            w, h = self._frame_size(name)
            self._content[name] = (w, h)
            self._images[name] = QImage(w + 2, h + 2, QImage.Format_ARGB32_Premultiplied)
            self._images[name].fill(Qt.transparent)
            painter = QPainter(self._images[name])
            painter.drawPixmap(1, 1, self.sprites[name].scaled(w, h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation))
            painter.end()
            self._layers[name] = QImage(w + 2 + 2 * self.PAD_X, h + 2 + self.PAD_TOP, QImage.Format_ARGB32_Premultiplied)
        return self._images[name]

    def _layer(self, name, sy, sway, now):
        """把贴图一条一条地画到中间层上：越靠上的条摆得越多，整张图跟着呼吸伸缩。
        相邻的条重叠两个像素，而且是"覆盖"着画：每条下沿采不准的那一两行会被下一条的上沿盖掉，看不出接缝。"""
        img, layer = self._images[name], self._layers[name]
        layer.fill(Qt.transparent)
        lp = QPainter(layer)
        lp.setCompositionMode(QPainter.CompositionMode_Source)
        lp.setRenderHint(QPainter.SmoothPixmapTransform)
        cw, ch = self._content[name]
        feet, y = self.PAD_TOP + 1 + ch, 0                 # 脚底在中间层上的位置（内容最后一行的下一行）
        while y < ch:
            y2 = min(ch, y + self.STRIP)
            lift = 1 - (y + y2) / 2 / ch                   # 这一条离脚底有多高（0 到 1）
            off = sway * lift * lift * math.sin(now * 1.3 + lift * 9)
            top, bottom = max(0, y - self.OVERLAP + 1), min(img.height(), y2 + self.OVERLAP + 1)   # 连同重叠的部分
            lp.drawImage(QRectF(self.PAD_X + off, feet - (ch - top + 1) * sy, img.width(), (bottom - top) * sy),
                         img, QRectF(0, top, img.width(), bottom - top))
            y = y2
        lp.end()

    def _sparkles(self, p, x, bottom, width, now):
        """兴奋时一圈星星循环着往上飘、越飘越淡。"""
        p.setPen(Qt.NoPen)
        for k in range(7):
            phase = (now * 0.45 + k * 0.37) % 1.0
            r = 5.5 * math.sin(math.pi * phase)
            cx = x + 16 + (width - 32) * ((k * 0.618) % 1.0) + math.sin(now * 2 + k) * 5
            cy = bottom - 12 - (self.height_px + 18) * phase
            p.setBrush(QColor(255, 236, 140, int(235 * math.sin(math.pi * phase))))
            p.drawPolygon(QPolygonF([QPointF(cx + r * sx, cy + r * sy) for sx, sy in STAR]))

    def _zzz(self, p, x, bottom, width, now):
        """休息时从头顶飘出 Zzz。"""
        for k in range(3):
            phase = (now * 0.4 + k / 3) % 1.0
            font = QFont("Microsoft YaHei", int(9 + 5 * phase), 75)
            font.setItalic(True)
            p.setFont(font)
            p.setPen(QColor(110, 130, 190, int(230 * math.sin(math.pi * phase))))
            p.drawText(QPointF(x + width * 0.6 + 22 * phase + k * 3, bottom - self.height_px * 0.8 - 26 * phase), "z")

    def _draw_bubble(self, p, w, y0, now):
        bw, bh = self._bubble_size()
        x, cx = (w - bw) / 2, w / 2
        p.setPen(QPen(QColor("#5b6b8c"), 1.6))
        p.setBrush(QColor(255, 255, 255, 238))
        p.drawRoundedRect(QRectF(x, y0, bw, bh), 10, 10)
        p.save()
        p.setPen(Qt.NoPen)
        p.drawPolygon(QPolygonF([QPointF(cx - 9, y0 + bh - 1), QPointF(cx + 9, y0 + bh - 1), QPointF(cx, y0 + bh + BUBBLE_TAIL)]))
        p.restore()
        p.drawLine(QPointF(cx - 9, y0 + bh - 0.8), QPointF(cx, y0 + bh + BUBBLE_TAIL))
        p.drawLine(QPointF(cx, y0 + bh + BUBBLE_TAIL), QPointF(cx + 9, y0 + bh - 0.8))
        p.setPen(QColor("#1f2430"))
        p.setFont(BUBBLE_FONT)
        cy = float(y0 + BUBBLE_PAD)
        for text, rect in zip(self._shown(now), self._bubble_blocks()):     # 字逐个冒出来
            p.drawText(QRectF(x + BUBBLE_PAD, cy, rect.width(), rect.height()), Qt.TextWordWrap, text)
            cy += rect.height() + 5

    # ---------- 动画 ----------
    def _tick(self):
        now = time.time()
        if self.bubble and now >= self.bubble["until"]:
            self.bubble = None
            self._relayout()
        if self.alert_until and now >= self.alert_until:
            self.alert_until = 0
            self._set_pose(self.base_pose)
        self.update()

    # ---------- 鼠标 ----------
    def mousePressEvent(self, e):
        self._press, self._press_pos = e.globalPos(), QPointF(self.pos)

    def mouseMoveEvent(self, e):
        if self._press is None:
            return
        delta = e.globalPos() - self._press
        if not self.dragging and delta.manhattanLength() > DRAG_THRESHOLD:
            self.dragging = True
        if self.dragging:
            self.pos = self._press_pos + QPointF(delta)
            self._clamp()
            self._relayout()

    def mouseReleaseEvent(self, _):
        if self.dragging:
            self.dragging = False
            self._clamp()
            self._relayout()
            self.moved.emit(self.pos.x(), self.pos.y())
        elif self._press is not None:
            self.clicked.emit()
        self._press = None

    def _clamp(self):
        screen = self._screen()
        self.pos.setX(min(max(self.pos.x(), screen.left() + 40), screen.right() - 40))
        self.pos.setY(min(max(self.pos.y(), screen.top() + self.height_px), screen.bottom() + 1))

    def nativeEvent(self, eventType, message):
        """鼠标落在完全透明的像素上时，让事件穿过去，落到下面的窗口上。"""
        if eventType == b"windows_generic_MSG" and self._canvas is not None:
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == 0x0084:               # WM_NCHITTEST
                x = ctypes.c_short(msg.lParam & 0xFFFF).value
                y = ctypes.c_short((msg.lParam >> 16) & 0xFFFF).value
                pos = self.mapFromGlobal(QPoint(x, y))
                if self.rect().contains(pos) and self._canvas.pixelColor(pos).alpha() < 24:
                    return True, -1               # HTTRANSPARENT
        return False, 0
