// Draws the street. Everything here is a picture of the state the server sends.
const $ = id => document.getElementById(id);
const ROOFS = [['#ff9dbd', '#ec7fa4'], ['#c9b3f5', '#a88be0'], ['#9fd8f0', '#74bbd9'], ['#ffd58a', '#e8b55f']];
const WINDOWS = [[42, 112], [122, 112]];

const guest = (x, y, i) => `<g class="guest" data-i="${i}"><rect x="${x + 8}" y="${y + 12}" width="20" height="20" fill="${['#ffb3c8', '#fff8f0'][i]}"/><rect x="${x + 12}" y="${y + 19}" width="4" height="4" fill="#45206f"/><rect x="${x + 20}" y="${y + 19}" width="4" height="4" fill="#45206f"/></g>`;
const KUMO = `<g transform="translate(84 -4) scale(.42)"><path d="M17 52 22 14 47 33ZM83 52 78 14 53 33Z" fill="#fff8f0"/><path d="M24 42 26 23 39 34ZM76 42 74 23 61 34Z" fill="#f7a8c4"/><ellipse cx="50" cy="58" rx="35" ry="29" fill="#fff8f0"/><ellipse cx="38" cy="56" rx="4" ry="5" fill="#5c4a6e"/><ellipse cx="62" cy="56" rx="4" ry="5" fill="#5c4a6e"/><path d="M46 64h8l-4 4z" fill="#f08caa"/></g>`;

// Only fixed drawing goes through innerHTML; names and logs are always set as text.
function drawHouse(i) {
  const [roof, edge] = ROOFS[i % ROOFS.length];
  return `<svg viewBox="0 0 200 210" aria-hidden="true">
    <path class="plan" d="M70 32H130V50H156V68H180V86H200V102H184V209H16V102H0V86H20V68H44V50H70Z"/>
    <g class="up"><rect class="smoke" x="38" y="14" width="12" height="12" fill="#fff"/><rect class="smoke b" x="38" y="14" width="12" height="12" fill="#fff"/>
    <rect x="34" y="28" width="22" height="46" fill="#e7a8ba"/>
    <path d="M70 32H130V50H156V68H180V86H200V102H0V86H20V68H44V50H70Z" fill="${roof}"/><path d="M0 95H200V102H0Z" fill="${edge}"/>
    <rect x="16" y="102" width="168" height="108" fill="#fff1f5"/><path d="M16 138H184M16 174H184M58 102V138M142 138V174M58 174V210" stroke="#f7d3de" stroke-width="2"/>
    ${WINDOWS.map(([x, y], n) => `<rect x="${x - 4}" y="${y - 4}" width="44" height="44" fill="#d98aa6"/><rect class="glass" x="${x}" y="${y}" width="36" height="36"/>${guest(x, y, n)}`).join('')}
    <rect class="door" x="82" y="160" width="36" height="50" fill="#f594b2"/><rect x="108" y="184" width="5" height="5" fill="#45206f"/><rect class="step" x="74" y="204" width="52" height="6" fill="#f7d3de"/>${i === 0 ? KUMO : ''}</g></svg>`;
}

const houses = new Map();
let stoodAt = null;

export function drawStreet(servers, selected, label, onPick) {
  for (const [id, el] of houses) if (!servers.some(s => s.id === id)) { el.remove(); houses.delete(id); }
  servers.forEach((s, i) => {
    let el = houses.get(s.id);
    if (!el) {
      el = document.createElement('button');
      el.innerHTML = drawHouse(i);
      el.onclick = () => onPick(s.id);
      houses.set(s.id, el);
      $('houses').append(el);
    }
    el.className = 'house ' + s.state;
    el.style.setProperty('--built', s.progress ?? 1);
    el.setAttribute('aria-pressed', s.id === selected);
    el.setAttribute('aria-label', `${s.name} ${label(s)}`);
    el.querySelectorAll('.guest').forEach(g => g.classList.toggle('in', s.state === 'online' && s.players.online > +g.dataset.i));
  });
  if (stoodAt !== null && stoodAt !== selected) { pulse('walk', 900); houses.get(selected)?.scrollIntoView({ block: 'nearest', inline: 'center' }); }
  stoodAt = selected;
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
