# 发布到 GitHub

仓库：<https://github.com/JohnLee1997/purocat_ths_signal>。上传用 `packaging/upload_github.py`，
传什么、怎么传、哪些东西永远不离开这台电脑，都在这一页。

（所有命令都用 Anaconda 的 Python：`C:\ProgramData\anaconda3\python.exe`。直接敲 `python`
会落到微软商店的占位程序上，没有反应。）

---

## 会传上去哪些文件

`git push` 只传 **git 追踪的文件**（`git ls-files` 列出来的，现在共 71 个）。按目录分：

| 目录 / 位置 | 内容 | 个数 |
|---|---|---|
| 根目录 `*.py` | 主程序：`pet.py`（入口）、`monitor.py`（监控引擎）、`quotes.py` + `sources.py`（行情和三家数据源）、`indicators.py` + `rules.py` + `formula.py`（指标、规则、公式）、`portfolio.py`（模拟持仓）、`narrative.py` + `explain.py` + `ai.py`（小猫说什么、AI 解读）、`webui.py`、`kurocat.py`、`store.py`、`schedule.py`、`notify.py`、`bars.py`、`periods.py`、`net.py`、`paths.py`、`check_signal.py` | 21 |
| 根目录其他 | `README.md`、`LICENSE`、`requirements.txt`、`config.ini`（纯默认值，推送密钥等字段全是空的）、`.gitignore`、`setup_task.ps1`（开机定时任务的装法）、`大盘资金进场-公式.txt`（指标公式的抄录笔记） | 7 |
| `formula_lang/` | 同花顺公式解释器（词法、语法、求值、函数表） | 5 |
| `web/` | KuroCat 菜单「股票」页签用的页面（HTML 由 `webui.py` 出，`stocks.css`、`stocks.js` 在这） | 2 |
| `kurocat_custom/` | 给 KuroCat 源码打的补丁、编译脚本、`README.md`，以及 **`dist/KuroCat.exe`（约 7.5 MB，编译好的补丁版小猫）** | 5 |
| `packaging/` | 打 exe、打安装包、传 GitHub 的脚本和 NSIS 脚本、图标，以及这份说明本身 | 6 |
| `docs/` | `使用手册.md` + `images/` 里 5 张图（logo 和 README 的 4 张截图） | 6 |
| `tests/` | 19 个测试文件（450 个用例，不联网、不碰 `data/`） | 19 |

`kurocat_custom/dist/KuroCat.exe` 单独说一下：它放在仓库里是故意的——克隆的人不用装 Rust 和 Node
也能直接跑（`pet.py` 第一次运行就是从这里装小猫）。7.5 MB 对 GitHub 来说很小（单文件 100 MB 才拒收）。

## 不会传上去哪些东西

`.gitignore` 挡住的，push 碰都不碰：

- **`data/`** —— 自选库、设置（**里面有 AI 密钥**）、提醒记录、模拟持仓、K 线缓存。最重要的就是这条。
- `packaging/KuroCat股票版-安装包.exe`、`packaging/release/`、`dist/`、`build/` —— 打包产物。
  安装包**只通过 Release 附件**发布（见下），不进 git 历史（60 MB 的二进制每改一次提交一次，仓库会越来越重）。
- `__pycache__/`、`*.pyc`、`.idea/`、`.zcode/`、`check.log`、根目录 `*.spec`（PyInstaller 每次打包自动重写）。

想确认到底哪些会跟着走：`git ls-files`（会传的）和 `git status --ignored --short`（被挡住的）。

## 第一次怎么传

git 身份已经不是占位的 `thsPrj <thsprj@local>`，换成了 `JohnLee1997 <75055464+JohnLee1997@users.noreply.github.com>`
（GitHub 的 noreply 邮箱：不暴露真实邮箱，提交照样挂到账号名下）。想换成别的：

```bash
git config user.name "你想显示的名字"
git config user.email "你的邮箱"
git rebase --root --exec "git commit --amend --reset-author --no-edit"   # 历史提交的作者也一起改
```

步骤：

```bash
# 1. 干跑：只检查身份和工作区，不真传
C:\ProgramData\anaconda3\python.exe packaging\upload_github.py --check

# 2. 真传：把 origin 指到仓库、push master（第一次 GitHub 会弹浏览器让登录一次）
C:\ProgramData\anaconda3\python.exe packaging\upload_github.py
```

仓库地址已经写在脚本的 `DEFAULT_REPO` 里，不用带参数；哪天要传别的仓库，把地址当参数带上就行。

## 顺手发一个带安装包的 Release

```bash
C:\ProgramData\anaconda3\python.exe packaging\upload_github.py --tag v1.0
```

发 Release 要 GitHub 令牌（push 本身不要，浏览器登录就行）：

1. GitHub 网页 → 头像 → **Settings → Developer settings → Personal access tokens → Tokens (classic)**
   → Generate new token，勾上 **repo** 权限，生成后马上复制（**只显示这一次**）；
2. 设置环境变量再跑（`ghp_` 开头那串就是令牌）：
   - cmd：`set GITHUB_TOKEN=ghp_xxx`
   - PowerShell：`$env:GITHUB_TOKEN="ghp_xxx"`
3. 脚本会自动：建 tag → 写发布说明（全新安装不预置任何信号等，附 SHA-256 前 16 位）→
   把 `packaging/KuroCat股票版-安装包.exe` 传成附件。

没有令牌也能发：脚本会打印 `releases/new` 的网址，浏览器里选 tag、把安装包拖进去就行。
想先看看再公开：加 `--draft` 存成草稿，网页上检查完再点发布。

## 以后更新

```bash
git add -A && git commit -m "改动说明"
C:\ProgramData\anaconda3\python.exe packaging\upload_github.py          # 平时更新就这两步

# 发新版本：先打出新安装包，再带 --tag
C:\ProgramData\anaconda3\python.exe packaging\build_exe.py
python packaging\build_installer.py
C:\ProgramData\anaconda3\python.exe packaging\upload_github.py --tag v1.1
```
