# -*- coding: utf-8 -*-
"""全市场公式选股：「指标」页里的选股指标。一段同花顺/通达信公式，对全部沪深 A 股跑一遍，命中的列在页面上。

和盯盘（monitor.py）完全分开：点了「选股」才开始，自己的后台线程、自己的进度，不动 quotes 的取数闸门
（用户点这一下就是"现在要取数"）。清单和前复权日线直连东财（fetch_stock_list / fetch_qfq_daily）；
东财被拦（这台机器上时好时坏）就兜底「不复权日线 + 新浪因子表自己乘」。不复权日线走 sources 的轮动，
但读写和小猫共用的 data/bars/<代码>.raw.csv 缓存——自选里已经取过的直接用。

快：二十个线程一起取数（腾讯、新浪各吃得住这个并发，实测全市场冷扫一分钟级）；头一回只取这个选股
要用的那一段（日线 280/400/700 根，不是整段历史），之后全在缓存里，每天 Archiver 自动补几根，
再跑就是秒级。

命中怎么算（和通达信选股一个意思）：在时间段的最后一根 K 线上条件成立。公式是裸表达式就算它；
有几行布尔输出（比较、CROSS 这类）就得同时成立。「区间内出现过」公式里自己写 EXIST(...,N)。

周期：日、周、月、季、年。后四种都从日线合成——日线存档补到最新，它们自然就是最新的。"""
import bisect
import datetime as dt
import json
import math
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import indicators
import periods
import quotes
import sources
from bars import Bar, is_index
from formula_lang import Bars

FETCH_GAP = 0.0           # 单个请求之间不另歇：并发数（WORKERS）本身就是节流
WORKERS = 24              # 一起取数的线程数：实测腾讯 ~110 只/秒、新浪 ~90，24 并发稳
ARCHIVE_WORKERS = 10      # 每天补档不用那么急，慢点儿来
ROWS_SHOWN = 10           # 页面上最多列几只
PERIODS = {"day": "日线", "week": "周线", "month": "月线", "quarter": "季线", "year": "年线"}
ADJUSTS = {"qfq": "前复权", "none": "不复权"}
BAR_CHOICES = (280, 400, 700)
EM_MAX = 6000             # 东财一次最多要这么多根日线（年线 700 根要 ×245，只能拿到多少算多少）
PERIOD_X = {"week": 5.3, "month": 22.5, "quarter": 68.0, "year": 245.0}   # 一根要摊多少根日线（多留零头）


def daily_count(screen):
    """这个选股要备多少根日线。给了开始日期就按日子跨度估（日历天打七二折≈交易日）；
    没给就按根数：日线直接是要的根数（头一回只取这一段，不是整段历史），周以上按一根摊多少根日线。"""
    start, end = screen.get("start") or "", screen.get("end") or ""
    if start:
        try:
            last = dt.date.fromisoformat(end) if end else dt.date.today()
            span = (last - dt.date.fromisoformat(start)).days
        except ValueError:
            span = None
        if span is not None and span >= 0:
            return min(EM_MAX, int(span * 0.72) + 40)
    if screen["period"] == "day":
        return int(screen["bars"])
    return min(EM_MAX, int(screen["bars"] * PERIOD_X.get(screen["period"], 1.0)) + 30)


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
    tmp = "%s.%d.tmp" % (path, threading.get_ident())      # 临时文件带上线程号：同一个文件两个线程同时写也不抢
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


def _cache_last_date(path):
    """盘点用：只看缓存文件最后一行的日期（文件按日期追加，读尾巴几十个字节就行，
    一万个文件两三秒点完，一根网线都不动）。读不出来给 None，算它缺。"""
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - 80))
            tail = f.read().decode("utf-8", "replace").strip()
        line = tail.splitlines()[-1] if tail else ""
        date = line.split(",")[0].strip()
        return date if len(date) == 10 and date[4] == "-" else None
    except (OSError, IndexError):
        return None


# 「一次要过 N 根、它只给得出这么多」的记账：新股没几年历史，要 1800 只回 500，
# 记下来就不再为这事一遍遍重取。存在缓存目录的 sizes.json，一轮跑完落盘。
_asked_lock = threading.RLock()      # 可重入：_note_asked / flush_asked 拿着锁调 _asked()
_asked_state = [None, {}]


