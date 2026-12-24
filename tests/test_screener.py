# -*- coding: utf-8 -*-
"""选股引擎：清单缓存、剔除、命中判定、周期合成与时间段、前复权的兜底、后台跑一轮、页面接口。
K 线一次取全 + 每天只补增量 + 导出/导入补齐也在这儿。取数全部换成编的，不联网，不碰 data/。"""
import base64
import datetime as dt
import json
import os
import shutil
import tempfile
import time
import unittest
import urllib.request
from unittest import mock

import quotes
import screener
import sources
from bars import Bar
from formula_lang import Bars
from store import Store
from test_webui import ORIGIN, OPENER, FakeMonitor

N = 500


def fake_daily(symbol, jump=False):
    """编一段日线：一路阴跌，最后一天（jump=True 的）高开大涨 6%。"""
    out = []
    for i in range(N):
        close = 20.0 - 0.01 * i
        if jump and i == N - 1:
            close = 20.0 - 0.01 * (N - 2) + 1.2
        d = (dt.date(2024, 6, 3) + dt.timedelta(days=i)).isoformat()
        out.append(Bar(d, close - 0.05, close + 0.06, close - 0.06, close, 1000.0 + i))
    return out


LIST = [
    {"symbol": "sh600001", "name": "甲公司", "price": 10.0, "pct": 5.0},
    {"symbol": "sh600002", "name": "乙ST公司", "price": 8.0, "pct": 4.0},      # ST：默认剔除
    {"symbol": "sz000003", "name": "丙公司", "price": 7.0, "pct": 3.0},
    {"symbol": "sz000004", "name": "丁公司", "price": 6.0, "pct": 2.0},
    {"symbol": "sh000001", "name": "上证指数", "price": 3600.0, "pct": 0.2},   # 指数不该进清单，进来也要能算
]
KDATA = {"sh000001": fake_daily("sh000001")}
for row in LIST:
    KDATA.setdefault(row["symbol"], fake_daily(row["symbol"], jump=row["pct"] >= 3.0))

JUMP = "XG:C>REF(C,1)*1.05;"                     # 最后一天大涨 6% 的那些命中
TWO = "A:C>REF(C,1);\nB:C>REF(C,1)*1.05;"        # 两行布尔输出：都得成立（大涨的最后一天 A、B 都真）
NOCOND = "MID:MA(C,20);"                         # 没有条件行：报公式不合适


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ths_screen_")
        self.store = Store(self.tmp)
        self.store.add_symbols([("sz000004", "丁公司")])      # 在自选里：勾「剔除自选」时不要它
        self.quotes_dir = tempfile.mkdtemp(prefix="ths_bars_")
        patches = [
            mock.patch.object(quotes, "CACHE_DIR", self.quotes_dir),
            mock.patch.object(screener, "FETCH_GAP", 0),
            mock.patch.object(sources, "fetch_stock_list", lambda: [dict(r) for r in LIST]),
            mock.patch.object(sources, "fetch_kline", self.fake_kline),
            mock.patch.object(sources, "fetch_qfq_daily", self.fake_qfq),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def fake_kline(self, symbol, count=1800):
        return list(KDATA[symbol])

    def fake_qfq(self, symbol, count):
        return [b.scaled(1.0) for b in KDATA[symbol]]

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)
        shutil.rmtree(self.quotes_dir, ignore_errors=True)

    def screen(self, **kw):
        scr = {"name": "测试", "source": JUMP, "desc": "", "period": "day", "adjust": "none",
               "bars": 280, "start": "", "end": "", "exclude": []}
        scr.update(kw)
        return scr


class HitTests(Base):
    def eval_result(self, source, rows=None):
        rows = rows or fake_daily("x", jump=True)
        return screener.indicators.compile_source("t", source).run(Bars.from_rows(rows), None)

    def test_bare_expression_counts_the_last_bar(self):
        self.assertTrue(screener.hit_of(self.eval_result("C>REF(C,1)*1.05;")))
        self.assertFalse(screener.hit_of(self.eval_result("C<REF(C,1);")))

    def test_multiple_bool_lines_must_all_hold(self):
        self.assertTrue(screener.hit_of(self.eval_result(TWO)))
        self.assertFalse(screener.hit_of(self.eval_result("A:C>REF(C,1);\nB:C<REF(C,1);")))

    def test_no_condition_raises(self):
        with self.assertRaises(ValueError):
            screener.hit_of(self.eval_result(NOCOND))


