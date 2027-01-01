// c34 — 리그 태블릿 [대회]: 여는 주소 ↔ 대회 PWA 가 읽는 규칙을 두 소스에서 꺼내 맞춰 본다.
const fs = require('fs'), path = require('path'), vm = require('vm'), assert = require('assert');
const court = fs.readFileSync(path.join(__dirname, '..', 'ps_court', 'ps_court_playus.html'), 'utf8');
const appPath = path.join(__dirname, '..', '..', 'pwa-tournament', 'tournament-app.js');
if (!fs.existsSync(appPath)) { console.log('모노repo 밖 — 건너뜀'); process.exit(0); }
const app = fs.readFileSync(appPath, 'utf8');
const cut = (src, from, to) => { const i = src.indexOf(from), j = src.indexOf(to, i); assert(i >= 0 && j > i, from); return src.slice(i, j); };
const ctx = vm.createContext({ URL, URLSearchParams, decodeURIComponent, encodeURIComponent, Date });
vm.runInContext(cut(court, 'const TOURNAMENT_APP', 'function openTournament')
  + cut(app, 'const isHexId', 'const PS_TABLET = (')
  + cut(app, 'const isEventT = ', 'const isFreeFee')
  + cut(app, 'const tabletTournaments', 'const pushToScoreboard')
  + ';this.f={tournamentUrl,parseTabletMode,tabletBackUrl,tabletTournaments};', ctx);
const { tournamentUrl, parseTabletMode, tabletBackUrl, tabletTournaments } = ctx.f;
const C = 'a'.repeat(24), K = 'b'.repeat(24);
const u = new URL(tournamentUrl({ centerId: C, courtId: K, courtLabel: '코트 2' }, 'tok.en+/=', 'https://psa1.padelsociety.co.kr/'));
assert(!u.search.includes('tok'), '토큰은 # 뒤에만');
const m = parseTabletMode(u.search, u.hash);
assert.deepStrictEqual([m.centerId, m.courtId, m.label, m.token, m.back], [C, K, '코트 2', 'tok.en+/=', 'https://psa1.padelsociety.co.kr/']);
assert.strictEqual(parseTabletMode('?t=1', '#k=x'), null);
assert.strictEqual(parseTabletMode('?tablet=1&center=zz', ''), null);
for (const bad of ['javascript:alert(1)', 'https://evil.com/', 'https://padelsociety.co.kr.evil.com/', 'http://8.8.8.8/']) assert.strictEqual(tabletBackUrl(bad), '', bad);
assert(tabletBackUrl('http://192.168.0.5:5000/'));
const t = (id, date, x) => ({ id, centerId: C, date, groups: [{}], ...x });
const r = tabletTournaments([t('end', '2027-01-02', { stage: 'completed' }), t('pm', '2027-01-02', { startTime: '13:00' }), t('am', '2027-01-02', { startTime: '09:00' }),
  t('d2', '2027-01-01', {}), t('old', '2027-01-01', { stage: 'completed' }), t('wait', '2027-01-02', { groups: [] }), t('other', '2027-01-02', { centerId: K }), t('next', '2027-01-09', { groups: [] })], C, '2027-01-02');
assert.deepStrictEqual(r.now.map((x) => x.id).join(), 'd2,am,pm,end');
assert.deepStrictEqual([r.waiting[0].id, r.next.id].join(), 'wait,next');
// 대진 없는 이벤트(대회 앱 8.99)는 코트 태블릿에 '추첨 전 대회' 로 뜨지 않는다
const e = tabletTournaments(['2027-01-02', '2027-01-09'].map((d) => t('ev', d, { groups: null, type: 'special', specialFormat: 'event' })), C, '2027-01-02');
assert.deepStrictEqual([e.now.length, e.waiting.length, e.next], [0, 0, null]);
console.log('OK tournament_mode');
