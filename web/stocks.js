/* 信号助手在 KuroCat 右键菜单里的「股票」页签。
 *
 * KuroCat 的菜单第一次切到这个页签时，从信号助手（webui.py，本机 127.0.0.1:27521）取这个文件，
 * 取到后调用 window.__thsStocks.mount(页签面板)。页面是用 KuroCat 菜单自己的样式类搭的（menu-card、toggle-row、
 * seg-btn、nametag-input、lang-select、sub-action-btn、wardrobe-status-msg…），所以和另外三个页签长得一样；
 * 数据都从 /api/… 拿。改这个文件不用重新编译 KuroCat：关掉菜单再打开就是新的。
 *
 * 注意：不要用 KuroCat 自己在处理的那些 data- 属性（data-tab、data-action、data-i18n、data-breed…），
 * 它的菜单脚本按这些属性转发点击、覆盖文字。这里自己的属性一律叫 data-v。
 */
(function () {
  'use strict';

  const BASE = new URL('.', document.currentScript.src).href.replace(/\/$/, '');
  const VIEWS = [['quotes', '行情'], ['watch', '自选'], ['indicators', '指标'], ['rules', '信号'], ['remind', '提醒'], ['settings', '设置']];
  const COMBINE = [['all', '同时满足'], ['any', '任一满足']];
  const PLACEHOLDER = "把同花顺里的指标代码粘到这里。写法就是同花顺公式：\n金叉:CROSS(MA(C,5),MA(C,10)),NODRAW;\nDRAWTEXT(金叉,LOW*0.99,'金叉');";
  const UP = 'ths-up', DOWN = 'ths-down', FLAT = 'ths-flat';
  const CLASS = { buy: 'ths-state-buy', ready: 'ths-state-ready', reduce: 'ths-state-reduce', watch: 'ths-state-watch' };
  const SORTS = [['', '自选顺序'], ['down', '涨幅从高到低'], ['up', '涨幅从低到低']];    // 行情页的排序按钮，点一下换一种
  const COLOR_NAMES = ['红', '橙', '黄', '绿', '青', '蓝', '紫', '粉', '棕', '灰'];      // 十个备选颜色的叫法（只用在提示里）
  const MINUTE_MS = 30000;                // 「多股」视图里隔多久问信号助手要一次分时线（它那边一分钟才真取一回）

  // ---------- 页面此刻的状态（重新画一遍时靠它们记住输入到哪儿了） ----------
  let panel = null, root = null, body = null, statusEl = null, monSwitch = null, noteBox = null;
  let state = null;                       // /api/state 的内容；null = 联系不上信号助手
  let timer = null, noteTimer = null, confirmTimer = null, validateTimer = null;
  let busy = false;                       // 有一件事正在办，别重复提交
  let acting = false;                     // 正在办的是 act（保存、删除、试算这类大的）：小设置不抢在它前头
  let pending = 0;                        // 排着队的小设置还有几件没存完
  let queue = Promise.resolve();          // 小设置一件接一件地存
  let lost = false;                       // 最近一次没联系上信号助手（它可能退出了）
  let view = remember('ths.view') || 'quotes';
  let layout = remember('ths.layout') === 'grid' ? 'grid' : 'list';       // 行情页：列表还是多股同列
  let sortKey = remember('ths.sort') || '';                                // 行情页按什么排：'' 自选顺序，down 涨幅从高到低，up 涨幅从低到高
  if (!SORTS.some(([id]) => id === sortKey)) sortKey = '';
  let sideForm = null;                     // 规则编辑里「新方向 / 编辑方向」的小表单；见 openSideForm
  const minuteData = new Map();           // 「多股」视图的分时线：代码 → { data, failed }
  let minuteAt = 0, minuteSeq = 0, minuteKey = '';     // 上回要分时是几点（页面这边）、第几批、要的是哪几只
  let note = null;                        // 顶上的提示条：{ kind: 'ok' | 'err' | '', text }
  let symbol = remember('ths.symbol') || '';       // 试算用哪一只
  let trial = null;                       // 试算结果
  const revealed = new Set();             // 行情卡片上点开"为什么"的
  const hist = new Map();                 // 行情卡片下面展开的「信号历史」：代码 → { open, range, page, rows, total, more, at, loading, error, seq }
  let watchUI = { text: '', multi: [], focus: false };    // 自选页：输入框里的字、等点选的代码
  let indEdit = null;                     // null = 没在编辑指标；否则 { old: 名称或 null }
  let screenEdit = null;                  // null = 没在建/编辑选股；否则见 screenDraft（字段都记在里面，重画不丢）
  const screenUI = { poll: null, checked: new Set() };     // 选股：进度轮询的句柄、结果表里勾了哪些
  const barsUI = { text: '', ok: true, timer: null };      // 「K线数据」卡里那行提示：记在模块里，页面几秒一重画也丢不了
  const jobsUI = { poll: null, archive: null, export: null };   // 补档/导出的进度：跑着的时候 1.5 秒问一回 /api/data/jobs
  let ruleEdit = null;                    // null = 没在编辑规则；见 openRule
  const stratUI = { name: '' };           // 「战法」卡里新建那行的名字输入（重画不丢）
  let confirmKey = '';                    // 删除按钮点第一下变成"确认删除？"
  let srcUI = freshSource();               // 「设置」里添加数据源的表单写到哪儿了；open = 表单露不露着
  let tested = null;                       // 「测一下」的结果：{ key, ok, text }
  let idleTicks = 0;                       // 不在盯盘的时段，隔几回才取一次行情
  if (!VIEWS.some(([id]) => id === view)) view = 'quotes';
  // AI 解读：行情卡片下面展开的解读块 代码 → { open, items, pending, at, loading, error, seq }；「设置」页那张卡片填到哪儿了；
  // 「测一下」的结果（aiTest）
  const ai = new Map();
  const TONES = [['', '白色'], ['error', '红色'], ['done', '绿色'], ['waiting', '黄色']];     // KuroCat 气泡的四种颜色字条
  const KINDS = { auto: '出了提醒', volume: '结合量价', holdings: '持仓分析' };                                 // 几种解读怎么叫
  let aiUI = null, aiTest = null, aiTimer = null;

  // 模拟持仓（「自选」页顶上的板块）：输入到哪儿了记在这儿。行情来了只换数字、办完一件事整个重画，都不冲掉正在填的字。
  // tab 是买入还是卖出；text、quote：代码框里的字和查到的那只（/api/portfolio/quote 的应答）；price、shares：限价、数量框里的字；
  // entry*：「登记已有持仓」那张小表单；resetOpen、capital：重置。seq：查到第几次（中间又查了别的，先发的那份就不要了）
  const AI_HOLDINGS = 'portfolio';                    // AI 持仓分析在信号助手那边的“代码”（ai.HOLDINGS）
  const PF_SAVED = 'ths.pf.symbol';                   // 上回在交易面板里看的是哪只
  const PF_PARTS = [[1, '全仓'], [0.5, '1/2仓'], [1 / 3, '1/3仓'], [0.25, '1/4仓']];      // 便捷按钮：比例、叫法
  const PF_BOOK = [['asks', 4, '卖五'], ['asks', 3, '卖四'], ['asks', 2, '卖三'], ['asks', 1, '卖二'], ['asks', 0, '卖一'],
    ['bids', 0, '买一'], ['bids', 1, '买二'], ['bids', 2, '买三'], ['bids', 3, '买四'], ['bids', 4, '买五']];     // 五档，从上到下
  let pfUI = { tab: 'buy', text: '', focus: false, quote: null, seq: 0, price: '', shares: '',
    entryOpen: false, entryText: '', entryQuote: null, entryPrice: '', entryShares: '', entryDay: '', resetOpen: false, capital: '' };
  let pfLive = null;                      // 模拟持仓板块此刻的“只换数字”函数：自选页上 tick() 每隔几秒叫一回

  // ---------- 小工具 ----------
  function freshSource() {
    return { open: false, kind: 'tencent', name: '', quote: '', kline: '' };
  }

  function clock(seconds) {                // 时间戳（秒）→ 时:分:秒
    return seconds ? new Date(seconds * 1000).toLocaleTimeString('zh-CN', { hour12: false }) : '';
  }
  function remember(key, value) {
    try {
      if (value === undefined) return localStorage.getItem(key);
      localStorage.setItem(key, value);
    } catch (e) { /* 存不了就算了 */ }
    return null;
  }

  function el(tag, attrs, ...children) {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(attrs || {})) {
      if (value === null || value === undefined || value === false) continue;
      if (key === 'class') node.className = value;
      else if (key === 'text') node.textContent = value;
      else if (key === 'value') node.value = value;
      else if (key.slice(0, 2) === 'on' && typeof value === 'function') node.addEventListener(key.slice(2).toLowerCase(), value);
      else if (key === 'selected' || key === 'disabled') node[key] = !!value;
      else node.setAttribute(key, value === true ? '' : value);
    }
    for (const child of children) if (child !== null && child !== undefined) node.append(child);
    return node;
  }

  function chevron() {
    const NS = 'http://www.w3.org/2000/svg';
    const svg = document.createElementNS(NS, 'svg');
    for (const [key, value] of Object.entries({ class: 'select-chevron', width: '11', height: '11', viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor', 'stroke-width': '2.4', 'stroke-linecap': 'round', 'stroke-linejoin': 'round', 'aria-hidden': 'true' })) {
      svg.setAttribute(key, value);
    }
    const path = document.createElementNS(NS, 'path');
    path.setAttribute('d', 'M6 9l6 6 6-6');
    svg.append(path);
    return svg;
  }

  function wrap(select) {                 // KuroCat 的下拉框：一个带箭头的壳
    return el('div', { class: 'select-wrap ths-select-wrap' }, select, chevron());
  }

  function refreshIcon() {                 // ↻：「总信号」右边的刷新
    const NS = 'http://www.w3.org/2000/svg';
    const svg = document.createElementNS(NS, 'svg');
    for (const [key, value] of Object.entries({ width: '14', height: '14', viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor', 'stroke-width': '2.2', 'stroke-linecap': 'round', 'stroke-linejoin': 'round', 'aria-hidden': 'true' })) {
      svg.setAttribute(key, value);
    }
    for (const d of ['M21 12a9 9 0 1 1-9-9c2.52 0 4.93 1 6.74 2.74L21 8', 'M21 3v5h-5']) {
      const path = document.createElementNS(NS, 'path');
      path.setAttribute('d', d);
      svg.append(path);
    }
    return svg;
  }

  function track() {
    return el('span', { class: 'toggle-track', 'aria-hidden': 'true' }, el('span', { class: 'toggle-thumb' }));
  }

  function toggle(label, on, title, onclick) {      // KuroCat 的开关行：名字在左，开关在右
    return el('button', { class: 'toggle-row' + (on ? ' is-on' : ''), type: 'button', role: 'switch', 'aria-checked': String(on), title, onclick },
      el('span', { class: 'toggle-label', text: label }), track());
  }

  function mini(label, onclick, cls) {
    return el('button', { class: 'sub-action-btn' + (cls ? ' ' + cls : ''), type: 'button', onclick }, label);
  }

  function dangerButton(key, onConfirm, label = '删除', armedLabel = '确认删除？') {   // 要点两下：第一下变成"确认…？"
    const armed = confirmKey === key;
    return mini(armed ? armedLabel : label, () => {
      if (armed) {
        confirmKey = '';
        act(onConfirm);
        return;
      }
      confirmKey = key;
      clearTimeout(confirmTimer);
      confirmTimer = setTimeout(() => { confirmKey = ''; drawBody(); }, 4000);
      drawBody();
    }, armed ? 'ths-danger' : '');
  }

  function badge(side, label, why, onclick) {       // 分档 / 方向的小标签：颜色跟着方向走（自己建的、改过颜色的也在）
    const own = side ? (state.sides || []).find((s) => s.id === side) : null;
    return el('button', { class: 'ths-state ' + (own ? 'ths-side' : CLASS[side] || 'ths-state-watch'), type: 'button',
      style: own ? sideStyle(own.color) : null,
      title: why ? (onclick ? '点一下看为什么：' + why : why) : '', onclick, disabled: !onclick },
      label || '…');
  }

  function sideStyle(color) {                      // 一个方向的颜色用到标签上：底色淡、边框深一点、字最亮（深色底上看得清）
    const [r, g, b] = [1, 3, 5].map((i) => parseInt(color.slice(i, i + 2), 16));
    const light = (v) => Math.round(v + (255 - v) * 0.3);
    return 'color: rgb(' + [r, g, b].map(light).join(',') + '); background: rgba(' + [r, g, b].join(',') + ', 0.13);'
      + ' border-color: rgba(' + [r, g, b].join(',') + ', 0.34);';
  }

  function seg(size, options, current, onPick) {    // KuroCat 的分段按钮
    const box = el('div', { class: 'seg-control ' + size + ' ths-seg' });
    for (const [id, label] of options) {
      box.append(el('button', { class: 'seg-btn', type: 'button', 'data-v': id, onclick: async () => { await edit(() => onPick(id)); draw(); } }, label));
    }
    const draw = () => Array.from(box.children).forEach((b, i) => b.classList.toggle('active', options[i][0] === current()));
    draw();
    return box;
  }

  function input(placeholder, value, label, type) {
    return el('input', { class: 'nametag-input ths-input', type: type || 'text', placeholder, value, spellcheck: 'false', autocomplete: 'off', 'aria-label': label });
  }

  function title(text) {
    return el('div', { class: 'card-head' }, el('span', { class: 'card-title', text }));
  }

  async function api(name, data) {
    let response;
    try {
      response = await fetch(BASE + '/api/' + name, data === undefined ? { cache: 'no-store' } : {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data) });
    } catch (e) {
      lost = true;
      throw new Error('联系不上信号助手（它还在运行吗？）');
    }
    let payload = null;
    try { payload = await response.json(); } catch (e) { /* 答应的不是 JSON */ }
    if (!response.ok || !payload || payload.ok === false) {
      throw new Error((payload && payload.error) || '信号助手没答应（HTTP ' + response.status + '）');
    }
    lost = false;
    return payload;
  }

  function say(text, kind) {                         // 顶上的提示条。办成了的过几秒自己消失，出错的一直留着
    note = { kind: kind || '', text };
    clearTimeout(noteTimer);
    if (kind !== 'err') noteTimer = setTimeout(() => { note = null; drawTop(); }, 5000);
  }

  async function act(fn) {
    if (busy) return;
    busy = acting = true;
    clearTimeout(noteTimer);
    note = null;
    try {
      await fn();
    } catch (e) {
      note = { kind: 'err', text: (e && e.message) || String(e) };
      busy = acting = false;
      drawTop();
      if (noteBox && !noteBox.classList.contains('ths-hide')) noteBox.scrollIntoView({ block: 'nearest' });
      return;                                       // 出错时不重画：输入框里打的字还在
    }
    busy = acting = false;
    await refresh();
  }

  async function edit(fn) {                         // 编辑过程中的小动作：出错只在顶上报一句
    try { await fn(); } catch (e) { say((e && e.message) || String(e), 'err'); }
    drawTop();
  }

  function settle(fn) {                       // 「提醒」「设置」页里的小设置：成了没成都按信号助手那边现在的设置重画
    if (acting) return;
    busy = true;
    clearTimeout(noteTimer);
    note = null;
    // 一件接一件地存，前一件没存完后一件排着。刚在分钟框里改了数、转头就点加减或者开关时，
    // 框一失焦先存一次、紧接着又来一次，两次都得算数（以前后一下被当成重复提交，悄悄丢了）
    queue = queue.then(async () => {
      try {
        await fn();
      } catch (e) {
        note = { kind: 'err', text: (e && e.message) || String(e) };
      }
    }).then(async () => {
      if (--pending > 0) return;
      busy = false;
      await refresh();
    });
    pending += 1;
    return queue;
  }

  // ---------- 进出 ----------
  async function mount(target) {
    if (root && root.isConnected) return;           // 10 秒内重开菜单用的是同一个页面，里面的东西还在
    panel = target;
    if (!document.querySelector('link[data-ths-stocks]')) {
      const link = el('link', { rel: 'stylesheet', href: BASE + '/stocks.css', 'data-ths-stocks': '1' });
      document.head.appendChild(link);
    }
    monSwitch = toggle('监控', false, '开了才会盯盘、播报、提醒', () => act(async () => {
      const on = !(state && state.monitoring);
      await api('monitor', { on });
      say(on ? '监控已开启' : '监控已关闭', 'ok');
    }));
    statusEl = el('span', { class: 'ths-status', text: '读取中…' });
    const bar = el('div', { class: 'seg-control seg-6 ths-seg' });
    for (const [id, label] of VIEWS) {
      bar.append(el('button', { class: 'seg-btn', type: 'button', 'data-v': id, onclick: () => switchView(id) }, label));
    }
    noteBox = el('div', { class: 'ths-hide' });
    body = el('div', { class: 'ths-body' });
    root = el('div', { class: 'ths' }, el('div', { class: 'ths-top' }, monSwitch, statusEl), bar, noteBox, body);
    target.replaceChildren(root);
    clearInterval(timer);
    timer = setInterval(tick, 4000);
    clearInterval(aiTimer);
    aiTimer = setInterval(aiPoll, 2000);             // 解读块露着、还在解读的时候，两秒看一眼结果
    api('focus', { on: true }).catch(() => {});
    await refresh();
  }
  window.__thsStocks = { mount };

  async function refresh() {
    try { state = await api('state'); } catch (e) { state = null; }
    if (state && symbol && !state.watchlist.some((w) => w.symbol === symbol)) symbol = '';
    if (state && state.screens && state.screens.progress && state.screens.progress.running && !screenUI.poll) {
      startScreenPoll();                  // 页面重开的时候选股还在跑：把进度接上
    }
    if (state && state.bars && state.bars.archive && state.bars.archive.running && !jobsUI.poll) {
      startJobsPoll();                    // 补档也还在跑：进度条接上（导出是点按钮那一下自己接的）
    }
    drawTop();
    drawBody();
  }

  async function tick() {                           // 行情页露着的时候，每隔几秒取一次最新价
    if (!panel || panel.classList.contains('hidden') || busy) return;
    if (state && state.watching === false && ++idleTicks % 3) return;     // 不在盯盘：报价不会变，隔十几秒看一眼就行
    try {
      const fresh = await api('quotes');
      if (!state) { await refresh(); return; }      // 信号助手刚起来：整个页面重画
      Object.assign(state, fresh);
      if (note && note.kind === 'err' && note.text.indexOf('联系不上') === 0) note = null;   // 联系上了，那句"联系不上"就不用留着了
      drawTop();
      if (view === 'quotes') drawBody();
      else if (view === 'watch' && pfLive) await pfLive();     // 自选页：模拟持仓的数字原地换，输入框里的字不动
    } catch (e) {
      drawTop();                                   // 状态那一行会变成"联系不上信号助手，正在重试…"
    }
  }

  function switchView(id) {
    if (id === view) return;
    view = id;
    remember('ths.view', id);
    note = null;
    trial = null;
    tested = null;
    confirmKey = '';
    drawTop();
    drawBody();
  }

  // ---------- 画 ----------
  function drawTop() {
    const on = !!(state && state.monitoring);
    monSwitch.classList.toggle('is-on', on);
    monSwitch.setAttribute('aria-checked', String(on));
    statusEl.textContent = !state ? '联系不上信号助手' : lost ? '联系不上信号助手，正在重试…' : state.status;
    statusEl.title = state ? '点开关：' + (on ? '关闭监控' : '开启监控') : '';
    Array.from(root.children[1].children).forEach((b) => b.classList.toggle('active', b.dataset.v === view));
    if (!note) {
      noteBox.classList.add('ths-hide');
      return;
    }
    noteBox.classList.remove('ths-hide');
    noteBox.replaceChildren(el('div', { class: 'wardrobe-status-msg ths-note', 'data-kind': note.kind || null, role: 'status', text: note.text }));
  }

  function drawBody() {
    if (!body) return;
    if (!state) {
      body.replaceChildren(
        el('div', { class: 'wardrobe-status-msg', 'data-kind': 'err', text: '联系不上信号助手。它没在运行的话，请先启动 pet.py；启动后这里会自己恢复。' }),
        el('button', { class: 'sub-action-btn', type: 'button', onclick: refresh }, '重试'));
      return;
    }
    body.replaceChildren(view === 'watch' ? watchView() : view === 'indicators' ? indicatorsView()
      : view === 'rules' ? rulesView() : view === 'remind' ? remindView() : view === 'settings' ? settingsView() : quotesView(), footnote());
    if (watchUI.focus) {
      watchUI.focus = false;
      const field = body.querySelector('.ths-add-input');
      if (field) field.focus();
    }
    if (pfUI.focus) {                              // 模拟持仓：查完一只，光标回到代码框最后
      pfUI.focus = false;
      const field = body.querySelector('.ths-pf-code');
      if (field) { field.focus(); field.setSelectionRange(field.value.length, field.value.length); }
    }
    applyFolds();
  }

  function footnote() {                                // 每个子页底部的一行：风险提示
    return el('div', { class: 'ths-tip ths-foot', text: state.disclaimer || '技术分析不代表未来收益，股市有风险，入市需谨慎。本工具的内容不构成投资建议。' });
  }

  // ---------- 行情 ----------
  const MODE = () => (state.modes || []).find(([id]) => id === state.mode);     // 「总信号」现在选的做法

  function sortedQuotes() {                            // 行情页的先后：自选顺序（置顶的在最前，信号助手已经排好了），或者按涨幅
    const list = state.quotes.slice();
    const missing = sortKey === 'down' ? -1e9 : 1e9;   // 还没取到报价的排在最后
    const pct = (item) => (item.quote && item.quote.pct !== null && item.quote.pct !== undefined ? item.quote.pct : missing);
    if (sortKey === 'down') list.sort((a, b) => pct(b) - pct(a));   // 涨幅从高到低
    if (sortKey === 'up') list.sort((a, b) => pct(a) - pct(b));     // 涨幅从低到高
    return list;
  }

  function quotesView() {
    const box = el('div', { class: 'ths-view' });
    box.append(el('div', { class: 'ths-muted', text: state.market }));
    if (state.watching === false) box.append(el('div', { class: 'ths-tip', text: idleText() + '。什么时候取数、提醒，到「提醒」里改。' }));
    const mode = MODE();                              // 不是做短线的话，先说一句下面的档是按哪根 K 线算的
    if (mode && mode[0] !== 'short') box.append(el('div', { class: 'ths-tip', text: '现在是「' + mode[1] + '」：' + mode[2] + '要改到「信号」页。' }));
    if (!state.quotes.length) {
      box.append(el('div', { class: 'wardrobe-status-msg', text: '自选库是空的，到「自选」里添几只。' }));
      return box;
    }
    const grid = layout === 'grid';
    const [sortId, sortLabel] = SORTS.find(([id]) => id === sortKey) || SORTS[0];
    box.append(el('div', { class: 'ths-qhead' },
      seg('seg-2 ths-layout', [['list', '列表'], ['grid', '多股']], () => layout, (id) => { setLayout(id); }),
      mini('排序：' + sortLabel, () => {
        sortKey = SORTS[(SORTS.findIndex(([id]) => id === sortKey) + 1) % SORTS.length][0];
        remember('ths.sort', sortKey);
        drawBody();
      }, 'ths-sort')));
    if (grid) {
      box.append(el('div', { class: 'ths-tip', text: '点一格回到列表，展开那只的卡片。分时一分钟更新一回，最右边一点是最新价。' }));
      box.append(el('div', { class: 'ths-grid' }, ...sortedQuotes().map(tile)));
      loadMinutes();
      return box;
    }
    for (const item of sortedQuotes()) box.append(quoteCard(item));
    return box;
  }

  function setLayout(id) {
    if (id === layout) return;
    layout = id;
    remember('ths.layout', id);
    drawBody();
  }

  function quoteCard(item) {
    const q = item.quote, states = item.states || [], h = histState(item.symbol), a = aiState(item.symbol);
    const mark = (state.aiBadges || {})[item.symbol] || {};       // 名字旁的「AI」标记：正在解读 / 有没看过的解读
    // 为什么：档的来由（带指标）。先观望的说清楚是“启用了规则、最近没有一条在有效期里”，还是一条规则都没启用。
    // 此刻成立的只列指标自己的信号
    const why = [item.reason ? '为什么：' + item.reason : '']
      .concat(item.side === 'watch' && state.rulesOn ? ['启用了 ' + state.rulesOn + ' 条规则，最近没有一条在有效期里成立。'] : [])
      .concat(states.length ? ['此刻成立的指标信号：' + states.join('、')] : []).filter(Boolean).join(' ｜ ');
    const noIndicators = !state.enabled.length;        // 「提醒」页勾了的指标一定也在「指标」页勾着：这儿只看「指标」页
    const tone = !q || q.pct === null || q.pct === 0 ? FLAT : q.pct > 0 ? UP : DOWN;
    const open = revealed.has(item.symbol);
    const card = el('section', { class: 'menu-card', 'data-v': item.symbol },
      el('div', { class: 'ths-row' },
        el('span', { class: 'ths-name', title: item.symbol, text: item.name }),
        mark.pending ? el('span', { class: 'ths-ai ths-ai-think', title: 'AI 正在解读这一只', text: 'AI 解读中' })
          : mark.unread ? el('span', { class: 'ths-ai', title: '有没看过的 AI 解读，点「AI 解读」看', text: 'AI 新' }) : null,
        el('span', { class: 'ths-price ' + tone, text: q ? q.priceText : '--' }),
        item.gain && item.gain.open                                     // 前面有买点还没卖：右上角标「信号持仓中」（盖过档位；没买点过才是先观望）
          ? badge('buy', '信号持仓中', '前面有买点、还没等到卖点：' + item.gain.text, () => { open ? revealed.delete(item.symbol) : revealed.add(item.symbol); drawBody(); })
          : badge(item.side, item.side ? (state.labels[item.side] || item.side) : '', why,
            item.side ? () => { open ? revealed.delete(item.symbol) : revealed.add(item.symbol); drawBody(); } : null)),
      el('div', { class: 'ths-row' },
        el('span', { class: 'ths-chg ' + tone, text: q ? q.changeText + '  ' + q.pctText : '--'}),
        el('span', { class: 'ths-time', text: q ? q.time : '' })));
    if (open && why) card.append(el('div', { class: 'ths-sig', text: why }));
    card.append(el('div', { class: 'ths-sig', text: '最新信号：' + (item.signal || (noIndicators ? '「指标」页一个都没勾，看不到信号' : '最近 10 根 K 线上没有出过指标信号')) }));
    if (item.gain) card.append(el('div', { class: 'ths-sig' },
      el('span', { text: (item.gain.open ? '信号持仓中：' : '信号盈亏：') + item.gain.text + ' ' }),
      el('span', { class: colored(item.gain.pct),
        text: (item.gain.pct > 0 ? '+' : '') + item.gain.pct.toFixed(1) + '%' + (item.gain.open ? '（跟着现价走）' : '') })));
    if (item.winrate) card.append(el('div', { class: 'ths-sig' },
      el('span', { text: '信号胜率：' + item.winrate.win + '/' + item.winrate.total + ' ' }),
      el('span', { class: colored(item.winrate.rate - 50), text: '(' + item.winrate.rate + '%)' })));
    if (item.winrate && Number.isFinite(item.winrate.sum)) card.append(el('div', { class: 'ths-sig' },
      el('span', { text: '信号总收益：' }),
      el('span', { class: colored(item.winrate.sum),
        text: (item.winrate.sum > 0 ? '+' : '') + item.winrate.sum.toFixed(1) + '%' })));
    card.append(el('div', { class: 'ths-btns ths-hbtn' },
      mini(item.pinned ? '取消置顶' : '置顶', () => act(() => api('watchlist/pin', { symbol: item.symbol, on: !item.pinned })),
        item.pinned ? 'ths-pinned' : ''),
      mini(h.open ? '收起信号历史' : '信号历史', () => {
        h.open = !h.open;
        if (h.open) loadHistory(item.symbol); else drawBody();
      }),
      (() => {                                          // 有做完的段才有「信号收益历史」可看
        const t = tradeState(item.symbol);
        if (!item.winrate) return null;
        return mini(t.open ? '收起收益历史' : '信号收益历史', () => {
          t.open = !t.open;
          if (t.open) { t.page = 0; loadTrades(item.symbol); } else drawBody();   // 每次打开从最新一页看起
        });
      })()));
    // AI 解读：开关开着才有这一行（没配 AI 的人不用看它）：「AI 结合量价解读」是问一回，「AI 解读」是看今天的（今天有了解读、
    // 或者卡片上亮着「AI 新」，就算开关后来关了也还看得到）。自己占一行，和上面那行挤在一起菜单里放不下
    const hasAi = state.ai && (state.ai.on || a.items.length || a.open || mark.unread);
    if (hasAi) card.append(el('div', { class: 'ths-btns ths-hbtn' },
      state.ai.on ? mini('AI 结合量价解读', () => askAi(item.symbol), 'ths-ai-ask') : null,
      a.items.length || a.open || mark.unread ? mini(a.open ? '收起 AI 解读' : 'AI 解读', () => {
        a.open = !a.open;
        if (a.open) loadAi(item.symbol); else drawBody();
      }) : null));
    if (a.open) card.append(aiPanel(item));
    if (h.open) card.append(historyPanel(item));
    if (tradeState(item.symbol).open) card.append(tradesPanel(item));
    return card;
  }

  // ---------- AI 解读：行情卡片下面的解读块（今天的，新的在前）----------
  function aiState(symbol) {
    if (!ai.has(symbol)) ai.set(symbol, { open: false, items: [], pending: [], at: 0, loading: false, error: '', seq: 0 });
    return ai.get(symbol);
  }

  function askAi(symbol) {                             // 点了「AI 结合量价解读」：排进信号助手的后台，马上回；结果过两秒来取
    return act(async () => {
      await api('ai/ask', { symbol, volume: true });
      const a = aiState(symbol);
      a.open = true;
      a.pending = a.pending.concat(['volume']);
      await loadAi(symbol);
    });
  }

  async function loadAi(symbol) {                      // 向信号助手要这一只今天的解读（它那边顺手记成“看过了”）
    const a = aiState(symbol), seq = ++a.seq;
    a.loading = true;
    a.error = '';
    try {
      const data = await api('ai/results?symbol=' + encodeURIComponent(symbol));
      if (seq !== a.seq) return;                       // 中间又要了一次：这一份已经过时，不要
      a.items = data.items;
      a.pending = data.pending;
    } catch (e) {
      if (seq !== a.seq) return;
      a.error = (e && e.message) || String(e);
    }
    a.loading = false;
    a.at = Date.now();
    if (view === 'quotes') drawBody();
    else if (view === 'watch' && pfLive) pfLive();   // 自选页：模拟持仓板块里的 AI 分析块原地换
  }

  async function aiPoll() {                            // 露着的解读块里还有在解读的、或者又来了一条新的（卡片上亮着「AI 新」）：两秒来取一回结果
    if (!state || busy || view !== 'quotes' || !panel || panel.classList.contains('hidden')) return;
    for (const item of state.quotes) {
      const a = ai.get(item.symbol), mark = (state.aiBadges || {})[item.symbol] || {};
      if (a && a.open && (a.pending.length || mark.unread)) await loadAi(item.symbol);
    }
  }

  function aiPanel(item) {
    const a = aiState(item.symbol);
    const box = el('div', { class: 'ths-hist' });
    if (a.error) box.append(el('div', { class: 'ths-sig ths-err-text', text: 'AI 解读没读到：' + a.error }));
    if (a.pending.length) box.append(el('div', { class: 'ths-muted', text: '正在解读' + (a.loading ? '…' : '，一般几秒到半分钟') + '。' }));
    else if (!a.loading && !a.items.length) box.append(el('div', { class: 'ths-muted', text: '今天还没有让 AI 解读过这一只。' }));
    for (const r of a.items) {
      box.append(el('div', { class: 'ths-hrow' },
        el('div', { class: 'ths-hhead' },
          el('span', { class: 'ths-htime', text: r.time.slice(5) + ' · ' + (KINDS[r.kind] || r.kind) + ' · 用了 ' + r.seconds + ' 秒' }),
          el('span', { class: 'ths-hstage', text: r.spoken ? '小猫说过了' : '只在页面上' })),
        r.kind === 'auto' && r.trigger ? el('div', { class: 'ths-sig', text: '因为：' + r.trigger }) : null,
        r.error ? el('div', { class: 'ths-htext ths-err-text', text: '没成：' + r.error })
          : el('div', { class: 'ths-htext ths-ai-text', text: r.text })));
    }
    if (a.items.some((r) => !r.error)) box.append(el('div', { class: 'ths-sig', text: 'AI 解读只解释数据，不预测涨跌。' + (state.disclaimer || '') }));
    return box;
  }

  // ---------- 多股同列：一排两格，每格是名称、代码、现价、涨跌、分时图 ----------
  async function loadMinutes() {                       // 向信号助手要分时线（它那边一分钟里同一只只真取一回）。半分钟问一次就够
    if (!state || layout !== 'grid' || !state.quotes.length) return;
    const symbols = state.quotes.map((item) => item.symbol), key = symbols.join(',');
    const due = key !== minuteKey || Date.now() - minuteAt >= MINUTE_MS;
    minuteKey = key;
    if (!due && !symbols.some((s) => !minuteData.has(s))) return;
    const seq = ++minuteSeq;
    try {
      const data = await api('minutes?symbols=' + encodeURIComponent(key));
      if (seq !== minuteSeq || !state) return;       // 中间又要了新的一批：这份过时了
      for (const s of symbols) minuteData.set(s, { data: data.symbols[s] || null, failed: (data.failed || []).includes(s) });
      minuteAt = Date.now();
    } catch (e) {
      if (seq === minuteSeq) {
        minuteAt = Date.now() - MINUTE_MS + 8000;     // 没要到：八秒后再试，手上有的先画着；还没有的写一句取不到
        for (const s of symbols) if (!minuteData.has(s)) minuteData.set(s, { data: null, failed: true });
      }
    }
    if (layout === 'grid' && view === 'quotes') drawBody();
  }

  function minuteIndex(clockText) {                    // 现在是当天的第几分钟（9:30 开盘算第 0 分钟，午休不算）；午休是 null
    const m = /^(\d{1,2}):(\d{2})/.exec(clockText || '');
    if (!m) return null;
    const t = Number(m[1]) * 60 + Number(m[2]);
    if (t <= 570) return 0;
    if (t <= 690) return t - 570;
    if (t <= 780) return null;
    return Math.min(t - 660, 240);
  }

  function chartSvg(item) {                            // 分时图：价格线、均价线、昨收虚线。横轴是一天的 240 分钟，图随时间从左往右长
    const W = 132, H = 64, PAD = 3, NS = 'http://www.w3.org/2000/svg';
    const m = minuteData.get(item.symbol);
    const svg = (tag, attrs, ...children) => {
      const node = document.createElementNS(NS, tag);
      for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
      for (const child of children) node.append(child);
      return node;
    };
    const blank = (text) => el('div', { class: 'ths-chart ths-chart-blank', text });
    if (!m || (!m.data && !m.failed)) return blank('读取中…');
    if (!m.data || !m.data.points || !m.data.points.length) return blank('分时图暂时取不到');
    const points = m.data.points.map((p) => [Number(p[0]), Number(p[1]), p[2] === null ? NaN : Number(p[2])]);
    const q = item.quote;
    if (state.watching && q && q.price !== null) {     // 盯盘的时候最右边那一点用几秒一刷的最新价，看着是动的
      const at = minuteIndex(q.time);
      if (at !== null) points.push([at, q.price, NaN]);
    }
    let prev = m.data.prev;
    if (!(prev > 0) && q) prev = q.prev;
    const prices = points.map((p) => p[1]);
    let high = Math.max(...prices), low = Math.min(...prices);
    if (!(prev > 0)) prev = (high + low) / 2;
    const span = Math.max(high - prev, prev - low, prev * 0.002) || 1e-6;     // 昨收在正中：涨跌各占一半，至少留出 ±0.2%
    const x = (i) => (i / 240 * W).toFixed(2);
    const y = (v) => (PAD + (H - 2 * PAD) * (0.5 - (v - prev) / (2 * span))).toFixed(2);
    const line = (pick) => {
      let open = false;
      return points.reduce((d, p, i) => {
        const v = pick(p);
        if (!Number.isFinite(v)) { open = false; return d; }
        const head = open ? 'L' : 'M';
        open = true;
        return d + head + x(p[0]) + ' ' + y(v);
      }, '');
    };
    const path = (d, stroke, width, dash) => (d ? svg('path', { d, fill: 'none', stroke, 'stroke-width': width, 'stroke-linejoin': 'round',
      'stroke-linecap': 'round', ...(dash ? { 'stroke-dasharray': dash } : {}) }) : null);
    const up = prices[prices.length - 1] >= prev;
    const dot = svg('circle', { cx: x(points[points.length - 1][0]), cy: y(prices[prices.length - 1]), r: 1.8, fill: up ? '#ff6b6b' : '#4ade80' });
    return svg('svg', { class: 'ths-chart', viewBox: '0 0 ' + W + ' ' + H, role: 'img', 'aria-label': item.name + '的分时图' },
      path('M0 ' + y(prev) + 'L' + W + ' ' + y(prev), 'rgba(156, 163, 175, 0.55)', 0.8, '3 3'),
      path(line((p) => p[2]), '#fbbf24', 1),
      path(line((p) => p[1]), up ? '#ff6b6b' : '#4ade80', 1.3),
      dot);
  }

  function openFromTile(symbolId) {                    // 点了多股同列里的一格：回到列表，展开那只的卡片（为什么、信号历史）
    layout = 'list';
    remember('ths.layout', 'list');
    revealed.add(symbolId);
    histState(symbolId).open = true;
    loadHistory(symbolId);
    drawBody();
    const card = body.querySelector('.menu-card[data-v="' + symbolId + '"]');
    if (card) card.scrollIntoView({ block: 'start' });
  }

  function tile(item) {
    const q = item.quote;
    const tone = !q || q.pct === null || q.pct === 0 ? FLAT : q.pct > 0 ? UP : DOWN;
    return el('div', { class: 'menu-card ths-tile', role: 'button', tabindex: '0', title: '回到列表，展开' + item.name + '的卡片',
      onclick: () => openFromTile(item.symbol),
      onkeydown: (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); openFromTile(item.symbol); } } },
      el('span', { class: 'ths-thead' },
        el('span', { class: 'ths-tname ' + tone, text: item.name }),
        item.side ? badge(item.side, state.labels[item.side] || item.side, '') : null),
      el('span', { class: 'ths-tcode', text: item.code }),
      el('span', { class: 'ths-tquote' },
        el('span', { class: 'ths-tprice ' + tone, text: q ? q.priceText : '--' }),
        el('span', { class: 'ths-tchg ' + tone, text: q ? q.changeText : '--' })),
      el('span', { class: 'ths-tpct ' + tone, text: q ? q.pctText : '--' }),
      chartSvg(item));
  }

  // ---------- 信号历史：这只自选被提醒过的信号，按时段筛、往前翻 ----------
  const RANGES = [['today', '今天'], ['week', '本周'], ['month', '本月'], ['all', '全部']];    // 默认看全部

  // ---------- 信号收益历史：做完的每一段买卖（编号、开平日子、开平价、波段收益），核对总收益用的 ----------
  const trades = new Map();

  function tradeState(symbol) {
    if (!trades.has(symbol)) trades.set(symbol, { open: false, page: 0, rows: [], at: 0, loading: false, error: '', seq: 0 });
    return trades.get(symbol);
  }

  async function loadTrades(symbol) {
    const t = tradeState(symbol), seq = ++t.seq;
    t.loading = true;
    t.error = '';
    drawBody();
    try {
      const data = await api('gains?symbol=' + encodeURIComponent(symbol));
      if (seq !== t.seq) return;
      t.rows = data.items;
    } catch (e) {
      if (seq !== t.seq) return;
      t.error = (e && e.message) || String(e);
    }
    t.loading = false;
    t.at = Date.now();
    drawBody();
  }

  function tradesPanel(item) {
    const t = tradeState(item.symbol);
    const box = el('div', { class: 'ths-hist' });
    if (t.loading && !t.rows.length) box.append(el('div', { class: 'ths-muted', text: '读取中…' }));
    if (t.error) box.append(el('div', { class: 'ths-sig ths-err-text', text: '信号收益历史没读到：' + t.error }));
    else if (!t.loading && !t.rows.length) box.append(el('div', { class: 'ths-muted', text: '还没有做完的买卖段（要买点之后出现卖点才算一段）。' }));
    if (t.rows.length) {
      const head = el('tr', null,
        el('th', { text: '持仓编号' }), el('th', { text: '开仓/平仓时间' }),
        el('th', { text: '开仓/平仓价格' }), el('th', { text: '波段收益' }));
      const pages = Math.max(1, Math.ceil(t.rows.length / 10));              // 一页 10 条，和信号历史一样
      t.page = Math.min(t.page, pages - 1);
      const body = t.rows.slice(t.page * 10, t.page * 10 + 10).map((r) =>
        el('tr', { class: r.pct > 0 ? 'ths-up' : (r.pct < 0 ? 'ths-down' : '') },
          el('td', { text: '#' + r.no }),
          el('td', { text: r.open.slice(5) + ' / ' + r.close.slice(5) }),
          el('td', { text: r.openPrice + ' / ' + r.closePrice }),
          el('td', { text: (r.pct > 0 ? '+' : '') + r.pct.toFixed(1) + '%' })));
      box.append(el('table', { class: 'ths-screen-rows ths-trade-rows' }, head, ...body));
      const pagerBtn = (label, on, step) => el('button', {
        class: 'sub-action-btn', type: 'button', disabled: !on,
        onclick: () => { if (on) { t.page += step; drawBody(); } } }, label);
      box.append(el('div', { class: 'ths-btns ths-hpager' },                 // 翻页和信号历史一个样子
        pagerBtn('最新', t.page > 0, -t.page),
        pagerBtn('上一页', t.page > 0, -1),
        el('span', { class: 'ths-muted ths-hpage', text: (t.page + 1) + '/' + pages + '【' + t.rows.length + ' 条】' }),
        pagerBtn('下一页', t.page < pages - 1, 1)));
    }
    if (!t.loading && Date.now() - t.at > 30000) loadTrades(item.symbol);     // 开着的时候账变了：半分钟内自己刷新
    return box;
  }


  function histState(symbol) {
    if (!hist.has(symbol)) hist.set(symbol, { open: false, range: 'all', page: 0, rows: [], total: 0, more: false, at: 0, loading: false, error: '', seq: 0 });
    return hist.get(symbol);
  }

  async function loadHistory(symbol, reset) {
    const h = histState(symbol), seq = ++h.seq;
    if (reset) { h.page = 0; h.rows = []; }
    h.loading = true;
    h.error = '';
    drawBody();
    try {
      const data = await api('history?symbol=' + encodeURIComponent(symbol) + '&range=' + h.range + '&page=' + h.page);
      if (seq !== h.seq) return;                       // 中间又切了时段或者翻页：这一份已经过时，不要
      h.rows = data.items;
      h.total = data.total;
      h.more = data.more;
    } catch (e) {
      if (seq !== h.seq) return;
      h.error = (e && e.message) || String(e);
    }
    h.loading = false;
    h.at = Date.now();
    if (view === 'quotes') drawBody();
  }

  function historyPanel(item) {
    const h = histState(item.symbol);
    const box = el('div', { class: 'ths-hist' }, seg('seg-4 ths-range', RANGES, () => h.range, (id) => {
      h.range = id;
      loadHistory(item.symbol, true);
    }));
    if (h.loading && !h.rows.length) box.append(el('div', { class: 'ths-muted', text: '读取中…' }));
    if (h.error) box.append(el('div', { class: 'ths-sig ths-err-text', text: '信号历史没读到：' + h.error }));
    else if (!h.loading && !h.rows.length) box.append(el('div', { class: 'ths-muted', text: '这个时段里没有提醒过信号。' }));
    for (const row of h.rows) {
      box.append(el('div', { class: 'ths-hrow' + (row.dead ? ' ths-hist-dead' : '') },
        el('div', { class: 'ths-hhead' },
          el('span', { class: 'ths-htime', text: row.time }),
          el('span', { class: 'ths-state ths-htag ' + (row.color ? 'ths-side' : 'ths-state-' + row.side),
            style: row.color ? sideStyle(row.color) : null, text: row.label }),
          row.pending ? el('span', { class: 'ths-hstage', text: '盘中未确认' }) : null,
          row.settled ? el('span', { class: 'ths-hstage' + (row.dead ? ' ths-hstage-dead' : ''), text: row.settled }) : null),
        el('div', { class: 'ths-htext', text: row.text })));
    }
    // 翻页：最新 | 上一页 | 当前页/总页数【总条数】 | 下一页（到头了就灰着）
    const pages = Math.max(1, Math.ceil((h.total || 0) / 10)), pageNo = h.page + 1;   // 一页 10 条（服务端 HISTORY_PAGE）
    const pagerBtn = (label, on, step) => el('button', {
      class: 'sub-action-btn', type: 'button', disabled: !on,
      onclick: () => { if (on) { h.page += step; loadHistory(item.symbol); } } }, label);
    box.append(el('div', { class: 'ths-btns ths-hpager' },
      pagerBtn('最新', h.page > 0, -h.page),
      pagerBtn('上一页', h.page > 0, -1),
      el('span', { class: 'ths-muted ths-hpage', text: pageNo + '/' + pages + '【' + (h.total || 0) + ' 条】' }),
      pagerBtn('下一页', h.more, 1)));
    if (!h.loading && Date.now() - h.at > 30000) loadHistory(item.symbol);     // 开着的时候来了新提醒：半分钟内自己刷新
    return box;
  }

  // ---------- 自选 ----------
  function watchView() {
    const box = el('div', { class: 'ths-view' });
    if (state.pf) box.append(portfolioView());       // 模拟持仓（演示模式的那份信号助手没有：不画）
    const list = el('section', { class: 'menu-card' },
      el('div', { class: 'card-head' }, el('span', { class: 'card-title', text: '自选库' }),
        el('span', { class: 'card-chip', title: '监控时会盯着这些' }, state.watchlist.length + ' 只')));
    if (!state.watchlist.length) list.append(el('div', { class: 'ths-muted', text: '还是空的，在下面添一只。' }));
    for (const w of state.watchlist) {
      list.append(el('div', { class: 'ths-item' },
        el('span', { class: 'ths-item-name', text: (w.name || w.symbol) + '（' + w.symbol + '）' }),
        dangerButton('watch:' + w.symbol, () => api('watchlist/remove', { symbol: w.symbol }))));
    }
    box.append(list);

    const field = input('代码，比如 600519、000001、510300', watchUI.text, '要添加的代码');
    field.classList.add('ths-add-input');
    field.addEventListener('input', () => { watchUI.text = field.value; });
    field.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); addWatch(); } });
    const form = el('section', { class: 'menu-card' }, title('添加'),
      el('div', { class: 'ths-inline' }, field, mini('添加', () => addWatch())),
      el('div', { class: 'ths-tip', text: '可以加股票、ETF、指数，一次可以输多个，用空格隔开。像 000001 这种既是大盘又是股票的代码，会列出来让你选。' }));
    if (watchUI.multi.length) {
      const picks = el('div', { class: 'ths-picks' });
      for (const group of watchUI.multi) {
        for (const [code, name] of group.candidates) {
          picks.append(el('button', { class: 'sub-action-btn', type: 'button', title: group.token + ' → ' + code, onclick: () => act(async () => {
            await api('watchlist/add', { items: [[code, name]] });
            group.candidates = group.candidates.filter((c) => c[0] !== code);
            watchUI.multi = watchUI.multi.filter((g) => g.candidates.length);
            if (!group.candidates.length) watchUI.text = watchUI.text.replace(group.token, '').trim();
            say('加上了 ' + name, 'ok');
          }) }, name + '（' + code + '）'));
        }
      }
      form.append(el('div', { class: 'ths-tip', text: '这些代码对应好几个，点一个加一个：' }), picks);
    }
    box.append(form);
    return box;
  }

  function addWatch() {
    const text = watchUI.text.trim();
    if (!text) { say('先输入代码，比如 600519、000001。', 'err'); drawTop(); return; }
    watchUI.focus = true;
    return act(async () => {
      const found = await api('watchlist/resolve', { text });
      const fresh = found.single.filter(([code]) => !state.watchlist.some((w) => w.symbol === code));
      if (fresh.length) await api('watchlist/add', { items: fresh });
      watchUI.multi = found.multi;
      watchUI.text = found.missing.concat(found.multi.map((g) => g.token)).join(' ');
      const parts = [];
      if (fresh.length) parts.push('加上了 ' + fresh.map(([, name]) => name).join('、'));
      const known = found.single.length - fresh.length;
      if (known) parts.push(known + ' 个已经在自选库里了');
      if (found.multi.length) parts.push('有几个代码对应好几个，在下面点选');
      if (found.missing.length) parts.push('没有找到 ' + found.missing.join('、') + '，检查一下代码');
      if (parts.length) say(parts.join('；') + '。', found.missing.length ? 'err' : 'ok');
    });
  }

  // ---------- 模拟持仓：「自选」页顶上的板块 ----------
  function yuan(n) { return Number.isFinite(n) ? n.toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) : '--'; }
  function signed(n) { return Number.isFinite(n) ? (n > 0 ? '+' : '') + yuan(n) : '--'; }
  function tight(n) {                // 表格里的数：一栏只有三十来个像素宽，上万的写成「1.23 万」，不带上千位的逗号
    if (!Number.isFinite(n)) return '--';
    const a = Math.abs(n), sign = n < 0 ? '-' : '';
    if (a >= 1e6) return sign + Math.round(a / 1e4) + '万';
    if (a >= 1e4) return sign + (a / 1e4).toFixed(2) + '万';
    if (a >= 1000) return sign + Math.round(a);
    if (a >= 100) return sign + a.toFixed(1);
    return sign + a.toFixed(2);
  }
  const tightSign = (n) => Number.isFinite(n) && n > 0 ? '+' + tight(n) : tight(n);
  const toneOf = (n) => n > 0 ? UP : n < 0 ? DOWN : FLAT;
  const colored = (n) => Number.isFinite(n) ? ' ' + toneOf(n) : '';      // 这个数该红该绿：涨红跌绿，平的是白的；算不出来不上色
  const pctText = (p) => Number.isFinite(p) ? (p > 0 ? '+' : '') + p.toFixed(2) + '%' : '--';
  const priceText = (p) => Number.isFinite(p) ? (Math.abs(p * 100 - Math.round(p * 100)) < 1e-6 ? p.toFixed(2) : p.toFixed(3)) : '--';    // 基金有三位小数
  const withPct = (n, p) => signed(n) + (Number.isFinite(p) ? '（' + pctText(p) + '）' : '');
  function volText(v) { return v >= 1e4 ? (v / 1e4).toFixed(1) + '万' : String(Math.round(v)); }
  function todayText() { const d = new Date(); return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0'); }
  function feeOf(side, price, shares) {             // 手续费，和 portfolio.py 的 fee 一个算法（页面上估个数，真的以信号助手算的为准）
    const amount = price * shares;
    let total = Math.max(5, amount * 0.00025) + amount * 0.00001;
    if (side === 'sell') total += amount * 0.00005;
    return Math.round(total * 100) / 100;
  }
  function canBuy(price) {                          // 按这个限价、用可用资金最多能买多少股（整手，留足手续费）
    const budget = state.pf.available;
    if (!(price > 0) || budget <= 0) return 0;
    let shares = Math.floor(budget / (price * 1.00026) / 100) * 100;
    while (shares > 0 && shares * price + feeOf('buy', price, shares) > budget + 1e-6) shares -= 100;
    return shares;
  }
  function canSell(symbol) {                        // 这只现在能卖多少股（今天买的明天才能卖，卖出挂单占着的也不算）
    const row = (state.pf.positions || []).find((p) => p.symbol === symbol);
    return row ? row.available : 0;
  }
  function pfQuoteLine(q) {                         // 查到的这只：名称、现价、涨跌幅（红涨绿跌）
    return q ? el('div', { class: 'ths-pfq' },
      el('span', { class: 'ths-pfq-name', text: q.name }),
      el('span', { class: 'ths-pfq-price' + colored(q.pct), text: priceText(q.price) }),
      el('span', { class: 'ths-pfq-pct' + colored(q.pct), text: pctText(q.pct) }))
      : el('div', { class: 'ths-muted', text: '输入代码回车（或者点「查询」），带出现价和五档。' });
  }
  function pfPriceDefault() {                       // 查到一只、换了页签：限价先填这一侧最靠前的那个价（买入填卖一，卖出填买一；没有盘口就用最新价）
    const U = pfUI, best = U.quote ? (U.quote[U.tab === 'buy' ? 'asks' : 'bids'] || [])[0] : null;
    const p = best ? best[0] : U.quote ? U.quote.price : null;
    U.price = p > 0 ? priceText(p) : '';
  }
  async function pfLookup(key) {                    // 代码框里回车、「查询」：查出是哪一只，带出名称、现价、五档
    const U = pfUI, trade = key === 'trade', text = (trade ? U.text : U.entryText).trim(), seq = ++U.seq;
    if (!text) throw new Error('先输入代码，比如 600900、000001。');
    const q = await api('portfolio/quote', { text });     // 是哪一只信号助手定：000001 挑平安银行，不挑上证指数
    if (seq !== U.seq) return;                      // 中间又查了别的：这一份过时了
    if (trade) {
      U.quote = q;
      U.focus = true;
      remember(PF_SAVED, q.symbol);
      pfPriceDefault();
      U.shares = '';
    } else {
      U.entryQuote = q;
    }
    say('查到了：' + q.name + '（' + q.symbol.slice(2) + '）', 'ok');
  }
  function pfPick(p) {                              // 点了持仓表里的一行：卖出页签切到这只
    const U = pfUI;
    U.tab = 'sell';
    U.text = p.symbol.slice(2);
    act(async () => {
      U.quote = await api('portfolio/quote', { symbol: p.symbol });
      remember(PF_SAVED, p.symbol);
      pfPriceDefault();
      U.shares = '';
    });
  }
  function askHoldings() {                          // 点了「AI 持仓分析」：排进信号助手的后台，马上回；结果过两秒来取
    return act(async () => {
      await api('ai/holdings', {});
      const h = aiState(AI_HOLDINGS);
      h.open = true;
      h.pending = h.pending.concat(['holdings']);
      await loadAi(AI_HOLDINGS);
    });
  }

  function portfolioView() {
    const P = state.pf, U = pfUI;
    const parts = {};                               // 行情来了整个换掉的那几块（里面没有输入框）
    const paint = () => {
      const now = state.pf;
      parts.acts.replaceChildren(...pfActs());
      parts.asset.replaceChildren(...pfAssets(now));
      parts.table.replaceChildren(...pfTable(now));
      parts.list.replaceChildren(...pfLists(now));
      parts.ai.replaceChildren(...(ai.get(AI_HOLDINGS).open ? [aiPanel({ symbol: AI_HOLDINGS })] : []));
      if (parts.numbers) parts.numbers();
    };
    const card = el('section', { class: 'menu-card ths-pf' }, el('div', { class: 'card-head' }, el('span', { class: 'card-title', text: '模拟持仓' })),
      parts.acts = el('div', { class: 'ths-pf-acts' }), parts.asset = el('div', { class: 'ths-pf-asset' }), parts.table = el('div', { class: 'ths-pt', role: 'table', 'aria-label': '持仓' }));
    if (U.resetOpen) card.append(pfReset());
    card.append(pfTrade(parts), parts.list = el('div', { class: 'ths-pf-list' }), parts.ai = el('div', { class: 'ths-pf-ai' }),
      el('div', { class: 'ths-pf-foot' },
        el('span', { class: 'ths-tip', text: '一律到价才成交：买入挂单等卖一不到或等于限价，卖出挂单等买一高于或等于限价，成交价就是委托价；收盘后下的单，开盘到了价才成交。不在自选里的股票，下单后自动加进自选。' }),
        mini('重置', () => { U.resetOpen = !U.resetOpen; U.capital = String(state.pf.capital); drawBody(); }, U.resetOpen ? 'ths-danger' : '')));
    pfLive = async (quote) => {                     // 每隔几秒：代码框里那只的盘口重新要一份，然后只换数字
      if (view !== 'watch' || !state || !state.pf) return;
      if (quote) {
        U.quote = quote;
        pfPriceDefault();
      } else if (U.quote) {
        const want = U.quote.symbol;
        try {
          const fresh = await api('portfolio/quote', { symbol: want });
          if (U.quote && U.quote.symbol === want) U.quote = fresh;
        } catch (e) { /* 这一回没要到：先留着上一份 */ }
      }
      if (view === 'watch' && state && state.pf) paint();
    };
    paint();
    if (!U.quote && !U.text) {                      // 头一回打开：接着看持仓里市值最大的那只（没有持仓就看上回看过的）
      const first = P.positions.length ? P.positions[0].symbol : remember(PF_SAVED);
      if (first) {
        U.text = first.slice(2);
        api('portfolio/quote', { symbol: first }).then((q) => pfLive(q)).catch(() => {});     // 查不到就算了，框里的代码还在
      }
    }
    return card;
  }

  function pfActs() {                               // 板块上的三个按钮：AI 持仓分析（开关开着才排）、看 AI 分析（有过分析才出来）、让小猫说一遍
    const on = !!(state.ai && state.ai.on), h = aiState(AI_HOLDINGS), mark = (state.aiBadges || {})[AI_HOLDINGS] || {};
    const row = [];
    if (mark.pending) row.push(el('span', { class: 'ths-ai ths-ai-think', text: 'AI 分析中' }));
    if (on) row.push(mini('AI 持仓分析', () => askHoldings(), 'ths-ai-ask'));
    if ((on || h.items.length || h.open) && (h.items.length || h.open || mark.unread)) {
      row.push(mini(h.open ? '收起 AI 分析' : '看 AI 分析', () => { h.open = !h.open; if (h.open) loadAi(AI_HOLDINGS); else drawBody(); }));
    }
    row.push(mini('让小猫说一遍', () => act(async () => { await api('portfolio/say', {}); say('让小猫说一遍模拟持仓今天的盈亏（空仓就不说）。', 'ok'); })));
    return row;
  }

  function pfAssets(P) {                            // 资产概况：四个钱的数两列，盈亏两行整行（带百分比）
    const row = (label, text, tone, tip) => el('div', { class: 'ths-asset', title: tip || '' }, el('span', { text: label }), el('span', { class: tone || '', text }));
    return [row('总资产', yuan(P.total), '', '初始资金 ' + yuan(P.capital) + '。总资产 = 可用资金 + 挂单冻结 + 总市值'),
      row('可用资金', yuan(P.available), '', P.frozen > 0 ? '另有 ' + yuan(P.frozen) + ' 元被买入挂单占着，撤单就退回来' : ''),
      row('总市值', yuan(P.market), '', '手里的股票按现价算值多少'),
      row('挂单冻结', yuan(P.frozen), P.frozen > 0 ? UP : '', '买入挂单占着的资金（含手续费）'),
      el('div', { class: 'ths-asset ths-wide', title: '总资产比初始资金多了还是少了' }, el('span', { text: '总盈亏' }),
        el('span', { class: colored(P.pnl), text: withPct(P.pnl, P.pnlPct) })),
      el('div', { class: 'ths-asset ths-wide', title: '今天总资产的变化：手里的股票相对昨天收盘的涨跌，加上今天买卖赚的' }, el('span', { text: '当日盈亏' }),
        el('span', { class: colored(P.day), text: withPct(P.day, P.dayPct) }))];
  }

  function pfTable(P) {                             // 持仓表：六列。一只股票整行跟着它自己的总盈亏上色——赚了全红、亏了全绿（2026-12-15 用户的规矩，和行情页一样红涨绿跌）。
    if (!P.positions.length) return [el('div', { class: 'ths-muted', text: P.orders.length ? '还没有持仓，下面挂着单。' : '还没有持仓。在下面买入，或者点「登记已有持仓」把手里已有的登进来。' })];
    const cell = (first, second, tip) => el('div', { class: 'ths-pc', role: 'cell', title: tip || '' },
      el('span', { text: first }), el('span', { text: second }));
    const head = (first, second) => el('span', { class: 'ths-pc', role: 'columnheader' },     // 表头一列最多四个字，断行断在斜杠那儿
      el('span', { text: first }), second ? el('br') : null, second ? el('span', { text: second }) : null);
    const rows = [el('div', { class: 'ths-ptr ths-pthead', role: 'row' },
      head('名称'), head('成本', '现价'), head('持仓', '可用'), head('市值'), head('盈亏'), head('当日', '盈亏'))];
    for (const p of P.positions) {
      const held = p.available < p.shares, why = held ? '（今天买的明天才能卖，或者有卖出挂单占着）' : '';
      rows.push(el('div', { class: 'ths-ptr' + colored(p.pnl), role: 'row', title: p.name + '（' + p.symbol.slice(2) + '）：点一下，卖出页签切到这只', onclick: () => pfPick(p) },
        el('div', { class: 'ths-pc ths-pfirst', role: 'cell' }, el('span', { class: 'ths-pname', text: p.name }), el('span', { class: 'ths-pcode', text: p.symbol.slice(2) })),
        cell(yuan(p.cost), priceText(p.price), '成本 ' + yuan(p.cost) + '，现价 ' + priceText(p.price) + '（' + pctText(p.pct) + '）'),
        cell(String(p.shares), (held ? '可' : '') + String(p.available), '持仓 ' + p.shares + ' 股，现在能卖 ' + p.available + ' 股' + why),
        cell(tight(p.market), '', '市值 ' + yuan(p.market) + ' 元'),
        cell(tightSign(p.pnl), pctText(p.pnlPct), '盈亏 ' + signed(p.pnl) + ' 元（' + pctText(p.pnlPct) + '）'),
        cell(tightSign(p.day), pctText(p.dayPct), '当日盈亏 ' + signed(p.day) + ' 元（' + pctText(p.dayPct) + '）')));
    }
    return rows;
  }

  function pfLists(P) {                             // 挂单、今日成交
    const out = [], today = todayText(), head = (text) => el('div', { class: 'ths-subhead', text });
    const side = (s) => el('span', { class: 'ths-pf-side ' + (s === 'buy' ? UP : DOWN), text: s === 'buy' ? '买入' : '卖出' });
    const when = (t) => (t.slice(0, 10) === today ? '' : t.slice(5, 10) + ' ') + t.slice(11);
    if (P.orders.length) {
      out.push(head('挂单（到了价才成交，不撤一直有效）'));
      for (const o of P.orders) {
        out.push(el('div', { class: 'ths-pf-row' },
          el('div', { class: 'ths-pf-line' }, side(o.side), el('span', { class: 'ths-pf-name', text: o.name }),
            el('span', { text: yuan(o.price) + ' × ' + o.shares + ' 股' }),
            mini('撤单', () => act(async () => { await api('portfolio/cancel', { id: o.id }); say('撤单了。', 'ok'); }))),
          el('div', { class: 'ths-pf-line ths-tip' }, el('span', { text: when(o.time) + ' 挂的，' + (o.side === 'buy' ? '占着 ' + yuan(o.amount) + ' 元' : '占着 ' + o.shares + ' 股') }))));
      }
    }
    if (P.trades.length) {
      out.push(head('今日成交'));
      for (const t of P.trades) {
        out.push(el('div', { class: 'ths-pf-row' },
          el('div', { class: 'ths-pf-line' }, t.kind === 'entry' ? el('span', { class: 'ths-pf-side', text: '登记' }) : side(t.side),
            el('span', { class: 'ths-pf-name', text: t.name }), el('span', { text: yuan(t.price) + ' × ' + t.shares + ' 股' }),
            el('span', { class: 'ths-tip', text: t.fee ? '费 ' + yuan(t.fee) : '不收费' })),
          el('div', { class: 'ths-pf-line ths-tip' }, el('span', { text: when(t.time) + (t.kind === 'entry' ? ' 登记的，' + (t.day_bought === today ? '今天买入的' : t.day_bought + ' 买入的') : ' 成交的') }))));
      }
    }
    return out;
  }

  function pfBook(pick) {                           // 五档：卖五 … 卖一、买一 … 买五，最好的紧挨着中间。点一行，限价就填那个价
    const head = el('span', { class: 'ths-bktime' }), rows = [];
    const box = el('div', { class: 'ths-book' }, el('div', { class: 'ths-bkhead' }, el('span', { text: '五档 · 量(手)' }), head));
    for (const [side, index, label] of PF_BOOK) {
      const price = el('span', { class: 'ths-bkp' }), volume = el('span', { class: 'ths-bkv' });
      const row = el('button', { class: 'ths-bk', type: 'button', onclick: () => { const p = Number(row.dataset.v); if (p > 0) pick(p); } },
        el('span', { class: 'ths-bkl', text: label }), price, volume);
      rows.push({ side, index, row, price, volume });
      box.append(row);
    }
    box.show = (q) => {                             // 换一份行情。价按相对昨收上色（红涨绿跌）；量是手，这家行情源不给就是空的
      const stamp = q ? String(q.time || '').trim() : '';     // "20261215 15:00:03"（腾讯）或 "2026-12-15 15:00:03"（新浪）
      const day = stamp.slice(0, 10).replace(/[^0-9]/g, '');
      const old = day.length === 8 && day !== todayText().replace(/-/g, '');
      head.textContent = q ? (old ? day.slice(4, 6) + '-' + day.slice(6, 8) + ' ' : '') + (q.watching ? '' : '收盘 ') + stamp.slice(-8) : '';
      for (const r of rows) {
        const level = q ? (q[r.side] || [])[r.index] : null, p = level ? level[0] : null;
        r.row.dataset.v = p > 0 ? String(p) : '';
        r.row.disabled = !(p > 0);
        r.row.title = p > 0 ? '点一下，限价填 ' + priceText(p) : '';
        r.price.textContent = p > 0 ? priceText(p) : '--';
        r.price.className = 'ths-bkp' + (p > 0 && q ? colored(p - q.prev) : '');
        r.volume.textContent = level && level[1] !== null && level[1] !== undefined ? volText(level[1]) : '';
      }
    };
    return box;
  }

  function pfTrade(parts) {                         // 交易面板：买入、卖出两个页签；代码、限价、数量、可买（可卖）、便捷按钮；右边是五档
    const U = pfUI, buy = U.tab === 'buy';
    const code = input('股票代码，比如 600900', U.text, '要买卖的股票代码');
    code.classList.add('ths-pf-code');
    code.addEventListener('input', () => { U.text = code.value; });
    code.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); act(() => pfLookup('trade')); } });
    const quoteLine = el('div'), can = el('div', { class: 'ths-tip ths-pf-can' }), amounts = el('div', { class: 'ths-tip ths-pf-num' });
    const price = input(buy ? '买入限价' : '卖出限价', U.price, buy ? '买入限价' : '卖出限价'), shares = input('多少股', U.shares, '买卖多少股');
    price.id = 'ths-pf-price';
    shares.id = 'ths-pf-shares';
    const book = pfBook((p) => { price.value = U.price = priceText(p); numbers(); });
    price.addEventListener('input', () => { U.price = price.value; numbers(); });
    shares.addEventListener('input', () => { U.shares = shares.value; numbers(); });
    shares.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); submit.click(); } });
    const numbers = () => {                        // 限价、数量、行情变了：五档、可买多少、金额、手续费都跟着算
      const q = U.quote, p = Number(U.price), count = Math.floor(Number(U.shares)), side = buy ? 'buy' : 'sell';
      const priced = U.price.trim() !== '' && p > 0, sized = U.shares.trim() !== '' && count > 0, free = q ? canSell(q.symbol) : 0;
      book.show(q);
      quoteLine.replaceChildren(pfQuoteLine(q));
      if (buy) can.textContent = priced ? '可买 ' + canBuy(p).toLocaleString('zh-CN') + ' 股' + (canBuy(p) ? '' : '（可用资金不够买一手）') : '填了限价，才知道按这个价能买多少股';
      else can.textContent = q ? '可卖 ' + free.toLocaleString('zh-CN') + ' 股' + (free ? '' : '（今天买的明天才能卖）') : '查一只有持仓的股票，才知道能卖多少';
      amounts.replaceChildren(el('div', { class: 'ths-pf-pair' },
        el('span', { text: '金额 ' + (priced && sized ? yuan(p * count) : '--') }),
        el('span', { text: '手续费约 ' + (priced && sized ? yuan(feeOf(side, p, count)) : '--') })),
        q && q.limitUp ? el('div', { text: '跌停 ' + priceText(q.limitDown) + ' · 涨停 ' + priceText(q.limitUp) }) : null);
    };
    const parts4 = el('div', { class: 'ths-pf-parts' }, ...PF_PARTS.map(([ratio, label]) => mini(label, () => {
      let most = 0, why = '';                       // 买入按可用资金算成整手；卖出按能卖的算，全仓就是全卖（零头也卖掉）
      if (buy) {
        const all = Number(U.price) > 0 ? canBuy(Number(U.price)) : 0;
        most = Math.floor(all * ratio / 100) * 100;
        why = !(Number(U.price) > 0) ? '先填限价，才能算能买多少' : all ? '按可用资金算，这个仓位不到一手' : '可用资金不够买一手';
      } else {
        most = ratio === 1 ? free0() : Math.floor(free0() * ratio / 100) * 100;
        why = U.quote ? '这只现在能卖的不够' : '先查一只有持仓的股票';
      }
      if (!most) { say(why, 'err'); drawTop(); return; }
      U.shares = String(most);
      shares.value = U.shares;
      numbers();
    })));
    const free0 = () => (U.quote ? canSell(U.quote.symbol) : 0);
    const submit = el('button', { class: 'fishing-cta-btn ths-pf-submit', type: 'button', onclick: () => {
      if (!U.quote) { say('先在代码框里回车（或者点「查询」），查出这只的行情。', 'err'); drawTop(); return; }
      return act(async () => {                    // 合不合规矩由信号助手那边判（整手、资金够不够、涨跌停价），不像话的原因原样报在这儿
        const o = (await api('portfolio/order', { symbol: U.quote.symbol, side: U.tab, price: U.price.trim(), shares: U.shares.trim() })).order;
        U.shares = '';
        say('挂上单了：' + (o.side === 'buy' ? '买入 ' : '卖出 ') + o.name + ' ' + yuan(o.price) + ' × ' + o.shares + ' 股，等到了价成交。', 'ok');
      });
    } }, buy ? '买入（模拟）' : '卖出（模拟）');
    parts.numbers = numbers;
    numbers();
    return el('div', { class: 'ths-pf-panel' },
      el('div', { class: 'ths-inline ths-pf-tabs' },
        seg('seg-2', [['buy', '买入'], ['sell', '卖出']], () => U.tab, (id) => { U.tab = id; pfPriceDefault(); U.shares = ''; drawBody(); }),
        mini('登记已有持仓', () => { U.entryOpen = !U.entryOpen; drawBody(); }, U.entryOpen ? 'ths-pinned' : '')),
      el('div', { class: 'ths-inline' }, code, mini('查询', () => act(() => pfLookup('trade')))),
      quoteLine,
      el('div', { class: 'ths-pf-grid' },
        el('div', { class: 'ths-pf-form' },
          el('div', { class: 'setting-row' }, el('label', { class: 'setting-label', for: price.id, text: '限价' }), price),
          el('div', { class: 'setting-row' }, el('label', { class: 'setting-label', for: shares.id, text: '数量' }), shares, el('span', { class: 'ths-unit', text: '股' })),
          can, parts4, amounts, submit),
        book),
      U.entryOpen ? pfEntry() : null);
  }

  function pfEntry() {                              // 登记已有持仓：以前买的，等不到那个价，直接算已经拿着（按成本价占资金，不收手续费）
    const U = pfUI, q = U.entryQuote;
    const code = input('股票代码，比如 600900', U.entryText, '要登记的股票代码');
    code.addEventListener('input', () => { U.entryText = code.value; });
    code.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); act(() => pfLookup('entry')); } });
    const cost = input('买入时的成本价', U.entryPrice, '买入的成本价'), count = input('多少股', U.entryShares, '登记多少股');
    const day = input('', U.entryDay || todayText(), '买入日期', 'date');
    cost.id = 'ths-pf-cost';
    count.id = 'ths-pf-count';
    day.id = 'ths-pf-day';
    cost.addEventListener('input', () => { U.entryPrice = cost.value; });
    count.addEventListener('input', () => { U.entryShares = count.value; });
    day.addEventListener('input', () => { U.entryDay = day.value; });
    return el('div', { class: 'ths-pf-entry' },
      el('div', { class: 'ths-subhead', text: '登记已有持仓' }),
      el('div', { class: 'ths-inline' }, code, mini('查询', () => act(() => pfLookup('entry')))),
      pfQuoteLine(q),
      el('div', { class: 'setting-row' }, el('label', { class: 'setting-label', for: cost.id, text: '成本价' }), cost),
      el('div', { class: 'setting-row' }, el('label', { class: 'setting-label', for: count.id, text: '股数' }), count, el('span', { class: 'ths-unit', text: '股' })),
      el('div', { class: 'setting-row' }, el('label', { class: 'setting-label', for: day.id, text: '买入日期' }), day),
      el('div', { class: 'ths-btns ths-even' }, mini('登记', () => {
        if (!q) { say('先在代码框里回车（或者点「查询」），查出这只的行情。', 'err'); drawTop(); return; }
        return act(async () => {                  // 100 股整数倍、资金够不够、日期对不对，都由信号助手那边判
          const name = q.name, paid = U.entryPrice.trim(), n = U.entryShares.trim();
          await api('portfolio/entry', { symbol: q.symbol, price: paid, shares: n, day: U.entryDay || todayText() });
          U.entryOpen = false;
          U.entryPrice = U.entryShares = '';
          say('登记了：' + name + ' 成本 ' + paid + ' × ' + n + ' 股。', 'ok');
        });
      })));
  }

  function pfReset() {                              // 重置：清空持仓、挂单、成交记录，换一笔初始资金
    const U = pfUI;
    const capital = input('初始资金，比如 100000', U.capital, '初始资金');
    capital.addEventListener('input', () => { U.capital = capital.value; });
    return el('div', { class: 'ths-pf-entry' },
      el('div', { class: 'ths-subhead', text: '重置模拟持仓' }),
      el('div', { class: 'ths-tip', text: '清空持仓、挂单、成交记录，换成下面这笔初始资金（1000 到 10 亿）。只是模拟，不碰真实的股票。' }),
      el('div', { class: 'ths-inline' }, capital,
        mini('确认重置', () => act(async () => { await api('portfolio/reset', { capital: U.capital.trim() }); U.resetOpen = false; say('模拟持仓重置了。', 'ok'); }), 'ths-danger'),
        mini('取消', () => { U.resetOpen = false; drawBody(); })));
  }

  // ---------- 指标 ----------
  function picker() {
    const watch = state.watchlist;
    if (!watch.length) return el('div', { class: 'wardrobe-status-msg', text: '自选库是空的，先到「自选」里添一只，才能试算。' });
    if (!watch.some((w) => w.symbol === symbol)) symbol = watch[0].symbol;
    const select = el('select', { class: 'lang-select', id: 'ths-symbol', 'aria-label': '用哪一只来试算' });
    for (const w of watch) select.append(el('option', { value: w.symbol, text: (w.name || w.symbol) + '（' + w.symbol + '）', selected: w.symbol === symbol }));
    select.addEventListener('change', () => {
      symbol = select.value;
      remember('ths.symbol', symbol);
      trial = null;                  // 上次的结果是另一只的
      drawBody();
    });
    return el('div', { class: 'setting-row' }, el('label', { class: 'setting-label', for: 'ths-symbol', text: '试算用' }), wrap(select));
  }

  function trialBox() {
    if (!trial) return null;
    let lines;
    if (trial.kind === 'indicator' && trial.groups) {
      lines = [];                                     // 一个周期一组，组合做法下每组前面标上是哪个周期的
      for (const g of trial.groups) {
        const head = g.scope ? '【' + g.scope + '】' : '';
        for (const o of g.outputs) lines.push(head + o.name + ' = ' + (o.value === null ? '—' : o.value.toFixed(3)));
        lines.push(...g.signals.map((text) => head + text));
      }
    } else if (trial.kind === 'indicator') {
      lines = trial.outputs.map((o) => o.name + ' = ' + (o.value === null ? '—' : o.value.toFixed(3))).concat(trial.signals);
    } else {
      lines = trial.lines || ['规则：' + trial.describe, '最近成立的日子：' + (trial.dates.length ? trial.dates.join('  ') : '没有'),
        '最新这根 K 线上：' + (trial.latest ? '成立' : '不成立')];
      if (trial.daily) lines = ['这条规则的条件里有换手率、量比、成交额：整条按日线算，天数按交易日算。'].concat(lines);   // 周线、月线做法里
    }
    return el('div', { class: 'wardrobe-status-msg ths-trial', role: 'status', text: [trial.title, trial.name + '（' + trial.symbol + '）'].concat(lines).join('\n') });
  }

  function runTrial(name, payload) {
    if (!state.watchlist.length) { say('自选库是空的，先到「自选」里添一只，才能试算。', 'err'); drawTop(); return; }
    return act(async () => { trial = await api('trial/' + name, payload); });
  }

  function indicatorsView() {
    const box = el('div', { class: 'ths-view' }, picker(), trialBox());
    const groups = [['内置指标', state.library.filter((x) => x.builtin)], ['自己添加的', state.library.filter((x) => !x.builtin)]];
    for (const [label, list] of groups) {
      if (!list.length) continue;
      const card = el('section', { class: 'menu-card' }, title(label));
      for (const ind of list) {
        const on = state.enabled.includes(ind.name);
        const row = el('div', { class: 'ths-item' },
          toggle(ind.name, on, ind.desc + (ind.error ? '\n公式有问题：' + ind.error : ''), () => act(() => api('indicators/enabled', {
            names: on ? state.enabled.filter((n) => n !== ind.name) : state.enabled.concat([ind.name]) }))),
          el('div', { class: 'ths-btns' },
            ind.error ? null : mini('试算', () => { trial = null; runTrial('indicator', { name: ind.name, symbol }); }),
            ind.mine ? mini('编辑', () => { indEdit = { old: ind.name }; drawBody(); scrollEditor(); }) : null,
            ind.mine ? dangerButton('ind:' + ind.name, () => api('indicators/delete', { name: ind.name })) : null));
        if (ind.error) row.append(el('span', { class: 'ths-err', text: '公式有问题' }));
        card.append(row);
        // 「设置」页的“内置解释”开着：内置指标的说明直接写在卡片上（不用鼠标悬停）；关着就只在名字上悬停才看得到
        if (state.explain && ind.builtin && ind.desc) card.append(el('div', { class: 'ths-sig', text: ind.desc }));
        // 这个指标会出哪些信号，一眼看得到。同花顺的指标大多只画线：没有信号的写明只看数值（BIAS、ATR 这类没有公认的阈值）；
        // 换手率、量比、成交额只有日线上有数，什么做法都按日线算。「提醒」页勾了它的也标出来
        card.append(el('div', { class: 'ths-sig', text: '信号：' + (ind.signals.length ? ind.signals.join('、') : '无（只看数值）')
          + (ind.basic ? ' ｜ 按日线算' : '') + (ind.alert ? ' ｜ 「提醒」页勾了，出信号就提醒' : '') }));
      }
      box.append(card);
    }
    box.append(screensCard());
    if (screenEdit) box.append(screenEditor());
    else box.append(el('button', { class: 'fishing-cta-btn', type: 'button', onclick: () => { screenEdit = screenDraft(null); drawBody(); scrollEditor(); } }, '+ 新建选股'));
    if (indEdit) box.append(indicatorEditor());
    else box.append(el('button', { class: 'fishing-cta-btn', type: 'button', onclick: () => { indEdit = { old: null }; drawBody(); scrollEditor(); } }, '+ 添加自定义指标'));
    box.append(el('div', { class: 'ths-tip', text: '勾上的指标，它的信号出现在行情卡片的「最新信号」和“此刻成立”里，写成“指标·信号”；小猫唠嗑技术面时也只引用这里的指标。规则里用到的指标不受勾选影响。' }));
    box.append(el('div', { class: 'ths-tip', text: '「提醒」页的「指标提醒」里只有这儿勾了的指标：想要哪个的信号一出就提醒，先在这儿勾上它，再去那儿勾。'
      + '这儿取消勾选，那边的勾选跟着取消；刚勾上的默认不提醒。' }));
    return box;
  }

  function scrollEditor() {
    const card = body.querySelector('.ths-editor');
    if (card) card.scrollIntoView({ block: 'nearest' });
  }

  function indicatorEditor() {
    const old = indEdit.old;
    const data = state.library.find((x) => x.name === old) || {};
    const name = input('指标名称，比如：主力动向', data.name || '', '名称');
    const desc = input('一句话说明（可以不填）', data.desc || '', '说明');
    const source = el('textarea', { class: 'ths-area', spellcheck: 'false', 'aria-label': '同花顺公式', placeholder: PLACEHOLDER });
    source.value = data.source || '';
    return el('section', { class: 'menu-card ths-editor' }, title(old ? '编辑指标' : '添加自定义指标'),
      name, desc, title('同花顺公式'), source,
      el('div', { class: 'ths-btns ths-even' },
        el('button', { class: 'fishing-cta-btn', type: 'button', onclick: () => act(async () => {
          await api('indicators/save', { name: name.value, desc: desc.value, source: source.value, old });
          indEdit = null;
          say('已保存', 'ok');
        }) }, '保存'),
        mini('取消', () => { indEdit = null; drawBody(); })));
  }

  // ---------- 选股 ----------
  function screenDraft(d) {
    // 编辑一份选股时的全部字段：都记在 draft 里，画一遍又一遍也不丢打的字
    return d ? { old: d.name, name: d.name, desc: d.desc, source: d.source, period: d.period, adjust: d.adjust,
      bars: d.bars, start: d.start, end: d.end, exclude: (d.exclude || []).slice() }
      : { old: null, name: '', desc: '', source: '', period: 'day', adjust: 'qfq', bars: 400, start: '', end: '', exclude: ['ST'] };
  }

  function screenSummary(d) {
    const S = state.screens || {};
    const P = Object.fromEntries(S.periods || []), A = Object.fromEntries(S.adjusts || []);
    const bits = [P[d.period] || d.period, A[d.adjust] || d.adjust, d.bars + ' 根',
      d.start || d.end ? (d.start || '开头') + ' 到 ' + (d.end || '最新') : '到最新'];
    if (d.exclude && d.exclude.length) bits.push('剔除' + d.exclude.join('、'));
    return bits.join(' · ') + (d.signals && d.signals.length ? ' · 条件：' + d.signals.join('、') : '');
  }

  function screenProgress(prog) {
    const pct = prog.total ? Math.round(prog.done * 100 / prog.total) : 0;
    return el('div', { class: 'ths-screen-progress' },
      el('div', { class: 'ths-screen-ptext', text: '正在选「' + prog.name + '」：已扫 ' + prog.done + ' / ' + prog.total
        + '，命中 ' + prog.hits + (prog.failed ? '，取不到 ' + prog.failed + ' 只' : '') }),
      el('div', { class: 'ths-bar' }, el('div', { class: 'ths-bar-in', style: 'width:' + pct + '%' })),
      el('div', { class: 'ths-tip', text: '第一次跑要给每只取一遍K线，几千只要十几分钟；之后走缓存，几秒就完。' }),
      el('div', { class: 'ths-btns' }, mini('取消', () => act(async () => api('screen/cancel')))));
  }

  function screenResult(d) {
    const L = d.last, rows = L.rows || [], inWatch = new Set(state.watchlist.map((w) => w.symbol));
    const box = el('div', { class: 'ths-screen' });
    const bits = [L.at, '扫 ' + L.total + ' 只，命中 ' + L.hits + ' 只' + (L.hits > rows.length ? '，列前 ' + rows.length : '')];
    if (L.failed) bits.push('取不到 ' + L.failed + ' 只');
    if (L.cancelled) bits.push('中途取消');
    box.append(el('div', { class: 'ths-sig', text: bits.join(' · ') }));
    if (!rows.length) {
      box.append(el('div', { class: 'ths-sig', text: L.hits ? '命中的都没挤进前十。' : '一只都不命中。' }));
      return box;
    }
    const tbl = el('table', { class: 'ths-screen-rows' });
    tbl.append(el('tr', null, el('th', null), el('th', { text: '代码' }), el('th', { text: '名称' }),
      el('th', { text: '现价' }), el('th', { text: '今日涨跌' })));
    for (const r of rows) {
      const already = inWatch.has(r.symbol);
      const cb = el('input', { type: 'checkbox', 'aria-label': '勾选加入自选 ' + r.symbol, disabled: already, title: already ? '已经在自选里' : '' });
      cb.checked = screenUI.checked.has(r.symbol);
      cb.addEventListener('change', () => { if (cb.checked) screenUI.checked.add(r.symbol); else screenUI.checked.delete(r.symbol); });
      tbl.append(el('tr', null,
        el('td', null, cb),
        el('td', { text: r.symbol }),
        el('td', { text: r.name + (already ? '（已在自选）' : '') }),
        el('td', { text: r.price === null || r.price === undefined ? '—' : String(r.price) }),
        el('td', { class: r.pct > 0 ? 'ths-up' : r.pct < 0 ? 'ths-down' : 'ths-flat',
          text: r.pct === null || r.pct === undefined ? '—' : (r.pct > 0 ? '+' : '') + r.pct.toFixed(2) + '%' })));
    }
    box.append(tbl);
    box.append(el('div', { class: 'ths-btns' },
      mini('勾选加入自选', () => act(async () => {
        const syms = Array.from(screenUI.checked);
        if (!syms.length) { say('先在结果里勾上几只', 'err'); drawTop(); return; }
        await api('screen/watch', { symbols: syms });
        screenUI.checked.clear();
        say('已加入自选', 'ok');
      }))));
    return box;
  }

  function screensCard() {
    const S = state.screens || {};
    const head = title('选股指标');
    head.append(el('span', { class: 'card-chip', text: '沪深A股' }));
    const card = el('section', { class: 'menu-card' }, head);
    if (S.progress && S.progress.running) card.append(screenProgress(S.progress));
    if (S.progress && S.progress.error) card.append(el('div', { class: 'ths-sig', text: S.progress.error }));
    const defs = S.defs || [];
    if (!defs.length) card.append(el('div', { class: 'ths-sig',
      text: '还没有选股。新建一个：粘一段同花顺/通达信公式（比如布林带突破），选好周期，点「选股」就是它替你把全部沪深A股翻一遍，命中的直接列在这儿。' }));
    for (const d of defs) {
      card.append(el('div', { class: 'ths-item' },
        el('span', { class: 'ths-screen-name', text: d.name }),
        el('div', { class: 'ths-btns' },
          d.error ? null : mini('选股', () => act(async () => { await api('screen/run', { name: d.name }); startScreenPoll(); })),
          d.error ? null : mini('测试', () => act(async () => { trial = await api('screen/test', { name: d.name, symbol }); })),
          mini('编辑', () => { screenEdit = screenDraft(d); drawBody(); scrollEditor(); }),
          dangerButton('scr:' + d.name, () => api('screen/delete', { name: d.name })))));
      card.append(el('div', { class: 'ths-sig', text: screenSummary(d) + (d.error ? '\n公式有问题：' + d.error : '') }));
      if (d.last) card.append(screenResult(d));
    }
    return card;
  }

  function screenEditor() {
    const d = screenEdit;
    const S = state.screens || {};
    const name = input('选股名称，比如：布林带突破下沿', '', '名称');
    name.value = d.name;
    name.addEventListener('input', () => { d.name = name.value; });
    const desc = input('一句话说明（可以不填）', '', '说明');
    desc.value = d.desc;
    desc.addEventListener('input', () => { d.desc = desc.value; });
    const source = el('textarea', { class: 'ths-area', spellcheck: 'false', 'aria-label': '选股公式', placeholder: PLACEHOLDER });
    source.value = d.source;
    source.addEventListener('input', () => { d.source = source.value; });
    const start = input('开始日期（可留空）', '', '开始', 'date');
    start.value = d.start;
    start.addEventListener('change', () => { d.start = start.value; });
    const end = input('结束日期（留空=最新）', '', '结束', 'date');
    end.value = d.end;
    end.addEventListener('change', () => { d.end = end.value; });
    const excl = (kind, label) => {
      const cb = el('input', { type: 'checkbox', id: 'ths-scr-' + kind });
      cb.checked = d.exclude.includes(kind);
      cb.addEventListener('change', () => {
        d.exclude = cb.checked ? d.exclude.concat(kind) : d.exclude.filter((x) => x !== kind);
      });
      return el('label', { class: 'ths-check', for: 'ths-scr-' + kind }, cb, el('span', { text: label }));
    };
    const row = (label, ...controls) => el('div', { class: 'setting-row' }, el('label', { class: 'setting-label', text: label }), ...controls);
    return el('section', { class: 'menu-card ths-editor' }, title(d.old ? '编辑选股' : '新建选股'),
      name, desc,
      title('选股公式（同花顺/通达信写法）'), source,
      row('选股范围', el('span', { class: 'card-chip', text: 'A股 · 沪深（不含北交所）' })),
      row('剔除名单', excl('ST', 'ST'), excl('自选', '自选里的')),
      row('选股周期', seg('seg-' + Math.min(6, Math.max(2, (S.periods || []).length || 3)), S.periods || [],
        () => d.period, (v) => { d.period = v; })),
      row('复权方式', seg('seg-2', S.adjusts || [], () => d.adjust, (v) => { d.adjust = v; })),
      row('K线数量', seg('seg-3', (S.barChoices || [280, 400, 700]).map((b) => [String(b), b + ' 根']),
        () => String(d.bars), (v) => { d.bars = Number(v); })),
      row('时间段', el('div', { class: 'ths-dates' }, start, end)),
      el('div', { class: 'ths-tip', text: '命中 = 时间段最后一根 K 线上条件成立（和通达信选股一个意思）；要“区间里出现过”，公式里自己写 EXIST(条件,N)。周线、月线、季线、年线由日线合成，根数不够时按拿得到的算。头一回全市场选股要现取 K 线（约一两分钟，之后就是秒级）。' }),
      el('div', { class: 'ths-btns ths-even' },
        el('button', { class: 'fishing-cta-btn', type: 'button', onclick: () => act(async () => {
          await api('screen/save', { name: d.name, desc: d.desc, source: d.source, period: d.period, adjust: d.adjust,
            bars: d.bars, start: d.start, end: d.end, exclude: d.exclude, old: d.old });
          screenEdit = null;
          say('已保存', 'ok');
        }) }, '保存'),
        mini('取消', () => { screenEdit = null; drawBody(); })));
  }

  function startScreenPoll() {
    clearInterval(screenUI.poll);
    screenUI.poll = setInterval(async () => {
      let st = null;
      try { st = await api('screen/status'); } catch (e) { return; }   // 这一下没问上：等下个节拍
      if (state && state.screens) state.screens.progress = st;
      if (!st.running) {
        clearInterval(screenUI.poll);
        screenUI.poll = null;
        await refresh();                     // 跑完了：拿最终结果（写在这个选股名下的 last）
        return;
      }
      if (view === 'indicators' && !busy) drawBody();
    }, 1500);
  }

  function startJobsPoll() {              // 补档/导出：跑着的时候 1.5 秒问一回进度，画在「K线数据」卡里
    clearInterval(jobsUI.poll);
    jobsUI.poll = setInterval(async () => {
      let j = null;
      try { j = await api('data/jobs'); } catch (e) { return; }   // 这一下没问上：等下个节拍
      jobsUI.archive = j.archive;
      jobsUI.export = j.export;
      if (!(j.archive && j.archive.running) && !(j.export && j.export.running)) {
        clearInterval(jobsUI.poll);
        jobsUI.poll = null;
        drawBody();                      // 跑完了：把最后那行结果（保存到哪儿了/补到哪天了）画出来
        return;
      }
      if (view === 'settings' && !busy) drawBody();
    }, 1500);
  }

  // ---------- 卡片折叠：所有页面的卡片都能像 KuroCat 自己的面板那样收起、展开 ----------
  function applyFolds() {
    if (!body) return;
    body.querySelectorAll('.menu-card').forEach((card) => {
      const head = card.firstElementChild;
      if (!head || !head.classList.contains('card-head')) return;      // 没有卡片头的零散卡片不折
      const label = head.querySelector('.card-title');
      if (!label || !label.textContent.trim()) return;
      const key = 'ths.fold.' + view + '.' + label.textContent.trim();
      card.classList.toggle('ths-folded', remember(key) === '1');
      head.classList.add('ths-foldable');
      head.addEventListener('click', (e) => {
        if (e.target.closest('button, input, select, a, label')) return;
        remember(key, card.classList.toggle('ths-folded') ? '1' : '0');
      });
    });
  }

  // ---------- 规则 ----------
  function defaultValid(side) {
    const entry = state.sides.find((s) => s.id === side);
    return entry ? entry.valid : 0;
  }

  function effectText(side, days) {                 // 方向和天数管什么，一句话说清。跟着现在的做法变：做中长线是“3 根周 K 线内”
    const label = (state.labels || {})[side] || side;
    const W = state.validWords || { count: '个交易日', lead: '规则成立后', only: '规则成立的那天' };
    if (!(Number.isInteger(days) && days >= 0 && days <= state.validMax)) return '有效天数要是 0 到 ' + state.validMax + ' 之间的整数。';
    return days > 0
      ? W.lead + ' ' + days + ' ' + W.count + '内，这只股票在行情里都标成「' + label + '」。'
      : '只在' + W.only + '，这只股票在行情里标成「' + label + '」。';
  }

  function modeCard() {                              // 「总信号」：上面是下拉框，右边是刷新；选了就生效，小猫播报一遍
    const pick = MODE() || state.modes[0];
    const select = el('select', { class: 'lang-select', id: 'ths-mode', 'aria-label': '总信号' },
      ...state.modes.map(([id, text]) => el('option', { value: id, text, selected: id === pick[0] })));
    select.addEventListener('change', () => settle(async () => {
      await api('mode', { mode: select.value });
      say(state.monitoring ? '已切换，小猫马上播报一遍' : '已切换', 'ok');
    }));
    const refresh = el('button', { class: 'sub-action-btn ths-refresh', type: 'button', title: '刷新全局状态', 'aria-label': '刷新全局状态', onclick: () => settle(async () => {
      await api('mode', { mode: state.mode, refresh: true });
      say(state.monitoring ? '已刷新，小猫马上播报一遍' : '已刷新', 'ok');
    }) }, refreshIcon());
    return el('section', { class: 'menu-card ths-total' }, title('总信号'),
      el('div', { class: 'setting-row ths-mode-row' }, wrap(select), refresh),
      el('div', { class: 'ths-tip', text: pick[2] }));      // 风险提示在页面的最底下，每个子页都有（footnote）
  }

  // 战法：几套信号（买入+卖出+准备入场……）整包换着用。激活哪套，小猫按哪套盯盘，
  // 自选的回溯（信号历史、盈亏、胜率）整包按它重算。每套一块，展开看信号、块里建信号。
  function stratBadge() {                 // 战法回溯的成绩：赚的股票数/有信号总收益的股票数（胜率%）
    const st = state.strategies && state.strategies.stats;
    if (!st || !st.stocks) return null;
    return badge(st.rate >= 50 ? 'buy' : 'reduce', st.wins + '/' + st.stocks + ' 只（' + st.rate + '%）',
      '这套战法在「信号周期测算」选的周期里回溯下来：自选里做过信号、有信号总收益的 ' + st.stocks + ' 只股票，'
      + st.wins + ' 只的总收益是赚的。赚的股票过半标红，不过半标绿。');
  }

  function strategyBlocks() {             // 一套战法一块：头上是名字＋激活中；点开看每条信号、块里建信号
    const S = state.strategies;
    const blocks = S.list.map((strat) => {
      const active = !!strat.active;
      const head = el('div', { class: 'card-head' },
        el('span', { class: 'card-title', text: strat.name }),
        // 头右侧的激活开关：开一个自动关掉别的；总得有一套激活，激活着的这个点了不动
        el('button', { class: 'toggle-row' + (active ? ' is-on' : ''), type: 'button', role: 'switch',
          'aria-checked': String(active), style: 'width:auto;flex:0 0 auto;margin:0',
          title: active ? '这套正激活着。总得有一套激活：要换，去开别的战法的开关。'
                        : '点一下整套激活：小猫改按它盯盘，回溯整包重算；原来激活的那套自动停。',
          onclick: active ? null : () => act(async () => {
            await api('strategy/switch', { name: strat.name });
            say('已激活「' + strat.name + '」，信号历史、盈亏、胜率都按它重算了', 'ok');
          }) }, track()));
      const rows = [
        el('div', { class: 'ths-sig',
          text: '信号：' + (strat.rules.length
            ? strat.rules.map((r) => r.name + '（' + (r.sideLabel || r.side) + '）').join('、')
            : '还没有，点下面的「新建信号」加。') }),
        el('div', { class: 'ths-item' }, stratBadge(),
          dangerButton('strategy:' + strat.name, () => api('strategy/delete', { name: strat.name }))),
        el('div', { class: 'ths-tip',
          text: active ? '激活中：小猫按这套盯盘，回溯按它算；改信号马上生效。'
                       : '没激活：改在档里；开了头上的开关，整套换上来、回溯重算。' }),
      ];
      strat.rules.forEach((rule, index) => {
        const label = rule.sideLabel || rule.side;
        rows.push(el('div', { class: 'ths-item' },
          toggle(rule.name || '（没有名字）', rule.enabled !== false, active ? (rule.enabled !== false ? '点一下停用' : '点一下启用') : '',
            active ? () => act(() => api('rules/toggle', { index, on: rule.enabled === false })) : null),
          badge(rule.side, label, '这条信号成立时，这只股票在行情里标成「' + label + '」。')));
        rows.push(el('div', { class: 'ths-btns' },
          active ? mini('试算', () => { trial = null; runTrial('rule', { rule, symbol }); }) : null,
          mini('编辑', () => openRule(index, strat.name)),
          dangerButton('srule:' + strat.name + ':' + index, () => active
            ? api('rules/delete', { index })
            : api('strategy/rule-delete', { name: strat.name, index }))));
      });
      rows.push(el('div', { class: 'ths-btns' },
        mini('+ 新建信号', () => openRule(-1, strat.name))));
      return el('section', { class: 'menu-card' }, head, ...rows);   // 行要一个个展开传，整个数组塞进去会被拼成文字
    });
    const name = input('新战法的名字，比如：均线战法', stratUI.name, '新战法的名字');
    name.maxLength = 30;
    name.addEventListener('input', () => { stratUI.name = name.value; });
    blocks.push(el('section', { class: 'menu-card' }, title('新建战法'),
      el('div', { class: 'ths-btns' },
        name,
        mini('新建', () => act(async () => {
          await api('strategy/new', { name: stratUI.name.trim() });
          stratUI.name = '';
          say('空战法建好并激活了：展开它，把信号一条条加进来', 'ok');
        }))),
      el('div', { class: 'ths-tip', text: '建的是空战法，建好马上激活；原来那套整套存着，随时点「激活」切回来。' })));
    return blocks;
  }

  function rulesView() {
    const box = el('div', { class: 'ths-view' }, picker(), trialBox());
    if (state.modes) box.append(modeCard());         // 信号助手还没更新到带「总信号」的那一版：没有这一项，页面和原来一样
    box.append(el('section', { class: 'menu-card' }, title('方向'),
      el('div', { class: 'ths-tip', text: '内置的建议买入 / 准备入场 / 建议卖出能改名换色，不能删；自己建的能改也能删（有规则在用的先改那些规则的方向）。' }),
      el('div', { class: 'ths-btns' },
        mini('管理方向', () => openSideForm(true)))));
    if (sideForm && !ruleEdit) box.append(sideFormCard(null));   // 不进规则编辑也能改方向、删自己建的方向（不能 append null：会画出"null"两个字）
    if (state.strategies) {                          // 战法：一套一块（旧版信号助手没有这一项，页面还是原来的规则卡）
      box.append(...strategyBlocks());
      if (ruleEdit) box.append(ruleEditor());        // 信号编辑卡：从哪个战法块里点开的就存回哪套
      return box;
    }
    if (!state.rules.length) box.append(el('div', { class: 'wardrobe-status-msg', text: '还没有规则。每只自选归到哪一档，全看这里的规则：哪条最近成立过、还在有效期内，行情里就标成那条规则的方向；都没有就是先观望。' }));
    state.rules.forEach((rule, index) => {
      const on = rule.enabled !== false;
      const label = rule.sideLabel || rule.side;
      box.append(el('section', { class: 'menu-card' },
        el('div', { class: 'ths-item' },
          toggle(rule.name || '（没有名字）', on, on ? '点一下停用' : '点一下启用',
            () => act(() => api('rules/toggle', { index, on: !on }))),
          badge(rule.side, label, '规则成立时，这只股票在行情里标成「' + label + '」。' + (rule.effect || ''))),
        el('div', { class: 'ths-muted', text: rule.describe }),
        el('div', { class: 'ths-tip', text: rule.effect }),
        // 条件里有换手率、量比、成交额的规则：周线、月线做法里整条按日线算（那三项只有日线上有数），要说明白
        rule.daily ? el('div', { class: 'ths-tip', text: '这条规则的条件里有换手率、量比、成交额：按日线算，提醒的名字后面标着“日线”，有效期按做法那根 K 线数。' }) : null,
        el('div', { class: 'ths-btns' },
          mini('试算', () => { trial = null; runTrial('rule', { rule, symbol }); }),
          mini('编辑', () => openRule(index)),
          dangerButton('rule:' + index + ':' + rule.name, () => api('rules/delete', { index })))));
    });
    box.append(ruleEdit ? ruleEditor() : el('button', { class: 'fishing-cta-btn', type: 'button', onclick: () => openRule(-1) }, '+ 新建规则'));
    return box;
  }

  function openRule(index, stratName) {
    const strat = stratName && state.strategies
      ? state.strategies.list.find((s) => s.name === stratName) : null;
    const list = strat ? strat.rules : state.rules;
    const r = index >= 0 ? list[index] : null;
    const usable = state.library.filter((x) => !x.error);
    const side = r && r.side ? r.side : 'buy';
    ruleEdit = {
      index, strategy: strat ? strat.name : null, name: r ? r.name : '', side,
      valid: r && Number.isInteger(r.valid) ? r.valid : defaultValid(side),
      validTouched: !!r,                          // 新建的规则：换个方向，天数跟着换成那个方向的默认值，手动改过之后就不跟了
      note: (r && r.note) || '', expr0: r ? r.expr : '',     // 手写规则的说明：表达式没改，保存时就留着
      conds: r ? (r.conds || []).map((c) => Object.assign({}, c)) : [],     // 拷一份：没点保存就取消，原规则不能变
      combine: (r && r.combine) || 'all', expr: r ? r.expr : '', errors: [],
      pick: { indicator: usable.length ? usable[0].name : '', signal: usable.length ? usable[0].signals[0] || '' : '', days: 1 },
      ui: null,
    };
    trial = null;
    drawBody();
    scrollEditor();
    if (!r) edit(regen); else validateRule();
  }

  function draft() {
    const R = ruleEdit;
    const rule = { name: R.name.trim(), side: R.side, valid: R.valid, expr: R.expr.trim(), combine: R.combine,
      conds: R.conds.map((c) => Object.assign({}, c)) };
    if (R.note && rule.expr === R.expr0.trim()) rule.note = R.note;
    return rule;
  }

  async function regen() {                          // 点选的条件一变，就用它们重写表达式
    const R = ruleEdit;
    R.expr = R.conds.length ? (await api('expr', { conds: R.conds, combine: R.combine })).expr : '';
    if (ruleEdit === R && R.ui) R.ui.expr.value = R.expr;
  }

  function validateRule() {                         // 边输入边校验；慢半拍再问，免得每敲一个字发一次请求
    clearTimeout(validateTimer);
    validateTimer = setTimeout(async () => {
      const R = ruleEdit;
      if (!R) return;
      let errors;
      try { errors = (await api('rules/validate', { rule: draft() })).errors; } catch (e) { errors = [(e && e.message) || String(e)]; }
      if (ruleEdit !== R || !R.ui) return;
      R.errors = errors;
      R.ui.hint.replaceChildren(...(errors.length ? errors : ['表达式可以用。']).map((line) => el('div', { text: line })));
      R.ui.hint.classList.toggle('ths-hide', !errors.length && !R.expr.trim());
      R.ui.hint.dataset.kind = errors.length ? 'err' : 'ok';
      R.ui.save.disabled = errors.length > 0;
    }, 200);
  }

  function condLabel(c) {
    const days = Number(c.days) || 1;
    return c.indicator + ' · ' + c.signal + (days > 1 ? '（' + days + ' ' + (state.unit || '日') + '内）' : '');
  }

  function ruleEditor() {
    const R = ruleEdit;
    const usable = state.library.filter((x) => !x.error);
    const name = input('规则名称，比如：放量突破', R.name, '规则名称');
    name.addEventListener('input', () => { R.name = name.value; validateRule(); });

    const indicator = el('select', { class: 'lang-select', id: 'ths-indicator', 'aria-label': '指标' });
    const signal = el('select', { class: 'lang-select', id: 'ths-signal', 'aria-label': '信号' });
    const days = input('', String(R.pick.days), '最近几日内', 'number');
    days.classList.add('ths-days');
    days.setAttribute('min', '1');
    days.setAttribute('max', String(state.daysMax));
    days.setAttribute('step', '1');
    const takeDays = () => {                         // 先原样记下，加上条件的时候再夹回范围里（见下面）
      const n = Number(days.value);
      R.pick.days = days.value.trim() !== '' && Number.isFinite(n) ? n : 0;
    };
    days.addEventListener('input', takeDays);
    const step = (delta) => {
      takeDays();
      R.pick.days = Math.min(state.daysMax, Math.max(1, R.pick.days + delta));
      days.value = String(R.pick.days);
    };

    const effect = el('div', { class: 'ths-tip' });       // "规则成立后 5 个交易日内，这只股票在行情里都标成「准备入场」"
    const valid = input('', String(R.valid), '成立后几天内都算', 'number');
    valid.classList.add('ths-days');
    valid.setAttribute('min', '0');
    valid.setAttribute('max', String(state.validMax));
    valid.setAttribute('step', '1');
    const showEffect = () => { effect.textContent = effectText(R.side, R.valid); };
    const takeValid = () => {                        // 先原样记下：超范围、空着的留给校验去报，别悄悄换成别的数
      const n = Number(valid.value);
      R.valid = valid.value.trim() !== '' && Number.isFinite(n) ? n : -1;
      R.validTouched = true;
      showEffect();
    };
    valid.addEventListener('input', () => { takeValid(); validateRule(); });
    const stepValid = (delta) => {                   // 点加减：框里原来是不对的数的话，夹回范围里再数
      takeValid();
      R.valid = Math.min(state.validMax, Math.max(0, R.valid + delta));
      valid.value = String(R.valid);
      showEffect();
      validateRule();                               // 框里原来是不对的数：校验的报错要跟着消掉
    };
    showEffect();
    const fillSignals = () => {
      const ind = usable.find((x) => x.name === R.pick.indicator) || usable[0];
      const names = ind ? ind.signals : [];
      if (!names.includes(R.pick.signal)) R.pick.signal = names[0] || '';
      signal.replaceChildren(...(names.length ? names.map((s) => el('option', { value: s, text: s, selected: s === R.pick.signal }))
        : [el('option', { value: '', text: ind ? '（这个指标没有信号，只看数值）' : '' })]));   // BIAS、ATR 这类只画线的：选不了条件
      if (ind) R.pick.indicator = ind.name;
    };
    indicator.replaceChildren(...usable.map((x) => el('option', { value: x.name, text: x.name, selected: x.name === R.pick.indicator })));
    fillSignals();
    indicator.addEventListener('change', () => { R.pick.indicator = indicator.value; R.pick.signal = ''; fillSignals(); });
    signal.addEventListener('change', () => { R.pick.signal = signal.value; });

    const conds = el('div', { class: 'ths-conds' });
    const drawConds = () => {
      conds.replaceChildren(...R.conds.map((c, i) => el('div', { class: 'ths-cond' },
        el('span', { text: condLabel(c) }),
        el('button', { type: 'button', title: '去掉这个条件', 'aria-label': '去掉这个条件', onclick: () => change(() => R.conds.splice(i, 1)) }, '×'))));
      if (!R.conds.length) conds.append(el('div', { class: 'ths-tip', text: '还没有条件。' }));
    };
    const change = (mutate) => edit(async () => {    // 条件一变：表达式跟着重写
      mutate();
      await regen();
      if (ruleEdit !== R) return;
      drawConds();
      validateRule();
    });

    const expr = el('textarea', { class: 'ths-area', spellcheck: 'false', 'aria-label': '公式表达式',
      placeholder: '比如："量能.倍量" AND "MACD.金叉"' });
    expr.value = R.expr;
    expr.addEventListener('input', () => { R.expr = expr.value; validateRule(); });
    const hint = el('div', { class: 'wardrobe-status-msg ths-hint ths-hide', role: 'status' });
    const save = el('button', { class: 'fishing-cta-btn', type: 'button', onclick: () => act(async () => {
      const rule = draft();                         // 试一遍校验，等它回来了再保存（按钮灰着的时候点不动）
      R.errors = (await api('rules/validate', { rule })).errors;
      if (R.errors.length) throw new Error(R.errors.join('\n'));
      if (R.strategy && state.strategies && R.strategy !== state.strategies.active) {
        await api('strategy/rule-save', { name: R.strategy, rule, index: R.index });   // 存进没激活的那套：档里改，不动现在盯盘的账
        ruleEdit = null;
        say('已存进「' + R.strategy + '」（这套还没激活，点它上面的「激活」整套换上来）', 'ok');
        return;
      }
      await api('rules/save', { rule, index: R.index });
      ruleEdit = null;
      say('已保存', 'ok');
    }) }, '保存');
    R.ui = { expr, hint, save };
    if (!usable.length) {
      indicator.replaceChildren(el('option', { value: '', text: '（指标广场里没有能用的指标）' }));
      signal.replaceChildren(el('option', { value: '', text: '' }));
    }
    drawConds();

    return el('section', { class: 'menu-card ths-editor' }, title(R.index >= 0 ? '编辑信号' : '新建信号'),
      R.strategy ? el('div', { class: 'ths-tip', text: '存进战法「' + R.strategy + '」。' }) : null,
      name,
      title('方向'),
      el('div', { class: 'ths-sides', role: 'radiogroup', 'aria-label': '方向' },
        ...state.sides.map((s) => {                        // 色点标签：选中的那个用它的颜色填满，多了自己换行
          const on = s.id === R.side;
          return el('button', { class: 'ths-chip' + (on ? ' is-on' : ''), type: 'button', role: 'radio', 'aria-checked': String(on),
            style: '--c:' + s.color, onclick: () => {
              if (R.side === s.id) return;
              R.side = s.id;
              if (!R.validTouched) {                     // 新建的规则还没手动改过天数：跟着这个方向的默认值走
                R.valid = defaultValid(s.id);
                valid.value = String(R.valid);
              }
              showEffect();
              drawBody();
            } }, el('span', { class: 'ths-dot', 'aria-hidden': 'true' }), s.label);
        })),
      el('div', { class: 'ths-btns' },
        mini('+ 新方向', () => openSideForm(false)),
        mini('编辑', () => openSideForm(true))),
      sideForm ? sideFormCard(R) : null,
      el('div', { class: 'setting-row ths-valid-row' },
        el('span', { class: 'setting-label', text: '成立后' }),
        el('div', { class: 'ths-stepper ths-valid' },
          mini('−', () => stepValid(-1), 'ths-step'), valid, mini('+', () => stepValid(1), 'ths-step')),
        el('span', { class: 'setting-label', text: (state.validWords || {}).row || '个交易日内都算' })),
      effect,
      title('点选条件'),
      el('div', { class: 'setting-row' }, el('label', { class: 'setting-label', for: 'ths-indicator', text: '指标' }), wrap(indicator)),
      el('div', { class: 'setting-row' }, el('label', { class: 'setting-label', for: 'ths-signal', text: '信号' }), wrap(signal)),
      el('div', { class: 'ths-tip', text: '这个信号在最近几' + (state.unit || '日') + '内出现过就算条件成立（1 = ' + (state.unit && state.unit !== '日' ? '当根 K 线' : '当天') + '）。' }),
      el('div', { class: 'ths-grid2' },
        el('div', { class: 'ths-stepper' },
          mini('−', () => step(-1), 'ths-step'), days, mini('+', () => step(1), 'ths-step')),
        mini('＋ 加上这个条件', () => {
          if (!R.pick.indicator || !R.pick.signal) return;
          takeDays();
          R.pick.days = Math.min(state.daysMax, Math.max(1, R.pick.days));     // 框里写着不对的数：夹回来，让人看到用的到底是几
          days.value = String(R.pick.days);
          const cond = { indicator: R.pick.indicator, signal: R.pick.signal, days: R.pick.days };
          change(() => R.conds.push(cond));
        })),
      conds,
      seg('seg-2', COMBINE, () => R.combine, async (id) => { R.combine = id; await regen(); validateRule(); }),
      title('公式表达式'),
      expr,
      hint,
      el('div', { class: 'ths-btns ths-even' }, save,
        mini('取消', () => { ruleEdit = null; drawBody(); })));
  }

  // ---------- 方向：新建一个，或者给已有的改名、换色 ----------
  function openSideForm(editing) {                    // 规则编辑里「+ 新方向」「编辑」：在方向下面原地展开一个小表单
    // pick：改哪一个（'' = 编辑时还没挑）；null 是新建。新建的先给它挑一个别的方向还没用的颜色，只填名字也能存
    const taken = (state.sides || []).map((s) => s.color);
    sideForm = editing ? { pick: '', name: '', color: '', error: '' }
      : { pick: null, name: '', color: (state.colors || []).find((c) => !taken.includes(c)) || '', error: '' };
    drawBody();
    const card = body.querySelector('.ths-side-form');
    if (card) card.scrollIntoView({ block: 'nearest' });
  }

  function sideFormCard(R) {
    const F = sideForm;
    const known = state.sides.find((s) => s.id === F.pick) || null;
    const fresh = F.pick === null;                     // 新建
    const name = input(fresh ? '名字，比如：回调低吸' : '换个叫法', F.name, '方向的名称');
    name.id = 'ths-side-name';
    name.maxLength = state.nameMax || 8;
    name.addEventListener('input', () => { F.name = name.value; F.error = ''; });
    const card = el('section', { class: 'menu-card ths-editor ths-side-form' }, title(fresh ? '新方向' : '编辑方向'));
    if (!fresh) {
      const select = el('select', { class: 'lang-select', id: 'ths-side-pick', 'aria-label': '改哪一个方向' },
        el('option', { value: '', text: '改哪一个…', selected: !known }),
        ...state.sides.map((s) => el('option', { value: s.id, text: s.label, selected: s.id === F.pick })));
      select.addEventListener('change', () => {        // 挑一个要改的：它的名字和颜色填进来
        const s = state.sides.find((x) => x.id === select.value) || null;
        sideForm = { pick: select.value, name: s ? s.label : '', color: s ? s.color : '', error: '' };
        drawBody();
      });
      card.append(el('div', { class: 'setting-row' }, el('label', { class: 'setting-label', for: 'ths-side-pick', text: '方向' }), wrap(select)));
    }
    if (known || fresh) {
      card.append(el('div', { class: 'setting-row' }, el('label', { class: 'setting-label', for: 'ths-side-name', text: '名称' }), name));
      card.append(el('div', { class: 'setting-row ths-color-row' }, el('span', { class: 'setting-label', text: '颜色' }),
        el('div', { class: 'ths-swatches', role: 'radiogroup', 'aria-label': '颜色' },
          ...(state.colors || []).map((c, i) => {
            const on = c === F.color, word = COLOR_NAMES[i] || c;
            return el('button', { class: 'ths-swatch' + (on ? ' is-on' : ''), type: 'button', role: 'radio', 'aria-checked': String(on),
              style: '--c:' + c, title: word, 'aria-label': word, onclick: () => { F.color = c; F.error = ''; drawBody(); } });
          }))));
      if (!fresh && known.builtin) card.append(el('div', { class: 'ths-tip', text: '这个是内置的方向：能改名、换色，不能删。' }));
      if (F.error) card.append(el('div', { class: 'ths-err-text ths-sig', role: 'alert', text: F.error }));
    }
    const buttons = el('div', { class: 'ths-btns ths-even' });
    if (known || fresh) {
      buttons.append(el('button', { class: 'fishing-cta-btn', type: 'button', onclick: () => act(async () => {
        const text = name.value.trim();
        let saved;
        try {
          saved = (await api('sides/save', { side: { id: known ? known.id : null, name: text, color: F.color } })).sides
            .find((s) => (known ? s.id === known.id : s.label === text));
        } catch (e) {                               // 名字太长、重名、没挑颜色：写在表单里，别让人滚到顶上找
          if (sideForm === F) { F.error = (e && e.message) || String(e); drawBody(); }
          return;
        }
        if (!saved) throw new Error('信号助手没把这个方向存上');
        if (R) {
          R.side = saved.id;
          if (!R.validTouched) R.valid = saved.valid;   // 新建的规则还没手动改过天数：跟着这个方向的默认值走
        }
        sideForm = null;
        say(known ? '已保存' : (R ? '建好了，这条规则的方向就是它' : '建好了'), 'ok');
      }) }, known ? '保存' : '用这个方向'));
    }
    if (known && !known.builtin) {
      buttons.append(dangerButton('side:' + known.id, async () => {
        await api('sides/delete', { id: known.id });
        if (R && R.side === known.id) {              // 这条规则正用着它：先回到建议买入，让人再挑一个
          R.side = 'buy';
          if (!R.validTouched) R.valid = defaultValid('buy');
        }
        sideForm = null;
        say('已删除', 'ok');
      }, '删除', '确认删除？'));
    }
    buttons.append(mini('取消', () => { sideForm = null; drawBody(); }));
    card.append(buttons);
    return card;
  }

  // ---------- 提醒 ----------
  function slider(name, tip, steps, current, save) {
    /* KuroCat 外观页里调大小的那种滑条：档位在 steps 里（[值, 叫法]），拖的时候只改字，松手才存。 */
    const max = steps.length - 1;
    const badge = el('span', { class: 'ths-value' });
    const at = () => Math.max(0, steps.findIndex(([value]) => value === current));
    const show = () => { badge.textContent = steps[Number(range.value)][1]; };
    const fill = () => range.style.setProperty('--pct', (Number(range.value) / max * 100).toFixed(1) + '%');
    const range = el('input', { class: 'scale-slider', type: 'range', min: '0', max: String(max), step: '1',
      value: String(at()), 'aria-label': name });
    fill();
    show();
    range.addEventListener('input', () => { fill(); show(); });
    range.addEventListener('change', () => settle(() => save(steps[Number(range.value)][0])));
    return el('div', { class: 'scale-slider-wrap' },
      el('div', { class: 'card-head' }, el('span', { class: 'card-title', text: name }), badge),
      range,
      el('div', { class: 'scale-ticks' }, el('span', { text: steps[0][1] }), el('span', { text: steps[max][1] })),
      el('div', { class: 'ths-tip', text: tip }));
  }

  function faceRow(label, kind, action, expressions, demo, tone) {
    const select = el('select', { class: 'lang-select', 'aria-label': label },
      ...expressions.map(([id, text]) => el('option', { value: id, text, selected: id === action })));
    select.addEventListener('change', () => settle(async () => {
      await api('remind/face', { kind, action: select.value });
      if (demo && select.value) await api('remind/try', { action: select.value });   // 平时的那几档：存的时候小猫自己就换好了
    }));
    const row = el('div', { class: 'setting-row' }, el('span', { class: 'setting-label', text: label }),
      el('div', { class: 'select-wrap ths-select-wrap ths-pick' }, select, chevron()));
    if (tone === undefined) return row;                // 信号助手还没更新到带气泡颜色的那一版：只有表情
    // 气泡的颜色另起一行，下拉框和上面那个对齐（名字、表情、气泡三个挤在一行，菜单里放不下，名字会被截成“建议…”）
    const bubble = el('select', { class: 'lang-select', 'aria-label': label + '的气泡颜色' },
      ...TONES.map(([id, text]) => el('option', { value: id, text, selected: id === tone })));
    bubble.addEventListener('change', () => settle(() => api('remind/bubble', { kind, tone: bubble.value })));
    return el('div', { class: 'ths-face' }, row,
      el('div', { class: 'setting-row' }, el('span', { class: 'setting-label ths-tone-label', text: '气泡' }),
        el('div', { class: 'select-wrap ths-select-wrap ths-tone-pick' }, bubble, chevron())));
  }

  function remindView() {
    const R = state.remind;
    const box = el('div', { class: 'ths-view' });

    const gaps = el('section', { class: 'menu-card' },
      slider('多久检查一次新信号', '盘中每隔这么久算一遍新信号；这一遍没有新信号，小猫就唠一句（盘面、技术面）。行情页的价格照旧几秒一刷。',
        R.checkSteps, R.check, (value) => api('remind', { check: value })),
      el('div', { class: 'card-divider' }),
      slider('同一条信号隔多久再提醒', '提醒过之后，这几个交易日里它再成立也不重复提醒；当天的收盘确认照发。',
        R.repeatSteps, R.repeat, (value) => api('remind', { repeat: value })));
    if (R.closedChatSteps) gaps.append(el('div', { class: 'card-divider' }),   // 信号助手还没更新到带这一项的那一版：不画
      slider('非盘中多久唠嗑一句', '午休、收盘后、周末、夜里，隔这么久说一句：某只自选的技术面、盘面、闲话。',
        R.closedChatSteps, R.closedChat, (value) => api('remind', { closedChat: value })));
    box.append(gaps);

    if (state.schedule) box.append(timingCard());      // 「取数和提醒」：从「设置」页搬到这儿
    if (R.holdings) box.append(el('section', { class: 'menu-card' },   // 模拟持仓的盈亏提醒：单独一个模块（盯真实持仓的人常看这个）
      toggle('持仓盈亏提醒', R.holdings.on, '', () => settle(() => api('remind', { holdings: !R.holdings.on }))),
      el('div', { class: 'ths-tip', text: '「自选」页模拟持仓的盈亏：开着的话，盘中每隔下面这么久，小猫说一遍今天赚了多少、几个点、哪几只赚了哪几只亏了；赚了恭喜一句，亏了宽慰一句。数字和上回一样就不重复，空仓不说，午休不说，不弹系统通知。' }),
      slider('盘中多久说一遍', '两次提醒至少隔这么久。收盘后的总结不受它管：跟在盘后复盘后面说。',
        R.holdings.steps, R.holdings.minutes, (value) => api('remind', { holdingsMinutes: value }))));
    box.append(el('section', { class: 'menu-card' },
      toggle('闲聊唠嗑', R.chat, '', () => settle(() => api('remind', { chat: !R.chat }))),
      el('div', { class: 'ths-tip', text: '开着：启动后打个招呼；盘中每检查一遍、没有新信号就唠一句；午休、收盘后、周末隔一阵说一句技术面。关掉：只剩定时播报和信号提醒。' }),
      R.windows === undefined ? null : el('div', { class: 'card-divider' }),   // 信号助手还没更新到带这个开关的那一版：不画
      R.windows === undefined ? null : toggle('Windows 通知', R.windows, '',
        () => settle(() => api('remind', { windows: !R.windows }))),
      R.windows === undefined ? null : el('div', { class: 'ths-tip',
        text: '开着：信号提醒和定时播报除了小猫头顶的气泡，还会弹一条 Windows 系统通知（带提示音，会留在操作中心里；config.ini 里配了的手机推送也一起发）。关掉：只剩小猫自己的气泡，桌面清静了。' })));

    const faces = el('section', { class: 'menu-card' },
      title('表情联动'),
      el('div', { class: 'ths-tip', text: '来提醒的时候做一次；平时跟着整体情况走，情况变了才换。选完小猫会示范一下。' }));
    if (R.tones) faces.append(el('div', { class: 'ths-tip', text: '气泡的颜色跟着方向走：建议买入、准备入场红色字条，建议减仓绿色，当日大跌红色，指标提醒和自己建的方向白色。'
      + 'KuroCat 的字条自带图标（红色 ❌、绿色 ✅、黄色 ⏳），嫌别扭就把那一档选成白色。' }));
    faces.append(el('div', { class: 'card-divider' }), title('来提醒的时候'));
    for (const [kind, label] of R.alertKinds) faces.append(faceRow(label, kind, R.faces[kind], R.expressions, true, R.bubbles ? R.bubbles[kind] : undefined));
    faces.append(el('div', { class: 'card-divider' }), title('平时（没有提醒的时候）'));
    for (const [kind, label] of R.restKinds) faces.append(faceRow(label, kind, R.faces[kind], R.expressions, false));
    const now = R.restKinds.find(([kind]) => kind === R.mood);
    if (now) {
      const doing = R.expressions.find(([id]) => id === R.faces[now[0]]);
      faces.append(el('div', { class: 'ths-tip', text: '现在的情况：' + now[1] + (doing && doing[0] ? '，小猫' + doing[1] : '') + '。' }));
    }
    if (R.faces.state_down === 'sleep') {
      faces.append(el('div', { class: 'ths-tip', text: '「大盘在下跌状态」选的是瞌睡：这段时间它会一直睡，被鼠标碰醒了过一会儿再睡。嫌烦就把那一档改成"不做表情"。' }));
    }
    box.append(faces);

    // 「指标提醒」里只有「指标」页勾了的指标（on_page）：那儿没勾的不用，也就不提醒。R.alertIndicators 本身也只算两边都勾着的
    const names = R.alertIndicators;
    const onPage = state.library.filter((x) => state.enabled.includes(x.name));
    const usable = onPage.filter((x) => !x.error && x.signals.length);
    const picks = el('section', { class: 'menu-card' }, title('指标提醒'),
      el('div', { class: 'ths-tip', text: '这里只有「指标」页勾了的指标。勾上的，它的信号一出现就提醒你，自己添加的也算。已经写进规则的信号不用再勾，会重复提醒。'
        + '想要别的指标也提醒，先到「指标」页勾上它。' }));
    if (R.basics) picks.append(el('div', { class: 'ths-tip', text: R.basics.join('、') + '只有日线上有数：不管「总信号」里选的是哪种做法，它们都按日线算（不是做短线的话，提醒的名字后面标着“日线”）。今天的数盘中在变，收盘后定格。' }));
    if (!onPage.length) picks.append(el('div', { class: 'ths-tip', text: '「指标」页一个指标都没勾：这里没有可勾的，指标信号都不提醒。' }));
    if (usable.length) {
      picks.append(el('div', { class: 'ths-btns ths-even' }, mini(names.length ? '全部取消' : '能用的全勾上', () => settle(() => api('remind/indicators', {
        names: names.length ? [] : usable.map((x) => x.name) })))));
    }
    for (const mine of [false, true]) {
      const list = onPage.filter((x) => x.mine === mine);
      if (!list.length) continue;
      if (mine) picks.append(title('自己添加的'));
      for (const ind of list) {
        const on = names.includes(ind.name);
        const why = ind.error ? '公式有问题，先到「指标」页改好：' + ind.error
          : ind.signals.length ? [ind.desc, '信号：' + ind.signals.join('、')].filter(Boolean).join('\n')
            : '这个指标里没有信号（没有 DRAWTEXT，也没有结果为真假的输出线），勾了也不会提醒。';
        const row = toggle(ind.name, on, why, () => settle(() => api('remind/indicators', {
          names: on ? names.filter((n) => n !== ind.name) : names.concat([ind.name]) })));
        row.disabled = !usable.some((x) => x.name === ind.name);
        picks.append(row);
        if (ind.name === '换手率' && R.turnover !== undefined) picks.append(stepper({     // 换手率那一行下面：门槛
          label: '换手率门槛', value: R.turnover, min: R.turnoverRange[0], max: R.turnoverRange[1], step: 0.5, digits: 2, width: 'ths-turnover',
          note: '%', below: '当天换手率高于它就算「换手率过高」，提醒你。', save: (n) => api('remind/turnover', { value: n }),
          bad: '换手率的门槛要是 ' + R.turnoverRange[0] + ' 到 ' + R.turnoverRange[1] + ' 之间的数' }));
      }
    }
    box.append(picks);

    box.append(el('section', { class: 'menu-card' },
      el('div', { class: 'ths-btns ths-even' },
        dangerButton('quit', () => api('quit', {}), '退出信号助手', '再点一下，确认退出'))));
    return box;
  }

  // ---------- 设置：数据源、其他。「取数和提醒」在「提醒」页（timingCard） ----------
  function idleText() {                               // 不在盯盘的时段：数据是哪一刻的、下一次几点取
    return '现在不取数：' + (state.dataTime ? '数据更新到 ' + state.dataTime : '还没取过数据')
      + (state.nextFetch ? '，下次 ' + state.nextFetch : '');
  }

  function sourceLine(s) {                            // 名单里一个源的近况
    const parts = [];
    if (!s.on) parts.push('没勾：不参与轮动');
    if (!s.builtin) {
      const caps = [s.quote ? '行情' : '', s.kline ? 'K 线' : ''].filter(Boolean).join('、');
      parts.push('自己加的 · ' + s.kindName + '格式' + (caps ? '，能取' + caps : ''));
    }
    if (s.state === 'idle') parts.push('还没用过');
    else if (s.state === 'cool') parts.push(clock(s.at) + ' ' + (s.text || '') + '，歇到 ' + clock(s.until));
    else parts.push('最近一次 ' + clock(s.at) + ' ' + (s.state === 'ok' ? '正常' : '不通：' + (s.text || '')));
    if (s.state !== 'idle') parts.push(s.good ? '今天成了 ' + s.good + ' 次' + (s.bad ? '、没成 ' + s.bad + ' 次' : '') : '今天没成 ' + s.bad + ' 次');
    return parts.join(' · ');
  }

  function testResult(key, data) {                    // 「测一下」：结果留在那一行下面
    return act(async () => { tested = Object.assign({ key }, await api('sources/test', data)); });
  }

  function shown(key) {                               // 这一行该显示的「测一下」结果：通的带点绿，不通的是红的
    return tested && tested.key === key
      ? el('div', { class: 'wardrobe-status-msg ths-trial', 'data-kind': tested.passed === false ? 'err' : 'ok', text: '测一下：' + tested.text }) : null;
  }

  function sourcesCard() {
    const list = state.sources, on = list.filter((s) => s.on);
    const card = el('section', { class: 'menu-card' },
      el('div', { class: 'card-head' }, el('span', { class: 'card-title', text: '数据源' }),
        el('span', { class: 'card-chip', title: '每次请求在勾着的源之间轮流用' }, on.length + ' 个勾着')));
    for (const s of list) {
      card.append(el('div', { class: 'ths-item' },
        toggle(s.name, s.on, s.kindName + '格式' + (s.builtin ? '' : '（自己加的）'), () => settle(() => api('sources/toggle', { id: s.id, on: !s.on }))),
        el('div', { class: 'ths-btns' },
          mini('测一下', () => testResult('source:' + s.id, { kind: s.kind, quote: s.quote, kline: s.kline })),
          dangerButton('source:' + s.id, () => api('sources/delete', { id: s.id })))));
      card.append(el('div', { class: 'ths-tip', text: sourceLine(s) }));
      const result = shown('source:' + s.id);
      if (result) card.append(result);
    }
    const need = [];
    if (!on.some((s) => s.quote)) need.push('行情没有可用的源');
    if (!on.some((s) => s.kline)) need.push('K 线没有可用的源');
    if (need.length) card.append(el('div', { class: 'wardrobe-status-msg', 'data-kind': 'err', text: need.join('，') + '：勾一个，或者在下面添一个。' }));
    card.append(el('div', { class: 'ths-tip', text: '每次请求在勾着的源之间轮流用，哪个不通就跳到下一个；连着两次不通就先歇一会儿，过几分钟再试。' }));
    const missing = state.builtins.some((id) => !list.some((s) => s.id === id));
    card.append(el('div', { class: 'ths-btns' },
      mini(srcUI.open ? '收起' : '＋ 添加数据源', () => { srcUI.open = !srcUI.open; tested = null; drawBody(); }),
      missing ? mini('恢复内置源', () => settle(() => api('sources/restore', {}))) : null));
    return card;
  }

  function sourceForm() {                             // 自己加一个源：格式 + 行情地址 / K 线地址（至少填一个）
    const U = srcUI, need = state.need[U.kind] || {};
    const kind = el('select', { class: 'lang-select', id: 'ths-src-kind', 'aria-label': '格式' },
      ...state.kinds.map(([id, text]) => el('option', { value: id, text, selected: id === U.kind })));
    kind.addEventListener('change', () => { U.kind = kind.value; tested = null; drawBody(); });
    const field = (key, label, cap) => {
      const node = input(((state.sources.find((s) => s.builtin && s.kind === U.kind) || {})[cap]) || '', U[key], label);
      node.addEventListener('input', () => { U[key] = node.value; });
      return node;
    };
    const payload = () => ({ kind: U.kind, name: U.name, quote: U.quote, kline: U.kline });
    return el('section', { class: 'menu-card' }, title('添加数据源'),
      el('div', { class: 'setting-row' }, el('label', { class: 'setting-label', for: 'ths-src-kind', text: '格式' }), wrap(kind)),
      field('name', '名字', 'name'), field('quote', '行情地址', 'quote'), field('kline', 'K 线地址', 'kline'),
      el('div', { class: 'ths-tip', text: '两个地址至少填一个，照着输入框里灰色的样子写。每个地址里要带的占位：行情 ' + (need.quotes || []).join('、') + '；K 线 ' + (need.kline || []).join('、') + '。' }),
      el('div', { class: 'ths-btns ths-even' },
        mini('＋ 添加', () => act(async () => {
          await api('sources/add', payload());
          srcUI = freshSource();
          say('加上了，已经勾上', 'ok');
        })),
        mini('测一下', () => testResult('new', payload()))),
      shown('new'));
  }

  function stepper(o) {                 // 「开盘前 [− 10 +] 分钟」「换手率门槛 [− 15 +] %」这样的小步进器：点加减、改框里的数都直接存
    // o：label、value、min、max、step、digits（留几位小数）、integer（只收整数）、width（整块的宽度类名）、note（紧跟在后面的字）、
    //    below（另起一行的说明）、save、bad（不像话时的提示）
    const field = input('', String(o.value), o.label, 'number');
    field.classList.add('ths-days');
    ['min', 'max', 'step'].forEach((k) => field.setAttribute(k, String(o[k])));
    const tidy = (n) => Number(n.toFixed(o.digits || 0));
    const fine = (n) => Number.isFinite(n) && n >= o.min && n <= o.max && (!o.integer || Number.isInteger(n));
    const take = (delta) => {                         // 点加减：框里是不对的数的话，从现在的设置起步
      const n = Number(field.value);
      const next = tidy(Math.min(o.max, Math.max(o.min, (field.value.trim() !== '' && Number.isFinite(n) ? n : o.value) + delta)));
      field.value = String(next);
      return settle(() => o.save(next));
    };
    field.addEventListener('change', () => {
      const n = Number(field.value);
      if (fine(n)) return settle(() => o.save(tidy(n)));
      field.value = String(o.value);                  // 不像话的数：退回去
      say(o.bad, 'err');
      drawTop();
      if (noteBox && !noteBox.classList.contains('ths-hide')) noteBox.scrollIntoView({ block: 'nearest' });   // 提示条在顶上，滚一下让人看见
    });
    field.addEventListener('keydown', (e) => { if (e.key === 'Enter') field.blur(); });     // 回车也算填好了（失焦时才存）
    const row = el('div', { class: 'setting-row ths-valid-row' },
      el('span', { class: 'setting-label', text: o.label }),
      el('div', { class: 'ths-stepper ' + (o.width || 'ths-minutes') }, mini('−', () => take(-o.step), 'ths-step'), field, mini('+', () => take(o.step), 'ths-step')),
      o.note ? el('span', { class: 'setting-label', text: o.note }) : null);
    return o.below ? el('div', { class: 'ths-step-wrap' }, row, el('div', { class: 'ths-tip', text: o.below })) : row;
  }

  function minutes(label, value, note, save) {       // 「开盘前 [− 10 +] 分钟」
    const max = state.schedule.max;
    return stepper({ label, value, min: 1, max, step: 1, digits: 0, integer: true, note, save, bad: '分钟要是 1 到 ' + max + ' 的整数' });
  }

  function timingCard() {
    const S = state.schedule, save = (fields) => api('schedule', fields);
    return el('section', { class: 'menu-card' }, title('取数和提醒'),
      toggle('盘中提醒', S.intraday, '', () => settle(() => save({ intraday: !S.intraday }))),
      el('div', { class: 'ths-tip', text: '09:25–15:05 盯盘：隔几秒取行情、算信号、提醒。关掉的话盘中完全不取数，只剩盘前和盘后两段。' }),
      el('div', { class: 'card-divider' }),
      toggle('没收盘先提醒', S.unconfirmed, '', () => settle(() => save({ unconfirmed: !S.unconfirmed }))),
      el('div', { class: 'ths-tip', text: '盘中先提醒一次（标着“未确认”），收盘以后再确认一遍。' }),
      el('div', { class: 'card-divider' }),
      toggle('盘前提醒', S.pre, '', () => settle(() => save({ pre: !S.pre }))),
      minutes('开盘前', S.preMinutes, '分钟，' + S.preTime + ' 说一段', (n) => save({ preMinutes: n })),
      el('div', { class: 'ths-tip', text: '开盘前说一段：大盘的集合竞价、按昨天收盘算各只的档、集合竞价里谁动得大。最早 9:15（再早还没有今天的行情）。' }),
      toggle('盘后复盘', S.post, '', () => settle(() => save({ post: !S.post }))),
      minutes('收盘后', S.postMinutes, '分钟，' + S.postTime + ' 说一段', (n) => save({ postMinutes: n })),
      el('div', { class: 'ths-tip', text: '收盘后说一段：大盘、涨跌各几只、收盘确认的信号。过了点太久就不补了，过了复盘的时间就只剩唠嗑。' }),
      el('div', { class: 'card-divider' }),
      el('div', { class: 'ths-tip', text: state.watching ? (state.monitoring ? '正在盯盘：隔几秒取一回行情。' : '现在是交易时段：页面开着就取行情；监控关着，不算信号、不提醒。') : idleText() + '。' }));
  }

  function explainCard() {                            // 「设置」页的「解读」：内置解释的开关（信号助手还没更新到带这一项的那一版：不画）
    if (state.explain === undefined) return null;
    const on = !!state.explain;
    return el('section', { class: 'menu-card' }, title('解读'),
      toggle('内置解释', on, '', () => settle(() => api('settings/explain', { on: !on }))),
      el('div', { class: 'ths-tip', text: (on
        ? '开着：小猫说技术面时，每个内置指标都带一句它此刻说明什么（“DIF 在 DEA 下方，零轴下方，空头走势”），「指标」页也把说明直接写出来。'
        : '关着：小猫只报数字，信号成立的时候才说“指标上算……”。') + '自己添加的指标没有内置解释，可以交给下面的 AI 解读。' }));
  }

  function aiCard() {                                 // 「设置」页的「AI 解读」：开关、服务、接口地址、模型、密钥、测一下、今天的用量
    const A = state.ai;
    if (!aiUI) aiUI = { preset: A.preset, url: A.url, model: A.model, key: '' };     // 头一回、或者刚存过：按信号助手那边的设置来
    const U = aiUI;
    const service = el('select', { class: 'lang-select', id: 'ths-ai-preset', 'aria-label': '服务' },
      ...A.presets.map(([id, text]) => el('option', { value: id, text, selected: id === U.preset })));
    service.addEventListener('change', () => {        // 选了哪家：接口地址和模型换成那家的（还能手改）
      const found = A.presets.find(([id]) => id === service.value);
      U.preset = service.value;
      if (found && found[0] !== 'custom') { U.url = found[2]; U.model = found[3]; }
      aiTest = null;
      drawBody();
    });
    const row = (key, label, placeholder, type) => {  // 一行：名字 + 输入框。输入的字记在 U 里（重画一遍还在）
      const node = input(placeholder, U[key], label, type);
      node.id = 'ths-ai-' + key;
      node.addEventListener('input', () => { U[key] = node.value; });
      return el('div', { class: 'setting-row' }, el('label', { class: 'setting-label', for: node.id, text: label }), node);
    };
    // 存的时候带上填了的新密钥；没填（或者只打了空格）就不带，原来的密钥留着
    const payload = () => Object.assign({ preset: U.preset, url: U.url, model: U.model }, U.key.trim() ? { key: U.key } : {});
    // AI 总开关下面的三个分开关：信号、指标、持仓，各自管各自的时候叫不叫 AI（总开关关着就都不叫）
    const FEED_TIPS = { signal: '出了买入、准备入场、减仓和自己建的方向的信号时解读', indicator: '勾了要提醒的指标出了信号时解读',
      holdings: '每天收盘总结以后分析一遍模拟持仓' };
    const feeds = A.feeds ? el('div', { class: 'ths-feeds' + (A.on ? '' : ' ths-feeds-off') },
      el('span', { class: 'ths-feeds-label', text: '哪些时候叫 AI' }),
      ...Object.keys(A.feeds).map((id) => mini({ signal: '信号', indicator: '指标', holdings: '持仓' }[id] || id,
        () => settle(() => api('ai/settings', { feeds: { [id]: !A.feeds[id] } })), A.feeds[id] ? 'ths-pinned' : ''))) : null;
    return el('section', { class: 'menu-card' }, title('AI 解读'),
      toggle('AI 解读', A.on, '', () => settle(() => api('ai/settings', { on: !A.on }))),
      el('div', { class: 'ths-tip', text: (A.on
        ? '开着：出了信号、勾着的指标有异动时，把这一只的指标数值、内置解释和最近 12 根 K 线发给下面这家服务，让它解读这段数据；'
          + '行情卡片上还有「AI 结合量价解读」。'
        : '关着：不调用。填好下面的服务、模型和 API Key，再打开，才会解读。')
        + '只解释数据、不预测涨跌、不给买卖建议；小猫说的时候角标是「AI 解读」。密钥只存在本机 data/settings.json 里，这里只显示末四位。' }),
      feeds,
      feeds ? el('div', { class: 'ths-tip', text: '三个分开关各自管各自的：' + Object.keys(A.feeds).map((id) => '「' + ({ signal: '信号', indicator: '指标', holdings: '持仓' }[id] || id) + '」' + FEED_TIPS[id]).join('，') + '。「自选」页的「AI 持仓分析」按钮不受它们管，点了就是要点。' }) : null,
      el('div', { class: 'ths-ai-form' },
        el('div', { class: 'setting-row' }, el('label', { class: 'setting-label', for: 'ths-ai-preset', text: '服务' }), wrap(service)),
        row('url', '接口地址', 'https://…/v1', 'text'),
        row('model', '模型', '模型的名字', 'text'),
        row('key', 'API Key', A.hasKey ? '已保存（末四位 ' + A.keyTail + '），要换就输入新的' : '到那家的开放平台申请一个', 'password')),
      el('div', { class: 'ths-btns ths-even' },
        mini('保存', () => act(async () => {
          await api('ai/settings', payload());
          aiUI = aiTest = null;
          say('已保存', 'ok');
        })),
        mini('测一下', () => act(async () => {           // 用卡片上填的（没保存的先存上），发一句极短的话；最长等四十秒
          await api('ai/settings', payload());
          aiUI = null;
          aiTest = await api('ai/test', {});
        })),
        A.hasKey ? mini('删掉密钥', () => settle(async () => { await api('ai/settings', { clearKey: true }); aiUI = aiTest = null; })) : null),
      el('div', { class: 'ths-tip', text: '今天用了 ' + A.used + ' / ' + A.limit + ' 次' + (A.pending.length ? '，正在解读 ' + A.pending.length + ' 只' : '')
        + (A.error ? '。最近一次没成：' + A.error : '') }),
      aiTest ? el('div', { class: 'wardrobe-status-msg ths-trial', 'data-kind': 'ok', role: 'status',
        text: '测一下：通了，它回“' + aiTest.text + '”，用了 ' + aiTest.seconds + ' 秒' }) : null);
  }

  // K 线数据：一次取全、永久增量地攒在本地，每天收盘后自动补档；导出成 zip，导入补齐缺的日子。
  // 这张卡上三个按钮的提示都写在本卡里面（不打到页面顶上去）
  function barsCard() {
    if (!state.bars) return null;
    const A = jobsUI.archive || state.bars.archive;      // 轮询里的进度比 /api/state 那份新，跑着的时候以它为准
    const E = jobsUI.export;                             // 导出任务（POST /api/data/export 起的那个）
    const result = el('div', { class: 'ths-sig ths-bars-note' + (barsUI.text && !barsUI.ok ? ' ths-err-text' : '') },
      barsUI.text);
    const tell = (text, ok) => {                       // 卡内提示（记在模块里，页面重画也留着）：出错的留着，办成了的过几秒淡出
      barsUI.text = text;
      barsUI.ok = ok !== false;
      clearTimeout(barsUI.timer);
      if (barsUI.ok) barsUI.timer = setTimeout(() => { barsUI.text = ''; drawBody(); }, 6000);
      drawBody();
    };
    const run = (fn) => act(async () => {              // 这张卡的事：成败都说在本卡里，不打到页面顶上
      try { await fn(); }
      catch (e) { tell((e && e.message) || String(e), false); }
    });
    const picked = el('input', { type: 'file', accept: '.csv,.zip', multiple: true, class: 'ths-hide' });
    picked.addEventListener('change', () => run(async () => {
      const files = Array.from(picked.files || []);
      if (!files.length) return;
      tell('正在读选的文件……', true);
      const payload = { files: [], zip: null };
      for (const f of files) {
        if (f.name.toLowerCase().endsWith('.zip')) {
          payload.zip = await new Promise((resolve, reject) => {       // zip 走 base64，服务端解开
            const fr = new FileReader();
            fr.onload = () => resolve(String(fr.result).split(',')[1] || '');
            fr.onerror = reject;
            fr.readAsDataURL(f);
          });
        } else {
          payload.files.push({ name: f.name, text: await f.text() });
        }
      }
      const out = await api('data/import', payload);
      tell(out.note, true);
      picked.value = '';
    }));
    const bad = A ? Object.keys(A.failed || {}).length : 0;
    const bar = (done, total) => el('div', { class: 'ths-bar' },
      el('div', { class: 'ths-bar-in', style: 'width:' + (total ? Math.min(100, Math.round((done || 0) * 100 / total)) : 0) + '%' }));
    const archLine = A ? (A.running
      ? (A.phase === 'check'
        ? '每日存档：正在盘点 ' + (A.done || 0) + '/' + (A.total || '?') + ' 只，看缺多少根K线……'
        : '每日存档：缺 ' + (A.missing || A.total || '?') + ' 只' + (A.bars ? '、共 ' + A.bars + ' 根K线' : '') +
          '——正在补 ' + (A.done || 0) + '/' + (A.total || '?') + '……')
      : '每日存档：收盘后自动补到最新' + (A.at ? '（已补到 ' + A.at + (A.atTime ? ' ' + A.atTime : '') + '）' : '') +
        (A.fetched ? '，上次补 ' + A.fetched + ' 只' + (A.bars ? '、' + A.bars + ' 根' : '') : '') +
        (bad ? '，有 ' + bad + ' 只没补上' : '')) : '';
    return el('section', { class: 'menu-card' }, title('K线数据'),
      el('div', { class: 'ths-sig',
        text: '日、周、月、季、年的 K 线都从本地日线上合成；历史一次取全，之后每天自动补新的几根，永久留在本机 data\\bars（现在 '
          + state.bars.files + ' 个文件，共 ' + state.bars.mb + ' MB）。' }),
      archLine ? el('div', { class: 'ths-sig', text: archLine }) : null,
      A && A.running ? el('div', { class: 'ths-sig' }, bar(A.done, A.total)) : null,
      E && E.running ? el('div', { class: 'ths-sig' },
        el('div', { text: '正在打包导出：' + (E.done || 0) + '/' + (E.total || '?') + ' 个文件……（打完会弹出保存窗口）' }),
        bar(E.done, E.total)) : null,
      E && !E.running && E.note ? el('div', { class: 'ths-sig', text: E.note }) : null,
      el('div', { class: 'ths-btns ths-stack' },
        el('button', { class: 'sub-action-btn', type: 'button', onclick: () => run(async () => {
          const out = await api('data/export', {});     // 后台打包＋进度条；打完程序弹系统保存窗口，选哪儿存哪儿
          startJobsPoll();
          tell(out.note, true);
        }) }, '导出（zip）'),
        el('button', { class: 'sub-action-btn', type: 'button', onclick: () => picked.click() }, '导入（补齐缺失的K线）'),
        A && !A.running ? el('button', { class: 'sub-action-btn', type: 'button', onclick: () => run(async () => {
          const out = await api('data/archive', {});
          startJobsPoll();                              // 进度条接上；补完小猫也会说一声
          tell(out.note, true);
        }) }, bad ? '重试失败的 ' + bad + ' 只' : '立即补档') : null),
      picked, result,
      el('div', { class: 'ths-tip', text: '导入可以选本页导出的 zip，或者名字像 sh600900.raw.csv 的 csv；只补本地缺的那几天，已有的数不动。补档失败会在上面报出来，点一下就重试。' }));
  }

  function settingsView() {
    if (!state.sources || !state.schedule) {          // 信号助手还没更新到带「设置」页的那一版（重启一下就好）
      return el('div', { class: 'wardrobe-status-msg', text: '信号助手还是旧的版本，重启一下 pet.py 才有「设置」页。' });
    }
    const box = el('div', { class: 'ths-view' }, explainCard(), state.ai ? aiCard() : null, sourcesCard(), barsCard());
    if (srcUI.open) box.append(sourceForm());
    const spanSelect = el('select', { class: 'lang-select', id: 'ths-span', 'aria-label': '信号周期测算' },
      ...(state.spanOptions || [['year', '1年']]).map(([id, text]) =>
        el('option', { value: id, text, selected: id === (state.signalSpan || 'year') })));
    spanSelect.addEventListener('change', () => act(async () => {
      await api('signal/span', { span: spanSelect.value });
      say('已按 ' + (spanSelect.options[spanSelect.selectedIndex] || {}).text + '重算买卖信号的历史', 'ok');
    }));
    box.append(el('section', { class: 'menu-card' }, title('其他'),
      el('div', { class: 'setting-row' },
        el('label', { class: 'setting-label', text: '信号周期测算' }), wrap(spanSelect)),
      el('div', { class: 'ths-tip', text: '换了买入 / 卖出（建议买入 / 建议卖出）的规则，或者换了这个周期，就把买卖两边的信号历史整个删掉，按现行规则在这段周期里重新算一遍——行情页的信号盈亏、信号胜率跟着新账走。' }),
      toggle('开机自动启动', state.autostart, '开机登录后自己启动信号助手（和小猫）', () => settle(async () => {
        await api('autostart', { on: !state.autostart });
        await new Promise((resolve) => setTimeout(resolve, 400));     // 注册表是主线程改的，等它一下再回来看
      }))));
    return box;
  }
})();
