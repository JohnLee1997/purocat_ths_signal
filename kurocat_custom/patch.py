"""给 KuroCat v5.2.2 的源码打补丁：右键菜单多一个「股票」页签，并且不再在线升级。

由 build.py 调用；也可以单独运行：

    python kurocat_custom/patch.py E:/kurocat-build/repo            打补丁
    python kurocat_custom/patch.py E:/kurocat-build/repo --check    只看打过没有

每一处替换都要求原文恰好出现一次，对不上就直接报错停下，不会把源码改坏。行尾（CRLF / LF）保持原样。

改了什么：
  menu.html                 页签栏改成四格，加「股票」按钮和一个空面板（面板里先放一句"需要信号助手在运行"）
  src/menuMain.ts           允许切到 stocks 页签；第一次切过去时从本机 127.0.0.1:27521 加载信号助手的页面脚本；
                            上次停在 stocks 的话，下次打开菜单还停在那儿（记在页面的 localStorage 里，
                            因为菜单关掉 10 秒后窗口会被销毁、页面重新加载）
  src-tauri/src/updater.rs  check_latest_update 不再联网，直接返回"已是最新"（不这样的话一升级页签就没了）
  src-tauri/src/mcp.rs      /health 多返回一个 stocksTab 字段，信号助手靠它认出这是带页签的版本
  locales/*.json            九个语言文件各加一个页签名；托盘图标的名字从 KuroCat 改成「KuroCat股票版」
                            （信号助手自己不再放托盘图标，控制栏里只留这一个）

  另外修 KuroCat 自己的一个毛病（2026-12-11）：菜单打开的时候打字，小猫不跟着敲。
  原因在 Windows：一个进程给自己的键盘注册了 Raw Input 以后（KuroCat 的窗口库 tao 就这么干），
  这个进程自己的窗口在前台时，Windows 不调用它排在最前面的那个低级键盘钩子。所以菜单页面把自己
  在 DOM 里看到的按键报给后端，后端送进和键盘钩子同一条管道（会去重，钩子也收到了的话不会敲两下）：
  src/menuMain.ts           监听 keydown / keyup，调用 report_menu_key
  src-tauri/src/lib.rs      新命令 report_menu_key，登记进命令表
  src-tauri/src/input_hook.rs  KeySource 多一个 MenuDom；report_menu_key 把按键塞进键盘钩子用的那条通道；
                            去重的窗口在“有一方是 MenuDom”时从 40 毫秒放宽到 2 秒
"""
import re
import sys
from pathlib import Path

TAG = "v5.2.2"
WEB_PORT = 27521              # 信号助手的网页服务端口，要和 webui.py 的 PORT 一致。
                               # 别用 27420 / 27421：那是 KuroCat 自己的（本机接口、OBS 直播源的默认端口）

TAB_LABELS = {
    "zh-CN": "股票", "zh-TW": "股票", "en-US": "Stocks", "ja-JP": "株式", "ko-KR": "주식",
    "de-DE": "Aktien", "es-ES": "Acciones", "pt-BR": "Ações", "ru-RU": "Акции",
}

SYS_TAB_TAIL = """          <span data-i18n="menu.tab_sys">系统</span>
        </button>"""

STOCKS_BUTTON = SYS_TAB_TAIL + """
        <button class="menu-tab-btn" data-tab="stocks" type="button" role="tab" aria-selected="false">
          <svg width="11.5" height="11.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.15" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <path d="M4 19V5"></path>
            <path d="M4 19h16"></path>
            <path d="M7 15l4-5 3 3 5-7"></path>
          </svg>
          <span data-i18n="menu.tab_stocks">股票</span>
        </button>"""

STOCKS_PANEL_OLD = """        </div>
      </div>

      <!-- Fixed Bottom Footer -->"""        # 依次是：system 面板的结束、tab-body 的结束

