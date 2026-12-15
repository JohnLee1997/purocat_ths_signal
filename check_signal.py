"""命令行版：按自选库和「买卖信号设置」里的规则算一遍，有新信号就提醒。

平时开着桌面宠物的话用不到它；宠物没开的时候，可以拿它配合 Windows 定时任务顶着。
  python check_signal.py                看已收盘的 K 线，有新信号就提醒
  python check_signal.py --live         盘中模式：连今天这根没走完的 K 线一起看，提醒里标注"未确认"
  python check_signal.py --dry-run      只打印，不提醒也不记状态（可以搭配 --live）
  python check_signal.py --history 6    另外列出每条规则最近 6 次成立的日期，方便和同花顺对照
  python check_signal.py --test-notify  发一条测试提醒
"""
import argparse
import configparser
import datetime as dt
import os
import sys
import time

import narrative
import notify
import periods
import quotes
import rules
from formula_lang import FormulaError
from monitor import Monitor
from store import Store, first_run

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
LOG_FILE = os.path.join(BASE_DIR, "check.log")


def log(msg):
    line = "[%s] %s" % (dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), msg)
    print(line)
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def main():
    ap = argparse.ArgumentParser(description="自选库 + 指标规则的信号提醒（命令行版）")
    ap.add_argument("--live", action="store_true", help="盘中模式：把今天这根没走完的 K 线也看一遍")
    ap.add_argument("--dry-run", action="store_true", help="只打印，不提醒、不记状态")
    ap.add_argument("--history", type=int, metavar="N", default=0, help="列出每条规则最近 N 次成立的日期")
    ap.add_argument("--test-notify", action="store_true", help="发一条测试提醒")
    ap.add_argument("--config", default=os.path.join(BASE_DIR, "config.ini"), help="配置文件路径")
    args = ap.parse_args()
    if sys.stdout:                                 # 用 pythonw 后台运行时没有控制台
        sys.stdout.reconfigure(errors="replace")

    cfg = configparser.ConfigParser()
    if not cfg.read(args.config, encoding="utf-8"):
        sys.exit("找不到配置文件：%s" % args.config)
    if args.test_notify:
        ok, summary = notify.send(cfg, "信号助手：测试提醒", "能看到这条，说明这个提醒渠道是通的。")
        log("测试提醒 → %s" % summary)
        return 0 if ok else 1

    store = Store()
    first_run(store, args.config)
    problems = []
    mon = Monitor(store, cfg, dry_run=args.dry_run, log=log)
    mon.on("error", problems.append)
    mon.on("alerts", lambda alerts: [deliver(a, cfg, args.dry_run) for a in alerts])

    for attempt in range(3):                       # 收盘后那一次，今天的 K 线没出来就每分钟再看一眼
        now = dt.datetime.now()
        mon.peek_quotes()                          # 拿到报价，K 线才能拿今天的真实涨跌核对复权基准
        mon.evaluate(now, live=True if args.live else None)
        stale = (now.weekday() < 5 and quotes.CLOSE_TIME <= now.time() < dt.time(16)
                 and any(d != now.strftime("%Y-%m-%d") for d in mon.last_date.values()))
        if args.dry_run or attempt == 2 or not stale:
            break
        log("还没拿到今天收盘的 K 线，一分钟后再试")
        time.sleep(60)

    if args.history:
        show_history(mon, store, args.history)
    return 1 if problems else 0


def deliver(alert, cfg, dry_run):
    body = alert["body"] + "\n" + narrative.RISK          # 推送出去的提醒后面也带一句风险提示
    if dry_run:
        log("  [试运行] 会提醒：%s" % alert["title"])
        return
    ok, summary = notify.send(cfg, alert["title"], body)
    log("  已提醒 %s → %s" % (alert["title"], summary))


def show_history(mon, store, count):
    """每只自选：最新这根 K 线是什么样，每条规则最近几次成立在哪天。按「总信号」里选的做法算（默认日线）。"""
    now = dt.datetime.now()
    enabled = [r for r in (store.rules() or []) if r.get("enabled", True)]
    scope = periods.scope(periods.periods_of(mon.signal_mode()))
    for item in store.watchlist():
        try:
            bars = mon.context(item["symbol"], now)[0]
        except Exception as e:  # noqa: BLE001
            log("%s（%s）拿不到 K 线：%s" % (item.get("name"), item["symbol"], e))
            continue
        forming = quotes.bar_forming(bars[-1].date, now)
        log("%s（%s）｜日线 %s%s｜%s %s｜做法：%s%s" % (
            item.get("name") or item["symbol"], item["symbol"], bars[-1].date,
            "（盘中，未收盘）" if forming else "", "最新价" if forming else "收盘", bars[-1].close,
            periods.label(mon.signal_mode()), "（%s）" % scope if scope else ""))
        dirs = rules.load_directions(mon.store.settings())     # 方向的名字跟着设置走（改过名的、自己建的）
        for rule in enabled:
            try:
                lines = mon.trial_rule(rule, item["symbol"], count, now)["lines"]
            except FormulaError as e:
                log("  规则「%s」算不出来：%s" % (rule["name"], e))
                continue
            log("  规则「%s」（%s）：" % (rule["name"], rules.side_label(rules.side_of(rule, dirs), dirs)))
            for line in lines:
                log("    " + line)


if __name__ == "__main__":
    sys.exit(main())
