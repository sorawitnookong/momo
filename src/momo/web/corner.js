// The two signs hanging top right: the bell and the Momo account.
import { burstFrom, play, working } from './motion.js';
import { CAT } from './houses.js';

const $ = id => document.getElementById(id);
const DOT = { online: '#74c39e', ready: '#74c39e', joined: '#86bfdf', left: '#c9b3f5', stopped: '#e8bd68', friend: '#c9b3f5', overdue: '#e8bd68', crashed: '#d64560', failed: '#d64560' };
const FACES = {
  momo: ['Momo', '<use href="#block"/><circle cx="35" cy="52" r="5" fill="#45206f"/><circle cx="65" cy="52" r="5" fill="#45206f"/><path d="M43 63q7 8 14 0" fill="none" stroke="#45206f" stroke-width="4" stroke-linecap="round"/>'],
  kumo: ['Kumo', `<rect width="100" height="100" rx="20" fill="#c8b6f0"/>${CAT}`],
  melly: ['Melly', '<circle cx="50" cy="50" r="45" fill="#fff" stroke="#b58cf5" stroke-width="5"/><circle cx="36" cy="52" r="5" fill="#45206f"/><circle cx="64" cy="52" r="5" fill="#45206f"/><path d="M43 63q7 7 14 0" fill="none" stroke="#45206f" stroke-width="4" stroke-linecap="round"/><circle cx="26" cy="62" r="6" fill="#ffb3c8"/><circle cx="74" cy="62" r="6" fill="#ffb3c8"/>'],
};
const face = who => `<svg viewBox="0 0 100 100" aria-hidden="true">${(FACES[who] ?? FACES.momo)[1]}</svg>`;
let latest = null;