STOCKS_PANEL_NEW = """        </div>
        <div class="tab-panel hidden" data-tab-panel="stocks" id="stocks-panel">
          <div class="wardrobe-status-msg" id="stocks-fallback">「股票」页签由信号助手提供，需要它先运行起来（启动 pet.py），然后重新打开这个菜单。</div>
        </div>
      </div>

      <!-- Fixed Bottom Footer -->"""      # 新面板放在 tab-body 里面（和另外三个面板并列），别把底栏挤到外面去


def div_balance(text):
    """<div 和 </div> 的个数差。补丁只加一个面板，加之前和加之后应该一样。"""
    return len(re.findall(r"<div\b", text)) - text.count("</div>")

ENSURE_PANEL = """// ---- 信号助手定制：第四个页签「股票」 ----
// 面板里的内容由本机运行的信号助手提供（http://127.0.0.1:%d/stocks.js），第一次切到这个页签时才加载。
// 页面脚本由信号助手那边随时更新，不用重新编译 KuroCat。
const STOCKS_SCRIPT_URL = 'http://127.0.0.1:%d/stocks.js';
// 上次是不是停在「股票」页签。菜单关掉 10 秒后窗口会被销毁、页面变量留不住，所以记在页面的本地存储里。
const THS_LAST_TAB = 'ths-last-tab';
function lastTabWasStocks(): boolean {
  try {
    return localStorage.getItem(THS_LAST_TAB) === 'stocks';
  } catch (err) {
    return false;
  }
}
function ensureStocksPanel(): void {
  if (document.querySelector('script[data-ths-stocks]')) return;
  const script = document.createElement('script');
  script.src = STOCKS_SCRIPT_URL;
  script.dataset.thsStocks = '1';
  script.addEventListener('load', () => {
    const panel = document.querySelector<HTMLElement>('[data-tab-panel="stocks"]');
    const page = (window as unknown as { __thsStocks?: { mount(el: HTMLElement): void } }).__thsStocks;
    if (panel && page) page.mount(panel);
  });
  script.addEventListener('error', () => script.remove()); // 信号助手没在运行：下次切过来再试
  document.head.appendChild(script);
}

""" % (WEB_PORT, WEB_PORT)

# switchTab 的开头（函数没关：后面接的原函数体的剩余部分和原来的右花括号）。
SWITCH_NEW_HEAD = """function switchTab(nextTab: MenuTabId): void {
  activeTab = nextTab;
  try {
    localStorage.setItem(THS_LAST_TAB, nextTab === 'stocks' ? 'stocks' : '');
  } catch (err) {
    void err; // 存不了就算了
  }
"""

