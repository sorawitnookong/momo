// Draws the street. Everything here is a picture of the state the server sends.
import { house } from './houses.js';

const $ = id => document.getElementById(id);
const houses = new Map();
let stoodAt = null, listed = '';

export function drawStreet(servers, selected, label, onPick) {
  for (const [id, el] of houses) if (!servers.some(s => s.id === id)) { el.remove(); houses.delete(id); }
  servers.forEach((s, i) => {
    let el = houses.get(s.id);
    if (!el) {
      el = document.createElement('button');
      el.onclick = () => onPick(s.id);
      el.append(document.createElement('span'), sign());
      houses.set(s.id, el);
      $('houses').append(el);
    }
    const look = s.kind + (i === 0);
    if (el.dataset.look !== look) { el.dataset.look = look; el.firstChild.innerHTML = house(s.kind, i === 0); }
    const [name, now] = el.lastChild.children;
    if (name.textContent !== s.name) name.textContent = s.name;
    if (now.textContent !== label(s)) now.textContent = label(s);
    el.className = 'house ' + s.state;
    el.style.setProperty('--built', s.progress ?? 1);
    el.setAttribute('aria-pressed', s.id === selected);
    el.setAttribute('aria-label', `${s.name} ${label(s)}`);
    el.querySelectorAll('.guest').forEach(g => g.classList.toggle('in', s.state === 'online' && s.players.online > +g.dataset.i));
  });
  if (stoodAt !== null && stoodAt !== selected) { pulse('walk', 900); houses.get(selected)?.scrollIntoView({ block: 'nearest', inline: 'center' }); }
  stoodAt = selected;
}

function sign() {  // the name board on the roof
  const board = document.createElement('span');
  board.className = 'sign';
  board.append(document.createElement('b'), document.createElement('small'));
  return board;
}

/** Every server by name in the brick wall, for when the street gets long. */
export function drawList(servers, selected, label, onPick) {
  const key = JSON.stringify(servers.map(s => [s.id, s.name, s.state]));
  if (key !== listed) {  // rebuilt only on change, so a click or focus is never lost
    listed = key;
    const had = document.activeElement?.closest('#list button')?.dataset.id;
    $('list').replaceChildren(...servers.map(s => {
      const b = document.createElement('button'), name = document.createElement('span'), now = document.createElement('small');
      b.type = 'button'; b.dataset.id = s.id; b.className = s.state; b.title = s.name;
      name.textContent = s.name; now.textContent = label(s);
      b.append(name, now);
      b.onclick = () => onPick(s.id);
      return b;
    }));
    if (had) [...$('list').children].find(b => b.dataset.id === had)?.focus();
  }
  for (const b of $('list').children) b.toggleAttribute('aria-current', b.dataset.id === selected);
}

export function drawMomo(face, text) {
  const m = $('momo');
  m.dataset.face = face;
  m.classList.toggle('asleep', face === 'sleep');
  m.classList.toggle('hot', face === 'hot');
  m.classList.toggle('scared', face === 'scared');
  if ($('say').textContent !== text) $('say').textContent = text;
  place();
}

export function place() {
  const el = houses.get(stoodAt), small = innerWidth <= 820, m = $('momo').offsetWidth;
  const x = el ? el.offsetLeft + el.offsetWidth + (small ? -m * .55 : 28) : 40;
  $('momo').style.transform = `translateX(${x}px)`;
  $('say').style.transform = `translateX(${small ? $('street').scrollLeft : Math.max(0, x + m / 2 - $('say').offsetWidth / 2)}px)`;
}

export function pulse(name, ms) {
  $('momo').classList.add(name);
  setTimeout(() => $('momo').classList.remove(name), ms);
}

export function drawStack(id, label, pct) {
  const el = $(id), on = Math.round(pct / 12.5);
  if (!el.children.length) el.innerHTML = '<b></b>' + '<i></i>'.repeat(8) + `<span>${label}</span>`;
  el.classList.toggle('hot', pct > 80);
  el.firstChild.textContent = pct + '%';
  el.querySelectorAll('i').forEach((b, i) => b.classList.toggle('on', 8 - i <= on));
}

const GB = 2 ** 30;
export const size = b => b >= 1000 * GB ? `${(b / 1024 / GB).toFixed(1)} TB` : `${Math.floor(b / GB)} GB`;
export const tight = d => d.free < 10 * GB;

export function drawChest(disks) {
  const d = disks.find(x => x.ours) ?? disks[0];
  $('chest').hidden = !d;
  if (!d) return;
  const used = 1 - d.free / d.total, h = Math.round(28 * used);
  $('disk-free').textContent = `เหลือ ${size(d.free)}`;
  $('disk-name').textContent = `ไดรฟ์ ${d.name}`;
  $('disk-fill').setAttribute('y', 56 - h);
  $('disk-fill').setAttribute('height', h);
  $('chest').classList.toggle('hot', tight(d));
  $('chest').setAttribute('aria-label', `ไดรฟ์ ${d.name} เหลือ ${size(d.free)} จาก ${size(d.total)} ดูทุกไดรฟ์`);
  $('drives').replaceChildren(...disks.map(x => {
    const li = document.createElement('li'), name = document.createElement('b'), bar = document.createElement('progress'), text = document.createElement('span');
    name.textContent = `ไดรฟ์ ${x.name}${x.ours ? ' (Momo เก็บแมพที่นี่)' : ''}`;
    bar.max = 1; bar.value = 1 - x.free / x.total; bar.setAttribute('aria-label', `ใช้ไปของไดรฟ์ ${x.name}`);
    text.textContent = `เหลือ ${size(x.free)} จาก ${size(x.total)}${tight(x) ? ' ใกล้เต็มแล้ว' : ''}`;
    li.append(name, bar, text);
    return li;
  }));
}
