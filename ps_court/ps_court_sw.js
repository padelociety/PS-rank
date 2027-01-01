// v55 = 태블릿 c21(2026-11-11): 📷 카메라 다시 연결 · 유튜브 초록 화면 [OBS 다시 켜기] · 하이라이트 [직전 랠리]·[60초].
// v54 = 태블릿 c20(2026-11-09): 방송 PC 는 묶인 센터만(403 → psDenied).
// v53 = 태블릿 c19(2026-11-01): 📱 인스타 스토리(최근 클립 → 세로판 미리보기 → 올리기). 태블릿 BUILD 와 같이 올린다.
// v52 = 태블릿 c18(2026-10-21): 방송 중 문제(재연결·업로드·카메라)를 LIVE 줄에. 태블릿 BUILD 와 같이 올린다.
// v68 = 태블릿 c34(2026-12-30): 맨 위 [리그]·[대회].
const CACHE = 'ps-court-v68';

self.addEventListener('install', e => {
  e.waitUntil(
    caches.open(CACHE).then(c => c.addAll([
      '/PS-rank/ps_court/ps_court_playus.html',
      '/PS-rank/ps_court/ps_court_playus_manifest.json',
      '/PS-rank/ps_court/ps_court.html',
      '/PS-rank/ps_court/ps_court_manifest.json',
    ]))
  );
  self.skipWaiting();
});

self.addEventListener('activate', e => {
  e.waitUntil(
    caches.keys().then(keys =>
      Promise.all(keys.filter(k => k !== CACHE).map(k => caches.delete(k)))
    )
  );
  self.clients.claim();
});

self.addEventListener('fetch', e => {
  const url = e.request.url;
  // 운영 도구 HTML은 네트워크 우선 + 캐시 갱신 → 항상 최신, 오프라인엔 캐시 폴백.
  if (url.includes('ps_court.html') || url.includes('ps_court_playus.html')) {
    e.respondWith(
      fetch(e.request)
        .then(res => {
          const clone = res.clone();
          caches.open(CACHE).then(c => c.put(e.request, clone));
          return res;
        })
        .catch(() => caches.match(e.request))
    );
    return;
  }
  e.respondWith(fetch(e.request).catch(() => caches.match(e.request)));
});
