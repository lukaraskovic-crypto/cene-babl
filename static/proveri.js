/* babl cene – "Proveri link": paste a product link from a shop, get the price verdict from share/lk/<shard>.json.
   key()/shard() must stay identical to lookup.py and to the browser extension. */
(() => {
  const BASE = '';   // same origin (this script only runs on cene.babl.cc)
  const key = u => {
    try {
      u = (u || '').trim(); if (!u) return '';
      const x = new URL(/^https?:\/\//i.test(u) ? u : 'https://' + u);
      let h = x.hostname.toLowerCase(); if (h.startsWith('www.')) h = h.slice(4);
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
    if (r.g === 'real' && r.l) return ['good', '✅ Pravo sniženje', `Cena je ${pc(1 - r.p / r.l)}% ispod najniže cene iz poslednjih 30 dana (${L}).`];
    if (r.g === 'raised' && r.l) return ['bad', '😈 Cena podignuta pred akciju', `Na etiketi piše −${pc(claimed)}%, a cena je ${pc(r.p / r.l - 1)}% iznad najniže cene iz poslednjih 30 dana (${L}).`];
    if (r.g === 'fake' && r.l) return ['bad', '😈 Lažni popust', `Na etiketi piše −${pc(claimed)}%, ali cena nije niža od najniže cene iz poslednjih 30 dana (${L}).`];
    if (r.g === 'nochange' && r.l) return ['warn', '➖ Nema stvarnog sniženja', `Cena je ista kao najniža cena iz poslednjih 30 dana (${L}).`];
    return ['', 'ℹ️ Nema istaknutog popusta', r.l ? `Najniža cena iz poslednjih 30 dana: ${L}.` : 'Još skupljamo istoriju cene za ovaj artikal.'];
  }

  function chart(h, p) {
    const pts = (h || []).map(x => x[1]).concat([p]); if (pts.length < 2) return '';
    const W = 320, H = 70, mn = Math.min(...pts), mx = Math.max(...pts), sp = mx - mn || 1;
    const xy = pts.map((v, i) => [(i / (pts.length - 1) * (W - 8) + 4).toFixed(1), (H - 6 - (v - mn) / sp * (H - 12)).toFixed(1)]);
    return `<svg viewBox="0 0 ${W} ${H}" width="100%" height="${H}" role="img" aria-label="Istorija cene"><polyline fill="none" stroke="currentColor" stroke-width="2" points="${xy.map(a => a.join(',')).join(' ')}"/><circle cx="${xy[xy.length - 1][0]}" cy="${xy[xy.length - 1][1]}" r="3.5" fill="currentColor"/></svg>
      <div class="m" style="display:flex;justify-content:space-between"><span>najniža ${nf(mn)} din</span><span>najviša ${nf(mx)} din</span></div>`;
  }

  async function check(u) {
    const out = document.getElementById('pl-out'); const k = key(u);
    if (!k) { out.innerHTML = '<p>Nalepite ceo link do proizvoda iz prodavnice (počinje sa https://).</p>'; return; }
    out.innerHTML = '<p>Proveravam…</p>';
    try { history.replaceState(null, '', '?u=' + encodeURIComponent(u.trim())); } catch (e) {}
    let r = null, meta = null;
    try { r = (await fetch(BASE + '/share/lk/' + shard(k) + '.json').then(x => x.json()))[k]; } catch (e) {}
    if (!r) {
      let f = null;     // a foreign shop's product we compare with Serbia (share/lk-ab/, written by abroad.py)
      try { f = (await fetch(BASE + '/share/lk-ab/' + shard(k) + '.json').then(x => x.json()))[k]; } catch (e) {}
      if (f) { await foreign(f, out); return; }
      try { meta = await fetch(BASE + '/share/lk/meta.json').then(x => x.json()); } catch (e) {}
      const host = k.split('/')[0], known = meta && meta.hosts.includes(host);
      let fm = null; if (!known) { try { fm = await fetch(BASE + '/share/lk-ab/meta.json').then(x => x.json()); } catch (e) {} }
      if (fm && fm.hosts.includes(host)) {
        out.innerHTML = '<div class="box"><b>Ovu stranu prodavnicu pratimo, ali za ovaj artikal nemamo isti model u Srbiji.</b><br>Poredimo samo proizvode koje prodaju i naše prodavnice, po šifri modela ili po nazivu. Probajte pretragu po nazivu modela.</div>'
          + `<p><a class="btn pri" href="/#q=${encodeURIComponent(k.split('/')[1].replace(/[-_]+/g, ' ').replace(/\.html$/, '').slice(0, 60))}">Pretraži po nazivu</a></p>`;
        return;
      }
      const name = encodeURIComponent(k.split('/')[1].replace(/[-_]+/g, ' ').replace(/\.html$/, '').slice(0, 60));
      out.innerHTML = `<div class="box"><b>${known ? 'Ovaj artikal još ne pratimo.' : esc(host) + ' još nije među prodavnicama koje pratimo.'}</b><br>`
        + (known ? 'Pratimo tehniku koja je na sajtu prodavnice bila u ponudi poslednjih dana. Probajte pretragu po nazivu modela.' : 'Možda isti model prodaje neka od onih koje pratimo. A ovu možete da nam predložite: proverićemo da li dozvoljava čitanje cena i, ako dozvoljava, dodati je.')
        + `</div><p><a class="btn pri" href="/#q=${name}">Pretraži po nazivu</a>${known ? '' : '<button class="btn" id="pl-sug" type="button" style="cursor:pointer;font:inherit;font-weight:700">Predloži prodavnicu</button>'}</p>`;
      const sg = document.getElementById('pl-sug'); if (sg) sg.onclick = async () => { sg.disabled = true; let ok = false;
        try { ok = (await fetch('https://hxtdrtsqigvuvhaszxna.supabase.co/rest/v1/rpc/log_feedback', { method: 'POST', headers: { apikey: 'sb_publishable_DPAXHrrEuhxB1ABfXQ7UrQ_azF6yuZ5', 'Content-Type': 'application/json' },
          body: JSON.stringify({ f: { kind: 'shop', store: host.slice(0, 40), url: 'https://' + host, msg: 'Predlog prodavnice: ' + host, lang: 'sr', sid: sessionStorage.getItem('sid') || '' } }) })).ok; } catch (e) {}
        sg.textContent = ok ? 'Predlog je poslat, hvala' : 'Slanje nije uspelo, pokušajte ponovo'; sg.disabled = ok; };
      return;
    }
    const [cls, title, text] = verdict(r);
    const cheaper = r.x && r.xs && r.xs !== r.s && r.x < r.p - 100;
    out.innerHTML = `<div class="box"><div class="m">${esc(r.s)}${r.c ? ' · ' + esc(r.c) : ''}</div><h2 style="margin:6px 0 8px">${esc(r.n)}</h2>
      <div><span class="pr">${nf(r.p)} din</span>${r.o > r.p ? ` <span class="was">${nf(r.o)} din</span>` : ''}</div>
      <p style="margin:12px 0 4px"><span class="tag ${cls}">${title}</span></p><p style="margin:4px 0 12px">${text}</p>
      ${cheaper ? `<p><b>Isti model je danas jeftiniji u prodavnici ${esc(r.xs)}: ${nf(r.x)} din</b> (${nf(r.p - r.x)} din manje).</p>` : ''}
      ${chart(r.h, r.p)}
      <p style="margin-top:14px"><a class="btn pri" href="/#a=${encodeURIComponent(r.i)}">🔔 Prati cenu – javićemo vam kad padne</a>${r.u ? `<a class="btn" href="/${esc(r.u)}">Istorija cene</a>` : ''}</p></div>
`;
  }

  const CC = {HR:'Hrvatska',SI:'Slovenija',BA:'BiH',ME:'Crna Gora',MK:'S. Makedonija',GR:'Grčka',AT:'Austrija',AL:'Albanija',CH:'Švajcarska',NL:'Holandija',BE:'Belgija',HU:'Mađarska',RO:'Rumunija',BG:'Bugarska',DE:'Nemačka',IT:'Italija',US:'SAD',GB:'V. Britanija',CN:'Kina',FR:'Francuska',ES:'Španija',PL:'Poljska',CZ:'Češka'};
  const money = (p, c) => p.toLocaleString('de-DE', { maximumFractionDigits: 2 }) + ' ' + ({ EUR: '€', USD: '$', GBP: '£' }[c] || c);
  async function foreign(f, out) {
    let s = null;     // the same model's Serbian listing, for its history and the "follow the price" link
    if (f.sk) { try { s = (await fetch(BASE + '/share/lk/' + shard(f.sk) + '.json').then(x => x.json()))[f.sk]; } catch (e) {} }
    const diff = f.l / f.sr - 1, where = (CC[f.cc] || f.cc) + ' · ' + f.s + (f.shop ? ' (' + f.shop + ')' : '');
    const v = diff <= -0.2 ? ['good', '🙌 Isplati se naručiti', `I sa dostavom, carinom i PDV-om je oko ${pc(-diff)}% jeftinije nego u Srbiji.`]
      : diff < 0 ? ['warn', '➖ Mala razlika', `Sa dostavom, carinom i PDV-om je samo oko ${pc(-diff)}% jeftinije – uz čekanje i rizik reklamacije, kupovina u Srbiji je obično bolja.`]
      : ['bad', '🏠 Bolje kupiti u Srbiji', `Kad se dodaju dostava, carina i PDV, ovde je oko ${pc(diff)}% skuplje nego u Srbiji.`];
    out.innerHTML = `<div class="box"><div class="m">${esc(where)}</div><h2 style="margin:6px 0 8px">${esc(f.t || f.n)}</h2>
      <div><span class="pr">${money(f.p, f.c)}</span> <span class="m">≈ ${nf(f.r)} din</span></div>
      <p style="margin:8px 0 0">Sa dostavom${f.sh ? '' : ' (procena)'}, carinom i PDV-om oko <b>${nf(f.l)} din</b>.</p>
      <p style="margin:12px 0 4px"><span class="tag ${v[0]}">${v[1]}</span></p><p style="margin:4px 0 12px">${v[2]}</p>
      <p><b>U Srbiji:</b> ${esc(f.n)} – od <b>${nf(f.sr)} din</b> (${esc(f.st)}).${f.m ? ' <span class="m">Prepoznato po nazivu (bez šifre modela) – proverite da li je isti model.</span>' : ''}</p>
      ${s ? chart(s.h, s.p) : ''}
      ${s ? `<p style="margin-top:14px"><a class="btn pri" href="/#a=${encodeURIComponent(s.i)}">🔔 Prati cenu u Srbiji</a>${s.u ? `<a class="btn" href="/${esc(s.u)}">Istorija cene</a>` : ''}</p>` : ''}</div>
      <p class="m">Procena uvoza: cena + dostava + 10% carine (na iznos preko 50 €) + 20% PDV + troškovi pošte. Cena u inostranstvu je proverena ${esc(f.d || '')}.</p>`;
  }

  window.addEventListener('DOMContentLoaded', () => {
    const f = document.getElementById('pl-form'), i = document.getElementById('pl-in');
    if (!f) return;
    f.addEventListener('submit', e => { e.preventDefault(); check(i.value); });
    const q = new URLSearchParams(location.search).get('u');
    if (q) { i.value = q; check(q); }
  });
})();
