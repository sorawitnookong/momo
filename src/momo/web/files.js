// The config files of one server. Text that isn't saved yet waits in `drafts`, so moving around never loses it.
import { burstFrom, play, working } from './motion.js';

const $ = id => document.getElementById(id);
const MOST = 200;
let id = null, all = [], open = null;  // open: the file as the server last gave it
const drafts = new Map();
const key = path => `${id} ${path}`;

export function setup(call, notice) {
  const dirty = () => open && drafts.has(key(open.path));

  function drawList() {
    const words = $('file-search').value.toLowerCase().split(/\s+/).filter(Boolean);
    const found = all.filter(p => words.every(w => p.toLowerCase().includes(w)));
    $('file-count').textContent = found.length > MOST ? `เจอ ${found.length} ไฟล์ พิมพ์เพิ่มเพื่อหาให้แคบลง` : found.length ? `${found.length} ไฟล์` : 'ไม่เจอไฟล์ ถ้าเพิ่งสร้างเซิร์ฟ ลองเปิดเซิร์ฟสักครั้งก่อน';
    $('paths').replaceChildren(...found.slice(0, MOST).map(path => {
      const li = document.createElement('li'), b = document.createElement('button'), name = document.createElement('span'), where = document.createElement('small');
      const cut = path.lastIndexOf('/');
      name.textContent = path.slice(cut + 1) + (drafts.has(key(path)) ? ' (ยังไม่เซฟ)' : '');
      where.textContent = path.slice(0, Math.max(cut, 0));
      b.dataset.path = path;
      b.append(name, where);
      b.onclick = () => { notice(''); load(path); };
      li.append(b);
      return li;
    }));
    mark();
  }

  function mark() {
    for (const b of $('paths').querySelectorAll('button')) b.toggleAttribute('aria-current', b.dataset.path === open?.path);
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

  $('file-search').oninput = drawList;
  $('file-text').oninput = () => {
    const text = $('file-text').value, had = dirty();
    if (text === open.text) drafts.delete(key(open.path)); else drafts.set(key(open.path), { text, stamp: open.stamp });
    if (had !== dirty()) drawList();
  };
  $('file-text').onkeydown = e => { if ((e.ctrlKey || e.metaKey) && e.code === 'KeyS') { e.preventDefault(); save(); } };
  $('file-save').onclick = () => save();
  $('file-back').onclick = () => { open = null; mark(); };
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
    if (!same) { id = sid; all = []; open = null; $('file-search').value = ''; $('paths').replaceChildren(); $('file-count').textContent = 'กำลังหาไฟล์...'; mark(); }
    try {
      const list = await call('GET', `/servers/${sid}/files`);
      if (sid !== id) return;
      all = list;
      drawList();
    } catch (e) { if (sid === id) notice(e.message); }
  };
}