class SeriesTests(Base):
    def test_daily_count(self):
        self.assertEqual(screener.daily_count(self.screen(bars=280)), 280)   # 日线：头一回只取要的那段
        self.assertEqual(screener.daily_count(self.screen(bars=400)), 400)
        self.assertGreater(screener.daily_count(self.screen(period="week", bars=700)), 700 * 5)
        self.assertEqual(screener.daily_count(self.screen(period="year", bars=700)), screener.EM_MAX)   # 年线要的比东财上限还多：封顶
        start = "2020-01-01"
        self.assertGreater(screener.daily_count(self.screen(start=start)), 1500)   # 给了开始日期：按六年多的跨度估
        self.assertEqual(screener.daily_count(self.screen(start="哪天")), 280)     # 日期不像话：当没给

    def test_window_and_bars_trim(self):
        rows = fake_daily("x")
        ctx = screener.RunCtx()
        out, _ = screener.series("sh600001", self.screen(bars=100), rows, ctx)
        self.assertEqual(len(out), 100)
        self.assertEqual(out[-1].date, rows[-1].date)
        out, _ = screener.series("sh600001", self.screen(start=rows[10].date, end=rows[50].date), rows, ctx)
        self.assertEqual([out[0].date, out[-1].date], [rows[10].date, rows[50].date])

    def test_week_aggregates_from_daily(self):
        ctx = screener.RunCtx()
        out, _ = screener.series("sh600001", self.screen(period="week", bars=280), fake_daily("x"), ctx)
        self.assertLess(len(out), len(KDATA["sh600001"]))          # 合成过必然变少
        self.assertTrue(all(dt.date.fromisoformat(b.date).weekday() == 0 for b in out))   # 周线标周一

    def test_quarter_and_year_aggregate_from_daily(self):
        days = []
        d = dt.date(2023, 12, 29)                                  # 周五：Q4 的最后一个交易日
        while len(days) < 300:
            if d.weekday() < 5:
                days.append(d)
            d += dt.timedelta(days=1)
        daily = [Bar(x.isoformat(), 10, 10.5, 9.5, 10, 100) for x in days]
        q = quotes.period_series(daily, "quarter")                # 合成完第一根（只有 2023 一个交易日的 Q4）会扔掉
        self.assertEqual([b.date for b in q][:4], ["2024-01-01", "2024-04-01", "2024-07-01", "2024-10-01"])
        y = quotes.period_series(daily, "year")
        self.assertEqual([b.date for b in y][:2], ["2024-01-01", "2025-01-01"])
        q1 = [b for b in daily if "2024-01-01" <= b.date < "2024-04-01"]   # 2024Q1 的交易日的量并成一根
        self.assertEqual((q[0].open, q[0].close, q[0].volume), (10, 10, 100 * len(q1)))

    def test_qfq_falls_back_to_factors_when_eastmoney_is_down(self):
        def broken(symbol, count):
            raise sources.SourceError("东财不通")

        table = {"2024-06-03": 1.0, "2025-06-01": 2.0}
        with mock.patch.object(sources, "fetch_qfq_daily", broken), \
                mock.patch.object(quotes, "_factors", lambda symbol, now, allow=None, force=False: table):
            rows = screener._daily("sh600001", self.screen(adjust="qfq"), screener.RunCtx())
        raw = KDATA["sh600001"]
        self.assertAlmostEqual(rows[0].close, raw[0].close / 2)     # 2025-06-01 前的乘 1/2
        self.assertAlmostEqual(rows[-1].close, raw[-1].close)      # 之后的乘 1


