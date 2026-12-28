// Sending many files, or whole folders, into one folder of a server.

/** Every file in what was dropped, with its path. Must be called right in the drop event, before anything is awaited. */
export function dropped(data) {
  const items = [...data.items].filter(i => i.kind === 'file').map(i => i.webkitGetAsEntry?.() ?? i.getAsFile()).filter(Boolean), found = [];
  const walk = async (entry, base) => {
    const path = base + entry.name;
    if (entry.isFile) return found.push({ path, file: await new Promise((ok, no) => entry.file(ok, no)) });
    const reader = entry.createReader();
    for (;;) {  // it hands out about a hundred at a time
      const some = await new Promise((ok, no) => reader.readEntries(ok, no));
      if (!some.length) return;
      for (const e of some) await walk(e, path + '/');
    }
  };
  return (async () => { for (const i of items) if (i instanceof File) found.push({ path: i.name, file: i }); else await walk(i, ''); return found; })();
}

export const picked = files => [...files].map(file => ({ path: file.webkitRelativePath || file.name, file }));

/** Sends `list` a few at a time. `stop` is a signal; what already arrived stays. Resolves to what went wrong. */
export async function send(sid, uid, list, onProgress, stop) {
  const total = list.reduce((n, x) => n + x.file.size, 0) || 1, going = new Map(), bad = [], queue = [...list];
  let sent = 0, done = 0;
  const tell = () => onProgress((sent + [...going.values()].reduce((a, b) => a + b, 0)) / total, done);
  const one = item => new Promise((ok, no) => {  // fetch can't tell how far an upload has come
    const x = new XMLHttpRequest(), halt = () => x.abort();
    x.open('PUT', `/api/servers/${sid}/uploads/${uid}?path=${encodeURIComponent(item.path)}`);
    x.setRequestHeader('content-type', 'application/octet-stream');
    x.responseType = 'json';
    x.upload.onprogress = e => { going.set(item, e.loaded); tell(); };
    x.onload = () => x.status === 200 ? ok() : no(Object.assign(new Error(typeof x.response?.detail === 'string' ? x.response.detail : `${item.path} ส่งไม่สำเร็จ`), { final: true }));
    x.onerror = () => no(new Error(`${item.path} ส่งไม่สำเร็จ`));
    x.onabort = () => no(new Error('stopped'));
    x.onloadend = () => stop.removeEventListener('abort', halt);
    stop.addEventListener('abort', halt);
    x.send(item.file);
  });
  const worker = async () => {
    for (let item; !stop.aborted && (item = queue.shift());) {
      for (let tries = 1; ; tries++) {
        try { await one(item); sent += item.file.size; done++; break; } catch (e) {
          if (stop.aborted) break;
          if (!e.final && tries < 3) { await new Promise(r => setTimeout(r, 1500)); continue; }
          bad.push(e.message);
          break;
        } finally { going.delete(item); tell(); }
      }
      if (bad.length > 20) return;  // something is wrong with all of them
    }
  };
  await Promise.all([1, 2, 3, 4].map(worker));
  return bad;
}
