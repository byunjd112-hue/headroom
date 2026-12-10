'use strict';
// MyLink web UI. One bundle, two roles:
//   device (phone, over TLS)  -> remote screen + PC files (/api/fs)
//   admin  (PC, loopback)     -> pairing/devices + phone files (/api/phone)
// File and folder names are untrusted input: they only ever reach the DOM as text nodes.

const $view = document.getElementById('view');
const $tabs = document.getElementById('tabs');
const $modal = document.getElementById('modal');
const $toast = document.getElementById('toast');

const ICONS = {
  screen: '<rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8M12 16v4"/>',
  folder: '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
  file: '<path d="M6 3h8l4 4v14H6z"/><path d="M14 3v4h4"/>',
  image: '<rect x="3" y="5" width="18" height="14" rx="2"/><circle cx="9" cy="10" r="1.5"/><path d="M21 16l-5-5-8 8"/>',
  link: '<path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1"/><path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1"/>',
  phone: '<rect x="7" y="2" width="10" height="20" rx="2"/><path d="M11 18h2"/>',
  back: '<path d="M15 5l-7 7 7 7"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  upload: '<path d="M12 16V4M7 9l5-5 5 5M4 20h16"/>',
  download: '<path d="M12 4v12M7 11l5 5 5-5M4 20h16"/>',
  refresh: '<path d="M20 11a8 8 0 1 0-2.3 5.7"/><path d="M20 5v6h-6"/>',
  check: '<path d="M5 12l5 5 9-10"/>',
  select: '<rect x="4" y="4" width="16" height="16" rx="3"/><path d="M8 12l3 3 5-6"/>',
  sort: '<path d="M7 5v14M4 16l3 3 3-3M14 7h6M14 12h4M14 17h2"/>',
  edit: '<path d="M4 20h4L19 9l-4-4L4 16z"/>',
  move: '<path d="M5 12h14M13 6l6 6-6 6"/>',
  copy: '<rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2"/>',
  trash: '<path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13"/>',
  keyboard: '<rect x="2" y="6" width="20" height="12" rx="2"/><path d="M6 10h.01M10 10h.01M14 10h.01M18 10h.01M7 14h10"/>',
  keys: '<rect x="4" y="4" width="16" height="16" rx="3"/><path d="M9 15V9l3 4 3-4v6"/>',
  fit: '<path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/>',
  right: '<rect x="6" y="3" width="12" height="18" rx="6"/><path d="M12 3v7h6"/>',
  close: '<path d="M6 6l12 12M18 6L6 18"/>',
  full: '<path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/><rect x="8" y="8" width="8" height="8" rx="1"/>',
  rotate: '<rect x="8" y="3" width="8" height="13" rx="1.5"/><path d="M4 14a8 8 0 0 0 8 7M12 21l-2.5-2.5M12 21l-2.5 2"/><path d="M20 10a8 8 0 0 0-3-5"/>',
};
function icon(name) {
  const s = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  s.setAttribute('class', 'i'); s.setAttribute('viewBox', '0 0 24 24');
  s.innerHTML = ICONS[name] || '';
  return s;
}

/** Tiny DOM builder. Strings become text nodes, never HTML. */
function h(tag, props, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k === 'class') el.className = v;
    else if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else if (k in el && k !== 'list') el[k] = v;
    else el.setAttribute(k, v);
  }
  for (const kid of kids.flat()) {
    if (kid == null || kid === false) continue;
    el.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
  }
  return el;
}

let toastTimer;
function toast(msg) {
  $toast.textContent = msg; $toast.hidden = false;
  clearTimeout(toastTimer); toastTimer = setTimeout(() => { $toast.hidden = true; }, 2600);
}

async function api(path, body) {
  const opt = body === undefined ? {} : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) };
  let res;
  try { res = await fetch(path, opt); } catch { throw new Error('연결할 수 없습니다. 네트워크를 확인해 주세요'); }
  let data = null;
  try { data = await res.json(); } catch { /* non-JSON body */ }
  if (!res.ok) throw new Error((data && data.error) || `요청 실패 (${res.status})`);
  return data;
}

// ---------- modal helpers ----------
function closeModal() { $modal.hidden = true; $modal.replaceChildren(); }
function openSheet(...kids) {
  const sheet = h('div', { class: 'sheet' }, ...kids);
  $modal.replaceChildren(sheet); $modal.hidden = false;
  $modal.onclick = (e) => { if (e.target === $modal) closeModal(); };
  return sheet;
}
function confirmBox(title, text, okLabel, danger) {
  return new Promise((resolve) => {
    openSheet(h('h3', {}, title), text && h('p', {}, text), h('div', { class: 'btns' },
      h('button', { class: 'btn', onclick: () => { closeModal(); resolve(false); } }, '취소'),
      h('button', { class: 'btn primary' + (danger ? ' danger' : ''), onclick: () => { closeModal(); resolve(true); } }, okLabel || '확인')));
  });
}
function promptBox(title, value, okLabel) {
  return new Promise((resolve) => {
    const input = h('input', { type: 'text', value: value || '', autocomplete: 'off' });
    const done = (v) => { closeModal(); resolve(v); };
    input.addEventListener('keydown', (e) => { if (e.key === 'Enter') done(input.value.trim()); });
    openSheet(h('h3', {}, title), input, h('div', { class: 'btns' },
      h('button', { class: 'btn', onclick: () => done(null) }, '취소'),
      h('button', { class: 'btn primary', onclick: () => done(input.value.trim()) }, okLabel || '확인')));
    input.focus();
    const dot = input.value.lastIndexOf('.');
    input.setSelectionRange(0, dot > 0 ? dot : input.value.length);
  });
}
function menuSheet(title, items) {
  openSheet(h('h3', {}, title), h('div', { class: 'menu' }, items.filter(Boolean).map((it) =>
    h('button', { class: it.danger ? 'danger' : '', onclick: () => { closeModal(); it.run(); } }, icon(it.icon), it.label))));
}