class RunTests(Base):
    def test_full_round_picks_hits_and_records_last(self):
        self.store.save_screen("布林", JUMP, period="day", adjust="none", exclude=["ST"])
        runner = screener.Runner(self.store)
        runner.run("布林")
        runner._thread.join(10)
        last = self.store.screens()["布林"]["last"]
        self.assertEqual(last["total"], 4)
        self.assertEqual(last["failed"], 0)
        self.assertEqual([r["symbol"] for r in last["rows"]], ["sh600001", "sz000003"])   # 大涨的两只，按涨跌排
        self.assertFalse(runner.running())

    def test_exclude_watchlist(self):
        self.store.save_screen("布林", JUMP, period="day", adjust="none", exclude=["ST", "自选"])
        runner = screener.Runner(self.store)
        runner.run("布林")
        runner._thread.join(10)
        last = self.store.screens()["布林"]["last"]
        self.assertEqual([r["symbol"] for r in last["rows"]], ["sh600001", "sz000003"])  # 剔掉的是 ST 和自选里的 sz000004（它本来也不命中）
        self.assertEqual(last["total"], 3)

    def test_only_one_run_at_a_time(self):
        def slow(symbol, count=1800):
            time.sleep(0.4)
            return list(KDATA[symbol])
        with mock.patch.object(sources, "fetch_kline", slow):
            self.store.save_screen("慢", JUMP, period="day", adjust="none", exclude=[])
            runner = screener.Runner(self.store)
            runner.run("慢")
            with self.assertRaises(ValueError):
                runner.run("慢")
            runner._thread.join(10)
        self.assertFalse(runner.running())

    def test_bad_formula_refuses_to_start(self):
        self.store.save_screen("坏", NOCOND)
        runner = screener.Runner(self.store)
        with self.assertRaises(ValueError):
            runner.run("坏")

    def test_stock_list_cached_for_the_day(self):
        calls = []

        def counting():
            calls.append(1)
            return [dict(r) for r in LIST]
        with mock.patch.object(sources, "fetch_stock_list", counting):
            screener.stock_list(self.store)
            screener.stock_list(self.store)
        self.assertEqual(len(calls), 1)
        with open(self.store.root + "/stocklist.json", encoding="utf-8") as f:
            self.assertEqual(json.load(f)["rows"][0]["symbol"], "sh600001")

    def test_test_screen_on_any_symbol(self):
        self.store.save_screen("布林", JUMP)
        out = screener.test_screen(self.store, "布林", "sh600001")
        self.assertIn("命中", "".join(g["signals"][-1] for g in out["groups"]))
        with self.assertRaises(ValueError):
            screener.test_screen(self.store, "布林", "600001")


