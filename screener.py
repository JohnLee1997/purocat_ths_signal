# -*- coding: utf-8 -*-
"""全市场公式选股：「指标」页里的选股指标。一段同花顺/通达信公式，对全部沪深 A 股跑一遍，命中的列在页面上。

和盯盘（monitor.py）完全分开：点了「选股」才开始，自己的后台线程、自己的进度，不动 quotes 的取数闸门
（用户点这一下就是"现在要取数"）。清单和前复权日线直连东财（fetch_stock_list / fetch_qfq_daily）；
不复权日线走 sources 的轮动，但读写和小猫共用的 data/bars/<代码>.raw.csv 缓存——自选里已经取过的直接用。

命中怎么算（和通达信选股一个意思）：在时间段的最后一根 K 线上条件成立。公式是裸表达式就算它；
有几行布尔输出（比较、CROSS 这类）就得同时成立。「区间内出现过」公式里自己写 EXIST(...,N)。

前复权的取法：先东财 fqt=1 一次到位；东财不通再兜底「不复权日线 + 新浪因子表自己乘」。
股票清单缓存在 data/stocklist.json，一天一份；命中股票展示的现价、今日涨跌就是清单里带的，不多花一个请求。"""
import datetime as dt
import json
import math
import os
import threading
import time

import indicators
import periods
import quotes
import sources
from bars import Bar, is_index
from formula_lang import Bars

FETCH_GAP = 0.1          # 每取完一只歇这么久：全市场五千多只，别把源打出火气（也连累盯盘）
ROWS_SHOWN = 10          # 页面上最多列几只
PERIODS = {"day": "日线", "week": "周线", "month": "月线"}
ADJUSTS = {"qfq": "前复权", "none": "不复权"}
BAR_CHOICES = (280, 400, 700)
EM_MAX = 6000            # 东财一次最多要这么多根日线（周线 700 根要 ×5，月线 ×22）
WEEK_X, MONTH_X = 5.3, 22.5   # 合成周线、月线时一根要摊多少根日线（多留一点零头）


def daily_count(screen):
    """要合成出 bars 根周线/月线，得先有多少根日线。日线就按平时的 1800 根。"""
    if screen["period"] == "day":
        return sources.HISTORY
    per = WEEK_X if screen["period"] == "week" else MONTH_X
    return min(EM_MAX, int(screen["bars"] * per) + 30)


def stock_list(store, refresh=False):
    """当天的全 A 清单就用缓存；没有缓存、过了今天或点名要刷新，就取一份存下来。"""
    path = os.path.join(store.root, "stocklist.json")
    today = dt.date.today().isoformat()
    if not refresh and os.path.isfile(path):
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            if data.get("at") == today:
                return data["rows"]
        except (ValueError, OSError, KeyError, TypeError):
            pass
    rows = sources.fetch_stock_list()
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"at": today, "rows": rows}, f, ensure_ascii=False)
    os.replace(tmp, path)
    return rows


# ---------- 取一只的 K 线（带缓存） ----------

def _cache_path(symbol, kind):
    return os.path.join(quotes.CACHE_DIR, "%s.%s.csv" % (symbol, kind))


def _save_cache(path, bars):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        for b in bars:
            f.write("%s,%g,%g,%g,%g,%g\n" % (b.date, b.open, b.high, b.low, b.close, b.volume))
    os.replace(tmp, path)


def _load_cache(path):
    out = []
    if os.path.isfile(path):
        with open(path, encoding="utf-8") as f:
            for line in f:
                p = line.strip().split(",")
                if len(p) == 6:
                    try:
                        out.append(Bar(p[0], *(float(x) for x in p[1:])))
                    except ValueError:
                        continue
    return out


def _fresh_enough(bars, count):
    return len(bars) >= min(count, 320)      # 新股没几年历史，只要不是空壳就算够用


def _qfq(symbol, path, bars, count, fetched):
    """前复权日线：头一回取一大段，之后只补新缺的几天。除权以后整条前复权序列会跟着变——
    补的时候对一遍重叠那几天的收盘价，对不上（说明除过权了）就把整条重取，别把两套口径拼在一起。"""
    now = dt.datetime.now()
    if bars and bars[-1].date >= quotes._expected_last(now):
        return bars                                   # 已经到最新一根了
    try:
        if not bars:
            bars = sources.fetch_qfq_daily(symbol, count)
        else:
            fresh = sources.fetch_qfq_daily(symbol, quotes._refill_count(bars, now))
            mine = {b.date: b.close for b in bars}
            drift = any(abs(mine[b.date] - b.close) > 1e-6 for b in fresh if b.date in mine)
            bars = sources.fetch_qfq_daily(symbol, count) if drift else quotes.merge_bars(bars, fresh)
    except Exception:  # noqa: BLE001 - 东财不通：不复权日线 + 因子表自己乘
        raw = _raw(symbol, min(count, sources.HISTORY), fetched)
        bars = quotes._adjust(raw, quotes._factors(symbol, now) or {}, "qfq")
    _save_cache(path, bars)
    fetched[0] += 1
    time.sleep(FETCH_GAP)
    return bars


