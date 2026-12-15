# KuroCat股票版 —— 同花顺指标信号，桌面小猫替你盯盘

一个跑在 Windows 上的 A 股盯盘工具：盯着你自选库里的股票、ETF、指数，按你自己搭的规则找买卖信号，
桌面宠物（开源的 [KuroCat](https://github.com/qianyiai/KuroCat) 小猫）冒气泡、做表情提醒你，可以再弹系统通知、
推送到微信 / 钉钉 / 企业微信。它还会主动说话：开盘前提醒一段、收盘后复盘一段、盘中到点播报、没有新信号就唠一句盘面
和某只自选的技术面。带一个照实盘规矩来的**模拟持仓**（限价单、到价成交、手续费、T+1），小猫盘中会报今天的盈亏。

程序托盘里只有一个图标——小猫自己的，名字就叫「KuroCat股票版」；所有设置都在它右键菜单多出来的「股票」页签里。

> **免责声明**：本项目只做技术指标的计算和提醒，不构成任何投资建议。技术分析不代表未来收益，股市有风险，入市需谨慎。
> 所有提醒和播报的末尾都带这句话，不是客套——请用自己的判断做决定。

## 功能一览

- **同花顺公式解释器**（`formula_lang/`）：把同花顺 App 里的指标代码直接粘进来就能用（`CROSS(MA(C,5),MA(C,10))` 这种写法），
  支持常见函数，公式里还能用 `HSL` 换手率、`LB` 量比、`AMOUNT` 成交额。内置 23 个指标，自己添加的不限。
- **规则即信号**：每条规则 = 若干条件（某指标的某信号最近 N 日内出现过）+ 同时满足 / 任一满足 + 一个方向
  （建议买入 / 准备入场 / 建议减仓，方向可以自己建、改名、换颜色）+ 有效天数。页面上看到的每一档，都能点开看到为什么。
- **六种做法**：做短线（日线）、做中长线（周线）、做长线（月线），以及两两结合（要同时成立）。
- **一天有节奏**：09:20 盘前提醒 → 09:25–15:05 盯盘（行情几秒一刷，信号去重、间隔可调）→ 15:10 盘后复盘；
  其余时间不取数。数据源三家免费轮着用（腾讯 / 新浪 / 东财），可以自己添加、删除。
- **模拟持仓**：初始资金 10 万（可改），买入 / 卖出两个页签照同花顺交易的样子，五档盘口点一下填限价，
  全仓 / ½ / ⅓ / ¼ 便捷按钮；一律到价才成交、挂单不撤一直有效、手续费照实盘（佣金万 2.5 最低 5 元、印花税卖出万 5、
  过户费万 0.1）、T+1；「登记已有持仓」把以前买的直接登进来（拿它盯真实持仓也行）。持仓表整行跟着这只的盈亏红涨绿跌。
- **小猫会说话**：定时播报、盘前盘后两段、盘中唠嗑（每句都有指标数值撑着，不编话）、模拟持仓的盈亏提醒
  （今天赚了多少、哪几只赚了哪几只亏了，赚了恭喜亏了宽慰）、收盘总结。表情和气泡颜色跟着方向走。
- **AI 解读（可选，默认关）**：接一个 OpenAI 兼容接口（预设智谱 / DeepSeek / 通义 / Kimi / 豆包），
  出了信号让它解读这段数据；也有持仓分析。只解释、不预测、不给建议，每天限 100 次，密钥只存本机。

详细的使用说明（每个页面、每项设置、K 线和复权怎么算的、数据源的脾气）在 [docs/使用手册.md](docs/使用手册.md)。

## 安装

### 方式一：安装包（推荐）

1. 下载 **KuroCat股票版-安装包.exe**（在仓库的 Releases 里，约 60 MB）。
2. 双击安装：默认装到当前用户目录（`%LOCALAPPDATA%\thsSignalPet`），不需要管理员权限。可选桌面快捷方式和开机自启。
3. 从开始菜单（或桌面）启动 **KuroCat股票版**。
4. 第一次启动会问一声要不要装桌宠 KuroCat：装的是本项目的补丁版（右键菜单带「股票」页签、托盘名「KuroCat股票版」），
   按当前用户安装。装好以后小猫出现在屏幕上，**在它身上右键 → 「股票」**就是全部设置。

装好以后想让它开机自启：安装时勾选，或者以后在小猫右键「股票 → 设置」里开「开机自动启动」。
卸载用开始菜单里的「卸载KuroCat股票版」。（你的数据在安装目录的 `data/` 里，卸载会一起删掉，想留着先备份。）

### 方式二：从源码运行

Windows + Python 3.9+（作者用的 Anaconda），依赖只有两个：

```
pip install -r requirements.txt     # PyQt5、numpy
python pet.py                       # 启动（桌面小猫 + 后台监控）
```

- 第一次运行会问一声要不要装 KuroCat：装的是本项目编译的带「股票」页签的补丁版（`kurocat_custom/dist/` 里有现成的；
  也可以用 `python kurocat_custom/build.py` 自己从官方源码编，见 [kurocat_custom/README.md](kurocat_custom/README.md)；
  KuroCat 本身是 MIT 协议）。
- `python pet.py --demo`：不联网的演示模式，小猫要说的话打进控制台。
- `python check_signal.py --dry-run --history 6 --live`：命令行版，只算一遍并列出每条规则最近的成立日期，
  适合先确认算出来的信号和你 App 里图上标的一致。

设置都在小猫右键菜单的「股票」页签里（行情、自选、指标、信号、提醒、设置六个子页）。
命令行和宠物版共用 `data/`，同一条信号不会重复提醒。

### 自己打安装包

```
python kurocat_custom/build.py                 # 编带「股票」页签的 KuroCat（要 Rust 和 Node，约 10 分钟）
C:\ProgramData\anaconda3\python.exe -m venv E:\tools\pyi-venv
E:\tools\pyi-venv\Scripts\python.exe -m pip install pyinstaller pyqt5 numpy
E:\tools\pyi-venv\Scripts\python.exe packaging\build_exe.py        # 打 exe、组装 packaging\release\
python packaging\build_installer.py           # 要 NSIS 3，产出 packaging\KuroCat股票版-安装包.exe
```

（从 Anaconda 直接打包会把几百 MB 的 MKL 拖进去，所以用干净的 venv，见 `packaging/build_exe.py` 里的说明。）

## 数据与隐私

- 行情、日线、五档、复权因子来自腾讯 / 新浪 / 东方财富的免费接口，在勾着的源之间轮着用，哪家不通自动换下一个；
  **数据只在用得着的时候取**（盘中几秒一次行情，盘前盘后各一轮 K 线，晚上和周末一次不取）。
- 你的一切都只存在本机 `data/` 目录（自选库、设置、提醒记录、模拟持仓、K 线缓存）；AI 密钥明文存在
  `data/settings.json`，页面只显示末四位。`data/` 已在 `.gitignore` 里，不会被提交。
- 推送渠道（Server酱 / PushPlus / 钉钉 / 企业微信）都不填的话，只用本机弹窗。

## 开发

```
python -m unittest discover tests    # 449 个测试，不联网、不碰 data/
```

测试覆盖：公式解释器、K 线与复权、周月线合成、取数闸门、三家数据源解析（含五档）、一天的安排、分档和规则、
六种做法、网页服务的每个接口、提醒设置、唠嗑与话术、表情联动、AI 解读、模拟持仓（手续费、整手、T+1、冻结、
到价成交、当日盈亏算术）等。

```
formula_lang/   同花顺公式解释器（支持的函数见 funcs.py 的 FUNCS）
indicators.py   23 个内置指标；rules.py  规则校验、拼装、方向
monitor.py      监控引擎：按时段走，拉行情、算信号、排小猫的话
quotes.py       行情层：取数闸门、复权、五档、涨跌停价；sources.py  三家源适配
portfolio.py    模拟持仓：资金、挂单、成交、手续费、T+1
narrative.py    小猫说什么；explain.py  内置指标的一句话解释；ai.py  AI 解读
webui.py + web/ KuroCat 菜单「股票」页签的本机网页服务（127.0.0.1:27521）和页面
kurocat_custom/ 给 KuroCat 源码打的补丁和编译脚本（托盘名「KuroCat股票版」也在这儿改）
packaging/      打 exe 和安装包的脚本（PyInstaller + NSIS）
```

## 许可

本项目代码以 [MIT](LICENSE) 协议发布。用到的 [KuroCat](https://github.com/qianyiai/KuroCat) 也是 MIT 协议，
补丁和重编译的说明见 [kurocat_custom/README.md](kurocat_custom/README.md)。

软件按“现状”提供，只做技术指标的计算和提醒，不构成投资建议。