// ---------- formatting ----------
function fmtSize(n) {
  if (n < 1024) return n + ' B';
  const u = ['KB', 'MB', 'GB', 'TB']; let i = -1;
  do { n /= 1024; i++; } while (n >= 1024 && i < u.length - 1);
  return n.toFixed(n < 10 ? 1 : 0) + ' ' + u[i];
}
function fmtDate(sec) {
  if (!sec) return '';
  const d = new Date(sec * 1000), p = (v) => String(v).padStart(2, '0');
  return `${d.getFullYear()}.${p(d.getMonth() + 1)}.${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}
const IMG_RE = /\.(jpe?g|png|gif|webp|bmp|heic|avif)$/i;

// =====================================================================
// File manager (shared by "PC files" on the phone and "phone files" on the PC)
// =====================================================================
function FileManager(base, rootLabel) {
  const st = { listing: null, sel: new Set(), selecting: false, clip: null, sort: 'name', filter: '', searching: false };
  const root = h('div', { class: 'fm' });
  const picker = h('input', { type: 'file', multiple: true, hidden: true });
  picker.addEventListener('change', () => { uploadFiles([...picker.files]); picker.value = ''; });

  const q = (p) => encodeURIComponent(p);
  const dlURL = (p, inline) => `${base}/download?path=${q(p)}${inline ? '&inline=1' : ''}`;

  async function load(path) {
    try {
      st.listing = await api(`${base}/list?path=${q(path || '')}`);
      st.sel.clear(); st.selecting = false; st.filter = ''; st.searching = false;
      render();
    } catch (e) {
      if (!st.listing) renderError(e.message); else toast(e.message);
    }
  }
  const reload = () => load(st.listing ? st.listing.path : '');

  function renderError(msg) {
    root.replaceChildren(h('div', { class: 'center' }, h('p', { class: 'muted' }, msg),
      h('button', { class: 'btn primary', onclick: () => load('') }, '다시 시도')));
  }

  function download(paths) {
    paths.forEach((p, i) => setTimeout(() => {
      const a = h('a', { href: dlURL(p), download: '' });
      document.body.append(a); a.click(); a.remove();
    }, i * 600));
    if (paths.length) toast(paths.length > 1 ? `${paths.length}개 내려받기를 시작합니다` : '내려받기를 시작합니다');
  }

  let bar; // progress element
  function uploadOne(file, dir, onProgress) {
    return new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open('POST', `${base}/upload?dir=${q(dir)}&name=${q(file.name)}`);
      xhr.upload.onprogress = (e) => { if (e.lengthComputable) onProgress(e.loaded / e.total); };
      xhr.onload = () => {
        if (xhr.status >= 200 && xhr.status < 300) return resolve();
        let msg = `업로드 실패 (${xhr.status})`;
        try { msg = JSON.parse(xhr.responseText).error || msg; } catch { /* keep default */ }
        reject(new Error(msg));
      };
      xhr.onerror = () => reject(new Error('업로드 중 연결이 끊어졌습니다'));
      xhr.send(file);
    });
  }
  async function uploadFiles(files) {
    if (!files.length || !st.listing || st.listing.isRoot) return;
    const dir = st.listing.path;
    let done = 0;
    try {
      for (const f of files) {
        await uploadOne(f, dir, (frac) => { if (bar) bar.style.width = ((done + frac) / files.length * 100) + '%'; });
        done++;
      }
      toast(`${done}개 파일을 보냈습니다`);
    } catch (e) {
      toast(e.message);
    }
    if (bar) bar.style.width = '0';
    if (st.listing && st.listing.path === dir) reload();
  }

  async function act(op, body, okMsg) {
    try { await api(`${base}/${op}`, body); if (okMsg) toast(okMsg); } catch (e) { toast(e.message); }
    reload();
  }
  async function newFolder() {
    const name = await promptBox('새 폴더 이름', '새 폴더', '만들기');
    if (name) act('mkdir', { dir: st.listing.path, name });
  }
  async function rename(e) {
    const name = await promptBox('이름 바꾸기', e.name, '바꾸기');
    if (name && name !== e.name) act('rename', { path: e.path, name });
  }
  async function remove(paths) {
    const ok = await confirmBox(`${paths.length}개 항목을 삭제할까요?`, base === '/api/fs' ? 'PC의 휴지통으로 이동합니다.' : '폰에서 완전히 삭제되며 되돌릴 수 없습니다.', '삭제', true);
    if (ok) act('delete', { paths }, '삭제했습니다');
  }
  function toClip(mode, paths) { st.clip = { mode, paths }; st.sel.clear(); st.selecting = false; render(); }
  function paste() {
    const c = st.clip; st.clip = null;
    act(c.mode, { paths: c.paths, dest: st.listing.path }, c.mode === 'move' ? '이동했습니다' : '복사했습니다');
  }

  function itemMenu(e) {
    menuSheet(e.name, [
      !e.dir && IMG_RE.test(e.name) && { icon: 'image', label: '미리 보기', run: () => preview(e) },
      { icon: 'download', label: e.dir && base === '/api/fs' ? 'ZIP으로 내려받기' : '내려받기', run: () => download([e.path]) },
      { icon: 'edit', label: '이름 바꾸기', run: () => rename(e) },
      { icon: 'move', label: '이동', run: () => toClip('move', [e.path]) },
      { icon: 'copy', label: '복사', run: () => toClip('copy', [e.path]) },
      { icon: 'select', label: '여러 개 선택', run: () => { st.selecting = true; st.sel.add(e.path); render(); } },
      { icon: 'trash', label: '삭제', danger: true, run: () => remove([e.path]) },
    ].filter((it) => it && !(e.dir && base !== '/api/fs' && it.icon === 'download')));
  }
  function preview(e) {
    const box = h('div', { class: 'preview', onclick: () => box.remove() }, h('img', { src: dlURL(e.path, true), alt: '' }));
    document.body.append(box);
  }

  function sorted(entries) {
    const f = st.filter.toLowerCase();
    const list = f ? entries.filter((e) => e.name.toLowerCase().includes(f)) : entries.slice();
    const cmp = { name: null, date: (a, b) => b.mtime - a.mtime, size: (a, b) => b.size - a.size }[st.sort];
    if (cmp) list.sort((a, b) => (a.dir !== b.dir ? (a.dir ? -1 : 1) : cmp(a, b)));
    return list;
  }

  function render() {
    const L = st.listing;
    const isRoot = !!L.isRoot;
    const name = isRoot ? rootLabel : (L.path.replace(/[\\/]+$/, '').split(/[\\/]/).pop() || L.path);
    const list = h('div', { class: 'fm-list' });
    const entries = sorted(L.entries || []);

    for (const e of entries) {
      const selected = st.sel.has(e.path);
      let pressTimer, longPressed = false;
      const row = h('button', {
        class: 'fm-item' + (selected ? ' sel' : ''),
        onclick: () => {
          if (longPressed) { longPressed = false; return; }
          if (st.selecting) { selected ? st.sel.delete(e.path) : st.sel.add(e.path); render(); return; }
          if (e.dir) load(e.path); else itemMenu(e);
        },
        oncontextmenu: (ev) => { ev.preventDefault(); if (!isRoot) itemMenu(e); },
        onpointerdown: () => { longPressed = false; pressTimer = setTimeout(() => { if (!isRoot && !st.selecting) { longPressed = true; itemMenu(e); } }, 550); },
        onpointerup: () => clearTimeout(pressTimer), onpointerleave: () => clearTimeout(pressTimer), onpointercancel: () => clearTimeout(pressTimer),
      },
        h('span', { class: 'fm-ico' + (e.dir ? ' dir' : IMG_RE.test(e.name) ? ' img' : '') }, icon(e.dir ? 'folder' : IMG_RE.test(e.name) ? 'image' : 'file')),
        h('span', { class: 'fm-meta' }, h('b', {}, e.name),
          h('span', {}, e.dir ? fmtDate(e.mtime) : `${fmtSize(e.size)} · ${fmtDate(e.mtime)}`)),
        st.selecting && h('span', { class: 'fm-check' }, icon('check')));
      list.append(row);
    }
    if (!entries.length) list.append(h('div', { class: 'center muted' }, st.filter ? '검색 결과가 없습니다' : '비어 있는 폴더입니다'));

    const progress = h('div', { class: 'progress' }, bar = h('i'));
    const top = h('div', { class: 'fm-bar' },
      !isRoot && h('button', { class: 'icon-btn', title: '상위 폴더', onclick: () => load(L.parent) }, icon('back')),
      h('div', { class: 'fm-title' }, h('b', {}, name), !isRoot && h('span', {}, L.path)),
      h('button', { class: 'icon-btn' + (st.searching ? ' on' : ''), title: '정렬/검색', onclick: () => { st.searching = !st.searching; if (!st.searching) st.filter = ''; render(); } }, icon('sort')),
      !isRoot && h('button', { class: 'icon-btn' + (st.selecting ? ' on' : ''), title: '선택', onclick: () => { st.selecting = !st.selecting; st.sel.clear(); render(); } }, icon('select')),
      !isRoot && h('button', { class: 'icon-btn', title: '새 폴더', onclick: newFolder }, icon('plus')),
      !isRoot && h('button', { class: 'icon-btn', title: '파일 보내기', onclick: () => picker.click() }, icon('upload')),
      h('button', { class: 'icon-btn', title: '새로 고침', onclick: reload }, icon('refresh')));

    let search = null;
    if (st.searching) {
      const input = h('input', { type: 'search', placeholder: '이 폴더에서 이름으로 찾기', value: st.filter });
      input.addEventListener('input', () => {
        st.filter = input.value;
        const pos = input.selectionStart; render();
        const again = root.querySelector('.fm-search input'); if (again) { again.focus(); again.setSelectionRange(pos, pos); }
      });
      const seg = h('div', { class: 'row' }, ['name', 'date', 'size'].map((k) =>
        h('button', { class: 'btn' + (st.sort === k ? ' primary' : ''), onclick: () => { st.sort = k; render(); } }, { name: '이름순', date: '최신순', size: '크기순' }[k])));
      seg.style.marginTop = '8px';
      search = h('div', { class: 'fm-search' }, input, seg);
    }

    let actions = null;
    if (st.clip) {
      actions = h('div', { class: 'fm-actions' },
        h('span', { class: 'label' }, `${st.clip.paths.length}개 ${st.clip.mode === 'move' ? '이동' : '복사'}`),
        h('button', { class: 'btn', onclick: () => { st.clip = null; render(); } }, '취소'),
        h('button', { class: 'btn primary', disabled: isRoot, onclick: paste }, '여기에 붙여넣기'));
    } else if (st.selecting) {
      const paths = [...st.sel], none = !paths.length;
      const files = (L.entries || []).filter((e) => st.sel.has(e.path) && (!e.dir || base === '/api/fs')).map((e) => e.path);
      actions = h('div', { class: 'fm-actions' },
        h('span', { class: 'label' }, `${paths.length}개 선택`),
        h('button', { class: 'btn', onclick: () => { (L.entries || []).forEach((e) => st.sel.add(e.path)); render(); } }, '전체'),
        h('button', { class: 'btn', disabled: !files.length, onclick: () => download(files) }, '내려받기'),
        h('button', { class: 'btn', disabled: none, onclick: () => toClip('move', paths) }, '이동'),
        h('button', { class: 'btn', disabled: none, onclick: () => toClip('copy', paths) }, '복사'),
        h('button', { class: 'btn danger', disabled: none, onclick: () => remove(paths) }, '삭제'));
    }
    root.replaceChildren(...[top, progress, search, list, actions, picker].filter(Boolean));
  }

  // Drag files from the desktop straight into the current folder.
  root.addEventListener('dragover', (e) => { e.preventDefault(); root.classList.add('drop'); });
  root.addEventListener('dragleave', () => root.classList.remove('drop'));
  root.addEventListener('drop', (e) => { e.preventDefault(); root.classList.remove('drop'); uploadFiles([...e.dataTransfer.files]); });

  load('');
  return { el: root, stop() {} };
}

// =====================================================================
// Remote screen
// =====================================================================
const VK = { Esc: 0x1B, Tab: 0x09, Enter: 0x0D, Back: 0x08, Del: 0x2E, Space: 0x20, Left: 0x25, Up: 0x26, Right: 0x27, Down: 0x28,
  Home: 0x24, End: 0x23, PgUp: 0x21, PgDn: 0x22, Shift: 0x10, Ctrl: 0x11, Alt: 0x12, Win: 0x5B, Hangul: 0x15, F4: 0x73, F5: 0x74, F11: 0x7A };

function RemoteView() {
  const canvas = h('canvas');
  const ctx = canvas.getContext('2d');
  const cursor = h('div', { class: 'rm-cursor', hidden: true });
  cursor.innerHTML = '<svg viewBox="0 0 14 21"><path d="M1 1v16.2l4.1-3.9 2.7 6.4 2.6-1.1-2.7-6.3H13z" fill="#fff" stroke="#1d1a2b" stroke-width="1.3" stroke-linejoin="round"/></svg>';
  const screen = h('div', { class: 'rm-screen' }, canvas);
  const status = h('div', { class: 'rm-status' }, '연결 중…');
  const kb = h('textarea', { class: 'rm-kb', autocapitalize: 'off', autocomplete: 'off', spellcheck: false });
  kb.setAttribute('autocorrect', 'off');
  const float = h('div', { class: 'rm-float' });
  const stage = h('div', { class: 'rm-stage' }, screen, cursor, status, kb, float);

  let ws = null, alive = true, retry = 0, control = true;
  let mode = 'pad';                        // pad | point | drag | scroll
  let cfg = { display: 0, maxw: 1280, q: 60 };
  let imgW = 0, imgH = 0;
  const view = { scale: 1, x: 0, y: 0 };   // local zoom/pan (CSS px)
  const mods = new Set();

  const send = (o) => { if (ws && ws.readyState === 1) ws.send(JSON.stringify(o)); };
  const setStatus = (t) => { status.textContent = t || ''; status.hidden = !t; };

  // ----- layout: fit the remote screen into the stage, then apply zoom/pan -----
  let lsw = 0, lsh = 0, fitW = 0, fitH = 0;
  let kbMode = false;                      // on-screen keyboard is up
  function layout() {
    if (!imgW) return;
    const sw = stage.clientWidth, sh = stage.clientHeight;
    lsw = sw; lsh = sh;
    // With the keyboard up the stage is a thin strip: fill its width and scroll
    // vertically instead of shrinking the whole PC screen into it.
    const fit = kbMode ? sw / imgW : Math.min(sw / imgW, sh / imgH);
    fitW = imgW * fit; fitH = imgH * fit;
    screen.style.width = fitW + 'px'; screen.style.height = fitH + 'px';
    const zw = fitW * view.scale, zh = fitH * view.scale;
    // Keep the picture on screen: centre when smaller than the stage, clamp when larger.
    view.x = zw <= sw ? (sw - zw) / 2 : Math.min(0, Math.max(sw - zw, view.x));
    view.y = zh <= sh ? (sh - zh) / 2 : Math.min(0, Math.max(sh - zh, view.y));
    screen.style.transform = `translate(${view.x}px, ${view.y}px) scale(${view.scale})`;
    placeCursor();
  }
  const ro = new ResizeObserver(layout); ro.observe(stage);

  function setCursor(cx, cy) {
    if (pts.size) return;                  // while a finger is down the phone leads; avoid jitter
    if (cx === 0xFFFF) { cursor.hidden = true; return; }
    cur.x = cx / 65534; cur.y = cy / 65534;
    setCursorLocal();
  }
  function setCursorLocal() { cursor.hidden = false; placeCursor(); }
  // The arrow sits on the stage, not inside the zoomed picture, so it keeps one size at any zoom.
  function placeCursor() {
    cursor.style.transform = `translate(${view.x + cur.x * fitW * view.scale}px, ${view.y + cur.y * fitH * view.scale}px)`;
  }
  // Bring the PC cursor (where the user is working) into the visible part.
  function centerOnCursor() {
    view.x = stage.clientWidth / 2 - cur.x * fitW * view.scale;
    view.y = stage.clientHeight * 0.45 - cur.y * fitH * view.scale;
    layout();
  }

  // ----- connection -----
  function connect() {
    if (!alive) return;
    setStatus(retry ? '다시 연결 중…' : '연결 중…');
    ws = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/ws/remote`);
    ws.binaryType = 'arraybuffer';
    ws.onopen = () => { retry = 0; send({ t: 'cfg', ...cfg }); };
    // Frames are decoded asynchronously; chain them so patches are painted in arrival order.
    let chain = Promise.resolve();
    ws.onmessage = (ev) => {
      if (typeof ev.data === 'string') {
        const m = JSON.parse(ev.data);
        if (m.t === 'info') { control = m.control; fillDisplays(m.displays); setStatus(control ? '' : '보기 전용 (PC에서 조작이 꺼져 있음)'); }
        return;
      }
      const dv = new DataView(ev.data);
      const kind = dv.getUint8(0);
      setCursor(dv.getUint16(1), dv.getUint16(3));
      if (kind !== 1 && kind !== 3) return;
      const sock = ws;
      chain = chain.then(async () => {
        try {
          const off = kind === 3 ? 9 : 5;
          const bmp = await createImageBitmap(new Blob([new Uint8Array(ev.data, off)], { type: 'image/jpeg' }));
          if (kind === 1) {
            if (bmp.width !== imgW || bmp.height !== imgH) { imgW = canvas.width = bmp.width; imgH = canvas.height = bmp.height; layout(); }
            ctx.drawImage(bmp, 0, 0);
          } else if (imgW) ctx.drawImage(bmp, dv.getUint16(5), dv.getUint16(7));
          bmp.close();
          if (stage.clientWidth !== lsw || stage.clientHeight !== lsh) layout();
        } catch { /* drop a corrupt frame */ }
        if (sock.readyState === 1) sock.send('{"t":"ack"}');
      });
    };
    ws.onclose = () => {
      if (!alive) return;
      setStatus('연결이 끊어졌습니다. 다시 연결 중…');
      retry++; setTimeout(connect, Math.min(5000, 500 * retry));
    };
  }

  // ----- pointer / touch -----
  // Modes: pad (default, laptop-touchpad style: finger motion moves the PC cursor
  // relatively), point (tap where you want to click), drag, scroll.
  // Two fingers always work the same: slide = wheel scroll, pinch = zoom the view,
  // quick two-finger tap = right click.
  const pts = new Map();
  const cur = { x: 0.5, y: 0.5 };          // last known PC cursor, 0..1
  const PAD_SPEED = 1.5;
  let tap = null, lastTap = null, longTimer = null, two = null, pendingMove = null, dragging = false, scrollAcc = 0;
  const clamp01 = (v) => Math.min(1, Math.max(0, v));

  function norm(e) {
    const r = canvas.getBoundingClientRect();
    return { x: clamp01((e.clientX - r.left) / r.width), y: clamp01((e.clientY - r.top) / r.height) };
  }
  // Direct-touch and drag: the arrow jumps to the finger at once instead of waiting for the PC's next frame.
  function lead(p) { cur.x = p.x; cur.y = p.y; setCursorLocal(); }
  function flushMove() { if (pendingMove) { send({ t: 'm', ...pendingMove }); pendingMove = null; } }
  function queueMove(p) { if (!pendingMove) requestAnimationFrame(flushMove); pendingMove = p; }
  let scrollAccX = 0;
  function wheel(dxPx, dyPx) {
    scrollAcc += dyPx * 6;                 // finger down -> content down -> wheel up
    scrollAccX -= dxPx * 6;                // finger left -> content left -> wheel right
    const y = Math.trunc(scrollAcc / 30) * 30, x = Math.trunc(scrollAccX / 30) * 30;
    if (x || y) { send({ t: 'w', y, x }); scrollAcc -= y; scrollAccX -= x; }
  }
  // When zoomed in, keep the PC cursor inside the visible part of the picture.
  function followCursor() {
    const sw = stage.clientWidth, sh = stage.clientHeight;
    if (fitW * view.scale <= sw + 1 && fitH * view.scale <= sh + 1) return;
    const m = Math.min(40, sh / 3);
    const px = view.x + cur.x * fitW * view.scale, py = view.y + cur.y * fitH * view.scale;
    if (px < m) view.x += m - px; else if (px > sw - m) view.x -= px - (sw - m);
    if (py < m) view.y += m - py; else if (py > sh - m) view.y -= py - (sh - m);
    layout();
  }

  stage.addEventListener('pointerdown', (e) => {
    if (e.target === kb || float.contains(e.target)) return;
    e.preventDefault();
    stage.setPointerCapture(e.pointerId);
    pts.set(e.pointerId, { x: e.clientX, y: e.clientY });
    const now = performance.now();
    if (pts.size === 2) {
      clearTimeout(longTimer); tap = null;
      if (dragging) { send({ t: 'b', b: 0, d: false }); dragging = false; }
      const [a, b] = [...pts.values()];
      const dist = Math.hypot(a.x - b.x, a.y - b.y), cx = (a.x + b.x) / 2, cy = (a.y + b.y) / 2;
      two = { dist, cx, cy, d0: dist, sx: cx, sy: cy, t: now, kind: null };
      return;
    }
    if (pts.size > 2) return;
    const p = norm(e);
    tap = { x: e.clientX, y: e.clientY, t: now, p, moved: false, button: e.button === 2 ? 1 : 0 };
    if (mode === 'pad') {
      // tap, then touch again and slide = drag with the left button held
      tap.dragArm = !!lastTap && now - lastTap.t < 350;
      longTimer = setTimeout(() => {
        if (tap && !tap.moved) { send({ t: 'click', ...cur, b: 1, n: 1 }); tap = null; if (navigator.vibrate) navigator.vibrate(25); }
      }, 600);
    } else if (mode === 'drag') { lead(p); send({ t: 'm', ...p }); send({ t: 'b', b: 0, d: true }); dragging = true; }
    else if (mode === 'scroll') { lead(p); send({ t: 'm', ...p }); } // the wheel acts on whatever is under the finger
    else if (mode === 'point') {
      lead(p); queueMove(p);
      longTimer = setTimeout(() => {       // long press = right click
        if (tap && !tap.moved) { send({ t: 'click', ...tap.p, b: 1, n: 1 }); tap = null; if (navigator.vibrate) navigator.vibrate(25); }
      }, 550);
    }
  });

  stage.addEventListener('pointermove', (e) => {
    const prev = pts.get(e.pointerId);
    if (!prev) { if (e.pointerType === 'mouse' && mode !== 'scroll') queueMove(norm(e)); return; }
    const dx = e.clientX - prev.x, dy = e.clientY - prev.y;
    pts.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (two && pts.size >= 2) {
      const [a, b] = [...pts.values()];
      const dist = Math.hypot(a.x - b.x, a.y - b.y), cx = (a.x + b.x) / 2, cy = (a.y + b.y) / 2;
      if (!two.kind) {
        if (Math.abs(dist - two.d0) > 28) two.kind = 'zoom';
        else if (Math.hypot(cx - two.sx, cy - two.sy) > 12) two.kind = view.scale > 1 && Math.abs(cx - two.sx) > Math.abs(cy - two.sy) ? 'zoom' : 'scroll';
      }
      if (two.kind === 'zoom') {
        const r = stage.getBoundingClientRect();
        const ns = Math.min(6, Math.max(1, view.scale * dist / two.dist));
        const fx = cx - r.left, fy = cy - r.top;
        view.x = fx - (fx - view.x) * (ns / view.scale) + (cx - two.cx);
        view.y = fy - (fy - view.y) * (ns / view.scale) + (cy - two.cy);
        view.scale = ns; layout();
      } else if (two.kind === 'scroll') wheel(cx - two.cx, cy - two.cy);
      two.dist = dist; two.cx = cx; two.cy = cy;
      return;
    }
    if (!tap) return;
    if (Math.hypot(e.clientX - tap.x, e.clientY - tap.y) > (mode === 'pad' ? 10 : 6)) { tap.moved = true; clearTimeout(longTimer); }
    if (mode === 'pad') {
      if (!tap.moved) return;
      if (tap.dragArm && !dragging) { send({ t: 'm', ...cur }); send({ t: 'b', b: 0, d: true }); dragging = true; }
      const r = canvas.getBoundingClientRect();
      cur.x = clamp01(cur.x + dx / r.width * PAD_SPEED); cur.y = clamp01(cur.y + dy / r.height * PAD_SPEED);
      followCursor(); setCursorLocal();
      queueMove({ x: cur.x, y: cur.y });
    } else if (mode === 'scroll') wheel(dx, dy);
    else if (tap.moved || mode === 'drag') { const p = norm(e); lead(p); queueMove(p); }
  });

  function up(e) {
    if (!pts.delete(e.pointerId)) return;
    clearTimeout(longTimer);
    const now = performance.now();
    if (two) {
      if (pts.size < 2) {
        if (!two.kind && now - two.t < 350) { send({ t: 'b', b: 1, d: true }); send({ t: 'b', b: 1, d: false }); } // two-finger tap
        if (view.scale < 1.12) { view.scale = 1; layout(); }
        two = null;
      }
      if (!pts.size) tap = null;
      return;
    }
    if (dragging) { flushMove(); send({ t: 'b', b: 0, d: false }); dragging = false; tap = null; lastTap = null; return; }
    if (tap && !tap.moved && mode !== 'scroll' && now - tap.t < 500) {
      if (mode === 'pad') {
        send({ t: 'click', x: cur.x, y: cur.y, b: 0, n: 1 });
        lastTap = { t: now };
      } else {
        let p = tap.p;
        // A quick second tap nearby reuses the first position so Windows sees a real double-click.
        if (lastTap && lastTap.p && now - lastTap.t < 400 && Math.hypot(tap.x - lastTap.x, tap.y - lastTap.y) < 30) p = lastTap.p;
        lastTap = { t: now, x: tap.x, y: tap.y, p };
        lead(p); send({ t: 'click', ...p, b: tap.button, n: 1 });
      }
    } else flushMove();
    tap = null;
  }
  stage.addEventListener('pointerup', up);
  stage.addEventListener('pointercancel', up);
  stage.addEventListener('contextmenu', (e) => e.preventDefault());
  stage.addEventListener('wheel', (e) => { e.preventDefault(); send({ t: 'w', y: -Math.sign(e.deltaY) * 120, x: 0 }); }, { passive: false });

  // ----- keyboard -----
  // The hidden textarea always holds a sentinel so Backspace has something to delete;
  // the diff against the sentinel tells us what the on-screen keyboard did.
  const SENT = '​​​​';
  let composing = false;
  const resetKb = () => { kb.value = SENT; kb.setSelectionRange(SENT.length, SENT.length); };
  function key(vk) { send({ t: 'k', b: vk, d: true }); send({ t: 'k', b: vk, d: false }); releaseMods(); }
  function releaseMods() {
    for (const m of mods) send({ t: 'k', b: VK[m], d: false });
    mods.clear(); renderKeys();
  }
  function typeText(s) {
    if (mods.size && s.length === 1 && /[a-z0-9]/i.test(s)) { key(s.toUpperCase().charCodeAt(0)); return; } // e.g. Ctrl+C
    for (const part of s.split(/(\n)/)) { if (part === '\n') key(VK.Enter); else if (part) send({ t: 'txt', s: part }); }
    if (mods.size) releaseMods();
  }
  function flushKb() {
    const v = kb.value;
    if (v.length < SENT.length) { for (let i = v.length; i < SENT.length; i++) key(VK.Back); }
    else if (v.length > SENT.length) typeText(v.slice(SENT.length).replace(/​/g, ''));
    resetKb();
  }
  kb.addEventListener('compositionstart', () => { composing = true; });
  kb.addEventListener('compositionend', () => { composing = false; flushKb(); });
  kb.addEventListener('input', (e) => { if (!composing && !e.isComposing) flushKb(); });
  kb.addEventListener('keydown', (e) => {
    const map = { Escape: VK.Esc, Tab: VK.Tab, ArrowLeft: VK.Left, ArrowRight: VK.Right, ArrowUp: VK.Up, ArrowDown: VK.Down, Delete: VK.Del, Home: VK.Home, End: VK.End, PageUp: VK.PgUp, PageDown: VK.PgDn };
    if (map[e.key]) { e.preventDefault(); key(map[e.key]); }
  });
  resetKb();

  // ----- toolbars -----
  const keysRow = h('div', { class: 'rm-keys', hidden: true });
  const KEYS = [['Ctrl', 'mod'], ['Alt', 'mod'], ['Shift', 'mod'], ['Win', 'mod'], ['Esc'], ['Tab'], ['Enter'], ['⌫', 'Back'], ['Del'], ['←', 'Left'], ['↑', 'Up'], ['↓', 'Down'], ['→', 'Right'],
    ['한/영', 'Hangul'], ['Home'], ['End'], ['PgUp'], ['PgDn'], ['F5'], ['F11'],
    ['복사', ['Ctrl', 67]], ['붙여넣기', ['Ctrl', 86]], ['실행취소', ['Ctrl', 90]], ['전체선택', ['Ctrl', 65]], ['창 전환', ['Alt', VK.Tab]], ['바탕화면', ['Win', 68]], ['창 닫기', ['Alt', VK.F4]]];
  function renderKeys() {
    keysRow.replaceChildren(h('button', { class: 'kb-close', onclick: () => kb.blur() }, '키보드 닫기'), ...KEYS.map(([label, spec]) => {
      if (spec === 'mod') {
        return h('button', { class: mods.has(label) ? 'on' : '', onclick: () => {
          if (mods.has(label)) { mods.delete(label); send({ t: 'k', b: VK[label], d: false }); } else { mods.add(label); send({ t: 'k', b: VK[label], d: true }); }
          renderKeys();
        } }, label);
      }
      if (Array.isArray(spec)) {
        return h('button', { onclick: () => { send({ t: 'k', b: VK[spec[0]], d: true }); send({ t: 'k', b: spec[1], d: true }); send({ t: 'k', b: spec[1], d: false }); send({ t: 'k', b: VK[spec[0]], d: false }); } }, label);
      }
      return h('button', { onclick: () => key(VK[spec || label]) }, label);
    }));
  }
  renderKeys();

  const modeSeg = h('div', { class: 'seg' });
  function renderMode() {
    modeSeg.replaceChildren(...[['pad', '터치패드'], ['point', '직접 터치'], ['drag', '드래그'], ['scroll', '스크롤']].map(([m, label]) =>
      h('button', { class: mode === m ? 'on' : '', onclick: () => { mode = m; renderMode(); } }, label)));
  }
  renderMode();

  const displaySel = h('select', { hidden: true, onchange: () => { cfg.display = +displaySel.value; view.scale = 1; send({ t: 'cfg', ...cfg }); } });
  function fillDisplays(list) {
    displaySel.replaceChildren(...list.map((d, i) => h('option', { value: i, selected: i === cfg.display }, `모니터 ${i + 1}`)));
    displaySel.hidden = list.length < 2;
  }
  const qualitySel = h('select', { onchange: () => { const [maxw, q] = qualitySel.value.split(',').map(Number); cfg.maxw = maxw; cfg.q = q; send({ t: 'cfg', ...cfg }); } },
    h('option', { value: '960,45' }, '빠르게'), h('option', { value: '1280,60', selected: true }, '보통'), h('option', { value: '1920,80' }, '선명하게'));

  const keysBtn = h('button', { class: 'icon-btn', title: '특수 키', onclick: () => { keysOpen = !keysOpen; keysRow.hidden = !keysOpen; keysBtn.classList.toggle('on', keysOpen); } }, icon('keys'));
  // Inside the Android app the page can ask for a screen orientation.
  const bridge = window.MyLinkApp;
  const ORIENT = [['sensor', '자동 회전'], ['landscape', '가로 고정'], ['portrait', '세로 고정']];
  let orient = 0;
  if (bridge) bridge.orient('sensor');
  const rotateBtn = h('button', { class: 'icon-btn', title: '화면 방향', hidden: !bridge, onclick: () => {
    orient = (orient + 1) % ORIENT.length; bridge.orient(ORIENT[orient][0]); toast(ORIENT[orient][1]);
  } }, icon('rotate'));
  const bar = h('div', { class: 'rm-bar' }, modeSeg, rotateBtn,
    h('button', { class: 'icon-btn', title: '키보드', onclick: () => { resetKb(); kb.focus(); } }, icon('keyboard')),
    keysBtn,
    h('button', { class: 'icon-btn', title: '오른쪽 클릭', onclick: () => { send({ t: 'b', b: 1, d: true }); send({ t: 'b', b: 1, d: false }); } }, icon('right')),
    h('button', { class: 'icon-btn', title: '화면에 맞춤', onclick: () => { view.scale = 1; layout(); } }, icon('fit')),
    qualitySel, displaySel);

  // ----- fullscreen: nothing but the PC screen, with two small floating buttons -----
  let fs = false, keysOpen = false;
  function setFs(on) {
    fs = on;
    document.body.classList.toggle('mode-fs', on);
    if (bridge && bridge.fullscreen) bridge.fullscreen(on);
    layout();
  }
  bar.insertBefore(h('button', { class: 'icon-btn', title: '전체 화면', onclick: () => setFs(true) }, icon('full')), bar.children[1]);
  float.append(
    h('button', { title: '키보드', onclick: () => { resetKb(); kb.focus(); } }, icon('keyboard')),
    h('button', { title: '전체 화면 끝내기', onclick: () => setFs(false) }, icon('close')));
  // Buttons must not steal focus from the hidden text field, or the keyboard would close.
  for (const box of [float, keysRow]) {
    box.addEventListener('mousedown', (e) => { if (document.activeElement === kb) e.preventDefault(); });
    box.addEventListener('click', (e) => { if (kbMode && !e.target.closest('.kb-close')) kb.focus(); });
  }

  // ----- keyboard mode: free the screen for the PC picture while typing -----
  // The app resizes the page when the on-screen keyboard opens, so a page much
  // shorter than the physical screen while our text field has focus means "typing".
  function checkKb() {
    const on = document.activeElement === kb && window.innerHeight < window.screen.height * 0.7;
    if (on === kbMode) return;
    kbMode = on;
    document.body.classList.toggle('mode-kb', on);
    keysRow.hidden = on ? false : !keysOpen;
    layout();
    if (on) centerOnCursor();
  }
  window.addEventListener('resize', checkKb);
  kb.addEventListener('focus', () => setTimeout(checkKb, 350));
  kb.addEventListener('blur', () => setTimeout(checkKb, 50));

  const el = h('div', { class: 'rm' }, stage, keysRow, bar);
  connect();
  return {
    el,
    stop() {
      alive = false; ro.disconnect(); releaseMods(); if (ws) ws.close();
      window.removeEventListener('resize', checkKb); document.body.classList.remove('mode-fs', 'mode-kb');
      if (bridge) { bridge.orient('default'); if (bridge.fullscreen) bridge.fullscreen(false); }
    },
  };
}

