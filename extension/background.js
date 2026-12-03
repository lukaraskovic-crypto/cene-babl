// babl cene extension – fetches one index shard from cene.babl.cc. Only the shard number (00–ff) leaves the browser,
// never the page address: the shop page you look at is matched locally, inside the extension.
const cache = new Map(); // shard -> {t, data}
const TTL = 60 * 60 * 1000;
async function getShard(sh) {
  const c = cache.get(sh);
  if (c && Date.now() - c.t < TTL) return c.data;
  const r = await fetch(`https://cene.babl.cc/share/lk/${sh}.json`, { cache: 'no-cache' });
  if (!r.ok) throw new Error('HTTP ' + r.status);
  const data = await r.json(); cache.set(sh, { t: Date.now(), data }); return data;
}
chrome.runtime.onMessage.addListener((msg, _sender, reply) => {
  if (msg && msg.type === 'lookup') {
    getShard(msg.shard).then(d => reply({ ok: true, rec: d[msg.key] || null })).catch(e => reply({ ok: false, err: String(e) }));
    return true; // async reply
  }
});
