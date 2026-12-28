import * as backupRoom from './backups.js';
import * as corner from './corner.js';
import * as fileRoom from './files.js';
import { CAT, KINDS, house } from './houses.js';
import * as modRoom from './mods.js';
import { burstFrom, play, working } from './motion.js';
import * as packs from './packs.js';
import { drawKinds, drawVersions, gb, ramPicker } from './picker.js';
import { drawChest, drawList, drawMomo, drawStack, drawStreet, place, pulse } from './scene.js';

const $ = id => document.getElementById(id);
const LABEL = { installing: 'กำลังสร้าง', failed: 'สร้างไม่สำเร็จ', offline: 'ปิดอยู่', starting: 'กำลังเปิด', online: 'ออนไลน์', stopping: 'กำลังเซฟและปิด', crashed: 'ล่ม' };
const POKES = ['ฮึบ!', 'จั๊กจี้นะ', 'วันนี้ขุดเพชรกันไหม'];
let state = { servers: [], host: { cpu: 0, ram: 0, ram_mb: 0, disks: [] }, bell: { unread: 0, latest: 0 } }, selected = null, view = 'home', before = {};
let chatter = null, retry = null, shownLog = null, lastActs = '', socket = null, room = 'console', shownRoom = '';
let role = 'admin', guest = false;  // guest: a friend with the everyday buttons only
const draft = { kind: 'neoforge', version: null, build: null, want: null };  // want: what a dropped pack asks for
let newRam = null, editRam = null;
const guesses = new Map();  // what a press should lead to, shown until the server says so itself

async function call(method, path, body) {
  let r;
  try {
    const file = body instanceof Blob;
    r = await fetch('/api' + path, { method, headers: { 'content-type': file ? 'application/octet-stream' : 'application/json' }, body: file ? body : body && JSON.stringify(body) });
  } catch { throw new Error('ติดต่อ Momo ไม่ได้ ดูว่าโปรแกรมยังเปิดอยู่ไหม'); }
  const data = await r.json().catch(() => ({}));
  if (r.ok) return data;
  if (r.status === 401 && path !== '/login') enter();
  throw new Error(typeof data.detail === 'string' ? data.detail : 'ข้อมูลที่กรอกยังไม่ถูก ลองเช็กอีกที');
}

function notice(text) { $('notice').textContent = text; $('notice').hidden = !text; if (text) play($('notice'), 'nudge'); }
const openMods = modRoom.setup(call, notice);
const drawFiles = fileRoom.setup(call, notice, () => role);
const drawBackups = backupRoom.setup(call, notice, ask, () => role);
const { load: loadMe, guest: showGuest, open: openAccount } = corner.setup(call, { goTo: id => { if (state.servers.some(s => s.id === id)) selected = id; show('home'); }, relogin: () => socket?.close(), ask });
const current = () => state.servers.find(s => s.id === selected);

function guess(id, next) {
  const from = state.servers.find(s => s.id === id)?.state;
  guesses.set(id, { from, next, until: Date.now() + 5000 });
  applyGuesses();
  draw();
}
function applyGuesses() {
  for (const [id, g] of guesses) {
    const s = state.servers.find(x => x.id === id);
    if (!s || Date.now() > g.until || (s.state !== g.from && s.state !== g.next)) guesses.delete(id);
    else s.state = g.next;
  }
}

// --- getting in

/** Momo covers its eyes while a hidden password is being typed. */
function guard() { $('guard').dataset.face = 'happy'; $('guard').classList.toggle('shy', !!$('password').value && $('password').type === 'password'); }
function peek(open) {
  $('password').type = open ? 'text' : 'password';
  $('peek').textContent = open ? 'ซ่อนรหัส' : 'ดูรหัส';
  $('peek').setAttribute('aria-pressed', open);
  guard();
}
$('peek').onclick = () => { peek($('password').type === 'password'); $('password').focus(); };
$('password').oninput = guard;
$('gate-cat').innerHTML = CAT;
$('row-houses').innerHTML = ['forge', 'fabric', 'vanilla'].map(kind => `<div class="house">${house(kind)}</div>`).join('');

