"""宠物菜单点开的四个面板：自选管理、自选实时行情、指标广场、买卖信号设置。

面板只管显示和收集输入，真正的数据都走 store / monitor / rules。
"""
from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtGui import QColor, QFont
from PyQt5.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QDialogButtonBox, QGridLayout,
                             QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                             QMessageBox, QPlainTextEdit, QPushButton, QSpinBox, QTableWidget,
                             QTableWidgetItem, QVBoxLayout, QWidget)

import indicators
import narrative
import periods
import quotes
import rules
from formula_lang import FormulaError, UnsupportedError

UP, DOWN, FLAT = QColor("#d0021b"), QColor("#1a9c4a"), QColor("#30343b")
STATE_COLORS = {"buy": UP, "ready": QColor("#d98200"), "reduce": DOWN, "watch": FLAT}     # 行情表"状态"一栏默认的颜色
MONO = QFont("Consolas", 10)


def _dirs(store):
    """现在有哪些方向（自己建的、改过名和颜色的也在）。面板是浅色底，这几个老面板里颜色按下面的 _side_color 来。"""
    return rules.load_directions(store.settings())


def _side_color(side, dirs):
    """一个方向在这几个浅色面板上的文字颜色：没改过颜色的内置方向用它原来那个深一点的颜色（菜单里那种亮黄在白底上看不清），
    改过颜色的和自己建的用它们自己的颜色；没归到哪一档的是灰的。"""
    if side not in dirs.colors:
        return STATE_COLORS.get(side, FLAT)
    return STATE_COLORS[side] if rules.DEFAULT_COLOR.get(side) == dirs.colors[side] else QColor(dirs.colors[side])


def _item(text, value=None, color=None, align=Qt.AlignLeft | Qt.AlignVCenter):
    """表格里的一格。value 用来排序，color 是文字颜色。"""
    cell = QTableWidgetItem(text)
    if value is not None:
        cell.setData(Qt.UserRole, value)
    cell.setTextAlignment(align)
    cell.setForeground(color or FLAT)
    return cell


def _pick_symbol(parent, store):
    """从自选库里挑一只，返回 (代码, 名称)；没有就返回 None。"""
    watch = store.watchlist()
    if not watch:
        QMessageBox.information(parent, "试算", "自选库是空的，先加一只进去。")
        return None
    labels = ["%s（%s）" % (w.get("name") or w["symbol"], w["symbol"]) for w in watch]
    label, ok = QInputDialog.getItem(parent, "试算", "用哪一只来试算？", labels, 0, False)
    if not ok:
        return None
    w = watch[labels.index(label)]
    return w["symbol"], w.get("name") or w["symbol"]


def _used(monitor):
    """现在的做法按哪几根 K 线算（「总信号」，在 KuroCat 菜单里选；托盘里的这几个面板跟着它走）。"""
    return periods.periods_of(monitor.signal_mode())


