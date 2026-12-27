// The five kinds of house. Shared by the street and the create page.
export const KINDS = {
  neoforge: { name: 'NeoForge', about: 'ลง mod สำหรับ 1.20.2 ขึ้นไป', pick: '1.21.1', roof: '#ff9dbd', edge: '#ec7fa4', cat: 0,
    path: 'M70 32V14L90 32H110L130 14V50H156V68H180V86H200V102H0V86H20V68H44V50H70Z' },
  forge: { name: 'Forge', about: 'ลง mod รุ่นคลาสสิก เหมาะกับ 1.20.1', pick: '1.20.1', roof: '#c9b3f5', edge: '#a88be0', cat: 14,
    path: 'M0 60H28V46H56V60H72V46H128V60H144V46H172V60H200V102H0Z' },
  fabric: { name: 'Fabric', about: 'ลง mod แบบเบา เปิดไว', pick: '1.21.1', roof: '#ffdf9e', edge: '#e8bd68', cat: 4,
    path: 'M100 30Q116 80 200 88V100q-12.5 14-25 0q-12.5 14-25 0q-12.5 14-25 0q-12.5 14-25 0q-12.5 14-25 0q-12.5 14-25 0q-12.5 14-25 0q-12.5 14-25 0V88Q84 80 100 30Z' },
  paper: { name: 'Paper', about: 'ใส่ plugin เพื่อนเข้าด้วยเกมปกติ', pick: '1.21.1', roof: '#bfe3f7', edge: '#86bfdf', cat: -2,
    path: 'M100 26 200 90V102H0V90Z' },
  vanilla: { name: 'Vanilla', about: 'เกมแท้จาก Mojang ไม่มี mod', pick: '1.21.1', roof: '#a9e2c6', edge: '#74c39e', cat: 0,
    path: 'M70 32H130V50H156V68H180V86H200V102H0V86H20V68H44V50H70Z' },
};
const WINDOWS = [[42, 112], [122, 112]];
const guest = (x, y, i) => `<g class="guest" data-i="${i}"><rect x="${x + 8}" y="${y + 12}" width="20" height="20" fill="${['#ffb3c8', '#fff8f0'][i]}"/><path d="M${x + 12} ${y + 19}h4v4h-4zM${x + 20} ${y + 19}h4v4h-4z" fill="#45206f"/></g>`;
export const CAT = '<path d="M17 52 22 14 47 33ZM83 52 78 14 53 33Z" fill="#fff8f0"/><path d="M24 42 26 23 39 34ZM76 42 74 23 61 34Z" fill="#f7a8c4"/><ellipse cx="50" cy="58" rx="35" ry="29" fill="#fff8f0"/><ellipse cx="38" cy="56" rx="4" ry="5" fill="#5c4a6e"/><ellipse cx="62" cy="56" rx="4" ry="5" fill="#5c4a6e"/><path d="M46 64h8l-4 4z" fill="#f08caa"/>';

// Only fixed drawing is made here; names and logs are always set as text.
export function house(kind, cat = false) {
  const k = KINDS[kind] ?? KINDS.vanilla;
  return `<svg viewBox="0 0 200 210" aria-hidden="true"><path class="plan" d="${k.path}M16 102V209H184V102"/>
    <g class="up"><path class="smoke" d="M38 14h12v12H38z" fill="#fff"/><path class="smoke b" d="M38 14h12v12H38z" fill="#fff"/>
    <path d="M34 28h22v62H34z" fill="#e7a8ba"/><path d="${k.path}" fill="${k.roof}"/><path d="M8 95H192V102H8Z" fill="${k.edge}"/>
    <path d="M16 102h168v108H16z" fill="#fff1f5"/><path d="M16 138H184M16 174H184M58 102V138M142 138V174M58 174V210" stroke="#f7d3de" stroke-width="2"/>
    ${WINDOWS.map(([x, y], n) => `<path d="M${x - 4} ${y - 4}h44v44h-44z" fill="${k.edge}"/><rect class="glass" x="${x}" y="${y}" width="36" height="36"/>${guest(x, y, n)}`).join('')}
    <path class="door" d="M82 160h36v50H82z" fill="${k.roof}"/><path d="M108 184h5v5h-5z" fill="#45206f"/><path class="step" d="M74 204h52v6H74z" fill="#f7d3de"/>
    ${cat ? `<g transform="translate(79 ${k.cat - 8}) scale(.42)">${CAT}</g>` : ''}</g></svg>`;
}