class DataTests(Base):
    """K 线一次取全、之后只补增量；导出 / 导入补齐。"""

    def setUp(self):
        super().setUp()
        quotes._fetched.clear()
        quotes._failed.clear()
        quotes.STALE.clear()
        self.allowed = set()
        self.calls = []

        def kline(symbol, count=1800):
            self.calls.append((symbol, count))
            return fake_daily(symbol) if count > 100 else fake_daily(symbol)[-count:]
        self.kline = kline

    def test_refill_count(self):
        self.assertEqual(quotes._refill_count([], dt.datetime.now()), sources.HISTORY)
        bars = fake_daily("x")
        now = dt.datetime.fromisoformat(bars[-1].date) + dt.timedelta(days=1)
        self.assertLess(quotes._refill_count(bars, now), 60)

    def test_merge_bars(self):
        old = fake_daily("x")[:-2]
        fresh = fake_daily("x")[-3:]                    # 重叠一天 + 两天新的
        both = quotes.merge_bars(old, fresh)
        self.assertEqual(len(both), len(old) + 2)       # 按日期并起来
        keep = quotes.merge_bars(old, [Bar(fresh[0].date, 1, 1, 1, 1, 1)], replace=False)
        self.assertEqual(keep[-1].close, old[-1].close)   # 补齐模式：重叠的那天还是自己的数
        kept_old = quotes.merge_bars(old, [Bar(old[0].date, 1, 1, 1, 1, 1)], replace=False)
        self.assertEqual(kept_old[0].close, old[0].close)

    def test_history_incremental_and_permanent(self):
        with mock.patch.object(sources, "fetch_kline", self.kline), \
                mock.patch.object(quotes, "fetch_allowed", lambda s: True):
            now = dt.datetime.fromisoformat(KDATA["sh600001"][-1].date) + dt.timedelta(hours=16)
            bars = quotes._history("sh600001", now)                      # 头一回：一次取全
            self.assertEqual(self.calls[0][1], sources.HISTORY)
            self.assertEqual(len(bars), N)
            quotes._history("sh600001", now + dt.timedelta(minutes=5))   # 当天再要：不重取
            self.assertEqual(len(self.calls), 1)
            # 第二天：只补几根；缓存里原来的都还在
            extra = [Bar((dt.date.fromisoformat(bars[-1].date) + dt.timedelta(days=i + 1)).isoformat(),
                         9, 9.5, 8.5, 9, 100) for i in range(3)]
            self.kline = lambda symbol, count=1800: (self.calls.append((symbol, count)), bars + extra)[1]
            with mock.patch.object(sources, "fetch_kline", self.kline):
                nxt = quotes._history("sh600001", now + dt.timedelta(days=4))
            self.assertLess(self.calls[-1][1], 100)                      # 增量：小根数
            self.assertEqual(nxt[0].date, bars[0].date)                  # 永久：一根都没丢
            self.assertEqual(nxt[-1].date, extra[-1].date)

    def test_qfq_refill_and_drift_refetch(self):
        path = os.path.join(self.quotes_dir, "sh600001.qfq.csv")
        base = fake_daily("x")
        end = dt.date.today() - dt.timedelta(days=1)          # 让缓存停在昨天：今天只要补几根
        bars = [Bar((end - dt.timedelta(days=N - i)).isoformat(), b.open, b.high, b.low, b.close, b.volume)
                for i, b in enumerate(base)]
        screener._save_cache(path, bars)
        screener._asked()["sh600001"] = 400                   # 这段历史已经一次要过了：不算缺
        counts = []

        def qfq(symbol, count):
            counts.append(count)
            fresh = [Bar(dt.date.today().isoformat(), 9, 9.5, 8.5, 9, 100)]
            if len(counts) == 1:                     # 头一回补：没有除权，收盘价对得上
                return bars[-3:] + fresh
            return [Bar(b.date, b.open, b.high, b.low, b.close * 0.5, b.volume) for b in bars[-3:]] + fresh   # 除权了
        with mock.patch.object(sources, "fetch_qfq_daily", qfq), \
                mock.patch.object(quotes, "_expected_last", lambda n=None: "9999-01-01"), \
                mock.patch.object(screener, "FETCH_GAP", 0):
            out = screener._qfq("sh600001", path, screener._load_cache(path), 400, screener.RunCtx())
            self.assertLess(counts[0], 100)                                 # 增量小根数
            self.assertEqual(out[-1].close, 9)
            screener._save_cache(path, out)
            out2 = screener._qfq("sh600001", path, screener._load_cache(path), 400, screener.RunCtx())
            self.assertEqual(counts[-1], 400)                               # 对不上 → 整条重取
            self.assertLess(out2[-4].close, out2[-3].close * 2 + 1)        # 换成新口径的了

    def test_qfq_short_cache_refetches_full_length(self):
        """先跑过 280 根的选股、后来改成 700 根：缓存不够长，整条重取一段更长的。"""
        path = os.path.join(self.quotes_dir, "sz000003.qfq.csv")
        screener._save_cache(path, fake_daily("x")[:280])
        counts = []

        def qfq(symbol, count):
            counts.append(count)
            return [b.scaled(1.0) for b in KDATA[symbol]]
        with mock.patch.object(sources, "fetch_qfq_daily", qfq), \
                mock.patch.object(quotes, "_expected_last", lambda n=None: "9999-01-01"):
            out = screener._qfq("sz000003", path, screener._load_cache(path), 700, screener.RunCtx())
        self.assertEqual(counts, [700])
        self.assertEqual(len(out), N)

    def test_qfq_short_stock_not_refetched_again(self):
        """新股没几年历史、要 700 只回 500：记在 sizes.json 里，日期没过时不再为这事重取。"""
        path = os.path.join(self.quotes_dir, "sz000003.qfq.csv")
        counts = []
        last = KDATA["sz000003"][-1].date

        def qfq(symbol, count):
            counts.append(count)
            return [b.scaled(1.0) for b in KDATA[symbol]]
        with mock.patch.object(sources, "fetch_qfq_daily", qfq), \
                mock.patch.object(quotes, "_expected_last", lambda n=None: last):
            screener._qfq("sz000003", path, [], 700, screener.RunCtx())          # 没缓存：一次要 700
            bars = screener._load_cache(path)
            out = screener._qfq("sz000003", path, bars, 700, screener.RunCtx())  # 日期是新的、深度记过账：不动了
        self.assertEqual(counts, [700])
        self.assertIs(out, bars)

    def test_qfq_without_eastmoney_depth_falls_to_history(self):
        """东财连着不通（这一轮记死了）：要的深度按不复权兜底的 1800 根算。"""
        def broken(symbol, count):
            raise sources.SourceError("东财不通")

        calls = []

        def kline(symbol, count=1800):
            calls.append((symbol, count))
            return list(KDATA[symbol])
        ctx = screener.RunCtx()
        for _ in range(3):
            ctx.em_fail()
        self.assertTrue(ctx.em_dead)
        with mock.patch.object(sources, "fetch_qfq_daily", broken), \
                mock.patch.object(sources, "fetch_kline", kline), \
                mock.patch.object(quotes, "_factors", lambda symbol, now, allow=None, force=False: {}) as _:
            out = screener._qfq("sh600001", self.quotes_dir + "/sh600001.qfq.csv", [], 6000, ctx)
        self.assertEqual(min(c[1] for c in calls), min(1800, sources.HISTORY))   # 没去找 6000 根
        self.assertEqual(len(out), N)