class WatchlistPanel(QWidget):
    """自选管理：输入代码加入自选库，选中一行删除。on_add 拿到新加进来的代码：就算现在不是取数的时段，也为它们取一回。"""
    changed = pyqtSignal()

    def __init__(self, store, resolve=quotes.resolve, on_add=lambda symbols: None):
        super().__init__(None, Qt.WindowTitleHint | Qt.WindowCloseButtonHint | Qt.WindowMinimizeButtonHint)
        self.store, self.resolve, self.on_add = store, resolve, on_add
        self.setWindowTitle("自选管理")
        self.resize(420, 380)
        self.list = QListWidget()
        self.input = QLineEdit()
        self.input.setPlaceholderText("代码，比如 600519、000001、510300；一次可以输多个，用空格隔开")
        add, remove = QPushButton("添加"), QPushButton("删除选中")
        self.input.returnPressed.connect(self.add)
        add.clicked.connect(self.add)
        remove.clicked.connect(self.remove)
        row = QHBoxLayout()
        row.addWidget(self.input, 1)
        row.addWidget(add)
        row.addWidget(remove)
        tip = QLabel("可以加股票、ETF、指数。像 000001 这种既是大盘又是股票的代码，会列出来让你选。")
        tip.setWordWrap(True)
        tip.setStyleSheet("color:#6b7280;")
        layout = QVBoxLayout(self)
        layout.addWidget(self.list, 1)
        layout.addLayout(row)
        layout.addWidget(tip)
        self.reload()

    def reload(self):
        self.list.clear()
        for w in self.store.watchlist():
            item = QListWidgetItem("%s（%s）" % (w.get("name") or w["symbol"], w["symbol"]))
            item.setData(Qt.UserRole, w["symbol"])
            self.list.addItem(item)

    def add(self):
        found = []
        for token in self.input.text().replace(",", " ").replace("，", " ").replace(";", " ").replace("；", " ").split():
            try:
                matches = self.resolve(token)
            except Exception as e:  # noqa: BLE001 - 断网之类
                QMessageBox.warning(self, "添加自选", "查询 %s 的时候出错：%s" % (token, e))
                return
            if not matches:
                QMessageBox.information(self, "添加自选", "没有找到 %s，检查一下代码。" % token)
            elif len(matches) == 1:
                found.append(matches[0])
            else:
                labels = ["%s（%s）" % (name, symbol) for symbol, name in matches]
                label, ok = QInputDialog.getItem(self, "添加自选", "%s 对应好几个，要加哪一个？" % token, labels, 0, False)
                if ok:
                    found.append(matches[labels.index(label)])
        if found:
            known = {w["symbol"] for w in self.store.watchlist()}
            self.store.add_symbols(found)
            self.on_add([symbol for symbol, _ in found if symbol not in known])     # 只为真新加的取
            self.reload()
            self.input.clear()
            self.changed.emit()

    def remove(self):
        row = self.list.currentRow()
        if row >= 0:
            self.store.remove_symbol(self.list.item(row).data(Qt.UserRole))
            self.reload()
            self.changed.emit()


