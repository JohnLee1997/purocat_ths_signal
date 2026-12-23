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
        self.assertEqual(screener.daily_count(self.screen()), sources.HISTORY)
        self.assertGreater(screener.daily_count(self.screen(period="week", bars=700)), 700 * 5)

    def test_window_and_bars_trim(self):
        rows = fake_daily("x")
        fetched = [0]
        out, _ = screener.series("sh600001", self.screen(bars=100), rows, fetched)
        self.assertEqual(len(out), 100)
        self.assertEqual(out[-1].date, rows[-1].date)
        out, _ = screener.series("sh600001", self.screen(start=rows[10].date, end=rows[50].date), rows, fetched)
        self.assertEqual([out[0].date, out[-1].date], [rows[10].date, rows[50].date])

    def test_week_aggregates_from_daily(self):
        fetched = [0]
        out, _ = screener.series("sh600001", self.screen(period="week", bars=280), fake_daily("x"), fetched)
        self.assertLess(len(out), len(KDATA["sh600001"]))          # 合成过必然变少
        self.assertTrue(all(dt.date.fromisoformat(b.date).weekday() == 0 for b in out))   # 周线标周一

    def test_qfq_falls_back_to_factors_when_eastmoney_is_down(self):
        def broken(symbol, count):
            raise sources.SourceError("东财不通")

        table = {"2024-06-03": 1.0, "2025-06-01": 2.0}
        with mock.patch.object(sources, "fetch_qfq_daily", broken), \
                mock.patch.object(quotes, "_factors", lambda symbol, now: table):
            rows = screener._daily("sh600001", self.screen(adjust="qfq"), [0])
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
            out = screener._qfq("sh600001", path, screener._load_cache(path), 1800, [0])
            self.assertLess(counts[0], 100)                                 # 增量小根数
            self.assertEqual(out[-1].close, 9)
            screener._save_cache(path, out)
            out2 = screener._qfq("sh600001", path, screener._load_cache(path), 1800, [0])
            self.assertEqual(counts[-1], 1800)                              # 对不上 → 整条重取
            self.assertLess(out2[-4].close, out2[-3].close * 2 + 1)        # 换成新口径的了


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


if __name__ == "__main__":
    unittest.main()