class ArchiverTests(Base):
    """每天收盘后自动把存档补到最新；失败记下来、设置页可重试。"""

    def archiver(self):
        return screener.Archiver(self.store, log=lambda text: None)

    def test_fresh_cache_needs_nothing(self):
        arch = self.archiver()
        last = KDATA["sh000001"][-1].date                     # 把“最新一根”定在编的日线上
        for sym in ("sh600001", "sz000003"):
            screener._save_cache(screener._cache_path(sym, "raw"), KDATA[sym])
        screener._save_cache(screener._cache_path("sh600001", "qfq"),
                             [b.scaled(1.0) for b in KDATA["sh600001"]])
        calls = []

        def kline(symbol, count=1800):
            calls.append(symbol)
            return list(KDATA[symbol])
        with mock.patch.object(sources, "fetch_kline", kline), \
                mock.patch.object(quotes, "_expected_last", lambda n=None: last):
            arch.start()
            arch._thread.join(10)
        self.assertEqual(calls, ["sh000001"])          # 只有指数那一根探路的请求
        self.assertEqual(arch._read()["at"], last)
        self.assertEqual(arch._read()["failed"], {})

    def test_stale_cache_gets_refilled(self):
        arch = self.archiver()
        last = KDATA["sh000001"][-1].date
        screener._save_cache(screener._cache_path("sh600001", "raw"), KDATA["sh600001"][:N - 40])
        counts = []

        def kline(symbol, count=1800):
            counts.append((symbol, count))
            if symbol == "sh000001" and count >= sources.HISTORY - 1:
                return list(KDATA[symbol])
            return list(KDATA[symbol]) if count >= N else list(KDATA[symbol])[-count:]
        with mock.patch.object(sources, "fetch_kline", kline), \
                mock.patch.object(quotes, "_expected_last", lambda n=None: last):
            arch.start()
            arch._thread.join(10)
        mine = [c for s, c in counts if s == "sh600001"]
        self.assertTrue(mine and mine[0] < sources.HISTORY)   # 按缺口补一小把，不是整段重取
        bars = screener._load_cache(screener._cache_path("sh600001", "raw"))
        self.assertEqual(bars[-1].date, last)                 # 补到最新了
        self.assertEqual(bars[0].date, KDATA["sh600001"][0].date)   # 老的一根没丢
        self.assertEqual(arch._read()["at"], last)

    def test_widespread_failure_not_stamped(self):
        arch = self.archiver()
        for row in LIST[:6]:
            screener._save_cache(screener._cache_path(row["symbol"], "raw"), fake_daily("x")[:3])

        def broken(symbol, count=1800):
            raise RuntimeError("全都不通")
        with mock.patch.object(sources, "fetch_kline", broken), \
                mock.patch.object(quotes, "_expected_last", lambda n=None: KDATA["sh000001"][-1].date):
            arch.start()
            arch._thread.join(10)
        self.assertEqual(arch._read()["at"], "")       # 断网式失败（多半文件都失败）：不记档，下次再自动来

    def test_sporadic_failure_recorded_and_retry_only_those(self):
        arch = self.archiver()
        screener._save_cache(screener._cache_path("sh600001", "raw"), fake_daily("x")[:3])
        screener._save_cache(screener._cache_path("sz000003", "raw"), fake_daily("x")[:3])
        last = KDATA["sh000001"][-1].date
        calls, boom = [], {"sh600001"}

        def kline(symbol, count=1800):
            calls.append(symbol)
            if symbol in boom:                                      # 头一回不通，重试就通
                boom.discard(symbol)
                raise RuntimeError("这只就是不通")
            return list(KDATA[symbol])
        with mock.patch.object(sources, "fetch_kline", kline), \
                mock.patch.object(quotes, "_expected_last", lambda n=None: last):
            arch.start()
            arch._thread.join(10)
            st = arch._read()
            self.assertEqual(st["at"], last)                        # 零星失败：照常记档
            self.assertEqual(list(st["failed"]), ["sh600001"])      # 失败的记在册
            calls = []
            arch.retry()                                            # 「设置」页的重试：只补失败那只
            arch._thread.join(10)
            self.assertEqual(calls, ["sh600001"])                   # 指数走缓存，只动了失败的那只
            self.assertEqual(arch._read()["failed"], {})            # 这次成了：清账

    def test_maybe_daily_once_a_day_and_not_live(self):
        arch = self.archiver()
        with mock.patch.object(quotes, "market_phase", lambda now=None: "live"):
            arch.maybe_daily()
        self.assertIsNone(arch._thread)                # 盘中不动
        arch._write({"at": quotes._expected_last(dt.datetime.now()), "atTime": "", "total": 0, "failed": {}})
        with mock.patch.object(quotes, "market_phase", lambda now=None: "closed"):
            arch.maybe_daily()
        self.assertIsNone(arch._thread)                # 今天已经补过：不重复
        with mock.patch.object(quotes, "market_phase", lambda now=None: "closed"), \
                mock.patch.object(sources, "fetch_kline", self.fake_kline):
            screener._save_cache(screener._cache_path("sh600001", "raw"), fake_daily("x")[:5])
            arch._write({"at": "2000-01-01", "atTime": "", "total": 0, "failed": {}})
            arch.maybe_daily()
            self.assertIsNotNone(arch._thread)
            arch._thread.join(10)

    def test_notify_on_done_and_running_totals(self):
        """补完了让小猫说一声；跑着的时候进度里带着总数，进度条才有刻度。"""
        said = []
        arch = screener.Archiver(self.store, log=lambda text: None, notify=said.append)
        last = KDATA["sh000001"][-1].date
        screener._save_cache(screener._cache_path("sh600001", "raw"), KDATA["sh600001"][:N - 40])
        with mock.patch.object(sources, "fetch_kline", self.fake_kline), \
                mock.patch.object(quotes, "_expected_last", lambda n=None: last):
            arch.start()
            arch._thread.join(10)
        self.assertEqual(len(said), 1)
        self.assertIn("补好", said[0])
        arch.progress = {"done": 3, "total": 9}
        arch._thread = mock.Mock(**{"is_alive.return_value": True})
        self.assertEqual((arch.status()["running"], arch.status()["done"], arch.status()["total"]), (True, 3, 9))
        arch._thread = None
        self.assertEqual(arch.status()["total"], 1)          # 不跑了：总数按记档那份（这一轮就 1 只）

    def test_check_counts_then_fetches_only_stale(self):
        """补档先盘点再补缺：盘点只读文件尾巴不走网，齐的一只请求都不发；缺几只、缺几根先报出来。"""
        said = []
        arch = screener.Archiver(self.store, log=lambda text: None, notify=said.append)
        last = KDATA["sh000001"][-1].date
        screener._save_cache(screener._cache_path("sh600001", "raw"), KDATA["sh600001"])            # 齐的
        screener._save_cache(screener._cache_path("sz000003", "raw"), KDATA["sz000003"][:N - 3])    # 缺 3 根
        calls = []

        def kline(symbol, count=1800):
            calls.append(symbol)
            return list(KDATA[symbol])
        with mock.patch.object(sources, "fetch_kline", kline), \
                mock.patch.object(quotes, "_expected_last", lambda n=None: last):
            arch.start()
            arch._thread.join(10)
        self.assertEqual(calls, ["sh000001", "sz000003"])     # 一个指数探路的 + 只取缺的那只
        self.assertEqual(arch._read()["fetched"], 1)
        self.assertEqual(arch._read()["bars"], 3)
        self.assertEqual(screener._load_cache(screener._cache_path("sz000003", "raw"))[-1].date, last)
        self.assertIn("1 只", said[0])
        self.assertIn("3 根", said[0])

    def test_all_fresh_notifies_all_set(self):
        """都齐着呢：盘点完直接收工，一根都不取，小猫说一声「是齐的」。"""
        said = []
        arch = screener.Archiver(self.store, log=lambda text: None, notify=said.append)
        last = KDATA["sh000001"][-1].date
        for sym in ("sh600001", "sz000003"):
            screener._save_cache(screener._cache_path(sym, "raw"), KDATA[sym])
        calls = []

        def kline(symbol, count=1800):
            calls.append(symbol)
            return list(KDATA[symbol])
        with mock.patch.object(sources, "fetch_kline", kline), \
                mock.patch.object(quotes, "_expected_last", lambda n=None: last):
            arch.start()
            arch._thread.join(10)
        self.assertEqual(calls, ["sh000001"])                 # 只有指数那一根探路的请求
        self.assertEqual(said, ["K 线存档是齐的，一根都不缺。"])
        self.assertEqual((arch._read()["at"], arch._read()["fetched"]), (last, 0))