async function enter() {
  let s;
  try { s = await call('GET', '/session'); } catch { return setTimeout(enter, 3000); }
  $('gate').hidden = s.signed_in;
  $('gate').classList.remove('welcome');
  $('gate-error').textContent = '';
  guard();
  $('world').hidden = !s.signed_in;
  $('quit').hidden = $('open-folder').hidden = !s.can_setup;  // only on the PC that runs Momo
  role = s.role ?? 'admin';
  guest = role === 'user';
  document.documentElement.classList.toggle('friend', role !== 'admin');
  document.documentElement.classList.toggle('helper', role === 'helper');
  if (guest) { room = 'backup'; view = 'home'; }
  if (s.signed_in) { role === 'admin' ? loadMe() : showGuest(s.name, role); return connect(); }
  const setup = s.needs_setup;
  $('gate-text').textContent = !setup ? 'ใส่รหัสเพื่อเข้าบ้าน' : s.can_setup ? 'ตั้งรหัสสำหรับเข้า Momo อย่างน้อย 8\u00a0ตัว' : 'ยังไม่ได้ตั้งรหัส เปิด Momo ที่เครื่องที่รันเซิร์ฟแล้วตั้งรหัสที่นั่นก่อน';
  $('gate-name').hidden = setup ? !s.can_setup : !s.named;
  $('gate-who').textContent = setup ? 'ชื่อของคุณ' : s.away ? 'ชื่อ' : 'ชื่อ (แอดมินเว้นว่างได้)';
  $('owner').required = !setup && s.away;
  $('gate-go').textContent = setup ? 'ตั้งรหัส' : 'เข้าบ้าน';
  $('gate-go').disabled = $('peek').disabled = $('password').disabled = setup && !s.can_setup;
  $('password').autocomplete = setup ? 'new-password' : 'current-password';
  $('gate-form').onsubmit = async e => {
    e.preventDefault();
    $('gate-error').textContent = '';
    try {
      await working($('gate-go'), () => call('POST', setup ? '/setup' : '/login', { password: $('password').value, ...(!$('gate-name').hidden && $('owner').value.trim() && { name: $('owner').value }) }));
      $('password').value = '';
      peek(false);
      $('gate').classList.add('welcome');  // the lights come on and the door opens
      if (still !== 'true') await new Promise(done => setTimeout(done, 550));
      enter();
    } catch (err) {
      $('gate-error').textContent = err.message;
      $('guard').classList.remove('shy');
      $('guard').dataset.face = 'scared';
      play($('password'), 'nudge');
      $('password').select();
    }
  };
  ($('gate-name').hidden ? $('password') : $('owner')).focus();
}

