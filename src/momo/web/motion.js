// Small reactions. All of it is decoration: nothing here decides anything.
const $ = id => document.getElementById(id);
const calm = () => document.documentElement.classList.contains('still');

/** Shows a button as busy until the work ends. The label stays, so the button keeps its size. */
export async function working(button, work) {
  if (button.getAttribute('aria-busy') === 'true') return;
  button.setAttribute('aria-busy', 'true');
  try { return await work(); } finally { button.removeAttribute('aria-busy'); }
}

export function play(el, name) {
  if (!el || calm()) return;
  el.classList.remove(name); void el.offsetWidth; el.classList.add(name);
  el.addEventListener('animationend', () => el.classList.remove(name), { once: true });
}

/** A handful of little blocks thrown from a point. */
export function burst(x, y, colours = ['#ff9dbd', '#ffd76e', '#83cdaa', '#c9b3f5'], count = 10) {
  if (calm()) return;
  for (let i = 0; i < count; i++) {
    const b = document.createElement('i');
    b.className = 'bit';
    b.style.cssText = `left:${x}px;top:${y}px;background:${colours[i % colours.length]}`;
    // inside an open panel or dialog, so the bits aren't hidden behind it
    (document.querySelector('dialog[open], [popover]:popover-open') ?? document.body).append(b);
    const side = (Math.random() - .5) * 150, up = 40 + Math.random() * 70;
    b.animate([
      { transform: 'none' },
      { transform: `translate(${side * .6}px, ${-up}px) rotate(120deg)`, easing: 'ease-in', offset: .4 },
      { transform: `translate(${side}px, 60px) rotate(300deg)`, opacity: 0 },
    ], { duration: 700 + Math.random() * 300, easing: 'ease-out' }).onfinish = () => b.remove();
  }
}
export const burstFrom = (el, ...rest) => { const r = el.getBoundingClientRect(); burst(r.left + r.width / 2, r.top + r.height / 2, ...rest); };

/** Lets a row shrink away before it is removed. */
export function leave(el) {
  if (calm()) { el.remove(); return; }
  el.animate([{ opacity: 1, height: `${el.offsetHeight}px` }, { opacity: 0, transform: 'translateX(40px)', height: 0, paddingBlock: 0 }], { duration: 200, easing: 'ease-in' }).onfinish = () => el.remove();
}

// Momo's eyes follow the pointer.
let frame = 0;
addEventListener('pointermove', e => {
  if (frame || calm() || document.hidden) return;
  frame = requestAnimationFrame(() => {
    frame = 0;
    const r = $('momo').getBoundingClientRect();
    if (!r.width) return;
    const dx = e.clientX - (r.left + r.width / 2), dy = e.clientY - (r.top + r.height / 2), far = Math.hypot(dx, dy) || 1, k = Math.min(1, far / 160);
    $('momo').style.setProperty('--look-x', `${(dx / far * 5 * k).toFixed(1)}px`);
    $('momo').style.setProperty('--look-y', `${(dy / far * 4 * k).toFixed(1)}px`);
  });
}, { passive: true });
