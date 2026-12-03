document.getElementById('f').addEventListener('submit', e => { e.preventDefault();
  chrome.tabs.create({ url: 'https://cene.babl.cc/proveri.html?u=' + encodeURIComponent(document.getElementById('u').value.trim()) }); });