// =====================================================================
// Admin: pairing and devices (PC only)
// =====================================================================
function AdminView() {
  const wrap = h('div', { class: 'wrap' });
  const el = h('div', { class: 'page' }, wrap);
  let timer = null, alive = true, lastKey = '';

  async function post(path, body) { try { await api(path, body || {}); } catch (e) { toast(e.message); } refresh(); }

  async function refresh() {
    let s, cl = null;
    try { [s, cl] = await Promise.all([api('/api/admin/status'), api('/api/admin/claude').catch(() => null)]); } catch (e) {
      wrap.replaceChildren(h('div', { class: 'card' }, h('h2', {}, '관리 화면을 열 수 없습니다'), h('p', { class: 'muted' }, e.message)));
      return;
    }
    // Only rebuild when something visible changed, so the QR image does not flicker.
    const k = JSON.stringify([s.devices, s.pairing, s.code, s.allowControl, s.hosts, s.helper, cl]);
    if (k === lastKey) { const t = wrap.querySelector('[data-left]'); if (t) t.textContent = left(s); return; }
    lastKey = k;

    const hosts = (s.hosts || []);
    const first = hosts[0] ? `${hosts[0].ip}:${s.port}` : `(네트워크 없음):${s.port}`;
    const status = h('div', { class: 'card' },
      h('h2', {}, `${s.pcName} · MyLink 실행 중`),
      h('dl', { class: 'kv' },
        ...hosts.flatMap((x) => [h('dt', {}, x.kind), h('dd', {}, `${x.ip}:${s.port}`)]),
        h('dt', {}, '보안코드'), h('dd', {}, s.fp.slice(0, 8).toUpperCase())),
      !hosts.some((x) => x.kind.includes('Tailscale')) && h('p', { class: 'muted small' }, '집 밖에서도 쓰려면 PC와 폰 양쪽에 Tailscale을 설치해 같은 계정으로 로그인하세요. 그러면 이 화면에 "어디서든" 주소가 나타납니다.'));

    let pair;
    if (s.pairing) {
      pair = h('div', { class: 'card' },
        h('h2', {}, '폰에서 QR을 스캔하세요'),
        h('p', { class: 'muted' }, '폰의 MyLink 앱 → "QR로 연결". 이 코드는 한 번만 쓸 수 있습니다.'),
        h('div', { class: 'pair' },
          h('img', { class: 'qr', src: '/api/admin/pair/qr.png?c=' + s.code, alt: '연결 QR' }),
          h('div', {},
            h('p', { class: 'muted small' }, 'QR을 쓸 수 없으면 직접 입력'),
            h('dl', { class: 'kv' }, h('dt', {}, '주소'), h('dd', {}, first), h('dt', {}, '보안코드'), h('dd', {}, s.fp.slice(0, 8).toUpperCase())),
            h('p', { class: 'code' }, s.code.slice(0, 4) + ' ' + s.code.slice(4)),
            h('p', { class: 'muted small', 'data-left': '1' }, left(s)),
            h('button', { class: 'btn', onclick: () => post('/api/admin/pair/stop') }, '닫기'))));
    } else {
      pair = h('div', { class: 'card' },
        h('h2', {}, '새 기기 연결'),
        h('p', { class: 'muted' }, '연결 창은 5분 동안만 열리고, 코드는 한 번 쓰면 사라집니다.'),
        h('button', { class: 'btn primary', onclick: () => post('/api/admin/pair/start') }, '연결 QR 만들기'));
    }

    const devs = h('div', { class: 'card' }, h('h2', {}, '연결된 기기'),
      s.devices.length ? s.devices.map((d) => h('div', { class: 'row' },
        h('span', { class: 'dot' + (d.connected ? ' on' : '') }),
        h('div', { class: 'grow' }, h('b', {}, d.name), h('div', { class: 'muted small' }, (d.connected ? '폰 파일 사용 가능 · ' : '') + '마지막 접속 ' + fmtDate(d.lastSeen))),
        h('button', { class: 'btn danger', onclick: async () => {
          if (await confirmBox(`'${d.name}' 연결을 해제할까요?`, '이 기기는 즉시 접속이 끊기고, 다시 쓰려면 QR 연결을 새로 해야 합니다.', '해제', true)) post('/api/admin/device/revoke', { id: d.id });
        } }, '해제')))
        : h('p', { class: 'muted' }, '아직 연결된 기기가 없습니다.'));
    devs.querySelectorAll('.row').forEach((r) => { r.style.padding = '8px 0'; });

    const toggle = h('input', { type: 'checkbox', checked: s.allowControl, onchange: () => post('/api/admin/control', { allow: toggle.checked }) });
    const ctl = h('div', { class: 'card' }, h('div', { class: 'row' },
      h('div', { class: 'grow' }, h('h2', {}, '폰에서 PC 조작 허용'), h('p', { class: 'muted' }, '끄면 폰에서는 화면 보기와 파일 사용만 가능하고 마우스·키보드 입력은 무시됩니다.')),
      h('label', { class: 'switch' }, toggle, h('span'))));

    let lock = null;
    if (s.helper && s.helper.supported) {
      lock = h('div', { class: 'card' },
        h('h2', {}, '잠금 화면에서도 사용 (실험 기능)'),
        h('p', { class: 'muted' }, s.helper.active
          ? '설치됨. PC가 잠겨 있어도 폰에서 잠금 화면이 보이고 암호를 입력해 풀 수 있습니다. Windows 로그인 후 MyLink가 자동으로 시작됩니다.'
          : 'PC가 잠겨 있을 때(Win+L, 화면 보호기 암호) 폰에서 암호를 입력해 풀 수 있게 합니다. 관리자 권한 확인 창이 한 번 뜹니다. 로그인할 때 MyLink 자동 시작도 함께 등록됩니다.'),
        s.helper.active
          ? h('button', { class: 'btn danger', onclick: () => post('/api/admin/helper', { install: false }) }, '제거')
          : h('button', { class: 'btn primary', onclick: () => { post('/api/admin/helper', { install: true }); toast('관리자 권한 창에서 "예"를 눌러 주세요'); } }, '설치'));
    }
    wrap.replaceChildren(...[status, pair, devs, ctl, lock, cl && claudeCard(cl)].filter(Boolean));
  }
  function claudeCard(c) {
    const last = c.last;
    const auto = h('input', { type: 'checkbox', checked: c.auto, onchange: () => post('/api/admin/claude/auto', { on: auto.checked }) });
    let state;
    if (c.running) state = c.stage || '모으는 중…';
    else if (last) state = `${fmtDate(last.at)} · 대화 ${last.chats}개(메시지 ${last.messages.toLocaleString()}개) · 폰 파일 ${last.files.toLocaleString()}개` + (last.newFiles ? ` (새 파일 ${last.newFiles}개)` : '');
    else state = '아직 모으지 않았습니다';
    return h('div', { class: 'card' },
      h('h2', {}, 'Claude용 텔레그램 자료'),
      h('p', { class: 'muted' }, '폰의 텔레그램 사진·문서와 텔레그램 대화 기록을 이 PC의 한 폴더에 모으고, 목차(INDEX.md)를 만듭니다. Claude 앱에서 이 폴더를 추가하면 Claude가 읽고 찾아볼 수 있습니다. 자료는 이 PC 밖으로 보내지지 않습니다.'),
      h('dl', { class: 'kv' },
        h('dt', {}, '폴더'), h('dd', {}, c.dir),
        h('dt', {}, '상태'), h('dd', {}, state),
        h('dt', {}, '폰'), h('dd', {}, c.phone ? '연결됨' : '연결 안 됨 (폰 앱에서 "PC에서 내 폰 파일 사용"을 켜 주세요)')),
      ...((last && last.notes) || []).map((n) => h('p', { class: 'muted small' }, '· ' + n)),
      h('div', { class: 'row' },
        h('button', { class: 'btn primary', disabled: c.running, onclick: () => post('/api/admin/claude/sync') }, c.running ? '모으는 중…' : '지금 모으기'),
        h('button', { class: 'btn', onclick: () => post('/api/admin/claude/open') }, '폴더 열기')),
      h('div', { class: 'row' },
        h('div', { class: 'grow' }, h('b', {}, '30분마다 자동으로 모으기')),
        h('label', { class: 'switch' }, auto, h('span'))),
      h('p', { class: 'muted small' }, '대화 기록: 텔레그램 대화는 폰에서 직접 꺼낼 수 없어서, PC용 텔레그램(Telegram Desktop) → 설정 → 고급 → "텔레그램 데이터 내보내기"에서 형식을 JSON으로 골라 내보내 주세요. 기본 저장 위치(다운로드\\Telegram Desktop)에 있으면 자동으로 찾아 변환합니다.'));
  }
  function left(s) {
    const sec = Math.max(0, s.expires - Math.floor(Date.now() / 1000));
    return `남은 시간 ${Math.floor(sec / 60)}분 ${sec % 60}초`;
  }

  refresh();
  timer = setInterval(() => { if (alive) refresh(); }, 2000);
  return { el, stop() { alive = false; clearInterval(timer); } };
}

