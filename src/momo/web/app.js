import { drawMomo, drawStack, drawStreet, place, pulse } from './scene.js';

const $ = id => document.getElementById(id);
const LABEL = { installing: 'กำลังสร้าง', failed: 'สร้างไม่สำเร็จ', offline: 'ปิดอยู่', starting: 'กำลังเปิด', online: 'ออนไลน์', stopping: 'กำลังเซฟและปิด', crashed: 'ล่ม' };
const POKES = ['ฮึบ!', 'จั๊กจี้นะ', 'วันนี้ขุดเพชรกันไหม'];
let state = { servers: [], host: { cpu: 0, ram: 0, ram_mb: 0 } }, selected = null, view = 'home', before = {};
let chatter = null, retry = null, shownLog = null, lastActs = '';

async function call(method, path, body) {
  let r;
  try {
    r = await fetch('/api' + path, { method, headers: { 'content-type': 'application/json' }, body: body && JSON.stringify(body) });
  } catch { throw new Error('ติดต่อ Momo ไม่ได้ ดูว่าโปรแกรมยังเปิดอยู่ไหม'); }
  const data = await r.json().catch(() => ({}));
  if (r.ok) return data;
  if (r.status === 401 && path !== '/login') enter();
  throw new Error(typeof data.detail === 'string' ? data.detail : 'ข้อมูลที่กรอกยังไม่ถูก ลองเช็กอีกที');
}

function notice(text) { $('notice').textContent = text; $('notice').hidden = !text; }
const current = () => state.servers.find(s => s.id === selected);

// --- getting in

async function enter() {
  let s;
  try { s = await call('GET', '/session'); } catch { return setTimeout(enter, 3000); }
  $('gate').hidden = s.signed_in;
  $('world').hidden = !s.signed_in;
  if (s.signed_in) return connect();
  const setup = s.needs_setup;
  $('gate-text').textContent = !setup ? 'ใส่รหัสเพื่อเข้าบ้าน' : s.can_setup ? 'ตั้งรหัสสำหรับเข้า Momo อย่างน้อย 8\u00a0ตัว' : 'ยังไม่ได้ตั้งรหัส เปิด Momo ที่เครื่องที่รันเซิร์ฟแล้วตั้งรหัสที่นั่นก่อน';
  $('gate-go').textContent = setup ? 'ตั้งรหัส' : 'เข้าบ้าน';
  $('gate-go').disabled = $('password').disabled = setup && !s.can_setup;
  $('password').autocomplete = setup ? 'new-password' : 'current-password';
  $('gate-form').onsubmit = async e => {
    e.preventDefault();
    $('gate-error').textContent = '';
    try { await call('POST', setup ? '/setup' : '/login', { password: $('password').value }); $('password').value = ''; enter(); }
    catch (err) { $('gate-error').textContent = err.message; }
  };
  $('password').focus();
}