def _asked():
    with _asked_lock:
        if _asked_state[0] != quotes.CACHE_DIR:
            data = {}
            try:
                with open(os.path.join(quotes.CACHE_DIR, "sizes.json"), encoding="utf-8") as f:
                    loaded = json.load(f)
                if isinstance(loaded, dict):
                    data = {str(k): int(v) for k, v in loaded.items()}
            except (OSError, ValueError, TypeError):
                pass
            _asked_state[:] = [quotes.CACHE_DIR, data]
        return _asked_state[1]


def _note_asked(symbol, count):
    with _asked_lock:
        book = _asked()
        if book.get(symbol, 0) < count:
            book[symbol] = count


def flush_asked():
    """把 sizes.json 写盘（一轮选股 / 补档结束的时候叫一回）。"""
    with _asked_lock:
        if not _asked_state[0]:
            return
        os.makedirs(quotes.CACHE_DIR, exist_ok=True)
        tmp = os.path.join(quotes.CACHE_DIR, "sizes.json.tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(_asked_state[1], f)
        os.replace(tmp, os.path.join(quotes.CACHE_DIR, "sizes.json"))


class RunCtx:
    """一轮取数的公共账本：取了几次数、东财还信不信（连着几次不通，这一轮不再试它）、
    没有东财时按多深的历史算够（兜底的不复权日线最多 1800 根）。多个线程共用，改的时候锁着。"""

    def __init__(self):
        self.lock = threading.Lock()
        self.fetched = 0
        self.em_bad = 0
        self.em_dead = False
        self.depth = EM_MAX

    def em_fail(self):
        with self.lock:
            self.em_bad += 1
            if not self.em_dead and self.em_bad >= 3:
                self.em_dead = True
                self.depth = sources.HISTORY

    def one_fetch(self):
        with self.lock:
            self.fetched += 1


def _raw(symbol, count, ctx=None):
    """不复权日线：和小猫共用的 raw.csv 缓存。日期旧了补几根新的；要的根数比缓存深
    （先跑过 400 根的选股、后来改成 700 根）就整条重取一段更长的——一次要过了、它只给得出这么多
    （新股没几年历史）的，记在 sizes.json 里，以后不再为这事重取。"""
    path = _cache_path(symbol, "raw")
    bars = _load_cache(path)
    now = dt.datetime.now()
    want = min(count, sources.HISTORY)
    asked = _asked().get(symbol, 0)
    if bars and bars[-1].date >= quotes._expected_last(now) and (len(bars) >= want or asked >= want):
        return bars
    if not bars:
        bars = sources.fetch_kline(symbol, want)
        _note_asked(symbol, want)
    else:
        bars = quotes.merge_bars(bars, sources.fetch_kline(symbol, quotes._refill_count(bars, now)))
        if len(bars) < want and asked < want:               # 补完还是不够长：整条要一次更长的
            bars = quotes.merge_bars(bars, sources.fetch_kline(symbol, want))
            _note_asked(symbol, want)
    _save_cache(path, bars)
    if ctx:
        ctx.one_fetch()
        time.sleep(FETCH_GAP)
    return bars


def _qfq(symbol, path, bars, count, ctx):
    """前复权日线（自己的 qfq.csv 缓存）。东财 fqt=1 一次到位，首选；它不通就兜底
    「不复权日线 + 新浪因子自己乘」。除权以后整条前复权序列都会变——补的时候对一遍重叠那几天的
    收盘价，对不上（除过权了）就把整条重取，别把两套口径拼在一起。缓存比要的短
    （先跑过 400 根、后来改 700 根）也算缺，整条重取。"""
    now = dt.datetime.now()
    want = min(count, ctx.depth)          # 东财不通时兜底最多也就不复权那 1800 根
    asked = _asked().get(symbol, 0)
    fresh = bool(bars) and bars[-1].date >= quotes._expected_last(now)
    if fresh and (len(bars) >= want or asked >= want):
        return bars
    full = not bars or (len(bars) < want and asked < want)
    drift = False
    try:
        if ctx.em_dead:
            raise sources.SourceError("东财这一轮已经不通了")
        if full:
            bars = sources.fetch_qfq_daily(symbol, want)
        else:
            fresh_bars = sources.fetch_qfq_daily(symbol, quotes._refill_count(bars, now))
            mine = {b.date: b.close for b in bars}
            drift = any(abs(mine[b.date] - b.close) > 1e-6 for b in fresh_bars if b.date in mine)
            bars = sources.fetch_qfq_daily(symbol, want) if drift else quotes.merge_bars(bars, fresh_bars)
        _note_asked(symbol, want)
    except Exception:  # noqa: BLE001 - 东财不通：不复权日线 + 因子表自己乘
        ctx.em_fail()
        raw = _raw(symbol, want, None)
        if raw:
            table = quotes._factors(symbol, now, allow=True, force=drift or full)
            made = quotes._adjust(raw, table or {}, "qfq")
            if made:
                bars = made
    _save_cache(path, bars)
    ctx.one_fetch()
    time.sleep(FETCH_GAP)
    return bars


def _daily(symbol, screen, ctx):
    """这只按选股的定义要的那份日线（还没合成周期）。qfq 和不复权各走各的缓存。"""
    count = daily_count(screen)
    if screen["adjust"] == "qfq" and not is_index(symbol):
        return _qfq(symbol, _cache_path(symbol, "qfq"), _load_cache(_cache_path(symbol, "qfq")), count, ctx)
    return _raw(symbol, count, ctx)


def series(symbol, screen, index_daily, ctx):
    """按定义把一只的 K 线备好：合成周期、卡时间段、留最后 N 根。返回 (日线列表, 大盘对齐用的那份)。"""
    daily = _daily(symbol, screen, ctx)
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


def evaluate(symbol, screen, library, index_daily, ctx):
    """对一只跑一遍选股公式。返回 (命中没有, 结果, 用于展示的K线)。"""
    rows, index_rows = series(symbol, screen, index_daily, ctx)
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
    ctx = RunCtx()
    index_daily = _raw("sh000001", sources.HISTORY, ctx)
    hit, result, rows = evaluate(symbol, scr, store.library(), index_daily, ctx)
    outputs = []
    for key, values in result.outputs.items():
        v = values[-1] if len(values) else float("nan")
        outputs.append({"name": key, "value": None if v != v else round(float(v), 4)})
    return {"title": "试算选股「%s」" % name, "kind": "indicator", "symbol": symbol,
            "name": next((r["name"] for r in stock_list(store) if r["symbol"] == symbol), symbol),
            "groups": [{"scope": PERIODS[scr["period"]], "outputs": outputs, "signals": _signal_lines(result, rows)}
                       , {"scope": "", "outputs": [], "signals": ["最新这根 K 线上：" + ("命中" if hit else "不命中")]}]}


class Runner:
    """一次只跑一个选股任务。二十个线程一起取数一起算，进度随时能被页面问走（status），
    跑完把结果记在这个选股名下。"""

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
        ctx = RunCtx()
        if cands and scr["adjust"] == "qfq":
            try:                                 # 东财先探一下：不通马上记死，别让五千只挨个白等它一次
                sources.fetch_qfq_daily(cands[0]["symbol"], 5)
            except Exception:  # noqa: BLE001
                ctx.em_fail()
                ctx.em_fail()
                ctx.em_fail()
        index_daily = None
        try:
            index_daily = _raw("sh000001", sources.HISTORY, ctx)
        except Exception:  # noqa: BLE001 - 大盘的都取不到，公式里 INDEXC 一类用不了就 NaN
            index_daily = []
        index_daily = index_daily or []
        hits, box, lock = [], {"done": 0, "failed": 0}, threading.Lock()

        def job(row):
            if self._stop.is_set():
                return
            try:
                hit, _, _ = evaluate(row["symbol"], scr, library, index_daily, ctx)
            except Exception:  # noqa: BLE001 - 单只不行（停牌太久、新股没K线、公式里某函数吃不下）：跳过
                hit = None
            with lock:
                box["done"] += 1
                if hit:
                    hits.append(row)
                else:
                    box["failed"] += 0 if hit is not None else 1
                self.progress = {"running": True, "name": name, "done": box["done"], "total": len(cands),
                                 "hits": len(hits), "failed": box["failed"]}

        try:
            with ThreadPoolExecutor(WORKERS) as ex:
                list(ex.map(job, cands))
        finally:
            flush_asked()
        hits.sort(key=lambda r: (r["pct"] is None, -(r["pct"] or 0)))
        last = {"at": dt.datetime.now().strftime("%Y-%m-%d %H:%M"), "total": len(cands), "hits": len(hits),
                "failed": box["failed"], "cancelled": self._stop.is_set(),
                "rows": [{k: r[k] for k in ("symbol", "name", "price", "pct")} for r in hits[:ROWS_SHOWN]]}
        self.store.save_screen_last(name, last)
        self.progress = {"running": False, "name": name, "done": len(cands), "total": len(cands),
                         "hits": len(hits), "failed": box["failed"]}
        self.log("选股「%s」跑完：命中 %d 只（取数 %d 次，失败 %d 只）%s"
                 % (name, len(hits), ctx.fetched, box["failed"], "，中途取消" if last["cancelled"] else ""))


class Archiver:
    """每天把 data/bars 里攒的 K 线存档补到最新（收盘后自动来一回；那会儿没开机，下次启动再补）。
    周线、月线、季线、年线都从日线合成，日线补好了它们自然就是新的。哪只补不上记在
    data/bars-archive.json，「设置」页看得见，点一下就只重试那几只。"""

    def __init__(self, store, log=None, notify=None):
        self.store = store
        self.log = log or (lambda text: None)
        self.notify = notify or (lambda text: None)     # 跑完了让小猫说一声（monitor 给的）
        self.path = os.path.join(store.root, "bars-archive.json")
        self._thread = None
        self._lock = threading.Lock()
        self.progress = {}

    def _read(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                return {"at": str(data.get("at", "")), "atTime": str(data.get("atTime", "")),
                        "total": int(data.get("total", 0)), "fetched": int(data.get("fetched", 0)),
                        "bars": int(data.get("bars", 0)),
                        "failed": {str(k): str(v) for k, v in (data.get("failed") or {}).items()}}
        except (OSError, ValueError, TypeError):
            pass
        return {"at": "", "atTime": "", "total": 0, "fetched": 0, "bars": 0, "failed": {}}

    def _write(self, st):
        tmp = self.path + ".tmp"
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(st, f, ensure_ascii=False)
        os.replace(tmp, self.path)

    def status(self):
        st = self._read()
        st["running"] = bool(self._thread and self._thread.is_alive())
        st["done"] = self.progress.get("done", st["total"] if not st["running"] else 0)
        if st["running"]:
            if self.progress.get("total"):   # 跑着的时候总数跟着这一轮走（磁盘上那份是上一回的）
                st["total"] = self.progress["total"]
            for key in ("phase", "missing", "bars"):   # 盘点/补缺两段的细目
                if key in self.progress:
                    st[key] = self.progress[key]
        return st

    def maybe_daily(self, now=None):
        """一天一回：不是盘中、还欠着最新一根没补，就补。今天的存档已经齐了就什么都不做。"""
        now = now or dt.datetime.now()
        if quotes.market_phase(now) == "live":
            return
        if self._thread and self._thread.is_alive():
            return
        if self._read()["at"] == quotes._expected_last(now):
            return
        self.start()

    def start(self, only=None):
        with self._lock:
            if self._thread and self._thread.is_alive():
                raise ValueError("正在补档呢，等它跑完再看。")
            self.progress = {"done": 0}
            self._thread = threading.Thread(target=self._work, args=(only,), daemon=True, name="bars-archive")
            self._thread.start()

    def retry(self):
        """「设置」页那颗按钮：有失败的先只补失败的，没有就整份补到最新。"""
        self.start(sorted(self._read()["failed"]) or None)

    def _work(self, only):
        try:
            files = sorted(fn for fn in os.listdir(quotes.CACHE_DIR) if fn.endswith((".raw.csv", ".qfq.csv")))
        except OSError:
            files = []
        if only is not None:
            want = {"%s.raw.csv" % s for s in only} | {"%s.qfq.csv" % s for s in only}
            files = [fn for fn in files if fn in want]
        ctx = RunCtx()
        expect = quotes._expected_last(dt.datetime.now())
        if not files:
            self._write({"at": expect, "atTime": dt.datetime.now().strftime("%Y-%m-%d %H:%M"),
                         "total": 0, "fetched": 0, "bars": 0, "failed": {}})
            self.progress = {"done": 0}
            return
        try:
            index = _raw("sh000001", sources.HISTORY, ctx)
        except Exception:  # noqa: BLE001
            index = []
        if index and index[-1].date < expect:
            self.log("K 线存档：指数最新一根还是 %s，今天（%s）不用补。" % (index[-1].date, expect))
            self.progress = {"done": 0}
            return                                    # 休市：不记档，下次触发再查（也就一个指数请求）
        # 按代码分组、一组一个活：先 raw 后 qfq——qfq 走兜底时要的正是刚补好的不复权日线，
        # 同一只的两份也不会两个线程同时写一个文件
        by_sym = {}
        for fn in files:
            symbol = fn.rsplit(".", 2)[0]
            by_sym.setdefault(symbol, []).append(fn.rsplit(".", 2)[1])
        for kinds in by_sym.values():
            kinds.sort(key=lambda k: 0 if k == "raw" else 1)
        # 盘点：先看每只本地补到哪天了——只读每个文件的最后一行，一根网线都不动。指数哪根最新
        # 是刚探来的，拿它一比就知道每只缺几根；缺多少先报出来，再只给缺的排活
        latest = index[-1].date if index else None
        dates = [b.date for b in index] if latest else []
        stale, missing_bars = {}, 0
        for i, symbol in enumerate(sorted(by_sym)):
            short = False
            for kind in by_sym[symbol]:
                last = _cache_last_date(os.path.join(quotes.CACHE_DIR, "%s.%s.csv" % (symbol, kind)))
                if latest:
                    if not last or last < latest:      # 空文件/读不出来也算缺（整条要重来）
                        short = True
                        missing_bars += len(dates) - bisect.bisect_right(dates, last or "")
            if short or not latest:                    # 指数没探到：分不出谁缺，只好按只全查一遍
                stale[symbol] = by_sym[symbol]
            self.progress = {"phase": "check", "done": i + 1, "total": len(by_sym),
                             "missing": len(stale), "bars": missing_bars if latest else None}
        if latest:
            self.log("K 线存档盘点完：%d 只里 %d 只缺最新的K线（共缺 %d 根），只补这几只。"
                     % (len(by_sym), len(stale), missing_bars))
        if not stale:
            self._write({"at": expect, "atTime": dt.datetime.now().strftime("%Y-%m-%d %H:%M"),
                         "total": len(by_sym), "fetched": 0, "bars": 0, "failed": {}})
            self.progress = {"done": 0}
            self.notify("K 线存档是齐的，一根都不缺。")
            return
        failed, box, lock = {}, {"done": 0}, threading.Lock()
        self.progress = {"phase": "fetch", "done": 0, "total": len(stale),
                         "missing": len(stale), "bars": missing_bars if latest else None}

        def job(item):
            symbol, kinds = item
            try:
                for kind in kinds:
                    path = os.path.join(quotes.CACHE_DIR, "%s.%s.csv" % (symbol, kind))
                    bars = _load_cache(path)
                    if kind == "qfq":
                        _qfq(symbol, path, bars, len(bars) or sources.HISTORY, ctx)
                    else:
                        _raw(symbol, len(bars) or sources.HISTORY, ctx)
            except Exception as e:  # noqa: BLE001 - 这只补不上：记下来给「设置」页
                with lock:
                    failed[symbol] = str(e).split("（")[0][:60]
            with lock:
                box["done"] += 1
                self.progress = {"phase": "fetch", "done": box["done"], "total": len(stale),
                                 "missing": len(stale), "bars": missing_bars if latest else None}

        try:
            with ThreadPoolExecutor(ARCHIVE_WORKERS) as ex:
                list(ex.map(job, sorted(stale.items())))
        finally:
            flush_asked()
        # 大面积失败（断网）：不记档，下次触发重来；零星失败记档，留着「重试」
        if failed and len(failed) > max(3, len(stale) // 3):
            self.log("K 线存档：%d/%d 只没补上，多半是网络的事，下次再自动试。" % (len(failed), len(stale)))
            self.progress = {"done": 0}
            self.notify("K 线存档这次没补成，多半是网络的事，下次自动再试。")
            return
        bars_note = "（%d 根）" % missing_bars if latest else ""
        self._write({"at": expect, "atTime": dt.datetime.now().strftime("%Y-%m-%d %H:%M"),
                     "total": len(by_sym), "fetched": len(stale) - len(failed),
                     "bars": missing_bars if latest else 0, "failed": failed})
        self.progress = {"phase": "fetch", "done": len(stale), "total": len(stale),
                         "missing": len(stale), "bars": missing_bars if latest else None}
        self.log("K 线存档补到 %s：%d 只缺的%s补好了%s。" % (
            expect, len(stale) - len(failed), bars_note,
            "，%d 只没补上（设置页可重试）" % len(failed) if failed else ""))
        self.notify("K 线存档补好了：缺的 %d 只%s都到 %s 了%s" % (
            len(stale) - len(failed), bars_note, expect,
            "，另外 %d 只没补上，设置页能重试。" % len(failed) if failed else "。"))
