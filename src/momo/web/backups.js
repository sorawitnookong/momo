// Copies of one server's world: make one, put one back, delete one.
import { working } from './motion.js';

const $ = id => document.getElementById(id);
const KEEP = 5;
const size = b => b >= 2 ** 30 ? `${(b / 2 ** 30).toFixed(1)} GB` : `${Math.max(1, Math.round(b / 2 ** 20))} MB`;
const when = at => new Date(at * 1000).toLocaleString('th-TH', { weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });

export function setup(call, notice, ask, role) {
  let server = null, rows = [], wasBusy = false;

  const allow = () => {
    const shut = ['offline', 'crashed'].includes(server.state), busy = !!server.job;
    $('backup-go').disabled = busy || !(shut || server.state === 'online');
    $('backup-hint').textContent = !rows.length ? 'ยังไม่มี backup ทำไว้ก่อนเริ่มเล่นหรือก่อนลง mod ใหม่นะ' : role() === 'user' ? 'จะกู้คืนหรือลบ ให้บอกแอดมิน' : shut ? 'กู้คืนแล้วแมพตอนนี้จะถูกเก็บเป็น backup ไว้ให้ก่อน' : 'จะกู้คืนต้องปิดเซิร์ฟก่อน';
    for (const b of $('backup-list').querySelectorAll('button')) b.disabled = busy || (b.dataset.act === 'restore' && !shut);
  };
  const button = (row, act, text, cls, label, onclick) => {
    const b = document.createElement('button');
    b.className = 'btn small ' + cls; b.dataset.act = act; b.textContent = text; b.onclick = onclick;
    b.setAttribute('aria-label', `${label} ${when(row.at)}`);
    return b;
  };
  const load = async () => {
    const id = server.id;
    let got;
    try { got = await call('GET', `/servers/${id}/backups`); } catch (e) { return notice(e.message); }
    if (id !== server.id) return;
    rows = got;
    $('backup-list').replaceChildren(...rows.map(r => {
      const li = document.createElement('li'), text = document.createElement('span'), more = document.createElement('small');
      text.textContent = when(r.at);
      more.textContent = (r.label === 'before' ? 'แมพก่อนกู้คืน ' : '') + size(r.size);
      text.append(more);
      li.append(text);
      if (role() !== 'user') li.append(button(r, 'restore', 'กู้คืน', 'go', 'กู้คืน backup', () => ask({ title: 'กู้คืนแมพนี้?', text: `แมพจะกลับไปเป็นของ ${when(r.at)} ส่วนแมพตอนนี้จะเก็บเป็น backup ไว้ให้ก่อน mod กับ config ไม่เปลี่ยน`, yes: 'กู้คืน' }, () => call('POST', `/servers/${id}/backups/${r.id}/restore`))));
      if (role() === 'admin') li.append(button(r, 'delete', 'ลบ', 'halt', 'ลบ backup', () => ask({ title: 'ลบ backup นี้?', text: `backup ของ ${when(r.at)} จะหายไปเลย เอากลับมาไม่ได้`, yes: 'ลบ' }, async () => { await call('DELETE', `/servers/${id}/backups/${r.id}`); await load(); })));
      return li;
    }));
    allow();
  };

  $('backup-go').onclick = () => {
    const id = server.id, go = drop => working($('backup-go'), () => call('POST', `/servers/${id}/backups`, { drop }));
    const oldest = rows.at(-1);
    if (rows.length >= KEEP && role() !== 'admin') return notice('backup เต็มแล้ว บอกแอดมินให้ลบอันเก่าก่อนนะ');
    if (rows.length < KEEP) return go(null).catch(e => notice(e.message));
    ask({ title: `มี backup ครบ ${rows.length} อันแล้ว`, text: `ทำอันใหม่แล้วลบอันเก่าสุด (${when(oldest.at)}) ให้เลยไหม อันเก่าจะถูกลบหลังอันใหม่เสร็จเรียบร้อยเท่านั้น ถ้าอยากเก็บไว้ ให้ยกเลิกแล้วลบอันอื่นแทน`, yes: 'ทำใหม่ ลบอันเก่า' }, () => go(oldest.id));
  };

  return (s, fresh) => {
    const done = wasBusy && !s.job && !fresh;
    if (server?.id !== s.id) { rows = []; $('backup-list').replaceChildren(); }
    server = s; wasBusy = !!s.job;
    $('backup-job').hidden = !s.job;
    if (s.job) { $('backup-step').textContent = `กำลัง${s.job.what === 'backup' ? ' backup' : s.job.what} ${Math.round(s.job.progress * 100)}%`; $('backup-bar').value = s.job.progress; }
    $('backup-error').textContent = s.trouble ?? '';
    allow();
    if (fresh || done) load();
  };
}
