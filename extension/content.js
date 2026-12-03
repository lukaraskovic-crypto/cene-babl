// babl cene extension – shows the price verdict for the product page you are on.
// key()/shard() must stay identical to lookup.py and static/proveri.js on the site.
(() => {
  const key = u => {
    try {
      const x = new URL(u); let h = x.hostname.toLowerCase(); if (h.startsWith('www.')) h = h.slice(4);
      const segs = decodeURIComponent(x.pathname).toLowerCase().split('/').filter(Boolean);
      return segs.length ? h + '/' + segs[segs.length - 1] : '';
    } catch (e) { return ''; }
  };
  const shard = k => { let h = 5381; for (let i = 0; i < k.length; i++) h = (Math.imul(h, 33) + k.charCodeAt(i)) >>> 0; return (h % 256).toString(16).padStart(2, '0'); };
  const nf = n => Math.round(n).toLocaleString('de-DE');
  const esc = s => String(s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const pc = x => Math.round(x * 100);

  function verdict(r) {
    const claimed = r.o > r.p ? 1 - r.p / r.o : 0, L = r.l ? nf(r.l) + ' din' : '';
    if (r.g === 'real' && r.l) return ['#1F6B45', '✅ Pravo sniženje', `${pc(1 - r.p / r.l)}% ispod najniže cene iz poslednjih 30 dana (${L}).`];
    if (r.g === 'raised' && r.l) return ['#B3261E', '😈 Cena podignuta pred akciju', `Piše −${pc(claimed)}%, a cena je ${pc(r.p / r.l - 1)}% iznad najniže iz 30 dana (${L}).`];
    if (r.g === 'fake' && r.l) return ['#B3261E', '😈 Lažni popust', `Piše −${pc(claimed)}%, ali cena nije niža od najniže iz 30 dana (${L}).`];
    if (r.g === 'nochange' && r.l) return ['#8A5A00', '➖ Nema stvarnog sniženja', `Ista cena kao najniža iz 30 dana (${L}).`];
    return ['#444', 'ℹ️ Nema istaknutog popusta', r.l ? `Najniža cena iz 30 dana: ${L}.` : 'Još skupljamo istoriju cene.'];
  }

  let host = null, shown = '', closed = new Set();
  function remove() { if (host) { host.remove(); host = null; } shown = ''; }
  function render(r, url) {
    remove();
    const [col, title, text] = verdict(r);
    const cheaper = r.x && r.xs && r.xs !== r.s && r.x < r.p - 100;
    host = document.createElement('div'); host.id = 'babl-cene-badge';
    host.style.cssText = 'all:initial;position:fixed;right:16px;bottom:16px;z-index:2147483647';
    const root = host.attachShadow({ mode: 'closed' });
    root.innerHTML = `<style>
      .c{font:14px/1.4 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Arial,sans-serif;color:#1b1b1b;background:#fff;border-radius:14px;box-shadow:0 8px 30px rgba(0,0,0,.25);width:300px;max-width:calc(100vw - 32px);overflow:hidden;border-top:5px solid ${col}}
      .h{display:flex;align-items:center;gap:8px;padding:10px 12px 0}.lg{width:22px;height:22px;border-radius:6px;background:#1F6B45;color:#CDEBD9;font-weight:800;display:grid;place-items:center;font-size:13px}
      .b{padding:6px 12px 12px}.t{font-weight:800;color:${col};font-size:15px;margin:4px 0 2px}.m{color:#555;font-size:12.5px}
      .x{margin-left:auto;border:0;background:none;font-size:18px;cursor:pointer;color:#777;padding:0 2px}
      a.btn{display:inline-block;margin:8px 6px 0 0;padding:7px 11px;border-radius:999px;font-weight:700;font-size:13px;text-decoration:none}
      a.p{background:#1F6B45;color:#fff}a.s{border:1.5px solid #1F6B45;color:#1F6B45}.ch{margin-top:6px;padding:6px 8px;background:#F1F7F3;border-radius:8px}
    </style><div class="c" role="dialog" aria-label="babl cene – provera popusta"><div class="h"><div class="lg">b</div><b>babl cene</b><button class="x" title="Zatvori" aria-label="Zatvori">×</button></div>
      <div class="b"><div class="t">${title}</div><div>${text}</div>
      <div class="m">Naša poslednja provera: ${nf(r.p)} din${r.o > r.p ? ` (precrtano ${nf(r.o)} din)` : ''}</div>
      ${cheaper ? `<div class="ch"><b>Jeftinije u prodavnici ${esc(r.xs)}: ${nf(r.x)} din</b> (${nf(r.p - r.x)} din manje)</div>` : ''}
      <a class="btn p" target="_blank" rel="noopener" href="https://cene.babl.cc/#a=${encodeURIComponent(r.i)}">🔔 Prati cenu</a><a class="btn s" target="_blank" rel="noopener" href="https://cene.babl.cc/proveri.html?u=${encodeURIComponent(url)}">Istorija cene</a></div></div>`;
    root.querySelector('.x').onclick = () => { closed.add(url); remove(); };
    document.documentElement.appendChild(host); shown = url;
  }

  async function check() {
    const url = location.href.split('#')[0];
    if (url === shown || closed.has(url)) return;
    const k = key(url); if (!k) { remove(); return; }
    try {
      const res = await chrome.runtime.sendMessage({ type: 'lookup', key: k, shard: shard(k) });
      if (location.href.split('#')[0] !== url) return;
      if (res && res.ok && res.rec) render(res.rec, url); else remove();
    } catch (e) { /* extension reloaded or offline: stay quiet */ }
  }
  check();
  let last = location.href;
  setInterval(() => { if (location.href !== last) { last = location.href; check(); } }, 1200);  // shops that change pages without reloading
})();