# 模块顶层，夹在 ENSURE_PANEL 和 switchTab 之间——只能放这儿：放进 switchTab 里的话，每切一次页签就重新注册一遍监听器。
# 见文件开头的说明：菜单窗口在前台时，Windows 不调用本进程的键盘钩子。
# 输入法组字的时候 keydown 只是 Process（keyCode 229），认 keyCode 不行，改按物理键位（event.code）认；
# 认不出的等松开再补报一下（keyup 一定带着真正的键）。按住没松的记 15 秒，过了就算丢了。
MENU_ECHO = """
// ---- 信号助手定制：在菜单里打字，小猫也跟着敲 ----
// 菜单窗口在前台时，Windows 不调用本进程的键盘钩子（窗口库 tao 给键盘注册了 Raw Input，排在最前面的
// 低级键盘钩子就被跳过），小猫就不知道你在菜单里打字。这里把页面里看到的按键报给后端（report_menu_key），
// 后端把它送进和键盘钩子同一条管道：钩子要是也收到了，去重会挡掉后边的那个，不会敲两下。
// 输入法组字时的 keydown 只是 Process，认 keyCode 不行，按物理键位（event.code）认；认不出的等松开再补
// （keyup 一定带着真正的键）。密码框里的按键不报。
const MENU_ECHO_NAMED: Record<string, number> = {
  Space: 0x20, Enter: 0x0d, NumpadEnter: 0x0d, Backspace: 0x08, Tab: 0x09, Escape: 0x1b,
  Delete: 0x2e, Insert: 0x2d, Home: 0x24, End: 0x23, PageUp: 0x21, PageDown: 0x22,
  ArrowUp: 0x26, ArrowDown: 0x28, ArrowLeft: 0x25, ArrowRight: 0x27, CapsLock: 0x14,
  ShiftLeft: 0xa0, ShiftRight: 0xa1, ControlLeft: 0xa2, ControlRight: 0xa3,
  AltLeft: 0xa4, AltRight: 0xa5, OSLeft: 0x5b, OSRight: 0x5c, ContextMenu: 0x5d,
  Minus: 0xbd, Equal: 0xbb, BracketLeft: 0xdb, BracketRight: 0xdd, Backslash: 0xdc, IntlBackslash: 0xe2,
  Semicolon: 0xba, Quote: 0xde, Backquote: 0xc0, Comma: 0xbc, Period: 0xbe, Slash: 0xbf,
  NumpadAdd: 0x6b, NumpadSubtract: 0x6d, NumpadMultiply: 0x6a, NumpadDivide: 0x6f, NumpadDecimal: 0x6e,
};
const MENU_ECHO_PRESSED = new Map<number, number>();
function menuEchoCodeVk(code: string): number {
  let match = /^Key([A-Z])$/.exec(code);
  if (match) return 0x41 + (match[1].charCodeAt(0) - 65);
  match = /^Digit([0-9])$/.exec(code);
  if (match) return 0x30 + Number(match[1]);
  match = /^Numpad([0-9])$/.exec(code);
  if (match) return 0x60 + Number(match[1]);
  match = /^F([1-9]|1[0-2])$/.exec(code);
  if (match) return 0x70 + Number(match[1]);
  return MENU_ECHO_NAMED[code] ?? 0;
}
function menuEchoVk(event: KeyboardEvent, composing: boolean): number {
  const target = event.target;
  if (target instanceof HTMLElement && (target as HTMLInputElement).type === 'password') return 0;
  const vk = event.keyCode;
  if (composing && (vk === 0xe5 || vk === 0xe7)) return menuEchoCodeVk(event.code);
  if (!vk || vk === 0xe5 || vk === 0xe7 || vk > 0xfe) return 0;
  return vk;
}
function reportMenuKey(vk: number, action: 'down' | 'up' | 'tap'): void {
  void invoke('report_menu_key', { vk, action }).catch(() => {});
}
window.addEventListener(
  'keydown',
  (event) => {
    const vk = menuEchoVk(event, true);
    if (!vk) return;
    const now = performance.now();
    MENU_ECHO_PRESSED.forEach((at, key) => {
      if (now - at >= 15000) MENU_ECHO_PRESSED.delete(key);
    });
    MENU_ECHO_PRESSED.set(vk, now);
    reportMenuKey(vk, 'down');
  },
  true,
);
window.addEventListener(
  'keyup',
  (event) => {
    const vk = menuEchoVk(event, false);
    if (!vk) return;
    const since = MENU_ECHO_PRESSED.get(vk);
    MENU_ECHO_PRESSED.delete(vk);
    if (since !== undefined && performance.now() - since < 15000) {
      reportMenuKey(vk, 'up');
    } else {
      reportMenuKey(vk, 'tap');
    }
  },
  true,
);

"""

SWITCH_HEAD = """function switchTab(nextTab: MenuTabId): void {
  activeTab = nextTab;
"""

INIT_OLD = "    activeTab = fishingState.active ? 'interact' : 'appearance';"

INIT_NEW = """    // 信号助手定制：上次停在「股票」页签的话，这次打开（哪怕页面重新加载过）还停在那儿
    activeTab = fishingState.active ? 'interact' : lastTabWasStocks() ? 'stocks' : 'appearance';"""

INIT_SWITCH_OLD = """  switchTab(activeTab);
  resolveInitReady();"""

INIT_SWITCH_NEW = """  switchTab(activeTab);
  if (activeTab === 'stocks') ensureStocksPanel();
  resolveInitReady();"""