class QuotesPanel(QWidget):
    """自选实时行情：红涨绿跌，点表头排序，最后两列是此刻的分档（建议买入 / 准备入场 / …）和最近的信号。"""
    COLUMNS = ("代码", "名称", "现价", "涨跌额", "涨跌幅", "更新时间", "状态", "最新信号")

    def __init__(self, store, on_visible=lambda visible: None, mode=lambda: ""):
        super().__init__(None, Qt.WindowTitleHint | Qt.WindowCloseButtonHint | Qt.WindowMinimizeButtonHint)
        self.store, self._on_visible, self._mode = store, on_visible, mode
        self.setWindowTitle("自选实时行情")
        self.resize(900, 400)
        self.table = QTableWidget(0, len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels(self.COLUMNS)
        self.table.setSortingEnabled(True)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.addWidget(self.table, 1)
        self._rows, self._quotes, self._signals, self._classes = {}, {}, {}, {}
        self.refresh_list()

    def refresh_list(self):
        watch = self.store.watchlist()
        if [w["symbol"] for w in watch] == list(self._rows):
            return
        self._rows = {w["symbol"]: i for i, w in enumerate(watch)}
        self.table.setSortingEnabled(False)
        self.table.setRowCount(len(watch))
        for w in watch:
            r = self._rows[w["symbol"]]
            self.table.setItem(r, 0, _item(w["symbol"]))
            self.table.setItem(r, 1, _item(w.get("name") or w["symbol"]))
            for c in range(2, len(self.COLUMNS)):
                self.table.setItem(r, c, _item("--" if c < 6 else "", 0.0, FLAT,
                                              Qt.AlignRight if c < 6 else Qt.AlignLeft | Qt.AlignVCenter))
        self.table.setSortingEnabled(True)

    def update_quotes(self, quotes):
        self._quotes = quotes
        self.refresh_list()
        self._fill()

    def update_signals(self, signals):
        self._signals = signals
        self._fill()

    def update_classes(self, classes):
        self._classes = classes
        self._fill()

    def _fill(self):
        # 用户点过表头之后行的顺序会变，所以按"代码"一列现找每一只所在的行
        rows = {self.table.item(r, 0).text(): r for r in range(self.table.rowCount())}
        dirs = _dirs(self.store)
        self.table.setSortingEnabled(False)
        for symbol, r in rows.items():
            q = self._quotes.get(symbol)
            if q:
                decimals = len(q.price_text.split(".")[1]) if "." in q.price_text else 2
                color = UP if q.pct > 0 else DOWN if q.pct < 0 else FLAT
                change = q.price - q.prev_close
                self.table.item(r, 2).setText(q.price_text)
                self.table.item(r, 2).setData(Qt.UserRole, q.price)
                self.table.item(r, 3).setText(("%+." + str(decimals) + "f") % change)
                self.table.item(r, 3).setData(Qt.UserRole, change)
                self.table.item(r, 4).setText("%+.2f%%" % q.pct)
                self.table.item(r, 4).setData(Qt.UserRole, q.pct)
                for c in (2, 3, 4):
                    self.table.item(r, c).setForeground(color)
                self.table.item(r, 5).setText(q.time)
            info = self._classes.get(symbol)                # 归到哪一档；鼠标停上去能看到为什么
            cell = self.table.item(r, 6)
            side = info["side"] if info else None
            cell.setText((info or {}).get("label") or narrative._label(side, dirs) or "")
            cell.setForeground(_side_color(side, dirs))
            cell.setData(Qt.UserRole, dirs.ids.index(side) if side in dirs.ids else -1)
            cell.setToolTip(info["reason"] if info else "")
            self.table.item(r, 7).setText(self._signals.get(symbol, ""))
        self.table.setSortingEnabled(True)

    def showEvent(self, _):
        # 标题里写明按哪根 K 线算（「总信号」里选的做法）；做短线和原来一样
        scope = self._mode()
        self.setWindowTitle("自选实时行情" + (" · " + scope if scope else ""))
        self._on_visible(True)

    def hideEvent(self, _):
        self._on_visible(False)


class IndicatorDialog(QDialog):
    """添加 / 编辑自定义指标：名字、说明、同花顺公式源码。"""
    PLACEHOLDER = ("把同花顺里的指标代码粘到这里。写法就是同花顺公式：\n"
                   "金叉:CROSS(MA(C,5),MA(C,10)),NODRAW;\nDRAWTEXT(金叉,LOW*0.99,'金叉');")

    def __init__(self, parent, indicator=None):
        super().__init__(parent)
        self.setWindowTitle("编辑指标" if indicator else "添加自定义指标")
        self.resize(640, 520)
        self.name = QLineEdit(indicator["name"] if indicator else "")
        self.desc = QLineEdit(indicator.get("desc", "") if indicator else "")
        self.source = QPlainTextEdit(indicator["source"] if indicator else "")
        self.source.setFont(MONO)
        self.source.setPlaceholderText(self.PLACEHOLDER)
        form = QGridLayout()
        form.addWidget(QLabel("名称"), 0, 0)
        form.addWidget(self.name, 0, 1)
        form.addWidget(QLabel("一句话说明"), 1, 0)
        form.addWidget(self.desc, 1, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(QLabel("公式源码"))
        layout.addWidget(self.source, 1)
        layout.addWidget(buttons)

    def values(self):
        return {"name": self.name.text().strip(), "desc": self.desc.text().strip(), "source": self.source.toPlainText()}


class PlazaPanel(QWidget):
    """指标广场：勾选启用哪些指标，可以添加自己粘贴的指标。"""
    changed = pyqtSignal()

    def __init__(self, store, monitor):
        super().__init__(None, Qt.WindowTitleHint | Qt.WindowCloseButtonHint | Qt.WindowMinimizeButtonHint)
        self.store, self.monitor = store, monitor
        self.setWindowTitle("指标广场")
        self.resize(880, 520)
        self.list = QListWidget()
        self.list.currentItemChanged.connect(self._show)
        self.list.itemChanged.connect(self._toggle)
        self.desc = QLabel()
        self.desc.setWordWrap(True)
        self.signals = QLabel()
        self.signals.setWordWrap(True)
        self.source = QPlainTextEdit()
        self.source.setFont(MONO)
        self.source.setReadOnly(True)
        add, edit, delete, test = (QPushButton("添加自定义指标"), QPushButton("编辑源码"), QPushButton("删除"), QPushButton("试算"))
        add.clicked.connect(lambda: self._edit(None))
        edit.clicked.connect(lambda: self._edit(self._current()))
        delete.clicked.connect(self._delete)
        test.clicked.connect(self._test)
        self._user_buttons = (edit, delete)
        right = QVBoxLayout()
        right.addWidget(self.desc)
        right.addWidget(self.signals)
        right.addWidget(QLabel("公式源码（只读）"), 0, Qt.AlignTop)
        right.addWidget(self.source, 1)
        row = QHBoxLayout()
        for b in (add, edit, delete, test):
            row.addWidget(b)
        right.addLayout(row)
        layout = QHBoxLayout(self)
        layout.addWidget(self.list, 1)
        layout.addLayout(right, 2)
        self.reload()

    def reload(self):
        self.library = self.store.library()
        enabled = self.store.settings().get("indicators", indicators.DEFAULT_SHOWN)
        self.list.blockSignals(True)
        self.list.clear()
        for name in self.library:
            item = QListWidgetItem(name + ("" if name in indicators.builtin_names() else "   （自己添加）"))
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked if name in enabled else Qt.Unchecked)
            item.setData(Qt.UserRole, name)
            self.list.addItem(item)
        self.list.blockSignals(False)
        self.list.setCurrentRow(0)

    def _current(self):
        item = self.list.currentItem()
        return item.data(Qt.UserRole) if item else None

    def _show(self, current, _):
        if not current:
            return
        name = current.data(Qt.UserRole)
        ind = self.library[name]
        try:
            names = indicators.static_signals(name, ind["source"])
            self.desc.setText("%s\n%s" % (name, ind.get("desc", "")))
            self.signals.setText("信号：" + "、".join(names))
            self.source.setPlainText(ind["source"])
            err = False
        except FormulaError as e:
            self.desc.setText("%s（公式有问题）" % name)
            self.signals.setText(str(e))
            self.source.setPlainText(ind["source"])
            err = True
        mine = name in self.store.user_indicators()
        for b in self._user_buttons:
            b.setEnabled(mine and not err)

    def _toggle(self, item):
        data = self.store.settings()
        was = indicators.shown_list(data)
        data["indicators"] = [self.list.item(i).data(Qt.UserRole) for i in range(self.list.count())
                              if self.list.item(i).checkState() == Qt.Checked]
        indicators.after_shown_change(data, was)          # 「提醒」页的勾选只认这儿勾着的：刚勾上的默认不提醒
        self.store.save_settings(data)
        self.changed.emit()

    def _edit(self, name):
        dialog = IndicatorDialog(self, self.library.get(name))
        if dialog.exec_() != QDialog.Accepted:
            return
        data = dialog.values()
        if not data["name"]:
            QMessageBox.warning(self, "指标", "给指标起个名字。")
            return
        if data["name"] != name and data["name"] in self.library:
            QMessageBox.warning(self, "指标", "已经有一个叫「%s」的指标了。" % data["name"])
            return
        try:
            indicators.check_source(data["name"], data["source"], self.library)
        except (FormulaError, UnsupportedError) as e:
            QMessageBox.warning(self, "这段公式用不了", "%s\n\n支持的函数可以在 formula_lang/funcs.py 的 FUNCS 里查。" % e)
            return
        self.store.save_user_indicator(data["name"], data["source"], data["desc"])
        if name and name != data["name"]:
            self.store.delete_user_indicator(name)
        self.reload()
        self.changed.emit()

    def _delete(self):
        name = self._current()
        if name and QMessageBox.question(self, "删除指标", "删掉「%s」？引用它的规则会跟着失效。" % name) == QMessageBox.Yes:
            self.store.delete_user_indicator(name)
            self.reload()
            self.changed.emit()

    def _test(self):
        name = self._current()
        picked = _pick_symbol(self, self.store) if name else None
        if not picked:
            return
        try:
            data = self.monitor.trial_indicator(name, picked[0])     # 按现在的做法算，一个周期一组
            lines = ["%s（%s）" % (picked[1], picked[0])]
            for group in data["groups"]:
                if group["scope"]:
                    lines.append("【%s】" % group["scope"])
                lines += ["%s = %.3f" % (o["name"], o["value"]) for o in group["outputs"] if o["value"] is not None]
                lines += [""] + group["signals"]
            QMessageBox.information(self, data["title"], "\n".join(lines[1:]))
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "试算「%s」" % name, str(e))