def _daily(symbol, screen, fetched):
    """这只按选股的定义要的那份日线（还没合成周期）。qfq 和不复权各走各的缓存。"""
    count = daily_count(screen)
    if screen["adjust"] == "qfq" and not is_index(symbol):
        return _qfq(symbol, _cache_path(symbol, "qfq"), _load_cache(_cache_path(symbol, "qfq")), count, fetched)
    return _raw(symbol, min(count, sources.HISTORY) if screen["adjust"] == "none" else count, fetched)


def _raw(symbol, count, fetched):
    """不复权日线：和小猫共用的 raw.csv 缓存，没有才去取（走轮动）。"""
    path = _cache_path(symbol, "raw")
    bars = _load_cache(path)
    if _fresh_enough(bars, count):
        return bars
    bars = sources.fetch_kline(symbol, count)
    _save_cache(path, bars)
    fetched[0] += 1
    time.sleep(FETCH_GAP)
    return bars


def series(symbol, screen, index_daily, fetched):
    """按定义把一只的 K 线备好：合成周期、卡时间段、留最后 N 根。返回 (日线列表, 大盘对齐用的那份)。"""
    daily = _daily(symbol, screen, fetched)
    rows = quotes.period_series(daily, screen["period"]) if screen["period"] != "day" else list(daily)
    start, end = screen.get("start") or "", screen.get("end") or ""
    if start:
        rows = [b for b in rows if b.date >= start]
    if end:
        rows = [b for b in rows if b.date <= end]
    rows = rows[-int(screen["bars"]):]
    if not rows:
        raise ValueError("这段时间里没有 K 线")
    lo = start or ""
    index_rows = [b for b in index_daily if lo <= b.date <= rows[-1].date]
    return rows, index_rows


def hit_of(result):
    """命中判定：裸表达式看最后一个数；有布尔输出线的，都得同时成立。都没有就报公式写得不合适。"""
    if result.value is not None:
        last = result.value[-1] if len(result.value) else float("nan")
        return bool(math.isfinite(last) and last != 0)
    sigs = list(result.signals.items())
    if not sigs:
        raise ValueError(NO_COND)
    return all(bool(arr[-1]) if len(arr) else False for _, arr in sigs)


NO_COND = ("公式里没有能当选股条件的东西：要么整个公式写成一个条件表达式（比如 CROSS(C,LOWER)>0），"
           "要么至少有一行是布尔输出（比较、CROSS、EXIST 这类）。")


def check_definition(name, source, library):
    """存选股、开跑之前查一遍：公式能不能用（check_source），以及里面有没有能当选股条件的东西
    （拿 check_source 那几根假 K 线跑一遍看有没有布尔输出或裸表达式——现在就拦下，别等全市场跑到一半才发现）。"""
    import numpy as np

    indicators.check_source(name, source, library)
    program = indicators.compile_source(name, source)
    ones = np.ones(indicators.SMOKE_BARS)
    bars = Bars(["2000-01-%02d" % (i + 1) for i in range(indicators.SMOKE_BARS)], ones, ones, ones, ones, ones)
    with np.errstate(all="ignore"):
        try:
            result = program.run(bars, indicators.Evaluator(library, bars).resolve)
        except Exception:  # noqa: BLE001 - 假 K 线跑不动的不算（和 check_source 同一口径）
            return
    if result.value is None and not result.signals:
        raise ValueError(NO_COND)


def evaluate(symbol, screen, library, index_daily, fetched):
    """对一只跑一遍选股公式。返回 (命中没有, 结果, 用于展示的K线)。"""
    rows, index_rows = series(symbol, screen, index_daily, fetched)
    fbars = Bars.from_rows(rows, index_rows=index_rows)
    ev = indicators.Evaluator(library, fbars)
    program = indicators.compile_source(screen["name"], screen["source"])
    result = program.run(fbars, ev.resolve)
    return hit_of(result), result, rows


def _signal_lines(result, rows, count=5):
    """这条公式最近几次信号在哪几天（试算展示用，和指标页的口径一样）。"""
    lines = []
    for name, arr in result.signals.items():
        dates = [rows[i].date for i in range(len(rows)) if arr[i]][-count:]
        lines.append("%s：%s" % (name, "  ".join(periods.note_date(d, "day") for d in dates) if dates else "从没出现过"))
    return lines