CLICK_OLD = """      if (next === 'appearance' || next === 'interact' || next === 'system') {
        switchTab(next);
      }
      return;"""

CLICK_NEW = """      if (next === 'appearance' || next === 'interact' || next === 'system' || next === 'stocks') {
        switchTab(next);
        if (next === 'stocks') ensureStocksPanel();
      }
      return;"""

REOPEN_OLD = "      switchTab(fishingState.active ? 'interact' : 'appearance');"

REOPEN_NEW = """      // 信号助手定制：上次停在「股票」页签的话，这次打开还停在那儿
      const reopenTab = fishingState.active ? 'interact' : activeTab === 'stocks' ? 'stocks' : 'appearance';
      switchTab(reopenTab);
      if (reopenTab === 'stocks') ensureStocksPanel();"""

UPDATER_OLD = """pub fn check_latest_update() -> Result<UpdateInfo, String> {
    let raw_json = fetch_latest_release_json()?;
    let rel: GhRelease = serde_json::from_str(&raw_json)
        .map_err(|e| format!("解析最新版本信息失败: {}", e))?;

    let install_kind = detect_install_kind();
    let info = build_update_info_from_release(&rel, CURRENT_VERSION, install_kind);
    store_cached_update_info(&info);
    Ok(info)
}"""

UPDATER_NEW = """pub fn check_latest_update() -> Result<UpdateInfo, String> {
    // 信号助手定制版：带「股票」页签，不联网检查、也不在线升级（官方安装包一装上页签就没了）。
    // 想跟进官方的新版本，用信号助手项目里的 kurocat_custom/build.py 重新编译。
    Ok(UpdateInfo {
        current_version: CURRENT_VERSION.to_string(),
        latest_version: CURRENT_VERSION.to_string(),
        has_update: false,
        release_url: String::new(),
        changelog_url: String::new(),
        asset_name: None,
        download_url: None,
        asset_sha256: None,
        asset_size: None,
        install_kind: detect_install_kind().to_string(),
        notes_summary: String::new(),
        release_notes: Vec::new(),
    })
}"""

HEALTH_RE = re.compile(r'(\n(\s*)"agentEventEndpoint":\s*"/agent/event")(\s*\}\))')

# ---- 在菜单里打字，小猫也跟着敲（见文件开头的说明）----
KEY_SOURCE_OLD = """enum KeySource {
    Primary = 0, // Windows WH_KEYBOARD_LL or macOS CGEventTap
    Hid = 1,     // macOS IOHIDManager (Karabiner VirtualHIDKeyboard / external BT keyboards)
    AppKit = 2,  // macOS NSEvent global monitor (Accessibility-backed passive fallback, #63)
}"""

KEY_SOURCE_NEW = """enum KeySource {
    Primary = 0, // Windows WH_KEYBOARD_LL or macOS CGEventTap
    Hid = 1,     // macOS IOHIDManager (Karabiner VirtualHIDKeyboard / external BT keyboards)
    AppKit = 2,  // macOS NSEvent global monitor (Accessibility-backed passive fallback, #63)
    MenuDom = 3, // 信号助手定制：菜单页面从 DOM 里报来的按键（见 report_menu_key）
}"""

PRIVACY_SET_OLD = """pub fn set_password_privacy_active(active: bool) {
    PASSWORD_PRIVACY_ACTIVE.store(active, Ordering::SeqCst);
}"""

PRIVACY_SET_NEW = PRIVACY_SET_OLD + """

/// 信号助手定制：菜单页面报来的按键（菜单窗口在前台时 Windows 不调用本进程的低级键盘钩子，见 lib.rs 的
/// `report_menu_key`）。送进和键盘钩子同一条管道：钩子也收到了的话，去重会挡掉后到的那个，小猫不会敲两下。
/// action：down 按下，up 松开，tap 按下再松开（输入法组字时 keydown 认不出是哪个键，只能等松开补报）。
pub fn report_menu_key(vk: u32, action: &str) {
    if vk == 0 || vk > 0xFE {
        return;
    }
    let Some(tx) = HOOK_TX.get() else {
        return;
    };
    let send = |down: bool| {
        let _ = tx.try_send(if down {
            RawHookMsg::KeyDown { vk, scan: 0, source: KeySource::MenuDom }
        } else {
            RawHookMsg::KeyUp { vk, scan: 0, source: KeySource::MenuDom }
        });
    };
    match action {
        "down" => send(true),
        "up" => send(false),
        "tap" => {
            send(true);
            send(false);
        }
        _ => {}
    }
}"""