function connect() {
  clearTimeout(retry);
  const ws = socket = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/api/ws`);
  ws.onopen = () => { notice(''); shownLog = null; };
  ws.onmessage = e => {
    const m = JSON.parse(e.data);
    if (m.type === 'state') { if (m.role && m.role !== role) return location.reload();  // the admin just changed what we may do
      state = m; applyGuesses(); draw(); }
    else if (m.id === selected) addLines(m.lines);
  };
  ws.onclose = () => { if (!closed && ws === socket && !$('world').hidden) { notice('การเชื่อมต่อหลุด กำลังต่อใหม่...'); retry = setTimeout(enter, 2000); } };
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
  if (guest) return;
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
    stopping: ['sleep', s.overdue ? (role !== 'admin' ? 'ปิดนานผิดปกติ บอกแอดมินหน่อยนะ' : 'ปิดนานผิดปกติ ลองดู console นะ') : 'เซฟแมพก่อนนอนนะ'], crashed: ['scared', guest ? 'แย่แล้ว เซิร์ฟล่ม ลองเปิดใหม่หรือบอกแอดมินนะ' : 'แย่แล้ว เซิร์ฟล่ม ดู console ข้างล่างนะ'],
    online: [busy ? 'hot' : 'happy', busy ? 'ร้อนจัง เครื่องทำงานหนักอยู่' : s.players.online ? `มีเพื่อนอยู่ในบ้าน ${s.players.online} คน` : 'บ้านเปิดแล้ว ชวนเพื่อนมาสิ'],
  }[s.state];
}

function actions(s) {
  if (s.state === 'failed') return guest ? [] : [['dismiss', 'เอาออก', '']];
  if (s.job && !['online', 'starting', 'stopping'].includes(s.state)) return [['wait', s.job.what === 'backup' ? 'กำลัง backup' : `กำลัง${s.job.what}`, '']];
  if (s.state === 'offline' || s.state === 'crashed') return [['start', 'เปิดเซิร์ฟ', 'go']];
  if (s.state === 'online') return [['restart', 'รีสตาร์ต', ''], ['stop', 'ปิดเซิร์ฟ', 'halt']];
  if (s.state === 'starting') return [['stop', 'ยกเลิก', ''], ['wait', 'กำลังเปิด', 'go']];
  if (s.state === 'stopping' && s.overdue && role === 'admin') return [['kill', 'บังคับปิด', 'halt']];
  return s.state === 'stopping' ? [['wait', 'กำลังเซฟ', 'halt']] : [];
}

function draw() {
  const { servers, host } = state;
  if (!current()) selected = servers[0]?.id ?? null;
  const s = current();
  const making = view === 'create';
  // while choosing, the scene shows the house you'd get
  const name = x => LABEL[x.state] ?? 'ตัวอย่าง', pick = id => { if (id !== 'draft') { selected = id; show('home'); } };
  drawStreet(making ? [{ id: 'draft', name: 'บ้านใหม่', kind: draft.kind, state: 'draft', players: { online: 0 } }] : servers, making ? 'draft' : selected, name, pick);
  $('fold').hidden = !servers.length;
  drawList(servers, making ? null : selected, name, pick);
  drawChest(host.disks ?? []);
  corner.drawBell(state.bell);
  $('title').textContent = making ? 'สร้างบ้านใหม่' : view === 'account' ? 'จัดการบัญชี' : 'บ้านของพวกเรา';
  drawStack('cpu', 'CPU', host.cpu);
  drawStack('ram', 'RAM', host.ram);
  if (!chatter) drawMomo(...(making ? ['happy', `${KINDS[draft.kind].name}${draft.version ? ' ' + draft.version : ''} ดีไหม`] : mood(s, host)));
  if (s && before[s.id] === 'starting' && s.state === 'online') { pulse('hop', 800); burstFrom($('momo')); }
  if (s && before[s.id] && before[s.id] !== s.state) play($('tag'), 'pop');
  before = Object.fromEntries(servers.map(x => [x.id, x.state]));

  $('home').hidden = view !== 'home';
  $('create').hidden = view !== 'create';
  $('account').hidden = view !== 'account';
  document.querySelectorAll('nav [data-view]').forEach(b => b.toggleAttribute('aria-current', b.dataset.view === view));
  $('empty').hidden = !!s;
  $('detail').hidden = !s;
  if (!s) return;
  const unready = s.state === 'installing' || s.state === 'failed';
  $('name').textContent = s.name;
  $('tag').textContent = LABEL[s.state];
  $('tag').className = 'tag ' + s.state;
  $('meta').textContent = [`Minecraft ${s.version}`, s.kind !== 'vanilla' && s.build ? `${KINDS[s.kind].name} ${s.build}` : KINDS[s.kind].name, s.java && `Java ${s.java}`, `port ${s.port}`,
    s.state === 'online' && s.players.max > 0 && `ผู้เล่น ${s.players.online}/${s.players.max}`, s.mem_mb && `ใช้ RAM ${(s.mem_mb / 1024).toFixed(1)} GB`, `ตั้ง RAM ${s.ram_min_mb ? gb(s.ram_min_mb) + ' ถึง ' : 'ไม่เกิน '}${gb(s.ram_mb)} GB`].filter(Boolean).join(', ');
  const acts = actions(s), key = s.id + JSON.stringify(acts);
  if (key !== lastActs) {  // rebuilt only on change, so a click or focus is never lost
    lastActs = key;
    $('acts').replaceChildren(...acts.map(([act, text, cls]) => {
      const b = document.createElement('button');
      b.className = 'btn ' + cls; b.textContent = text; b.setAttribute('aria-label', `${text} ${s.name}`);
      if (act === 'wait') { b.setAttribute('aria-busy', 'true'); return b; }
      b.onclick = () => act === 'kill' ? askKill(s) : run(b, act, s.id);
      return b;
    }));
  }
  $('build').hidden = !unready;
  $('rooms').hidden = unready;
  $('step').textContent = s.reason || s.step || '';
  $('bar').hidden = s.state === 'failed';
  $('bar').value = s.progress ?? 0;
  $('line').disabled = $('command').querySelector('button').disabled = s.state !== 'online';
  if (unready) return;
  if (shownLog !== s.id) loadLog(s.id);
  drawRoom(s);
}

function drawRoom(s) {
  for (const [name, box] of [['console', 'console'], ['mods', 'mods'], ['files', 'file-room'], ['ram', 'ram-room'], ['backup', 'backup-room'], ['care', 'care-room']]) {
    $(box).hidden = room !== name;
    $('tab-' + name).setAttribute('aria-selected', room === name);
    $('tab-' + name).tabIndex = room === name ? 0 : -1;
  }
  $('tab-mods').textContent = s.kind === 'paper' ? 'Plugin' : 'Mod';
  $('ram-room').querySelector('button').disabled = !['offline', 'crashed'].includes(s.state);
  $('ram-room').querySelector('button').textContent = ['offline', 'crashed'].includes(s.state) ? 'บันทึก RAM' : 'ปิดเซิร์ฟก่อนถึงจะเปลี่ยนได้';
  $('remove').disabled = !['offline', 'crashed'].includes(s.state);
  $('remove').textContent = $('remove').disabled ? 'ปิดเซิร์ฟก่อนถึงจะลบได้' : 'ลบเซิร์ฟนี้';
  if (room === 'backup') drawBackups(s, shownRoom !== s.id + room);
  if (room === 'files') drawFiles(s, shownRoom !== s.id + room);
  const key = s.id + room;
  if (key === shownRoom) return;
  shownRoom = key;
  if (room === 'mods') openMods(s.id);
  if (room === 'care') $('rename').value = s.name;
  if (room === 'ram') { editRam ??= ramPicker($('ram-edit'), state.host.ram_mb); editRam.set(s.ram_min_mb, s.ram_mb); }
  if (room === 'console') $('log').scrollTop = $('log').scrollHeight;
}
const tabs = [...document.querySelectorAll('[role=tab]')];
tabs.forEach((t, i) => {
  t.onclick = () => { room = t.id.slice(4); draw(); };
  t.onkeydown = e => { const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key]; if (step) { const mine = tabs.filter(x => x.offsetParent), next = mine[(mine.indexOf(t) + step + mine.length) % mine.length]; next.click(); next.focus(); } };
});
$('ram-room').onsubmit = async e => {
  e.preventDefault();
  try { await working(e.submitter, () => call('PUT', `/servers/${selected}/ram`, editRam.get())); burstFrom(e.submitter); notice('บันทึก RAM แล้ว มีผลตอนเปิดเซิร์ฟครั้งหน้า'); } catch (err) { notice(err.message); }
};

const LEADS_TO = { start: 'starting', stop: 'stopping', restart: 'stopping' };

async function run(button, act, id) {
  notice('');
  if (act === 'start') burstFrom(button);
  if (LEADS_TO[act]) guess(id, LEADS_TO[act]);
  try {
    await working(button, () => act === 'dismiss' ? call('DELETE', `/servers/${id}`) : call('POST', `/servers/${id}/${act}`));
    if (act === 'start' && id === selected) loadLog(id);
  } catch (e) {
    const g = guesses.get(id);  // it didn't happen, so put things back
    if (g) { guesses.delete(id); const s = state.servers.find(x => x.id === id); if (s) s.state = g.from; }
    notice(e.message);
    draw();
  }
}

function ask({ title, text, yes }, then) {
  $('ask-title').textContent = title; $('ask-text').textContent = text; $('ask-yes').textContent = yes;
  $('ask').onclose = () => { if ($('ask').returnValue === 'yes') then().catch(e => notice(e.message)); };
  $('ask').returnValue = 'no';
  $('ask').showModal();
}

/** For what can't be taken back lightly: the name has to be typed. */
function askName({ title, text, no, yes, name }, then) {
  $('kill-title').textContent = title; $('kill-text').textContent = text;
  $('kill-no').textContent = no; $('kill-yes').textContent = yes;
  $('kill-name').textContent = name;
  $('kill-confirm').value = '';
  $('kill-yes').disabled = true;
  $('kill-confirm').oninput = e => { $('kill-yes').disabled = e.target.value !== name; };
  $('kill').onclose = () => { if ($('kill').returnValue === 'yes') then().catch(e => notice(e.message)); };
  $('kill').returnValue = 'no';
  $('kill').showModal();
  $('kill-confirm').focus();
}
const askKill = s => askName({ title: 'บังคับปิดเซิร์ฟ?', text: 'แมพส่วนที่ยังไม่ได้เซฟจะหาย และอาจทำให้แมพเสียได้ ใช้เมื่อเซิร์ฟค้างจริงๆ เท่านั้น', no: 'ไม่ปิด รอต่อ', yes: 'บังคับปิด', name: s.name },
  () => call('POST', `/servers/${s.id}/kill`, { confirm: s.name }));

// --- looking after houses

$('rename-form').onsubmit = async e => {
  e.preventDefault();
  try { await working(e.submitter, () => call('PUT', `/servers/${selected}/name`, { name: $('rename').value })); notice('เปลี่ยนชื่อแล้ว'); } catch (err) { notice(err.message); }
};
$('remove').onclick = () => {
  const s = current();
  askName({ title: 'ลบเซิร์ฟนี้?', text: 'เซิร์ฟจะหายจากถนน แต่แมพยังเก็บไว้ในเครื่อง กู้คืนได้จากหีบพื้นที่เก็บข้อมูล', no: 'ไม่ลบ', yes: 'ลบเซิร์ฟ', name: s.name }, async () => {
    await call('POST', `/servers/${s.id}/remove`, { confirm: s.name });
    fileRoom.forget(s.id);
    notice(`ลบ ${s.name} แล้ว กู้คืนได้จากหีบพื้นที่เก็บข้อมูล`);
  });
};
const weight = b => b >= 2 ** 30 ? `${(b / 2 ** 30).toFixed(1)} GB` : `${Math.ceil(b / 2 ** 20)} MB`;
async function loadKept() {
  let rows;
  try { rows = await call('GET', '/removed'); } catch { return; }
  $('kept').hidden = !rows.length;
  $('kept-list').replaceChildren(...rows.map(r => {
    const li = document.createElement('li'), text = document.createElement('span'), more = document.createElement('small'), back = document.createElement('button'), gone = document.createElement('button');
    text.textContent = r.name; more.textContent = `${KINDS[r.kind]?.name ?? ''} ${r.version} ใช้ ${weight(r.size)}`;
    text.append(more);
    back.className = 'btn small go'; back.textContent = 'กู้คืน'; back.setAttribute('aria-label', `กู้คืน ${r.name}`);
    gone.className = 'btn small halt'; gone.textContent = 'ลบถาวร'; gone.setAttribute('aria-label', `ลบ ${r.name} ถาวร`);
    back.onclick = async () => {
      try { await working(back, () => call('POST', `/removed/${r.id}/restore`)); $('disk-panel').hidePopover(); selected = r.id; show('home'); notice(`กู้คืน ${r.name} แล้ว`); }
      catch (e) { $('disk-panel').hidePopover(); notice(e.message); }
    };
    gone.onclick = () => {
      $('disk-panel').hidePopover();
      askName({ title: 'ลบถาวร?', text: 'แมพ mod และ config ของเซิร์ฟนี้จะหายไปเลย กู้คืนไม่ได้อีก', no: 'เก็บไว้ก่อน', yes: 'ลบถาวร', name: r.name }, async () => {
        notice(`กำลังลบ ${r.name}`);
        await call('POST', `/removed/${r.id}/purge`, { confirm: r.name });
        notice(`ลบ ${r.name} ถาวรแล้ว`);
      });
    };
    li.append(text, back, gone);
    return li;
  }));
}
$('disk-panel').addEventListener('toggle', e => { if (e.newState === 'open') loadKept(); });

// --- creating

let closed = false;
$('quit').onclick = () => {
  ask({ title: 'ปิด Momo?', text: 'ทุกเซิร์ฟจะเซฟและปิดก่อน แล้ว Momo ค่อยปิด อยากใช้อีกให้เปิด Momo.exe', yes: 'เซฟแล้วปิด' },
    async () => { await call('POST', '/quit'); closed = true; notice('กำลังเซฟและปิด Momo ปิดแท็บนี้ได้เลย'); });
};

const FEW = 8;

async function loadBuilds() {
  const { kind, version } = draft, same = () => kind === draft.kind && version === draft.version;
  draft.build = null;
  $('build-pick').hidden = kind === 'vanilla' || !version;
  $('all-builds').hidden = true;
  if ($('build-pick').hidden) return;
  $('build-title').textContent = `${KINDS[kind].name} ตัวไหน`;
  $('builds').replaceChildren('กำลังหา...');
  try {
    const { builds, best } = await call('GET', `/builds?kind=${kind}&version=${encodeURIComponent(version)}`);
    if (!same()) return;
    const asked = draft.want?.version === version ? draft.want.build : null, first = builds.includes(asked) ? asked : best;
    if (asked && first !== asked) $('pack-error').textContent = `ไม่เจอ ${KINDS[kind].name} ${asked} ที่ pack นี้ใช้ เลือกตัวใกล้เคียงให้แล้ว เช็กก่อนสร้างนะ`;
    draft.build = first;
    const pick = v => { draft.build = v; };
    const some = builds.slice(0, FEW);
    for (const v of [best, first]) if (v && !some.includes(v)) some.push(v);
    drawVersions($('builds'), some, first, pick, 'build', best);
    if (!builds.length) $('builds').replaceChildren('เวอร์ชันนี้ยังไม่มีตัวเสถียร เลือกเวอร์ชันอื่นก่อนนะ');
    $('all-builds').hidden = builds.length <= some.length;
    $('all-builds').textContent = `ดูทั้งหมด ${builds.length} ตัว`;
    $('all-builds').onclick = () => { drawVersions($('builds'), builds, draft.build, pick, 'build', best); $('all-builds').hidden = true; $('builds').querySelector(':checked')?.focus(); };
  } catch (e) { if (same()) $('builds').replaceChildren(e.message); }
}

async function loadVersions() {
  const kind = draft.kind;
  draft.version = null;
  $('versions').replaceChildren('กำลังหาเวอร์ชัน...');
  loadBuilds();
  draw();
  try {
    const list = await call('GET', '/versions?kind=' + kind);
    if (kind !== draft.kind) return;  // another house was picked meanwhile
    const asked = draft.want?.version;
    if (asked && !list.includes(asked)) $('pack-error').textContent = `Momo ไม่มี Minecraft ${asked} แบบ ${KINDS[kind].name} ที่ pack นี้ใช้`;
    draft.version = list.includes(asked) ? asked : list.includes(KINDS[kind].pick) ? KINDS[kind].pick : list[0];
    drawVersions($('versions'), list, draft.version, v => { draft.version = v; draw(); loadBuilds(); });
    draw();
    loadBuilds();
  } catch (e) { if (kind === draft.kind) $('versions').replaceChildren(e.message); }
}

function pickKind(kind) {
  draft.kind = kind;
  drawKinds($('kinds'), kind, k => { draft.kind = k; draft.want = null; loadVersions(); pulse('hop', 800); });
  loadVersions();
}

const pack = packs.setup(call, p => {
  draft.want = p.version ? p : null;
  const f = $('create').elements;
  if (!f.name.value) f.name.value = p.name;
  if (p.ram_mb) { const most = state.host.ram_mb - 1024; newRam.set(Math.min(2048, p.ram_mb, most), Math.min(p.ram_mb, most)); }
  if (p.kind) pickKind(p.kind);
  pulse('hop', 800);
}, () => { draft.want = null; });

function show(next) {
  const fresh = view !== next;
  view = next;
  notice('');
  draw();
  if (view === 'account' && fresh) openAccount();
  if (view !== 'create' || !fresh) return;
  $('create-error').textContent = '';
  if (!newRam) { newRam = ramPicker($('ram-new'), state.host.ram_mb); newRam.set(2048, Math.min(4096, state.host.ram_mb - 1024)); }
  pickKind(draft.kind);
  scrollTo(0, 0);
}

$('create').onsubmit = async e => {
  e.preventDefault();
  const f = e.target.elements;
  $('create-error').textContent = '';
  if (pack.busy()) { $('create-error').textContent = 'รอ pack อัปโหลดเสร็จก่อนนะ'; return; }
  if (pack.id() && ['vanilla', 'paper'].includes(draft.kind)) { $('create-error').textContent = 'Server Pack ใช้ได้กับ NeoForge, Forge หรือ Fabric'; return; }
  if (!draft.version) { $('create-error').textContent = 'เลือกเวอร์ชันก่อนนะ'; return; }
  try {
    const { id } = await working(e.submitter, () => call('POST', '/servers', { name: f.name.value, kind: draft.kind, version: draft.version, build: draft.build, ...newRam.get(), port: +f.port.value, eula: f.eula.checked, pack: pack.id() }));
    pack.used();
    burstFrom(e.submitter);
    f.name.value = ''; f.eula.checked = false;
    selected = id;
    show('home');
  } catch (err) { $('create-error').textContent = err.message; play($('create-error'), 'nudge'); }
};

// --- small things

$('command').onsubmit = async e => {
  e.preventDefault();
  const text = $('line').value.trim();
  if (!text) return;
  $('line').value = '';
  try { await working(e.submitter ?? $('command').querySelector('button'), () => call('POST', `/servers/${selected}/command`, { command: text })); notice(''); $('log').scrollTop = $('log').scrollHeight; }
  catch (err) { $('line').value ||= text; notice(err.message); }
};
document.addEventListener('click', e => { const b = e.target.closest('[data-view]'); if (b) show(b.dataset.view); });
$('momo').onclick = () => {
  const s = current(), [face] = mood(s, state.host);
  pulse('hop', 800);
  burstFrom($('momo'), ['#ffb3c8', '#ffd9e4', '#83cdaa'], 7);
  clearTimeout(chatter);
  chatter = setTimeout(() => { chatter = null; draw(); }, 2200);
  drawMomo(face, face === 'sleep' ? 'งืม... ขออีกห้านาที' : POKES[Math.random() * POKES.length | 0]);
};
let folded = localStorage.getItem('momo-folded') === 'true';
function applyFold() {
  $('list').hidden = folded;
  $('fold').setAttribute('aria-expanded', !folded);
  $('fold').setAttribute('aria-label', folded ? 'กางรายชื่อเซิร์ฟ' : 'หุบรายชื่อเซิร์ฟ');
}
$('fold').onclick = () => { folded = !folded; localStorage.setItem('momo-folded', folded); applyFold(); };
applyFold();
let still = localStorage.getItem('momo-still') ?? String(matchMedia('(prefers-reduced-motion: reduce)').matches);
function applyMotion() {
  document.documentElement.classList.toggle('still', still === 'true' || document.hidden);
  $('motion').textContent = still === 'true' ? 'เปิดอนิเมชัน' : 'ปิดอนิเมชัน';
}
$('motion').onclick = () => { still = String(still !== 'true'); localStorage.setItem('momo-still', still); applyMotion(); };
document.addEventListener('visibilitychange', applyMotion);
addEventListener('resize', place);
$('street').addEventListener('scroll', place);
document.fonts.ready.then(place);
applyMotion();
enter();
