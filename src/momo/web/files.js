// The files of one server: a small file manager. Text that isn't saved yet waits in `drafts`, so moving around never loses it.
import { burstFrom, play, working } from './motion.js';
import { dropped, picked, send } from './uploads.js';

const $ = id => document.getElementById(id);
const MOST = 500;
let server = null, wasBusy = false, sending = null, cut = [];  // cut: paths waiting to be put down somewhere else
const chosen = new Set();
let id = null, here = '', seen = null, asked = 0, typing = null, open = null;  // open: the file as the server last gave it
const drafts = new Map();
const key = path => `${id} ${path}`;

/** Drops unsaved text of a server that has been removed. */
export function forget(sid) { for (const k of drafts.keys()) if (k.startsWith(sid + ' ')) drafts.delete(k); if (id === sid) id = null; }

export function setup(call, notice, role) {
  const base = path => path.slice(path.lastIndexOf('/') + 1), parent = path => path.slice(0, Math.max(path.lastIndexOf('/'), 0)), inside = (path, top) => path === top || path.startsWith(top + '/');
  const shut = () => ['offline', 'crashed'].includes(server.state) && !server.job;
  const dirty = () => open && drafts.has(key(open.path));

  function row(path, about, cls, onclick) {
    const title = base(path);
    const li = document.createElement('li'), b = document.createElement('button'), name = document.createElement('span'), more = document.createElement('small');
    name.textContent = title; more.textContent = about;
    b.className = cls;
    b.append(name, more);
    b.dataset.path = path;
    b.onclick = e => {
      if (!e.ctrlKey && !e.metaKey) return onclick ? onclick() : menuAt(b, path);
      if (!chosen.delete(path)) chosen.add(path);
      mark();
    };
    const dots = document.createElement('button');
    dots.className = 'more'; dots.textContent = '⋯';
    dots.setAttribute('aria-label', `จัดการ ${title}`);
    dots.onclick = () => menuAt(dots, path);
    li.append(b, dots);
    return li;
  }
  const weight = n => n >= 2 ** 30 ? `${(n / 2 ** 30).toFixed(1)} GB` : n >= 2 ** 20 ? `${(n / 2 ** 20).toFixed(1)} MB` : `${Math.ceil(n / 1024)} KB`;
  function fileRow(f, where = '') {
    const about = [where, weight(f.size), !f.edit && 'เปิดในเว็บไม่ได้', drafts.has(key(f.path)) && 'ยังไม่เซฟ'].filter(Boolean).join(', ');
    return row(f.path, about, 'file', f.edit ? () => { notice(''); load(f.path); } : null);
  }

  /** Asks for the folder or the search again and shows it. Only the newest answer counts. */
  async function refresh() {
    const at = id, mine = ++asked, words = $('file-search').value.trim(), folder = here;
    try {
      const got = await call('GET', words ? `/servers/${at}/files/search?words=${encodeURIComponent(words)}` : `/servers/${at}/files?folder=${encodeURIComponent(folder)}`);
      if (mine !== asked || at !== id) return false;
      seen = words ? { found: got } : got;
      chosen.clear();
      drawList();
      return true;
    } catch (e) {
      if (mine !== asked || at !== id) return false;
      if (!words && folder) { here = ''; return refresh(); }  // the folder is gone, so start from the top
      notice(e.message);
      return false;
    }
  }

  async function enter(folder) {
    here = folder;
    $('file-search').value = '';
    if (!await refresh()) return;
    $('paths').scrollTop = 0;
    ($('paths').querySelector('button:enabled') ?? $('trail').lastChild)?.focus();
  }

  function drawTrail() {
    const parts = here ? here.split('/') : [];
    $('trail').replaceChildren(...['ไฟล์', ...parts].map((name, i) => {
      const b = document.createElement('button');
      b.type = 'button';
      b.textContent = name;
      if (i === parts.length) b.setAttribute('aria-current', 'location');
      b.onclick = () => enter(parts.slice(0, i).join('/'));
      return b;
    }));
  }

  function drawList() {
    if (!seen) return;
    $('trail').hidden = !!seen.found;
    let rows;
    if (seen.found) {  // looked through every folder
      const { total, files } = seen.found;
      rows = files.map(f => fileRow(f, f.path.slice(0, Math.max(f.path.lastIndexOf('/'), 0))));
      $('file-count').textContent = total > files.length ? `เจอ ${total} ไฟล์ พิมพ์เพิ่มเพื่อหาให้แคบลง` : total ? `เจอ ${total} ไฟล์` : 'ไม่เจอไฟล์ชื่อนี้';
    } else {
      const { folders, files } = seen, waiting = [...drafts.keys()], many = folders.length + files.length > MOST;
      rows = folders.slice(0, MOST).map(f => row(f, [f === seen.world && 'แมพที่ใช้อยู่', waiting.some(k => k.startsWith(key(f) + '/')) && 'มีที่ยังไม่เซฟ'].filter(Boolean).join(', '), 'folder', () => enter(f)));
      rows.push(...files.slice(0, Math.max(0, MOST - folders.length)).map(f => fileRow(f)));
      $('file-count').textContent = ([folders.length && `${folders.length} โฟลเดอร์`, files.length && `${files.length} ไฟล์`].filter(Boolean).join(', ') || 'โฟลเดอร์ว่าง') + (many ? ` แสดง ${MOST} อันแรก ใช้ช่องค้นหาเพื่อหาที่เหลือ` : '');
      drawTrail();
    }
    $('paths').replaceChildren(...rows);
    mark();
  }

  function mark() {
    for (const b of $('paths').querySelectorAll('[data-path]')) {
      b.toggleAttribute('aria-current', b.dataset.path === open?.path);
      b.classList.toggle('chosen', chosen.has(b.dataset.path));
      b.classList.toggle('cut', cut.includes(b.dataset.path));
    }
    $('cabinet').classList.toggle('reading', !!open);
    $('file-open').hidden = !open;
    if (!open) return;
    $('file-save').disabled = !dirty();
    $('file-undo').disabled = !open.undo || dirty();
    $('file-undo').textContent = open.undo ? `ย้อนกลับ (${open.undo})` : 'ย้อนกลับ';
  }

  function showFile(f, note = '') {
    open = f;
    const draft = drafts.get(key(f.path));
    if (draft) f.stamp = draft.stamp;  // saving must still notice changes made since the draft began
    $('file-name').textContent = f.path;
    $('file-text').value = draft?.text ?? f.text;
    $('file-text').scrollTop = 0;
    $('file-note').textContent = note || (draft ? 'มีที่แก้ค้างไว้ ยังไม่ได้เซฟ' : 'ส่วนใหญ่มีผลหลังเปิดเซิร์ฟใหม่');
    drawList();
  }

  async function load(path) {
    const at = id;
    try { const f = await call('GET', `/servers/${at}/file?path=${encodeURIComponent(path)}`); if (at === id) showFile(f); }
    catch (e) { if (at === id) notice(e.message); }
  }

  function ask(title, text, yes, then) {
    $('ask-title').textContent = title; $('ask-text').textContent = text; $('ask-yes').textContent = yes;
    $('ask').returnValue = 'no';
    $('ask').onclose = () => { if ($('ask').returnValue === 'yes') then(); };
    $('ask').showModal();
  }

  async function save(force = false) {
    if (!dirty()) return;
    const at = id, { path, stamp } = open, text = $('file-text').value;
    notice('');
    try {
      const f = await working($('file-save'), () => call('PUT', `/servers/${at}/file`, { path, stamp, text, force }));
      if (!f) return;
      if (f.warning) { if (at === id && open?.path === path) ask('เซฟทั้งแบบนี้ไหม?', f.warning, 'เซฟเลย', () => save(true)); return; }
      const slot = `${at} ${path}`, later = drafts.get(slot);
      if (later && later.text !== text) later.stamp = f.stamp; else drafts.delete(slot);  // typed on while it was saving
      if (at !== id || open?.path !== path) return drawList();
      if (drafts.has(slot)) { open = f; mark(); return; }
      const top = $('file-text').scrollTop, caret = $('file-text').selectionStart;
      showFile(f, 'เซฟแล้ว ส่วนใหญ่มีผลหลังเปิดเซิร์ฟใหม่ ถ้าเซิร์ฟเปิดอยู่ mod บางตัวอาจเขียนทับ');
      $('file-text').setSelectionRange(caret, caret);
      $('file-text').scrollTop = top;
      burstFrom($('file-save'));
    } catch (e) { notice(e.message); play($('file-open'), 'nudge'); }
  }

  // --- changing which files there are

  const can = () => { if (!shut()) notice(server.job ? 'รอให้งานที่ทำอยู่เสร็จก่อนนะ' : 'ปิดเซิร์ฟก่อน แล้วค่อยเพิ่ม ลบ หรือเปลี่ยนชื่อ'); return shut(); };
  /** Does something to the files, then shows the folder again whether or not it worked. */
  async function act(work) {
    const at = id;
    notice('');
    try { await work(`/servers/${at}`); return true; } catch (e) { notice(e.message); return false; } finally { if (at === id) await refresh(); }
  }
  function dropDrafts(path) {
    for (const k of drafts.keys()) if (inside(k, key(path))) drafts.delete(k);
    if (open && inside(open.path, path)) { open = null; mark(); }
  }

  function askName(title, value, yes, then) {
    $('name-title').textContent = title; $('name-new').value = value; $('name-yes').textContent = yes;
    $('name-ask').returnValue = 'no';
    $('name-ask').onclose = () => { const name = $('name-new').value.trim(); if ($('name-ask').returnValue === 'yes' && name && name !== value) then(name); };
    $('name-ask').showModal();
    $('name-new').setSelectionRange(0, value.lastIndexOf('.') > 0 ? value.lastIndexOf('.') : value.length);
  }
  const at = name => here ? `${here}/${name}` : name;
  const create = folder => can() && askName(folder ? 'สร้างโฟลเดอร์' : 'สร้างไฟล์', folder ? 'โฟลเดอร์ใหม่' : 'ไฟล์ใหม่.txt', 'สร้าง', async name => {
    const path = at(name);
    if (await act(top => call('POST', `${top}/files/new`, { path, folder })) && !folder) load(path);
  });
  async function move(path, to) {
    if (open && inside(open.path, path)) { if (dirty()) return notice('เซฟไฟล์ที่แก้ค้างไว้ก่อนนะ'); open = null; }
    if ([...drafts.keys()].some(k => inside(k, key(path)))) return notice('เซฟไฟล์ที่แก้ค้างไว้ก่อนนะ');
    await call('POST', `/servers/${id}/files/move`, { path, to });
  }
  const rename = path => can() && askName('เปลี่ยนชื่อ', base(path), 'เปลี่ยน', name => act(() => move(path, parent(path) ? `${parent(path)}/${name}` : name)));
  const remove = paths => can() && ask(paths.length > 1 ? `ลบ ${paths.length} อันนี้?` : `ลบ ${base(paths[0])}?`, paths.includes(seen.world) ? 'นี่คือแมพที่ใช้อยู่ จะย้ายไปถังขยะ เปิดเซิร์ฟครั้งหน้าจะได้แมพใหม่ กู้คืนได้จากถังขยะ' : 'จะย้ายไปถังขยะก่อน กู้คืนได้', 'ลบ',
    () => act(async top => { for (const path of paths) { await call('POST', `${top}/files/delete`, { path }); dropDrafts(path); } }));
  const paste = () => can() && act(async () => { for (const path of cut.splice(0)) await move(path, at(base(path))); });
  const useWorld = path => can() && act(async top => { await call('POST', `${top}/files/world`, { path }); dropDrafts('server.properties'); });
  function download(path) {
    const a = document.createElement('a');
    a.href = `/api/servers/${id}/files/download?path=${encodeURIComponent(path)}`; a.download = base(path);
    a.click();
  }

  // --- the menu a right click opens

  function showMenu(x, y, items, from) {
    const menu = $('file-menu');
    menu.replaceChildren(...items.filter(Boolean).map(([text, run, cls = '']) => {
      const b = document.createElement('button');
      b.type = 'button'; b.setAttribute('role', 'menuitem'); b.tabIndex = -1; b.textContent = text; b.className = cls;
      b.onclick = () => { menu.hidePopover(); run(); };
      return b;
    }));
    if (menu.matches(':popover-open')) menu.hidePopover();
    menu.showPopover();
    menu.style.left = `${Math.max(8, Math.min(x, innerWidth - menu.offsetWidth - 8))}px`;
    menu.style.top = `${Math.max(8, Math.min(y, innerHeight - menu.offsetHeight - 8))}px`;
    menu.onkeydown = e => {
      const all = [...menu.children], now = all.indexOf(document.activeElement), step = { ArrowDown: 1, ArrowUp: -1 }[e.key];
      if (step) { e.preventDefault(); all[(now + step + all.length) % all.length].focus(); }
      if (e.key === 'Escape') from?.focus();
    };
    menu.firstChild?.focus();
  }
  function itemsFor(path) {
    const many = [...chosen];
    if (many.length > 1 && chosen.has(path)) return [[`ตัด ${many.length} อัน`, () => { cut = many; chosen.clear(); mark(); }], [`ลบ ${many.length} อัน`, () => remove(many), 'halt']];
    const f = (seen.found?.files ?? seen.files).find(x => x.path === path), folder = !f, fixed = path === 'server.properties';
    return [
      folder ? ['เปิด', () => enter(path)] : f.edit && ['เปิดแก้ไข', () => { notice(''); load(path); }],
      folder && seen.maps?.includes(path) && path !== seen.world && ['ใช้แมพนี้', () => useWorld(path)],
      !folder && ['ดาวน์โหลด', () => download(path)],
      !fixed && ['ตัด', () => { cut = [path]; mark(); }],
      !fixed && ['เปลี่ยนชื่อ', () => rename(path)],
      !fixed && ['ลบ', () => remove([path]), 'halt'],
    ];
  }
  const itemsHere = () => [
    ['อัปโหลดไฟล์', () => can() && $('up-files').click()], ['อัปโหลดโฟลเดอร์', () => can() && $('up-folder').click()],
    ['สร้างไฟล์', () => create(false)], ['สร้างโฟลเดอร์', () => create(true)],
    cut.length > 0 && [`วางที่นี่ (${cut.length})`, paste], ['โหลดใหม่', refresh], ['ถังขยะ', showBin],
  ];
  function menuAt(el, path) { const r = el.getBoundingClientRect(); showMenu(r.right - 40, r.bottom, itemsFor(path), el); }
  $('drawer').oncontextmenu = e => {
    if (!seen || e.target.closest('input')) return;
    e.preventDefault();
    const b = e.target.closest('li')?.querySelector('[data-path]');
    if (!b && seen.found) return;
    const keyed = !e.clientX && !e.clientY, r = (b ?? $('paths')).getBoundingClientRect();  // opened from the keyboard
    showMenu(keyed ? r.left + 30 : e.clientX, keyed ? r.top + 30 : e.clientY, b ? itemsFor(b.dataset.path) : itemsHere(), b);
  };

  // --- the bin

  async function showBin() {
    const at = id;
    let rows;
    try { rows = await call('GET', `/servers/${at}/trash`); } catch (e) { return notice(e.message); }
    if (at !== id) return;
    $('bin-hint').textContent = !rows.length ? 'ว่างเปล่า' : shut() ? '' : 'ปิดเซิร์ฟก่อนถึงจะกู้คืนได้';
    $('bin-list').replaceChildren(...rows.map(t => {
      const li = document.createElement('li'), text = document.createElement('span'), more = document.createElement('small');
      text.textContent = t.name;
      more.textContent = [t.what === 'replaced' && 'ถูกแทนที่', `${t.files} ไฟล์`, weight(t.size), new Date(t.at * 1000).toLocaleString('th-TH', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })].filter(Boolean).join(', ');
      text.append(more);
      const button = (label, cls, run) => { const b = document.createElement('button'); b.type = 'button'; b.className = `btn small ${cls}`; b.textContent = label; b.setAttribute('aria-label', `${label} ${t.name}`); b.onclick = () => run(b); return b; };
      const back = button('กู้คืน', 'go', b => working(b, async () => { $('bin').close(); if (await act(top => call('POST', `${top}/trash/${t.id}/restore`))) $('file-count').textContent = `กู้คืน ${t.name} แล้ว`; }));
      back.disabled = !shut();
      li.append(text, back);
      if (role() === 'admin') li.append(button('ลบถาวร', 'halt', () => { $('bin').close(); ask(`ลบ ${t.name} ถาวร?`, `${t.files} ไฟล์จะหายไปเลย เอากลับมาไม่ได้`, 'ลบถาวร', async () => { await act(top => call('DELETE', `${top}/trash/${t.id}`)); showBin(); }); }));
      return li;
    }));
    if (!$('bin').open) $('bin').showModal();
  }

  // --- uploading

  const choose = (count, some) => new Promise(done => {
    $('clash-text').textContent = `${some.join(', ')}${count > some.length ? ` และอีก ${count - some.length} ไฟล์` : ''} ถ้าแทนที่ ของเดิมจะไปอยู่ในถังขยะ`;
    $('clash-title').textContent = `มีไฟล์ชื่อซ้ำ ${count} ไฟล์`;
    $('clash').returnValue = 'no';
    $('clash').onclose = () => done($('clash').returnValue);
    $('clash').showModal();
  });
  async function upload(found) {
    if (sending || !can()) return;
    const at = id, folder = here, stop = new AbortController(), say = text => { $('up-text').textContent = text; };
    sending = { stop };
    notice(''); say('กำลังดูไฟล์'); $('up-bar').value = 0; drawState();
    let bad = [], done = 0, begun = null;
    try {
      const list = (await found).map(x => ({ ...x, path: folder ? `${folder}/${x.path}` : x.path }));
      if (!list.length) return;
      const ask = clash => call('POST', `/servers/${at}/uploads`, { files: list.map(x => [x.path, x.file.size]), clash });
      begun = await ask('ask');
      if (begun.clash) {
        const answer = await choose(begun.clash, begun.some);
        if (answer !== 'replace' && answer !== 'skip') { begun = null; return; }
        begun = await ask(answer);
      }
      const want = new Set(begun.paths), todo = list.filter(x => want.has(x.path));
      if (begun.id) bad = await send(at, begun.id, todo, (p, n) => { done = n; $('up-bar').value = p; say(`กำลังอัปโหลด ${Math.floor(p * 100)}% (${n}/${todo.length} ไฟล์)`); }, stop.signal);
      if (bad.length) notice(`${bad.length} ไฟล์ไม่สำเร็จ: ${bad.slice(0, 3).join(' / ')}`);
      if (stop.signal.aborted) notice(`หยุดแล้ว ใส่ไปได้ ${done} ไฟล์`);
    } catch (e) { notice(e.message); } finally {
      if (begun?.id) await call('POST', `/servers/${at}/uploads/${begun.id}/done`).then(() => { if (at === id) { server = { ...server, job: null }; wasBusy = false; } }).catch(() => {});  // don't wait to be told it is over
      sending = null;
      drawState();
      if (at === id) await refresh();
    }
  }
  $('up-stop').onclick = () => sending?.stop.abort();
  for (const name of ['up-files', 'up-folder']) $(name).onchange = e => { const list = picked(e.target.files); e.target.value = ''; upload(list); };
  let over = 0;
  const hasFiles = e => e.dataTransfer?.types.includes('Files');
  $('file-room').addEventListener('dragenter', e => { if (hasFiles(e)) { e.preventDefault(); over++; $('drawer').classList.add('over'); } });
  $('file-room').addEventListener('dragover', e => { if (hasFiles(e)) e.preventDefault(); });
  $('file-room').addEventListener('dragleave', e => { if (hasFiles(e) && --over <= 0) { over = 0; $('drawer').classList.remove('over'); } });
  $('file-room').addEventListener('drop', e => {
    if (!hasFiles(e)) return;
    e.preventDefault(); over = 0; $('drawer').classList.remove('over');
    if (!seen || seen.found) return notice('ล้างช่องค้นหาแล้วเข้าโฟลเดอร์ที่จะวางก่อนนะ');
    upload(dropped(e.dataTransfer));
  });
  $('add-files').onclick = () => can() && $('up-files').click();
  $('add-folder').onclick = () => can() && $('up-folder').click();
  $('new-file').onclick = () => create(false);
  $('new-folder').onclick = () => create(true);
  $('show-bin').onclick = showBin;

  function drawState() {
    const off = !shut() || !!sending;
    for (const b of ['add-files', 'add-folder', 'new-file', 'new-folder']) $(b).disabled = off;
    $('up-job').hidden = !sending;
    $('file-hint').textContent = sending ? 'อย่าเพิ่งปิดแท็บนี้จนกว่าจะเสร็จ' : server.job ? `กำลัง${server.job.what} ${Math.round(server.job.progress * 100)}%` : shut() ? 'ลากไฟล์หรือโฟลเดอร์มาวางได้เลย คลิกขวาเพื่อดูเมนู' : 'ตอนนี้แก้ไฟล์ได้อย่างเดียว จะเพิ่มหรือลบต้องปิดเซิร์ฟก่อน';
  }

  $('file-search').oninput = () => { clearTimeout(typing); typing = setTimeout(refresh, 200); };
  $('file-text').oninput = () => {
    const text = $('file-text').value, had = dirty();
    if (text === open.text) drafts.delete(key(open.path)); else drafts.set(key(open.path), { text, stamp: open.stamp });
    if (had !== dirty()) drawList();
  };
  $('file-text').onkeydown = e => { if ((e.ctrlKey || e.metaKey) && e.code === 'KeyS') { e.preventDefault(); save(); } };
  $('file-save').onclick = () => save();
  $('file-back').onclick = () => { open = null; mark(); };
  $('paths').onkeydown = e => {
    const path = e.target.closest('li')?.firstChild.dataset.path;
    if (path && path !== 'server.properties' && e.key === 'Delete') { e.preventDefault(); return remove(chosen.has(path) ? [...chosen] : [path]); }
    if (path && path !== 'server.properties' && e.key === 'F2') { e.preventDefault(); return rename(path); }
    if (e.key === 'Backspace' && here) { e.preventDefault(); enter(here.split('/').slice(0, -1).join('/')); }
  };
  $('file-reload').onclick = () => {
    const again = () => { drafts.delete(key(open.path)); notice(''); load(open.path); };
    if (dirty()) ask('ทิ้งที่แก้ไว้?', 'ที่พิมพ์ไว้และยังไม่ได้เซฟจะหาย', 'ทิ้งแล้วโหลดใหม่', again); else again();
  };
  $('file-undo').onclick = async () => {
    const at = id, { path, stamp } = open;
    notice('');
    try {
      const f = await working($('file-undo'), () => call('POST', `/servers/${at}/file/undo`, { path, stamp }));
      if (f && at === id && open?.path === path) showFile(f, 'ย้อนกลับแล้ว');
    } catch (e) { notice(e.message); }
  };
  $('open-folder').onclick = e => working(e.currentTarget, () => call('POST', `/servers/${id}/folder`)).catch(err => notice(err.message));
  addEventListener('beforeunload', e => { if (drafts.size || sending) e.preventDefault(); });

  return (s, fresh) => {
    const same = s.id === id, done = same && wasBusy && !s.job && !sending;
    server = s; wasBusy = !!s.job;
    if (!same) { id = s.id; seen = null; here = ''; open = null; cut = []; chosen.clear(); $('file-search').value = ''; $('paths').replaceChildren(); $('file-count').textContent = 'กำลังหาไฟล์...'; mark(); }
    drawState();
    if (fresh || done) refresh();
  };
}