function connect() {
  clearTimeout(retry);
  const ws = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/api/ws`);
  ws.onopen = () => { notice(''); shownLog = null; };
  ws.onmessage = e => {
    const m = JSON.parse(e.data);
    if (m.type === 'state') { state = m; draw(); }
    else if (m.id === selected) addLines(m.lines);
  };
  ws.onclose = () => { if (!$('world').hidden) { notice('การเชื่อมต่อหลุด กำลังต่อใหม่...'); retry = setTimeout(enter, 2000); } };
}

// --- console

function addLines(lines) {
  const box = $('log'), atEnd = box.scrollHeight - box.scrollTop - box.clientHeight < 40;
  for (const text of lines) {
    const d = document.createElement('div');
    d.textContent = text;
    if (/\/(ERROR|FATAL)\]|^Error|Exception/.test(text)) d.className = 'bad';
    else if (/\]: Done \(/.test(text)) d.className = 'ok';
    box.append(d);
  }
  while (box.childElementCount > 500) box.firstChild.remove();
  if (atEnd) box.scrollTop = box.scrollHeight;
}

async function loadLog(id) {
  shownLog = id;
  try {
    const lines = await call('GET', `/servers/${id}/log`);
    if (shownLog !== id) return;
    $('log').replaceChildren();
    addLines(lines);
    $('log').scrollTop = $('log').scrollHeight;
  } catch (e) { notice(e.message); }
}

// --- drawing

function mood(s, host) {
  if (!s) return ['sleep', 'ยังไม่มีบ้านเลย สร้างหลังแรกกันไหม'];
  const busy = host.cpu > 80 || host.ram > 80;
  return {
    installing: ['happy', 'กำลังก่อบ้านอยู่นะ'], failed: ['scared', 'สร้างไม่สำเร็จ ลองใหม่กันนะ'],
    offline: ['sleep', 'ง่วง... กดเปิดเซิร์ฟปลุกเราหน่อย'], starting: ['happy', 'กำลังเปิดไฟ รอแป๊บนะ'],
    stopping: ['sleep', s.overdue ? 'ปิดนานผิดปกติ ลองดู console นะ' : 'เซฟแมพก่อนนอนนะ'], crashed: ['scared', 'แย่แล้ว เซิร์ฟล่ม ดู console ข้างล่างนะ'],
    online: [busy ? 'hot' : 'happy', busy ? 'ร้อนจัง เครื่องทำงานหนักอยู่' : s.players.online ? `มีเพื่อนอยู่ในบ้าน ${s.players.online} คน` : 'บ้านเปิดแล้ว ชวนเพื่อนมาสิ'],
  }[s.state];
}

function actions(s) {
  if (s.state === 'failed') return [['dismiss', 'เอาออก', '']];
  if (s.state === 'offline' || s.state === 'crashed') return [['start', 'เปิดเซิร์ฟ', 'go']];
  if (s.state === 'online') return [['restart', 'รีสตาร์ต', ''], ['stop', 'ปิดเซิร์ฟ', 'halt']];
  if (s.state === 'starting') return [['stop', 'ยกเลิกการเปิด', '']];
  if (s.state === 'stopping' && s.overdue) return [['kill', 'บังคับปิด', 'halt']];
  return [];
}

function draw() {
  const { servers, host } = state;
  if (!current()) selected = servers[0]?.id ?? null;
  const s = current();
  drawStreet(servers, selected, x => LABEL[x.state], id => { selected = id; show('home'); });
  drawStack('cpu', 'CPU', host.cpu);
  drawStack('ram', 'RAM', host.ram);
  if (!chatter) drawMomo(...mood(s, host));
  if (s && before[s.id] === 'starting' && s.state === 'online') pulse('hop', 800);
  before = Object.fromEntries(servers.map(x => [x.id, x.state]));

  $('home').hidden = view !== 'home';
  $('create').hidden = view !== 'create';
  document.querySelectorAll('nav [data-view]').forEach(b => b.toggleAttribute('aria-current', b.dataset.view === view));
  $('empty').hidden = !!s;
  $('detail').hidden = !s;
  if (!s) return;
  const making = s.state === 'installing' || s.state === 'failed';
  $('name').textContent = s.name;
  $('tag').textContent = LABEL[s.state];
  $('tag').className = 'tag ' + s.state;
  $('meta').textContent = [`${s.kind === 'vanilla' ? 'Vanilla' : s.kind} ${s.version}`, s.java && `Java ${s.java}`, `port ${s.port}`,
    s.state === 'online' && `ผู้เล่น ${s.players.online}/${s.players.max}`, s.mem_mb && `ใช้ RAM ${(s.mem_mb / 1024).toFixed(1)}/${s.ram_mb / 1024} GB`].filter(Boolean).join(', ');
  const acts = actions(s), key = s.id + JSON.stringify(acts);
  if (key !== lastActs) {  // rebuilt only on change, so a click or focus is never lost
    lastActs = key;
    $('acts').replaceChildren(...acts.map(([act, text, cls]) => {
      const b = document.createElement('button');
      b.className = 'btn ' + cls; b.textContent = text; b.setAttribute('aria-label', `${text} ${s.name}`);
      b.onclick = () => act === 'kill' ? askKill(s) : run(b, act, s.id);
      return b;
    }));
  }
  $('build').hidden = !making;
  $('console').hidden = making;
  $('step').textContent = s.reason || s.step || '';
  $('bar').hidden = s.state === 'failed';
  $('bar').value = s.progress ?? 0;
  $('line').disabled = $('command').querySelector('button').disabled = s.state !== 'online';
  if (!making && shownLog !== s.id) loadLog(s.id);
}

async function run(button, act, id) {
  button.disabled = true;
  notice('');
  try {
    if (act === 'dismiss') await call('DELETE', `/servers/${id}`);
    else await call('POST', `/servers/${id}/${act}`);
    if (act === 'start' && id === selected) loadLog(id);
  } catch (e) { notice(e.message); }
  button.disabled = false;
}

function askKill(s) {
  $('kill-name').textContent = s.name;
  $('kill-confirm').value = '';
  $('kill-yes').disabled = true;
  $('kill-confirm').oninput = e => { $('kill-yes').disabled = e.target.value !== s.name; };
  $('kill').onclose = () => { if ($('kill').returnValue === 'yes') call('POST', `/servers/${s.id}/kill`, { confirm: s.name }).catch(e => notice(e.message)); };
  $('kill').returnValue = 'no';
  $('kill').showModal();
}

// --- creating

async function show(next) {
  view = next;
  notice('');
  draw();
  if (view !== 'create') return;
  const f = $('create').elements, total = state.host.ram_mb;
  $('create-error').textContent = '';
  const options = [2, 3, 4, 6, 8, 12, 16].filter(g => g * 1024 <= total - 1024);
  f.ram_mb.replaceChildren(...options.map(g => new Option(`${g} GB`, g * 1024, false, g === 4)));
  const note = () => { $('ram-note').textContent = f.ram_mb.value > total / 2 ? 'เกินครึ่งของ RAM ในเครื่อง เครื่องอาจหน่วง' : ''; };
  f.ram_mb.onchange = note; note();
  f.name.focus();
  if (f.version.options.length) return;
  try { f.version.replaceChildren(...(await call('GET', '/versions')).map(v => new Option(v, v, false, v === '1.21.1'))); }
  catch (e) { $('create-error').textContent = e.message; }
}

$('create').onsubmit = async e => {
  e.preventDefault();
  const f = e.target.elements;
  $('create-error').textContent = '';
  e.submitter.disabled = true;
  try {
    const { id } = await call('POST', '/servers', { name: f.name.value, version: f.version.value, ram_mb: +f.ram_mb.value, port: +f.port.value, eula: f.eula.checked });
    e.target.reset();
    selected = id;
    show('home');
  } catch (err) { $('create-error').textContent = err.message; }
  e.submitter.disabled = false;
};

// --- small things

$('command').onsubmit = async e => {
  e.preventDefault();
  const text = $('line').value.trim();
  if (!text) return;
  try { await call('POST', `/servers/${selected}/command`, { command: text }); $('line').value = ''; notice(''); $('log').scrollTop = $('log').scrollHeight; }
  catch (err) { notice(err.message); }
};
document.addEventListener('click', e => { const b = e.target.closest('[data-view]'); if (b) show(b.dataset.view); });
$('logout').onclick = async () => { try { await call('POST', '/logout'); location.reload(); } catch (e) { notice(e.message); } };
$('momo').onclick = () => {
  const s = current(), [face] = mood(s, state.host);
  pulse('hop', 800);
  clearTimeout(chatter);
  chatter = setTimeout(() => { chatter = null; draw(); }, 2200);
  drawMomo(face, face === 'sleep' ? 'งืม... ขออีกห้านาที' : POKES[Math.random() * POKES.length | 0]);
};
let still = localStorage.getItem('momo-still') ?? String(matchMedia('(prefers-reduced-motion: reduce)').matches);
function applyMotion() {
  $('world').classList.toggle('still', still === 'true' || document.hidden);
  $('motion').textContent = still === 'true' ? 'เปิดอนิเมชัน' : 'ปิดอนิเมชัน';
}
$('motion').onclick = () => { still = String(still !== 'true'); localStorage.setItem('momo-still', still); applyMotion(); };
document.addEventListener('visibilitychange', applyMotion);
addEventListener('resize', place);
$('street').addEventListener('scroll', place);
document.fonts.ready.then(place);
applyMotion();
enter();