class RuleDialog(QDialog):
    """新建 / 编辑一条规则：点选条件拼表达式，也可以直接改表达式。
    方向就是行情里的档；有效天数是规则成立之后、再过几根 K 线之内这只标的都算这一档（0 是只在成立的那根）。
    used 是现在按哪几根 K 线算：那几句说明跟着变（做中长线就是“根周 K 线内”）。"""
    DAYS_MAX = 120

    def __init__(self, parent, rule, library, used=("day",), dirs=None):
        super().__init__(parent)
        self.setWindowTitle("编辑规则" if rule else "新建规则")
        self.resize(680, 620)
        self.library, self.used, self.unit = library, used, rules.BAR_UNIT[used[0]]
        self.dirs = dirs or rules.DEFAULT      # 现在有哪些方向：内置的三个 + 自己建的（在 KuroCat 菜单里建的）
        self.name = QLineEdit(rule["name"] if rule else "")
        self.side = QComboBox()
        for s in self.dirs.sides:
            self.side.addItem(s["name"], s["id"])
        self.side.setCurrentIndex(max(0, self.side.findData(rules.side_of(rule, self.dirs)) if rule else 0))
        self.valid = QSpinBox()
        self.valid.setRange(0, rules.VALID_MAX)
        self.valid.setSuffix(" " + rules.editor_words(used)["row"])
        self.valid.setValue(rules.valid_days(rule, self.dirs) if rule else self.dirs.valid[self.side.currentData()])
        self._valid_touched = bool(rule)           # 新建的规则：换个方向，天数就跟着换成那个方向的默认值，手动改过之后就不跟了
        self.side.currentIndexChanged.connect(self._side_changed)
        self.valid.valueChanged.connect(self._valid_changed)
        self.effect = QLabel()
        self.effect.setWordWrap(True)
        self._note, self._expr0 = (rule or {}).get("note"), (rule or {}).get("expr", "").strip()   # 手写规则的说明，表达式没改就留着
        self.indicator = QComboBox()
        self.indicator.addItems(sorted(library))
        self.signal = QComboBox()
        self.days = QSpinBox()
        self.days.setRange(1, self.DAYS_MAX)
        self.days.setSuffix(" %s内（1 = %s）" % (self.unit, "当天" if self.unit == "日" else "当根 K 线"))
        add, remove = QPushButton("加上这个条件"), QPushButton("去掉选中的条件")
        add.clicked.connect(self._add_cond)
        remove.clicked.connect(self._remove_cond)
        self.conds = QListWidget()
        self.combine = QComboBox()
        self.combine.addItem("同时满足（并且）", "all")
        self.combine.addItem("任一满足（或者）", "any")
        self.combine.currentIndexChanged.connect(self._regenerate)
        self.expr = QPlainTextEdit()
        self.expr.setFont(MONO)
        self.expr.textChanged.connect(self._validate)
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        self.ok = buttons.button(QDialogButtonBox.Ok)

        top = QGridLayout()
        top.addWidget(QLabel("规则名称"), 0, 0)
        top.addWidget(self.name, 0, 1)
        top.addWidget(QLabel("方向"), 1, 0)
        top.addWidget(self.side, 1, 1)
        top.addWidget(QLabel("成立后几天内都算" if self.unit == "日" else "成立后几根 K 线内都算"), 2, 0)
        top.addWidget(self.valid, 2, 1)
        pick = QHBoxLayout()
        pick.addWidget(self.indicator, 3)
        pick.addWidget(self.signal, 3)
        pick.addWidget(self.days, 2)
        pick.addWidget(add)
        cond_row = QHBoxLayout()
        cond_row.addWidget(self.conds, 1)
        cond_row.addWidget(remove)
        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addWidget(self.effect)
        layout.addWidget(QLabel("点选条件：哪个指标的哪个信号，最近几%s内出现过" % self.unit))
        layout.addLayout(pick)
        layout.addLayout(cond_row)
        layout.addWidget(self.combine)
        layout.addWidget(QLabel("对应的公式表达式（熟悉公式的话可以直接改）"))
        layout.addWidget(self.expr, 1)
        layout.addWidget(self.hint)
        layout.addWidget(buttons)
        self._data = [dict(c) for c in (rule or {}).get("conds", [])]
        if rule:
            self.combine.setCurrentIndex(max(0, self.combine.findData(rule.get("combine", "all"))))
        self.indicator.currentIndexChanged.connect(self._fill_signals)
        self._fill_signals()
        for c in self._data:
            self._push(c)
        if rule:
            self.expr.setPlainText(rule["expr"])       # 有可能是手写的表达式，不用点选条件覆盖它
            self._validate()
        else:
            self._regenerate()
        self._show_effect()

    def _side_changed(self, *_):
        if not self._valid_touched:
            self.valid.blockSignals(True)
            self.valid.setValue(self.dirs.valid[self.side.currentData()])
            self.valid.blockSignals(False)
        self._show_effect()

    def _valid_changed(self, *_):
        self._valid_touched = True
        self._show_effect()

    def _show_effect(self):
        self.effect.setText(rules.effect({"side": self.side.currentData(), "valid": self.valid.value()}, self.used, self.dirs))

    def _fill_signals(self, *_):
        name = self.indicator.currentText()
        try:
            self.signal.clear()
            self.signal.addItems(indicators.static_signals(name, self.library[name]["source"]))
        except FormulaError:
            self.signal.clear()
            self.signal.addItem("（这个指标的公式有问题）")

    def _label(self, cond):
        days = int(cond.get("days", 1))
        return "%s · %s%s" % (cond["indicator"], cond["signal"], "" if days <= 1 else "（%d %s内）" % (days, self.unit))

    def _add_cond(self):
        cond = {"indicator": self.indicator.currentText(), "signal": self.signal.currentText(), "days": self.days.value()}
        if "（" in cond["signal"]:
            return
        self._data.append(cond)
        self._push(cond)
        self._regenerate()

    def _push(self, cond):
        item = QListWidgetItem(self._label(cond))
        item.setData(Qt.UserRole, cond)
        self.conds.addItem(item)

    def _remove_cond(self):
        row = self.conds.currentRow()
        if row >= 0:
            self._data.pop(row)
            self.conds.takeItem(row)
            self._regenerate()

    def _regenerate(self, *_):
        """点选条件一变，就用它们重写表达式（没有条件就清空）。"""
        self.expr.setPlainText(rules.expr_from_conditions(self._data, self.combine.currentData()) if self._data else "")

    def draft(self):
        data = {"name": self.name.text().strip(), "side": self.side.currentData(),
                "valid": self.valid.value(),
                "expr": self.expr.toPlainText().strip(), "combine": self.combine.currentData(),
                "conds": [dict(c) for c in self._data], "enabled": True}
        if self._note and data["expr"] == self._expr0:      # 表达式没改：原来那句人话的说明留着
            data["note"] = self._note
        return data

    def _validate(self, *_):
        errors = rules.validate(self.draft(), self.library, self.dirs)
        if not self.name.text().strip():
            errors = ["给规则起个名字"] + errors
        self.hint.setText("\n".join(errors) if errors else "表达式可以用。")
        self.hint.setStyleSheet("color:#b3261e;" if errors else "color:#1a9c4a;")
        self.ok.setEnabled(not errors)

    def _accept(self):
        self._validate()
        if self.ok.isEnabled():
            self.accept()