def test_screen(store, name, symbol):
    """在一只上试算这个选股（任何股票都行，不用先加自选）。口径和指标页的试算一样。"""
    scr = store.screens().get(name)
    if not scr:
        raise ValueError("没有叫「%s」的选股。" % name)
    if not isinstance(symbol, str) or len(symbol) != 8 or symbol[:2] not in ("sh", "sz") or not symbol[2:].isdigit():
        raise ValueError("代码要像 sh600900 这样的。")
    fetched = [0]
    index_daily = _raw("sh000001", sources.HISTORY, fetched)
    hit, result, rows = evaluate(symbol, scr, store.library(), index_daily, fetched)
    outputs = []
    for key, values in result.outputs.items():
        v = values[-1] if len(values) else float("nan")
        outputs.append({"name": key, "value": None if v != v else round(float(v), 4)})
    return {"title": "试算选股「%s」" % name, "kind": "indicator", "symbol": symbol,
            "name": next((r["name"] for r in stock_list(store) if r["symbol"] == symbol), symbol),
            "groups": [{"scope": PERIODS[scr["period"]], "outputs": outputs, "signals": _signal_lines(result, rows)}
                       , {"scope": "", "outputs": [], "signals": ["最新这根 K 线上：" + ("命中" if hit else "不命中")]}]}


class Runner:
    """一次只跑一个选股任务。进度随时能被页面问走（status），跑完把结果记在这个选股名下。"""

    def __init__(self, store, log=None):
        self.store = store
        self.log = log or (lambda text: None)
        self._stop = threading.Event()
        self._thread = None
        self.progress = {}

    def running(self):
        return bool(self._thread and self._thread.is_alive())

    def run(self, name):
        if self.running():
            raise ValueError("正在选「%s」，等它选完或者先取消。" % self.progress.get("name", ""))
        scr = self.store.screens().get(name)
        if not scr:
            raise ValueError("没有叫「%s」的选股。" % name)
        try:
            check_definition(name, scr["source"], self.store.library())
        except Exception as e:  # noqa: BLE001 - 公式有问题就别开工了
            raise ValueError("这个选股的公式有问题：%s" % e)
        self._stop.clear()
        self.progress = {"running": True, "name": name, "done": 0, "total": 0, "hits": 0, "failed": 0}
        self._thread = threading.Thread(target=self._work, args=(scr,), daemon=True, name="screener")
        self._thread.start()
        return {}

    def cancel(self):
        self._stop.set()
        return {}

    def status(self):
        st = dict(self.progress)
        st["running"] = self.running()
        return st

    def _work(self, scr):
        name = scr["name"]
        try:
            rows_all = stock_list(self.store)
        except Exception as e:  # noqa: BLE001 - 清单都拿不到：整轮报错
            self.progress = {"running": False, "name": name, "error": "股票清单取不到：%s" % e}
            self.log("选股「%s」没跑成：%s" % (name, e))
            return
        exclude = set(scr.get("exclude") or [])
        watching = {w["symbol"] for w in self.store.watchlist()}
        cands = [r for r in rows_all
                 if not (("ST" in exclude and "ST" in r["name"].upper()) or ("自选" in exclude and r["symbol"] in watching))]
        library = self.store.library()
        index_daily = None
        hits, failed, fetched = [], 0, [0]
        try:
            index_daily = _raw("sh000001", sources.HISTORY, fetched)
        except Exception:  # noqa: BLE001 - 大盘的都取不到，公式里 INDEXC 一类用不了就 NaN
            index_daily = []
        for i, row in enumerate(cands):
            if self._stop.is_set():
                break
            self.progress = {"running": True, "name": name, "done": i, "total": len(cands),
                             "hits": len(hits), "failed": failed}
            try:
                hit, _, _ = evaluate(row["symbol"], scr, library, index_daily, fetched)
            except Exception:  # noqa: BLE001 - 单只不行（停牌太久、新股没K线、公式里某函数吃不下）：跳过
                failed += 1
                continue
            if hit:
                hits.append(row)
        hits.sort(key=lambda r: (r["pct"] is None, -(r["pct"] or 0)))
        last = {"at": dt.datetime.now().strftime("%Y-%m-%d %H:%M"), "total": len(cands), "hits": len(hits),
                "failed": failed, "cancelled": self._stop.is_set(),
                "rows": [{k: r[k] for k in ("symbol", "name", "price", "pct")} for r in hits[:ROWS_SHOWN]]}
        self.store.save_screen_last(name, last)
        self.progress = {"running": False, "name": name, "done": len(cands), "total": len(cands),
                         "hits": len(hits), "failed": failed}
        self.log("选股「%s」跑完：命中 %d 只（取数 %d 次，失败 %d 只）%s"
                 % (name, len(hits), fetched[0], failed, "，中途取消" if last["cancelled"] else ""))
