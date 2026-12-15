<div align="center">

<img src="docs/images/logo.png" width="150" alt="KuroCat股票版"/>

# KuroCat股票版

**同花顺指标信号 · 桌面小猫替你盯盘**

把你自己在同花顺里用的指标和买卖规则交给一只桌面小猫——<br/>
出了信号它冒气泡、做表情、弹通知，收盘后替你复盘，还会照实盘规矩帮你记一本模拟持仓。

[快速开始](#-快速开始) · [功能特性](#-功能特性) · [使用手册](docs/使用手册.md) · [报告问题](../../issues)

![License](https://img.shields.io/badge/license-MIT-green) ![Platform](https://img.shields.io/badge/platform-Windows-blue) ![Python](https://img.shields.io/badge/Python-3.9%2B-blue) ![Release](https://img.shields.io/badge/release-v1.0-orange)

</div>

> ⚠️ **本项目完全免费开源**，没有任何付费版、会员、交流群。任何收费倒卖、拉群带单的都是骗子，请注意甄别。
>
> **免责声明**：本软件只做技术指标的计算和提醒，不构成任何投资建议。技术分析不代表未来收益，股市有风险，入市需谨慎。
> 每条提醒和播报的末尾都带这句话——不是客套，请用自己的判断做决定。

---

## 🎬 长什么样

所有功能都在小猫右键菜单的 **「股票」** 页签里（KuroCat 菜单自己的卡片风格）：

| 行情：每只自选一张卡片 | 自选：模拟持仓 + 五档下单 |
|:---:|:---:|
| <img src="docs/images/readme_quotes.png" width="290" alt="行情页"/> | <img src="docs/images/readme_portfolio.png" width="290" alt="模拟持仓"/> |

| 信号：规则看得见、改得了 | 指标：同花顺公式直接粘 |
|:---:|:---:|
| <img src="docs/images/readme_rules.png" width="290" alt="信号页"/> | <img src="docs/images/readme_indicators.png" width="290" alt="指标页"/> |

（截图为演示数据。**全新安装不预置任何信号**，每条规则都由你自己建——它是替你盯盘的工具，不是荐股软件。）

## ✨ 功能特性

- 🧮 **同花顺公式直接用** —— 把同花顺 App 里的指标代码原样粘进来就能跑（`CROSS(MA(C,5),MA(C,10))` 这种写法），
  公式里还能用换手率 `HSL`、量比 `LB`、成交额 `AMOUNT`。内置 23 个指标，自己添加的不限。
- 📐 **规则即信号** —— 一条规则 = 若干条件（某指标的某信号最近 N 日内出现过）+ 同时/任一满足 + 一个方向
  （建议买入 / 准备入场 / 建议减仓，方向可自建、改名、换颜色）+ 有效天数。行情里每一档都点得开「为什么」。
- ⏱️ **短线 · 中长线 · 长线** —— 日线、周线、月线三种周期，以及两两结合（要同时成立），共六种做法。
- 🗓️ **一天有节奏** —— 09:20 盘前提醒 → 09:25–15:05 盯盘（行情几秒一刷，信号去重）→ 15:10 盘后复盘；
  其余时间一次数都不取。数据源腾讯 / 新浪 / 东财三家免费轮着用，哪家不通自动换。
- 💼 **模拟持仓** —— 初始资金 10 万（可改），买入 / 卖出照同花顺交易的样子：五档盘口点一下填限价，
  全仓、½、⅓、¼ 便捷按钮；一律到价成交、挂单不撤一直有效、手续费照实盘（佣金万 2.5 最低 5 元、印花税卖出万 5、
  过户费万 0.1）、T+1。「登记已有持仓」把以前买的直接登进来，拿它盯真实持仓也行。
- 🐱 **小猫会说话** —— 定时播报、盘前盘后两段、盘中唠嗑（每句都有指标数值撑着，不编话）、持仓盈亏提醒
  （今天赚了多少、哪几只赚了哪几只亏了，赚了恭喜亏了宽慰）。表情和气泡颜色跟着方向走。
- 🤖 **AI 解读（可选，默认关）** —— 接一个 OpenAI 兼容接口（预设智谱 / DeepSeek / 通义 / Kimi / 豆包），
  出了信号让它解读数据；也有持仓分析。只解释、不预测、不给建议，每天限 100 次，密钥只存本机。
- 🔒 **数据只在本地** —— 自选库、设置、提醒记录、模拟持仓、K 线缓存全在本机 `data/` 目录，不联网上传。

详细说明（每个页面、每项设置、K 线和复权怎么算的、数据源的脾气）见 📖 [使用手册](docs/使用手册.md)。

## 📥 快速开始

### 方式一：安装包（推荐）

| 文件 | 说明 |
|---|---|
| `KuroCat股票版-安装包.exe` | 约 60 MB，装到当前用户目录，不需要管理员权限 |

① 从 [Releases](../../releases) 下载 **KuroCat股票版-安装包.exe**，双击安装（可选桌面快捷方式和开机自启）；

② 从开始菜单启动 **KuroCat股票版**。第一次启动会问一声要不要装桌宠 KuroCat——装的是本项目的补丁版
（右键菜单多一个「股票」页签、托盘名叫「KuroCat股票版」），按当前用户安装；

③ 在小猫身上**右键 → 「股票」**：先在「自选」里加几只股票，再把你的指标和买卖规则建进「指标」「信号」两页，
打开顶上的「监控」开关，小猫就开始盯盘了；

④ 想开机自启：安装时勾选，或以后在「股票 → 设置」里开「开机自动启动」。卸载用开始菜单里的「卸载KuroCat股票版」
（你的数据在安装目录的 `data/` 里，卸载会一起删掉，想留着先备份）。

<details>
<summary><b>方式二：从源码运行</b>（Windows + Python 3.9+，依赖只有 PyQt5 和 numpy）</summary>

```bash
pip install -r requirements.txt     # PyQt5、numpy
python pet.py                       # 启动（桌面小猫 + 后台监控）
```

- 第一次运行会问一声要不要装 KuroCat：装的是本项目编译的带「股票」页签的补丁版（`kurocat_custom/dist/` 里有现成的；
  也可以用 `python kurocat_custom/build.py` 自己从官方源码编，见 [kurocat_custom/README.md](kurocat_custom/README.md)）。
- `python pet.py --demo`：不联网的演示模式，小猫要说的话打进控制台。
- `python check_signal.py --dry-run --history 6 --live`：命令行版，只算一遍并列出每条规则最近的成立日期——
  适合先确认算出来的信号和你 App 里图上标的一致。
- 命令行和宠物版共用 `data/`，同一条信号不会重复提醒。

</details>

<details>
<summary><b>自己打安装包</b>（PyInstaller + NSIS）</summary>

```bash
python kurocat_custom/build.py                 # 编带「股票」页签的 KuroCat（要 Rust 和 Node，约 10 分钟）
C:\ProgramData\anaconda3\python.exe -m venv E:\tools\pyi-venv
E:\tools\pyi-venv\Scripts\python.exe -m pip install pyinstaller pyqt5 numpy
E:\tools\pyi-venv\Scripts\python.exe packaging\build_exe.py        # 打 exe、组装 packaging\release\
python packaging\build_installer.py           # 要 NSIS 3，产出 packaging\KuroCat股票版-安装包.exe
```

（从 Anaconda 直接打包会把几百 MB 的 MKL 拖进去，所以用干净的 venv，见 `packaging/build_exe.py` 里的说明。）

</details>

## 🧩 它是怎么工作的

小猫背后是一个本地监控引擎（`monitor.py`）：到了盯盘时段每隔几秒拉一次行情，K 线在盘前盘后各取一轮
（不复权日线 × 新浪复权因子），把你在「信号」页建的每条规则在日 / 周 / 月线上各算一遍，新出的信号去重后
交给小猫——气泡、表情、系统通知、微信 / 钉钉 / 企业微信推送，渠道任选。模拟持仓的挂单也在每回行情里对一遍价，
到价就成交。所有数据都从腾讯 / 新浪 / 东方财富的公开接口取，**只在用得着的时候取**。

## 🛠️ 开发者指南

```bash
python -m unittest discover tests    # 450 个测试，不联网、不碰 data/
python -m pyflakes *.py formula_lang/*.py
node --check web/stocks.js
```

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

## 📄 开源协议与致谢

本项目代码以 [MIT](LICENSE) 协议发布。软件按“现状”提供，只做技术指标的计算和提醒，不构成投资建议。

## ☕ 请作者喝杯奶茶

purocat_ths_signal完全免费开源，如果你觉得有用可以用微信扫一扫，请作者喝杯奶茶 ☕ 谢谢支持！

<p>
  <img src="docs/images/likes.JPG" width="200" height="200" alt="微信赞赏码" />
</p>

**致谢**：

- [KuroCat](https://github.com/qianyiai/KuroCat)（MIT 协议）—— 桌面小猫本体和它的设置菜单。
  本项目给它打了一个小补丁（右键菜单加「股票」页签、托盘改名），补丁和重编译的说明见
  [kurocat_custom/README.md](kurocat_custom/README.md)，logo 也来自它的图标。
- 腾讯财经、新浪财经、东方财富 —— 免费行情、K 线和复权因子数据。

如果这个项目帮到了你，欢迎 Star ⭐ 让更多炒股的同好看到它。
