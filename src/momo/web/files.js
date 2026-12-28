// The config files of one server. Text that isn't saved yet waits in `drafts`, so moving around never loses it.
import { burstFrom, play, working } from './motion.js';

const $ = id => document.getElementById(id);
const MOST = 500;
let id = null, here = '', seen = null, asked = 0, typing = null, open = null;  // open: the file as the server last gave it
const drafts = new Map();
const key = path => `${id} ${path}`;

/** Drops unsaved text of a server that has been removed. */
export function forget(sid) { for (const k of drafts.keys()) if (k.startsWith(sid + ' ')) drafts.delete(k); if (id === sid) id = null; }

export function setup(call, notice) {
  const dirty = () => open && drafts.has(key(open.path));

  function row(title, about, cls, onclick) {
    const li = document.createElement('li'), b = document.createElement('button'), name = document.createElement('span'), more = document.createElement('small');
    name.textContent = title; more.textContent = about;
    b.className = cls;
    b.append(name, more);
    if (onclick) b.onclick = onclick; else b.disabled = true;
    li.append(b);
    return li;
  }
  const weight = n => n >= 2 ** 30 ? `${(n / 2 ** 30).toFixed(1)} GB` : n >= 2 ** 20 ? `${(n / 2 ** 20).toFixed(1)} MB` : `${Math.ceil(n / 1024)} KB`;
  function fileRow(f, where = '') {
    const about = [where, weight(f.size), !f.edit && 'เปิดในเว็บไม่ได้', drafts.has(key(f.path)) && 'ยังไม่เซฟ'].filter(Boolean).join(', ');
    const li = row(f.path.slice(f.path.lastIndexOf('/') + 1), about, 'file', f.edit ? () => { notice(''); load(f.path); } : null);
    li.firstChild.dataset.path = f.path;
    return li;
  }

  /** Asks for the folder or the search again and shows it. Only the newest answer counts. */
  async function refresh() {
    const at = id, mine = ++asked, words = $('file-search').value.trim(), folder = here;
    try {
      const got = await call('GET', words ? `/servers/${at}/files/search?words=${encodeURIComponent(words)}` : `/servers/${at}/files?folder=${encodeURIComponent(folder)}`);
      if (mine !== asked || at !== id) return false;
      seen = words ? { found: got } : got;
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
      rows = folders.slice(0, MOST).map(f => row(f.slice(f.lastIndexOf('/') + 1), waiting.some(k => k.startsWith(key(f) + '/')) ? 'มีที่ยังไม่เซฟ' : '', 'folder', () => enter(f)));
      rows.push(...files.slice(0, Math.max(0, MOST - folders.length)).map(f => fileRow(f)));
      $('file-count').textContent = ([folders.length && `${folders.length} โฟลเดอร์`, files.length && `${files.length} ไฟล์`].filter(Boolean).join(', ') || 'โฟลเดอร์ว่าง') + (many ? ` แสดง ${MOST} อันแรก ใช้ช่องค้นหาเพื่อหาที่เหลือ` : '');
      drawTrail();
    }
    $('paths').replaceChildren(...rows);
    mark();
  }

  function mark() {
    for (const b of $('paths').querySelectorAll('.file')) b.toggleAttribute('aria-current', b.dataset.path === open?.path);
    $('cabinet').classList.toggle('reading', !!open);
    $('file-open').hidden = !open;
    $('file-none').hidden = !!open;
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

  $('file-search').oninput = () => { clearTimeout(typing); typing = setTimeout(refresh, 200); };
  $('file-text').oninput = () => {
    const text = $('file-text').value, had = dirty();
    if (text === open.text) drafts.delete(key(open.path)); else drafts.set(key(open.path), { text, stamp: open.stamp });
    if (had !== dirty()) drawList();
  };
  $('file-text').onkeydown = e => { if ((e.ctrlKey || e.metaKey) && e.code === 'KeyS') { e.preventDefault(); save(); } };
  $('file-save').onclick = () => save();
  $('file-back').onclick = () => { open = null; mark(); };
  $('paths').onkeydown = e => { if (e.key === 'Backspace' && here) { e.preventDefault(); enter(here.split('/').slice(0, -1).join('/')); } };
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
  addEventListener('beforeunload', e => { if (drafts.size) e.preventDefault(); });

  return async sid => {
    const same = sid === id;
    if (!same) { id = sid; seen = null; here = ''; open = null; $('file-search').value = ''; $('paths').replaceChildren(); $('file-count').textContent = 'กำลังหาไฟล์...'; mark(); }
    await refresh();
  };
}
