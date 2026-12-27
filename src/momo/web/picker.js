// Choosing by picking things up: houses for kinds, blocks for versions, a row of blocks for RAM.
import { KINDS, house } from './houses.js';

const gb = mb => mb % 1024 ? (mb / 1024).toFixed(1) : mb / 1024;

function choice(group, value, inside, onPick, checked) {
  const label = document.createElement('label'), input = document.createElement('input');
  Object.assign(input, { type: 'radio', name: group, value, required: true, checked, className: 'sr' });
  input.onchange = () => onPick(value);
  label.append(input, ...inside);
  return label;
}

function text(tag, value) { const e = document.createElement(tag); e.textContent = value; return e; }

export function drawKinds(box, chosen, onPick) {
  box.replaceChildren(...Object.entries(KINDS).map(([kind, k]) => {
    const pic = document.createElement('span');
    pic.className = 'pic house';
    pic.innerHTML = house(kind);
    return choice('kind', kind, [pic, text('b', k.name), text('small', k.about)], onPick, kind === chosen);
  }));
}

export function drawVersions(box, list, chosen, onPick, group = 'version', best = null) {
  box.replaceChildren(...list.map(v => {
    const block = text('span', v);
    if (v === best) block.append(text('small', 'แนะนำ'));
    return choice(group, v, [block], onPick, v === chosen);
  }));
}

/** Two handles over one row of blocks, one block per GB. Returns { get, set }. */
export function ramPicker(box, totalMb) {
  const top = Math.max(1, Math.min(32, Math.floor(totalMb / 1024) - 1));
  const row = document.createElement('div'), slide = document.createElement('div'), say = document.createElement('p'), warn = document.createElement('p');
  row.className = 'ram-blocks'; slide.className = 'slide'; warn.className = 'hint'; say.className = 'ram-say';
  box.className = 'ram-pick';
  row.style.setProperty('--n', top);
  for (let i = 0; i < top; i++) row.append(document.createElement('i'));
  const [low, high] = ['RAM เริ่มต้น (min)', 'RAM สูงสุด (max)'].map((name, i) => {
    const r = document.createElement('input');
    Object.assign(r, { type: 'range', min: 1, max: top, step: 1, className: i ? 'high' : 'low' });
    r.setAttribute('aria-label', name);
    slide.append(r);
    return r;
  });
  const draw = () => {
    const a = +low.value, b = +high.value;
    low.setAttribute('aria-valuetext', `${a} GB`); high.setAttribute('aria-valuetext', `${b} GB`);
    [...row.children].forEach((e, i) => { e.className = i < a ? 'kept' : i < b ? 'may' : ''; });
    say.replaceChildren(text('span', 'เริ่มที่ '), text('b', `min ${a} GB`), text('span', ' โตได้ถึง '), text('b', `max ${b} GB`));
    warn.textContent = b * 1024 > totalMb / 2 ? 'max เกินครึ่งของ RAM ในเครื่อง เครื่องอาจหน่วง' : `เครื่องนี้มี RAM ${Math.round(totalMb / 1024)} GB`;
    low.style.zIndex = a >= top ? 2 : 1;  // keep a handle reachable when both sit at the end
  };
  low.oninput = () => { if (+low.value > +high.value) high.value = low.value; draw(); };
  high.oninput = () => { if (+high.value < +low.value) low.value = high.value; draw(); };
  row.onpointermove = e => { const n = [...row.children].indexOf(e.target); [...row.children].forEach((b, i) => { b.style.setProperty('--lift', n < 0 ? 0 : Math.max(0, 3 - Math.abs(i - n))); }); };
  row.onpointerleave = () => [...row.children].forEach(b => b.style.setProperty('--lift', 0));
  row.onclick = e => {  // a block moves whichever handle is closer
    const n = [...row.children].indexOf(e.target) + 1;
    if (!n) return;
    (Math.abs(n - low.value) < Math.abs(n - high.value) ? low : high).value = n;
    draw();
  };
  box.replaceChildren(say, row, slide, warn);
  return {
    get: () => ({ ram_min_mb: low.value * 1024, ram_mb: high.value * 1024 }),
    set: (a, b) => { high.value = Math.round(b / 1024); low.value = Math.max(1, Math.round((a ?? b / 2) / 1024)); draw(); },
  };
}
export { gb };