// =====================================================================
// Shell
// =====================================================================
let current = null;
function show(tabs, id) {
  if (current) current.stop();
  const tab = tabs.find((t) => t.id === id) || tabs[0];
  current = tab.make();
  $view.replaceChildren(current.el);
  $tabs.replaceChildren(...tabs.map((t) => h('button', { class: t.id === tab.id ? 'on' : '', onclick: () => show(tabs, t.id) }, icon(t.icon), t.label)));
  $tabs.hidden = false;
  try { sessionStorage.setItem('tab', tab.id); } catch { /* storage may be unavailable */ }
}

async function boot() {
  let who;
  try { who = await api('/api/whoami'); } catch (e) {
    $view.replaceChildren(h('div', { class: 'center' }, h('h2', {}, 'MyLink'),
      h('p', { class: 'muted' }, location.protocol === 'https:' ? '이 기기는 아직 연결되지 않았습니다. 폰의 MyLink 앱에서 QR로 연결해 주세요.' : e.message)));
    return;
  }
  document.title = `MyLink · ${who.pcName}`;
  const tabs = who.role === 'admin'
    ? [{ id: 'link', label: '연결', icon: 'link', make: AdminView },
       { id: 'phone', label: '내 폰 파일', icon: 'phone', make: () => FileManager('/api/phone', '내 폰') }]
    : [{ id: 'screen', label: '원격 화면', icon: 'screen', make: RemoteView },
       { id: 'files', label: 'PC 파일', icon: 'folder', make: () => FileManager('/api/fs', '내 PC') }];
  let saved = null;
  try { saved = sessionStorage.getItem('tab'); } catch { /* ignore */ }
  show(tabs, saved);
}
boot();
