# 带「股票」页签的 KuroCat

KuroCat（https://github.com/qianyiai/KuroCat ，MIT 协议）的右键菜单是编译在它的程序里的网页，想加页签只能改源码重新编译。
这个目录里的脚本把这件事做成了三条命令：

```
python kurocat_custom/build.py            取官方源码 → 打补丁 → 编译，产物放进 kurocat_custom/dist/
python kurocat_custom/build.py install    关掉小猫，备份官方的 KuroCat.exe，换上编出来的
python kurocat_custom/build.py restore    换回官方版
```

和平时一样，要用 Anaconda 的 Python。`pet.py --install-kurocat` 也会优先装这里编出来的那一份。

## 现在这台电脑上的状态

- `%LOCALAPPDATA%\KuroCat\KuroCat.exe` 是这里编出来的：官方 v5.2.2 的源码 + 股票页签，关掉了在线升级。
- `%LOCALAPPDATA%\KuroCat\KuroCat.official-5.2.2.exe` 是官方的那一份，`restore` 用它换回去。
- 两份用的是同一个设置文件（`%APPDATA%\kuro-cat-pet\`），换来换去外观、名字牌、饰品进度都不变。
- `dist/BUILD.txt` 记着编出来的那一版的源码版本、大小和 SHA-256。

## 补丁改了什么（`patch.py`）

每一处替换都要求原文**恰好出现一次**，对不上就直接报错停下，不会把源码改坏；行尾（CRLF / LF）保持原样。

| 文件 | 改动 |
|---|---|
| `menu.html` | 页签栏从三格改成四格；加「股票」按钮和一个空面板（面板里先放一句"需要信号助手在运行"） |
| `src/menuMain.ts` | 允许切到 `stocks` 页签；第一次切过去（或者打开菜单时上次就停在它上）时，从本机 `127.0.0.1:27521/stocks.js` 取信号助手的页面脚本，取到后调用 `window.__thsStocks.mount(面板)`；停在哪个页签记在页面的 localStorage 里 |
| `src-tauri/src/updater.rs` | `check_latest_update()` 不再联网，直接返回"已是最新"。不这样的话一升级页签就没了 |
| `src-tauri/src/mcp.rs` | `/health` 多返回一个 `"stocksTab": 1`，`kurocat.has_tab()` 靠它认出这是带页签的版本 |
| `locales/*.json` | 九个语言文件各加一个 `"tab_stocks"` |
| `src/menuMain.ts`（另一处） | 监听菜单页面的 `keydown` / `keyup`，把按键报给后端（`report_menu_key`），见下一节 |
| `src-tauri/src/lib.rs` | 新命令 `report_menu_key`，登记进命令表 |
| `src-tauri/src/input_hook.rs` | 按键的来源多一种 `MenuDom`；`report_menu_key` 把报来的按键塞进键盘钩子用的那条通道 |

别的文件不动。单独看打过没有：`python kurocat_custom/patch.py E:/kurocat-build/repo --check`。

## 菜单里打字，小猫也跟着敲（2026-12-11 加的）

官方版有个毛病：它自己的菜单打开着的时候打字，小猫不跟着敲；在别的程序里打字才跟。原因在 Windows：
一个进程给自己的键盘注册了 Raw Input 以后（KuroCat 用的窗口库 tao 会注册），**这个进程自己的窗口在前台时，
Windows 不调用它排在最前面的那个低级键盘钩子**。KuroCat 全靠这个钩子知道你敲了什么键，所以在它的菜单里打字它看不见。
（别的进程之后要是也装了键盘钩子、排在它前面，它的钩子又能被调用——实测确认过是这样，原因见
https://stackoverflow.com/questions/13128692/wh-keyboard-ll-hook-doesnt-capture-input-in-own-process 。）

补丁的做法：菜单页面监听自己的 `keydown` / `keyup`，把按键报给后端；后端把它送进和键盘钩子**同一条管道**。
管道里本来就有去重：键盘钩子也收到了同一个键的话，后到的那个被挡掉，小猫不会敲两下。
输入法组字的时候 `keydown` 只是 Process，认不出是哪个键，按物理键位（`event.code`）认；还认不出的等松开（`keyup`
一定带着真正的键）再补报一下按下和松开。密码框里的按键不报。

换回官方版这个毛病就回来了。

## 「股票」页签里的内容从哪儿来

不在 KuroCat 的程序里。菜单页面第一次用到这个页签时，插一个 `<script>`，从信号助手（`webui.py`，必须开着）取
`web/stocks.js`，它在面板里画出页面，数据走 `/api/…`。所以**改页面不用重新编译 KuroCat**。

端口是 27521，写在 `patch.py` 的 `WEB_PORT` 和 `webui.py` 的 `PORT` 里，两边要一致；改了补丁就得重新编译。
没用 27421：那是 KuroCat 自己的 OBS 直播源默认的端口，两边会撞（27420 是它的本机接口）。

页面能用 KuroCat 自己的样式类（`menu-card`、`toggle-row`、`seg-btn`……），但有几个 data- 属性不能碰
（`data-tab`、`data-action`、`data-i18n`、`data-breed`……），它的菜单脚本按这些属性转发点击、覆盖文字。

## 编译需要什么

- Node（`npm`）、Rust（`cargo`），这台电脑上都已经有了。
- 微软的 C++ 编译器：用的是免安装的一份，在 `E:\tools\msvc-portable\msvc`（1.3 GB，不改系统、不要管理员权限，
  不要了直接删文件夹）。用它就是接受了微软 Visual Studio 的许可条款。路径不对的话用 `--msvc` 指出来。
- 源码、依赖、中间文件在 `E:\kurocat-build\`（几个 GB，不要了整个删掉），`--build-dir` 可改。
- 联网：第一次要下载源码和 Rust 依赖包（走系统代理）。之后可以离线编译。
- 时间：这台电脑上头一回大约 15 分钟，之后每次改补丁 3 分钟左右。

编译流程和官方发布一致（`npm run tauri -- build --no-bundle`），编出来的是单个 `KuroCat.exe`，直接放到安装目录就能用。

## 以后官方出了新版本

1. 把 `patch.py` 里的 `TAG` 改成新的版本号，顺便看看 `kurocat.py` 里 `RELEASE`、`OFFICIAL_SHA256`、`OFFICIAL_BACKUP`。
2. 先装上官方的新版本（`pet.py --install-kurocat`，装之前把 `kurocat_custom/dist/` 挪开，免得它又把旧的换了回去）。
3. 运行 `build.py`。源码改动大、补丁的原文对不上的话，脚本会报错停下，把新的原文抄进 `patch.py` 再来。
4. `build.py install`。

## 注意

- **别用官方安装包直接覆盖安装**，那样页签就没了（设置不会丢）；重新 `install` 一次就回来。
- 装着的这一份不会提示官方的新版本，想要新功能得自己按上面的步骤来。
- KuroCat 是 MIT 协议，改了自用没问题；它的版权声明还编在程序里。
- `build.py install` 会先请小猫退出（信号助手的看门狗可能把它拉回来，所以会多试几次）；实在换不了的话，
  先从托盘菜单退出信号助手再运行一次。
