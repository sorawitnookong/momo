// Dropping a server pack: send the zip, then fill the form with what Momo read from it.
import { play } from './motion.js';

const $ = id => document.getElementById(id);
const IDLE = 'ใส่ Server Pack';

function send(file, onProgress) {  // fetch can't tell how far an upload has come
  return new Promise((done, fail) => {
    const x = new XMLHttpRequest();
    x.open('POST', '/api/packs');
    x.setRequestHeader('content-type', 'application/octet-stream');
    x.responseType = 'json';
    x.upload.onprogress = e => onProgress(e.total ? e.loaded / e.total : 0);
    x.onload = () => x.status === 200 ? done(x.response) : fail(new Error(typeof x.response?.detail === 'string' ? x.response.detail : 'อัปโหลดไม่สำเร็จ ลองใหม่อีกครั้ง'));
    x.onerror = () => fail(new Error('อัปโหลดไม่สำเร็จ ดูว่า Momo ยังเปิดอยู่ไหม'));
    x.send(file);
  });
}

const tidy = name => name.replace(/\.zip$/i, '').replace(/[-_. ]*server([-_. ]?pack)?$/i, '').replace(/[-_]+/g, ' ').trim().slice(0, 40);

export function setup(call, onFound, onGone) {
  let got = null, busy = false;

  function clear() {
    got = null;
    $('pack-drop').hidden = false;
    $('pack-got').hidden = true;
    $('pack-error').textContent = '';
  }

  async function put(file) {
    if (!file || busy) return;
    $('pack-error').textContent = '';
    busy = true;
    $('pack-drop').setAttribute('aria-busy', 'true');
    $('pack-file').disabled = true;
    $('pack-bar').hidden = false;
    $('pack-bar').value = 0;
    try {
      const p = await send(file, at => {
        $('pack-bar').value = at;
        $('pack-text').textContent = at < 1 ? `กำลังอัปโหลด ${Math.floor(at * 100)}%` : 'กำลังอ่าน pack';
      });
      got = p.id;
      $('pack-name').textContent = file.name;
      $('pack-about').textContent = [`mod ${p.mods} ไฟล์ แตกแล้ว ${(p.size / 2 ** 30).toFixed(1)} GB`,
        p.kind ? 'เลือกเวอร์ชันข้างล่างให้แล้ว เช็กก่อนสร้างนะ' : 'หาไม่เจอว่าใช้ตัวไหน เลือกข้างล่างเองนะ',
        p.extra_java && 'ค่า Java พิเศษใน pack จะไม่ถูกใช้'].filter(Boolean).join(', ');
      $('pack-drop').hidden = true;
      $('pack-got').hidden = false;
      onFound({ ...p, name: tidy(file.name) });
    } catch (e) { $('pack-error').textContent = e.message; play($('pack-error'), 'nudge'); }
    busy = false;
    $('pack-drop').removeAttribute('aria-busy');
    $('pack-file').disabled = false;
    $('pack-bar').hidden = true;
    $('pack-text').textContent = IDLE;
  }

  $('pack-file').onchange = e => { put(e.target.files[0]); e.target.value = ''; };
  for (const t of ['dragenter', 'dragover']) $('pack-drop').addEventListener(t, e => { e.preventDefault(); $('pack-drop').classList.add('over'); });
  for (const t of ['dragleave', 'drop']) $('pack-drop').addEventListener(t, e => { e.preventDefault(); $('pack-drop').classList.remove('over'); });
  $('pack-drop').addEventListener('drop', e => put(e.dataTransfer.files[0]));
  $('pack-off').onclick = () => { call('DELETE', `/packs/${got}`).catch(() => {}); clear(); onGone(); };
  return { id: () => got, busy: () => busy, used: () => { clear(); onGone(); } };
}