function ago(at) {
  const s = Date.now() / 1000 - at;
  if (s < 60) return 'เมื่อกี้';
  if (s < 3600) return `${Math.floor(s / 60)} นาทีที่แล้ว`;
  if (s < 86400) return `${Math.floor(s / 3600)} ชั่วโมงที่แล้ว`;
  return new Date(at * 1000).toLocaleString('th-TH', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
}

export function setup(call, { goTo, relogin, ask }) {
  const news = async () => {
    const { items, seen } = await call('GET', '/notices');
    $('bell-clear').hidden = !items.length;
    $('news').replaceChildren(...(items.length ? items : [{ text: 'ยังไม่มีอะไรใหม่ เงียบสงบดี' }]).map(n => {
      const li = document.createElement('li');
      if (!n.id) { li.textContent = n.text; return li; }
      const b = document.createElement('button'), t = document.createElement('span'), when = document.createElement('small');
      t.textContent = n.text; when.textContent = ago(n.at);
      b.style.setProperty('--dot', DOT[n.kind] ?? '#c9b3f5');
      b.classList.toggle('new', n.id > seen);
      b.onclick = () => { $('bell-panel').hidePopover(); goTo(n.server); };
      b.append(t, when); li.append(b);
      return li;
    }));
    if (items.length && items[0].id > seen) await call('POST', '/notices/seen', { upto: items[0].id });
  };
  $('bell-panel').addEventListener('toggle', e => { if (e.newState === 'open') news().catch(() => {}); });
  $('bell-clear').onclick = () => { $('news').replaceChildren(); $('bell-clear').hidden = true; call('DELETE', '/notices').then(news, news).catch(() => {}); };

  const note = t => { $('me-note').textContent = t; };
  const me = data => {
    $('me-pic').innerHTML = face(data.avatar);
    $('me-name').textContent = data.name;
    $('me').setAttribute('aria-label', `บัญชี Momo ของ ${data.name}`);
    $('me-form').elements.name.value = data.name;
    $('faces').replaceChildren(...Object.entries(FACES).map(([id, [name]]) => {
      const l = document.createElement('label'), i = document.createElement('input'), pic = document.createElement('span');
      Object.assign(i, { type: 'radio', name: 'avatar', value: id, checked: id === data.avatar, className: 'sr' });
      i.setAttribute('aria-label', name);
      pic.className = 'avatar'; pic.innerHTML = face(id);
      l.append(i, pic);
      return l;
    }));
    $('me-facts').textContent = `${data.previous ? `เข้าใช้ครั้งก่อน ${ago(data.previous.at)} จาก ${data.previous.ip}` : 'เข้าใช้ครั้งแรก'} ตอนนี้เข้าอยู่ ${data.sessions} เครื่อง`;
    $('others').hidden = data.sessions < 2;
  };
  const load = () => call('GET', '/account').then(me).catch(() => {});
  const doing = (button, work, done) => working(button, () => work().then(() => { note(done); burstFrom(button); }, e => { note(e.message); play($('me-note'), 'nudge'); }));
  $('me-form').onsubmit = e => {
    e.preventDefault();
    const f = e.target.elements;
    const old = [$('me-pic').innerHTML, $('me-name').textContent];
    $('me-pic').innerHTML = face(f.avatar.value); $('me-name').textContent = f.name.value;
    doing(e.submitter, () => call('PUT', '/account', { name: f.name.value, avatar: f.avatar.value }).then(me, err => { [$('me-pic').innerHTML, $('me-name').textContent] = old; throw err; }), 'บันทึกแล้ว');
  };
  $('pw-form').onsubmit = e => {
    e.preventDefault();
    const f = e.target.elements;
    doing(e.submitter, () => call('POST', '/account/password', { old: f.old.value, new: f.new.value }).then(() => { e.target.reset(); load(); relogin(); }), 'เปลี่ยนรหัสแล้ว เครื่องอื่นต้องเข้าใหม่');
  };
  $('others').onclick = e => doing(e.currentTarget, () => call('POST', '/account/logout-others').then(me), 'ให้เครื่องอื่นออกหมดแล้ว');
  $('logout').onclick = () => call('POST', '/logout').then(() => location.reload(), e => note(e.message));
  const guest = (name, role) => { friend = true; $('me-role').textContent = `${name} เป็น${role === 'helper' ? 'ผู้ช่วย' : ' User'}`; $('me-pic').innerHTML = face('melly'); $('me-name').textContent = name; $('me').setAttribute('aria-label', `บัญชี Momo ของ ${name}`); };
  let friend = false;
  const loadPeople = people(call, ask);
  const open = () => { note(''); if (!friend) { load(); loadPeople(); } };
  return { load, guest, open };
}

/** The admin's list of friends who may use Momo. */
function people(call, ask) {
  const say = t => { $('people-note').textContent = t; };
  const show = data => {
    $('radmin-on').checked = data.radmin;
    $('people-link').textContent = !data.radmin ? 'ตอนนี้ปิดอยู่ เข้าได้แค่คนในบ้าน'
      : data.here ? `ให้เพื่อนเปิด http://${data.here}:${location.port || 80}/ เข้าได้เฉพาะเพื่อนที่ใส่ IP ไว้` : 'เครื่องนี้ยังไม่ได้เปิด Radmin VPN เพื่อนเลยยังเข้าไม่ได้';
    $('people-list').replaceChildren(...data.people.map(p => {
      const li = document.createElement('li'), text = document.createElement('span'), more = document.createElement('small'), out = document.createElement('button'), role = document.createElement('select');
      text.textContent = p.name; more.textContent = p.ip || 'เข้าได้เฉพาะในบ้าน';
      text.append(more);
      out.type = 'button'; out.className = 'btn small halt'; out.textContent = 'เอาออก'; out.setAttribute('aria-label', `เอา ${p.name} ออก`);
      out.onclick = () => act(out, () => call('DELETE', `/users/${p.id}`), `${p.name} เข้าไม่ได้แล้ว`);
      for (const [value, name] of [['user', 'User'], ['helper', 'ผู้ช่วย']]) role.add(new Option(name, value, false, p.role === value));
      role.setAttribute('aria-label', `ระดับของ ${p.name}`);
      role.onchange = () => {
        const want = role.value, set = () => act(role, () => call('PUT', `/users/${p.id}/role`, { role: want }), `${p.name} เป็น${want === 'helper' ? 'ผู้ช่วย' : ' User'} แล้ว`).then(ok => { if (!ok) role.value = p.role; });
        if (want === 'user') return set();
        role.value = p.role;  // stays as it was unless they say yes
        ask({ title: `ให้ ${p.name} เป็นผู้ช่วย?`, text: 'ผู้ช่วยใส่ mod ได้ ซึ่งเท่ากับรันโปรแกรมอะไรก็ได้บนเครื่องนี้ รวมถึงอ่านไฟล์ส่วนตัว ให้เฉพาะคนที่ไว้ใจมากๆ', yes: 'ให้เป็นผู้ช่วย' }, set);
      };
      li.append(text, role, out);
      return li;
    }));
  };
  const act = (button, work, done) => { say(''); return working(button, () => work().then(data => { show(data); say(done); return true; }, e => { say(e.message); return false; })); };
  const load = () => call('GET', '/users').then(show, e => say(e.message));
  $('radmin-on').onchange = async e => {
    const on = e.target.checked;
    try { show(await call('PUT', '/users/radmin', { on })); say(on ? 'เปิดแล้ว' : 'ปิดแล้ว'); } catch (err) { e.target.checked = !on; say(err.message); }
  };
  $('people-form').onsubmit = async e => {
    e.preventDefault();
    const form = e.target, f = form.elements;
    if (await act(e.submitter, () => call('POST', '/users', { name: f.name.value, password: f.password.value, ip: f.ip.value }), `เพิ่ม ${f.name.value} แล้ว ส่งชื่อกับรหัสให้เพื่อนได้เลย`)) form.reset();
  };
  return () => { say(''); return load(); };
}

export function drawBell(bell) {
  $('count').hidden = !bell.unread;
  $('count').textContent = bell.unread > 9 ? '9+' : bell.unread;
  $('bell').setAttribute('aria-label', bell.unread ? `แจ้งเตือนใหม่ ${bell.unread} เรื่อง` : 'แจ้งเตือน');
  if (latest !== null && bell.latest > latest) {
    $('bell').classList.remove('ring'); void $('bell').offsetWidth; $('bell').classList.add('ring');
  }
  latest = bell.latest;
}