MENU_OPEN_CMD_OLD = """#[tauri::command]
fn set_menu_open(state: State<'_, AppState>, open: bool) {
    state.menu_open.store(open, Ordering::Relaxed);
}"""

MENU_OPEN_CMD_NEW = MENU_OPEN_CMD_OLD + """

// 信号助手定制：菜单窗口在前台时，Windows 不调用本进程的键盘钩子（窗口库给键盘注册了 Raw Input），
// 菜单页面把自己在 DOM 里看到的按键报过来，见 input_hook::report_menu_key。
#[tauri::command]
fn report_menu_key(vk: u32, action: String) {
    crate::input_hook::report_menu_key(vk, &action);
}"""

HANDLER_OLD = "            set_menu_open,\n"
HANDLER_NEW = "            set_menu_open,\n            report_menu_key,\n"

# 去重：两个来源报了同一个键、间隔很短的话，后到的丢掉。原来只有 macOS 的多通道用，窗口 40 毫秒。
# 菜单页面报来的键有时要等松开才认得出（见上），可能比键盘钩子晚几十毫秒，所以和它有关时放宽到 2 秒。
DEDUP_OLD = """        if let Some((prev_at, prev_src)) = self.last_down[idx] {
            if prev_src != source && now.duration_since(prev_at) < Duration::from_millis(40) {
                return None;
            }
        }"""

DEDUP_NEW = """        if let Some((prev_at, prev_src)) = self.last_down[idx] {
            // 信号助手定制：菜单页面报来的按键（MenuDom）可能要等松开才认得出是哪个键，比键盘钩子晚一步到；
            // 和它有关的放宽到 2 秒，别的来源之间还是 40 毫秒。
            let window = if prev_src == KeySource::MenuDom || source == KeySource::MenuDom {
                Duration::from_millis(2000)
            } else {
                Duration::from_millis(40)
            };
            if prev_src != source && now.duration_since(prev_at) < window {
                return None;
            }
        }"""


def _rewrite(path, edits):
    """按 UTF-8 读进来、把行尾统一成 LF 再替换，写回时恢复成原来的行尾。"""
    raw = path.read_bytes()
    crlf = b"\r\n" in raw
    text = raw.decode("utf-8").replace("\r\n", "\n")
    for old, new in edits:
        count = text.count(old)
        if count != 1:
            raise SystemExit("%s：要替换的原文出现了 %d 次（应当正好 1 次）。KuroCat 的源码可能变了，补丁要跟着改。\n---\n%s" % (
                path.name, count, old[:120]))
        text = text.replace(old, new)
    path.write_bytes((text.replace("\n", "\r\n") if crlf else text).encode("utf-8"))


def patched(repo):
    """打过补丁了吗：每一处新加的标记都在才算，半截的不算。"""
    return ("| 'stocks'" in (repo / "src" / "menuMain.ts").read_text(encoding="utf-8")
            and "fn report_menu_key" in (repo / "src-tauri" / "src" / "lib.rs").read_text(encoding="utf-8"))


