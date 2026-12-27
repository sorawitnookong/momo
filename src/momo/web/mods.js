// The mod shelf of one server.
const $ = id => document.getElementById(id);
let id = null, busy = false;

export function setup(call, notice) {
  const show = data => {
    const plugin = data.folder === 'plugins', word = plugin ? 'plugin' : 'mod';
    $('drop').hidden = !data.folder;
    $('drop-text').textContent = `ใส่ ${word}`;
    $('mods-hint').textContent = !data.folder ? 'Vanilla ใส่ mod ไม่ได้ ถ้าอยากใส่ ให้สร้างเซิร์ฟแบบ NeoForge, Forge หรือ Fabric'
      : plugin ? 'มีผลหลังเปิดเซิร์ฟใหม่ เพื่อนไม่ต้องลงอะไรเพิ่ม' : 'มีผลหลังเปิดเซิร์ฟใหม่ เพื่อนส่วนใหญ่ต้องลง mod ชุดเดียวกันในเครื่องตัวเองด้วย';
    $('shelf').replaceChildren(...data.files.map(f => {
      const li = document.createElement('li'), name = document.createElement('span'), size = document.createElement('small'), on = document.createElement('button'), del = document.createElement('button');
      name.textContent = f.name; size.textContent = f.size > 1 << 20 ? `${(f.size / 2 ** 20).toFixed(1)} MB` : `${Math.ceil(f.size / 1024)} KB`;
      li.classList.toggle('off', !f.on);
      on.className = 'switch'; on.setAttribute('role', 'switch'); on.setAttribute('aria-checked', f.on); on.setAttribute('aria-label', `ใช้ ${f.name}`);
      del.className = 'btn small'; del.textContent = 'ลบ'; del.setAttribute('aria-label', `ลบ ${f.name}`);
      const path = `/servers/${id}/mods/${encodeURIComponent(f.name)}`;
      on.onclick = () => act(call('POST', `${path}/toggle`));
      del.onclick = () => {
        $('ask-title').textContent = `ลบ ${f.name}?`;
        $('ask-text').textContent = 'ไฟล์จะหายจากเซิร์ฟ และบล็อกหรือของจาก mod นี้ในแมพอาจหายตามไปด้วยตอนเปิดครั้งหน้า';
        $('ask').returnValue = 'no';
        $('ask').onclose = () => { if ($('ask').returnValue === 'yes') act(call('DELETE', path)); };
        $('ask').showModal();
      };
      li.append(on, name, size, del);
      return li;
    }));
  };
  const act = p => { notice(''); const at = id; return p.then(d => { if (at === id) show(d); }, e => notice(e.message)); };

  async function put(files) {
    if (busy) return;
    busy = true;
    const at = id, bad = [];
    for (const [i, f] of files.entries()) {
      $('drop-text').textContent = `กำลังใส่ ${i + 1}/${files.length}: ${f.name}`;
      try { await call('PUT', `/servers/${at}/mods/${encodeURIComponent(f.name)}`, f); } catch (e) { bad.push(e.message); }
    }
    busy = false;
    if (at === id) await act(call('GET', `/servers/${at}/mods`));
    if (bad.length) notice(bad.join(' / '));
  }
  $('files').onchange = e => { put([...e.target.files]); e.target.value = ''; };
  for (const t of ['dragenter', 'dragover']) $('drop').addEventListener(t, e => { e.preventDefault(); $('drop').classList.add('over'); });
  for (const t of ['dragleave', 'drop']) $('drop').addEventListener(t, e => { e.preventDefault(); $('drop').classList.remove('over'); });
  $('drop').addEventListener('drop', e => put([...e.dataTransfer.files]));
  return sid => { id = sid; $('shelf').replaceChildren(); return act(call('GET', `/servers/${sid}/mods`)); };
}