class RulesPanel(QWidget):
    """买卖信号设置：规则的列表，加、改、删、试算。"""
    changed = pyqtSignal()

    def __init__(self, store, monitor):
        super().__init__(None, Qt.WindowTitleHint | Qt.WindowCloseButtonHint | Qt.WindowMinimizeButtonHint)
        self.store, self.monitor = store, monitor
        self.setWindowTitle("买卖信号设置")
        self.resize(820, 420)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(("启用", "名称", "方向", "条件"))
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.itemChanged.connect(self._toggle)
        add, edit, delete, test = (QPushButton("新建规则"), QPushButton("编辑"), QPushButton("删除"), QPushButton("试算"))
        add.clicked.connect(lambda: self._edit(None))
        edit.clicked.connect(lambda: self._edit(self._selected()))
        delete.clicked.connect(self._delete)
        test.clicked.connect(self._test)
        row = QHBoxLayout()
        for b in (add, edit, delete, test):
            row.addWidget(b)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.addWidget(self.table, 1)
        layout.addLayout(row)
        self.reload()

    def reload(self):
        self._rules = self.store.rules() or []
        unit = rules.BAR_UNIT[_used(self.monitor)[0]]
        dirs = _dirs(self.store)
        self.table.setRowCount(len(self._rules))
        for r, rule in enumerate(self._rules):
            box = QTableWidgetItem()
            box.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            box.setCheckState(Qt.Checked if rule.get("enabled", True) else Qt.Unchecked)
            self.table.setItem(r, 0, box)
            self.table.setItem(r, 1, _item(rule["name"]))
            side = rules.side_of(rule, dirs)
            self.table.setItem(r, 2, _item(rules.side_label(side, dirs), color=_side_color(side, dirs)))
            self.table.setItem(r, 3, _item(rules.describe(rule, unit)))
        self.table.resizeColumnsToContents()
        self.table.horizontalHeader().setStretchLastSection(True)

    def _row(self, rule):
        return next((i for i, r in enumerate(self._rules) if r is rule), -1)

    def _selected(self):
        row = self.table.currentRow()
        return self._rules[row] if 0 <= row < len(self._rules) else None

    def _toggle(self, cell):
        if cell.column() == 0 and 0 <= cell.row() < len(self._rules):
            self._rules[cell.row()]["enabled"] = cell.checkState() == Qt.Checked
            self.store.save_rules(self._rules)
            self.changed.emit()

    def _edit(self, rule):
        dialog = RuleDialog(self, rule, self.store.library(), _used(self.monitor), _dirs(self.store))
        if dialog.exec_() != QDialog.Accepted:
            return
        data = dialog.draft()
        data["enabled"] = rule.get("enabled", True) if rule else True
        rules_list = self.store.rules() or []
        if rule:
            rules_list[self._row(rule)] = data
        else:
            rules_list.append(data)
        self.store.save_rules(rules_list)
        self.reload()
        self.changed.emit()

    def _delete(self):
        rule = self._selected()
        if rule and QMessageBox.question(self, "删除规则", "删掉「%s」？" % rule["name"]) == QMessageBox.Yes:
            rules_list = self.store.rules() or []
            rules_list.pop(self._row(rule))
            self.store.save_rules(rules_list)
            self.reload()
            self.changed.emit()

    def _test(self):
        rule = self._selected()
        picked = _pick_symbol(self, self.store) if rule else None
        if not picked:
            return
        try:
            data = self.monitor.trial_rule(rule, picked[0])         # 按现在的做法算；组合做法把每个周期单独的结果也列出来
            QMessageBox.information(self, data["title"], "%s（%s）\n%s" % (picked[1], picked[0], "\n".join(data["lines"])))
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "试算「%s」" % rule["name"], str(e))