def apply(repo):
    """给 repo（KuroCat 源码目录）打补丁。原样调用之前要先 git checkout -- . 恢复成官方原样。"""
    repo = Path(repo)
    page = repo / "menu.html"
    before = div_balance(page.read_text(encoding="utf-8"))
    _rewrite(page, [
        ('<div class="menu-tabs menu-tabs-3" role="tablist" aria-label="Settings">',
         '<div class="menu-tabs menu-tabs-4" role="tablist" aria-label="Settings">'),
        (SYS_TAB_TAIL, STOCKS_BUTTON),
        (STOCKS_PANEL_OLD, STOCKS_PANEL_NEW),
    ])
    after = div_balance(page.read_text(encoding="utf-8"))
    if before != after:       # 多一个少一个 </div>，菜单的底栏（退出按钮）就会跑到布局外面去
        raise SystemExit("menu.html：打完补丁 <div> 和 </div> 不配对了（原来差 %d，现在差 %d）" % (before, after))
    _rewrite(repo / "src" / "menuMain.ts", [
        ("type MenuTabId = 'appearance' | 'interact' | 'system';",
         "type MenuTabId = 'appearance' | 'interact' | 'system' | 'stocks';"),
        (SWITCH_HEAD, ENSURE_PANEL + MENU_ECHO + SWITCH_NEW_HEAD),
        (INIT_OLD, INIT_NEW),
        (INIT_SWITCH_OLD, INIT_SWITCH_NEW),
        (CLICK_OLD, CLICK_NEW),
        (REOPEN_OLD, REOPEN_NEW),
    ])
    _rewrite(repo / "src-tauri" / "src" / "updater.rs", [(UPDATER_OLD, UPDATER_NEW)])
    _rewrite(repo / "src-tauri" / "src" / "input_hook.rs", [
        (KEY_SOURCE_OLD, KEY_SOURCE_NEW),
        (PRIVACY_SET_OLD, PRIVACY_SET_NEW),
        (DEDUP_OLD, DEDUP_NEW),
    ])
    _rewrite(repo / "src-tauri" / "src" / "lib.rs", [
        (MENU_OPEN_CMD_OLD, MENU_OPEN_CMD_NEW),
        (HANDLER_OLD, HANDLER_NEW),
    ])

    mcp = repo / "src-tauri" / "src" / "mcp.rs"
    raw = mcp.read_bytes()
    crlf = b"\r\n" in raw
    text, n = HEALTH_RE.subn(r'\1,\n\2"stocksTab": 1\3', raw.decode("utf-8").replace("\r\n", "\n"))
    if n != 1:
        raise SystemExit("mcp.rs：没找到 /health 的返回内容（出现了 %d 次）" % n)
    mcp.write_bytes((text.replace("\n", "\r\n") if crlf else text).encode("utf-8"))

    locales = sorted((repo / "locales").glob("*.json"))
    if len(locales) != len(TAB_LABELS):
        raise SystemExit("locales 里有 %d 个语言文件，补丁认识的是 %d 个" % len(locales))
    for path in locales:
        label = TAB_LABELS.get(path.stem)
        if label is None:
            raise SystemExit("不认识的语言文件：%s" % path.name)
        raw = path.read_bytes()
        crlf = b"\r\n" in raw
        text, n = re.subn(r'(\n(\s*)"tab_sys": "[^"\n]*",)',
                          lambda m: m.group(1) + '\n' + m.group(2) + '"tab_stocks": "%s",' % label,
                          raw.decode("utf-8").replace("\r\n", "\n"))
        if n != 1:
            raise SystemExit("%s：没找到 tab_sys（出现了 %d 次）" % (path.name, n))
        # 托盘图标的名字：官方叫 KuroCat，这儿叫「KuroCat股票版」（信号助手自己不再放托盘图标，两个图标合成这一个）
        text, n = re.subn(r'"tooltip": "KuroCat"', '"tooltip": "KuroCat股票版"', text)
        if n != 1:
            raise SystemExit("%s：没找到托盘的 tooltip（出现了 %d 次）" % (path.name, n))
        path.write_bytes((text.replace("\n", "\r\n") if crlf else text).encode("utf-8"))
    print("补丁已打上：%s" % repo)


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if len(args) != 1:
        raise SystemExit(__doc__)
    if "--check" in sys.argv:
        print("打过补丁" if patched(args[0]) else "没打过补丁")
    else:
        apply(args[0])