class ApiTests(Base):
    def setUp(self):
        super().setUp()
        import webui
        self.webui = webui
        self.monitor = FakeMonitor(self.store)
        self.logs = []
        self.ui = webui.WebUI(self.store, self.monitor, log=self.logs.append, port=0)
        self.assertTrue(self.ui.start())
        self.port = self.ui.server.server_address[1]
        self.addCleanup(self.ui.stop)

    def call(self, method, path, body=None):
        req = urllib.request.Request("http://127.0.0.1:%d%s" % (self.port, path), method=method,
                                     data=None if body is None else json.dumps(body).encode("utf-8"),
                                     headers={"Origin": ORIGIN})
        with OPENER.open(req, timeout=5) as r:
            return json.loads(r.read().decode("utf-8"))

    def get(self, path):
        data = self.call("GET", path)
        self.assertTrue(data["ok"], data)
        return data

    def ok(self, path, body=None):
        data = self.call("POST", path, body)
        self.assertTrue(data["ok"], data)
        return data

    def test_save_validate_and_state(self):
        self.ok("/api/screen/save", {"name": "布林", "source": JUMP, "period": "day", "adjust": "qfq",
                                     "bars": 400, "exclude": ["ST"]})
        self.ok("/api/screen/save", {"name": "季线版", "source": JUMP, "period": "quarter", "adjust": "none",
                                     "bars": 280})
        data = self.get("/api/state")
        scr = [d for d in data["screens"]["defs"] if d["name"] == "布林"][0]
        self.assertEqual((scr["adjust"], scr["bars"], scr["signals"]), ("qfq", 400, ["XG"]))
        for bad in [{"period": "年线"}, {"bars": 300}, {"start": "不是日期"}, {"start": "2026-06-01", "end": "2026-01-01"},
                    {"source": "用不了的:QQQ(1);"}, {"source": NOCOND}]:
            body = {"name": "坏", "source": JUMP, "period": "day", "adjust": "qfq", "bars": 400}
            body.update(bad)
            data = self.call("POST", "/api/screen/save", body)
            self.assertFalse(data["ok"], bad)
        data = self.call("POST", "/api/screen/save", {"name": "布林", "source": JUMP})
        self.assertFalse(data["ok"])                                   # 重名

    def test_run_status_and_watch(self):
        self.ok("/api/screen/save", {"name": "布林", "source": JUMP, "period": "day", "adjust": "none", "exclude": ["ST"]})
        self.ok("/api/screen/run", {"name": "布林"})
        for _ in range(100):
            st = self.get("/api/screen/status")
            if not st["running"]:
                break
            time.sleep(0.05)
        self.assertFalse(st["running"])
        self.assertEqual(st["hits"], 2)
        data = self.get("/api/state")
        last = [d for d in data["screens"]["defs"] if d["name"] == "布林"][0]["last"]
        self.assertEqual(len(last["rows"]), 2)
        added = self.ok("/api/screen/watch", {"symbols": ["sh600001"]})
        self.assertTrue(added["ok"])
        self.assertIn("sh600001", [w["symbol"] for w in self.store.watchlist()])
        self.assertTrue(any("sh600001" in batch for batch in self.monitor.fetched))     # 新来的取了一回行情
        data = self.call("POST", "/api/screen/watch", {"symbols": ["sz999999"]})
        self.assertFalse(data["ok"])

    def test_test_route_any_symbol(self):
        self.ok("/api/screen/save", {"name": "布林", "source": JUMP, "period": "day", "adjust": "none", "bars": 280})
        data = self.ok("/api/screen/test", {"name": "布林", "symbol": "sh600001"})
        self.assertEqual(data["kind"], "indicator")
        self.assertIn("布林", data["title"])

    def test_export_and_import_fill_missing(self):
        import io
        import zipfile
        screener.stock_list(self.store)                    # 当天清单也进包
        raw = os.path.join(self.quotes_dir, "sh600001.raw.csv")
        screener._save_cache(raw, fake_daily("x"))
        # 导出：zip 里能找到这份 csv，还有清单
        req = urllib.request.Request("http://127.0.0.1:%d/api/data/export" % self.port, headers={"Origin": ORIGIN})
        with OPENER.open(req, timeout=5) as r:
            self.assertIn("attachment", r.headers.get("Content-Disposition", ""))
            with zipfile.ZipFile(io.BytesIO(r.read())) as zf:
                self.assertIn("sh600001.raw.csv", zf.namelist())
                self.assertIn("stocklist.json", zf.namelist())
        state = self.get("/api/state")
        self.assertGreaterEqual(state["bars"]["files"], 1)
        # 导入补齐：给三根更早的 K 线，只补缺的，已有的一根不动
        older = "\n".join("2023-01-0%d,8,8.5,7.5,8,900" % (i + 1) for i in range(3))
        data = self.ok("/api/data/import", {"files": [{"name": "sh600001.raw.csv", "text": older}]})
        self.assertEqual(data["added"], 3)
        bars = screener._load_cache(raw)
        self.assertEqual([b.date for b in bars[:3]], ["2023-01-01", "2023-01-02", "2023-01-03"])
        self.assertEqual(len(bars), N + 3)
        clash = "\n".join("%s,1,1,1,1,1" % b.date for b in bars[:5])
        data = self.ok("/api/data/import", {"files": [{"name": "sh600001.raw.csv", "text": clash}]})
        self.assertEqual(data["added"], 0)                       # 同一天的数不动
        self.assertEqual(screener._load_cache(raw)[0].close, bars[0].close)
        # zip 往返
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("sh600002.raw.csv", "\n".join("2023-02-0%d,7,7.5,6.5,7,800" % (i + 1) for i in range(2)))
        data = self.ok("/api/data/import", {"zip": base64.b64encode(buf.getvalue()).decode()})
        self.assertEqual(data["added"], 2)
        bad = self.call("POST", "/api/data/import", {"files": [{"name": "随便.csv", "text": "x"}]})
        self.assertFalse(bad["ok"])

    def test_export_job_and_data_jobs_route(self):
        """「导出（zip）」走后台任务：进度从 /api/data/jobs 看，打完发信号让主线程弹系统保存窗。"""
        import io
        import zipfile
        screener._save_cache(os.path.join(self.quotes_dir, "sh600001.raw.csv"), fake_daily("x"))
        got = []
        from PyQt5.QtCore import Qt
        # 真实运行时主线程有 Qt 事件循环、排队送达 PetApp；测试里没有循环，直连收
        self.ui.save_file.connect(lambda name, blob: got.append((name, blob)), Qt.DirectConnection)
        data = self.ok("/api/data/export")
        self.assertIn("打包", data["note"])
        for _ in range(200):                                  # 后台打包：等它跑完
            jobs = self.get("/api/data/jobs")
            if not jobs["export"]["running"]:
                break
            time.sleep(0.05)
        self.assertFalse(jobs["export"]["running"])
        self.assertEqual(jobs["export"]["total"], 1)
        self.assertIn("archive", jobs)                        # 补档进度从同一个口给
        self.assertEqual(len(got), 1)                         # 打包完成：主线程拿去弹保存窗的那一份
        name, blob = got[0]
        self.assertEqual(name, "K线数据-%s.zip" % dt.date.today().strftime("%Y%m%d"))
        with zipfile.ZipFile(io.BytesIO(blob)) as zf:
            self.assertIn("sh600001.raw.csv", zf.namelist())
        self.ui.note_export("D:/somewhere/x.zip")             # 保存窗口关了：结果写回进度，页面看得到
        self.assertIn("D:/somewhere/x.zip", self.get("/api/data/jobs")["export"]["note"])
        self.ui.note_export(None)
        self.assertIn("取消", self.get("/api/data/jobs")["export"]["note"])

    def test_archive_state_and_retry_route(self):
        data = self.get("/api/state")
        self.assertIn("archive", data["bars"])                    # 存档状态跟着 bars 一起给设置页
        started = []

        class Stub:
            def status(self):
                return {"at": "2026-12-22", "atTime": "15:20", "total": 7,
                        "failed": {"sh600001": "没取到"}, "running": False, "done": 7}

            def start(self, only=None):
                started.append(only)
        self.ui.archive = Stub()
        out = self.ok("/api/data/archive", {})
        self.assertIn("重试 1 只", out["note"])                   # 有失败的：先只重试失败的
        self.assertEqual(started, [["sh600001"]])


if __name__ == "__main__":
    unittest.main()
