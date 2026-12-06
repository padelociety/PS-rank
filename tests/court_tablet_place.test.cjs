// 코트 태블릿 자리 — 센터 · 코트 (c23 · 2026-12-06).
//
//     node tests/court_tablet_place.test.cjs
//
// 사용자: "센터가 여러군데 … 리그는 같이 운영 … 각 코트마다 테블릿 … 해당 센터의 코트의 리그매치만 보여줘야".
const fs = require('fs');
const path = require('path');
const src = fs.readFileSync(path.join(__dirname, '..', 'ps_court', 'ps_court_playus.html'), 'utf8');
const pick = (name) => {
  const i = src.indexOf(`function ${name}(`);
  if (i < 0) throw new Error('없다: ' + name);
  let d = 0, started = false;
  for (let j = src.indexOf('{', i); j < src.length; j++) {
    if (src[j] === '{') { d++; started = true; }
    else if (src[j] === '}') { d--; if (started && d === 0) return src.slice(i, j + 1); }
  }
  throw new Error('끝을 못 찾음: ' + name);
};
let fail = 0;
const t = (name, fn) => { try { fn(); console.log('  ✓ ' + name); } catch (e) { fail++; console.log('  ✗ ' + name + '\n    ' + e.message); } };
const eq = (a, b) => { if (JSON.stringify(a) !== JSON.stringify(b)) throw new Error(`${JSON.stringify(a)} !== ${JSON.stringify(b)}`); };
const has = (s, x) => { if (!s.includes(x)) throw new Error('없음: ' + x); };

const lib = new Function(`${pick('tbId')}; ${pick('tbLeagueCenters')}; ${pick('tabletMatchView')}; ${pick('tabletPlaceText')};
  return { tbId, tbLeagueCenters, tabletMatchView, tabletPlaceText };`)();

const lg = { centerId: { _id: 'HQ', name: '본점' }, extraCenterIds: [{ _id: 'AC', name: '아카데미' }] };
const place = (centerId, courtId) => ({ centerId, centerName: '아카데미', courtId: courtId || '', courtLabel: courtId ? '코트 2' : '' });

t('자리를 안 정했으면 전부 보인다(예전 그대로)', () => {
  eq(lib.tabletMatchView({ centerId: 'AC', courtId: 'k1' }, lg, place('')), 'here');
});
t('매치 센터 — 적힌 센터가 리그 센터면 그것 · 비면 주 센터(서버 matchCenterIdOf 와 같다)', () => {
  eq(lib.tabletMatchView({ centerId: 'AC' }, lg, place('AC')), 'here');
  eq(lib.tabletMatchView({}, lg, place('AC')), '');            // 센터 없는 매치 = 주 센터(본점)
  eq(lib.tabletMatchView({}, lg, place('HQ')), 'here');
  eq(lib.tabletMatchView({ centerId: 'XX' }, lg, place('HQ')), 'here'); // 리그 센터가 아닌 값 = 주 센터
});
t('코트를 정했으면 그 코트 매치 + 코트 미정 매치(tbd)', () => {
  eq(lib.tabletMatchView({ centerId: 'AC', courtId: 'k2' }, lg, place('AC', 'k2')), 'here');
  eq(lib.tabletMatchView({ centerId: 'AC', courtId: { _id: 'k2' } }, lg, place('AC', 'k2')), 'here');
  eq(lib.tabletMatchView({ centerId: 'AC', courtId: 'k1' }, lg, place('AC', 'k2')), '');
  eq(lib.tabletMatchView({ centerId: 'AC', courtId: null }, lg, place('AC', 'k2')), 'tbd');
  eq(lib.tabletMatchView({ centerId: 'HQ', courtId: 'k2' }, lg, place('AC', 'k2')), '');
});
t('리그 센터 목록 — 주 센터 먼저 · 중복 없음', () => {
  eq(lib.tbLeagueCenters({ centerId: 'HQ', extraCenterIds: ['AC', 'HQ', { _id: 'AC' }] }), ['HQ', 'AC']);
  eq(lib.tbLeagueCenters({}), []);
});
t('자리 글자', () => {
  eq(lib.tabletPlaceText(place('AC', 'k2')), '아카데미 · 코트 2');
  eq(lib.tabletPlaceText(place('AC')), '아카데미 · 모든 코트');
  eq(lib.tabletPlaceText(place('')), '');
});
t('배선 — 기기에 기억 · 목록 거르기 · 서버 주소 · 다시하기는 같은 센터·코트', () => {
  has(src, "const TABLET_PLACE_KEY = 'ps_tablet_place';");
  has(src, "psFetch('/league/court-tablet/places')");
  has(src, 'const view = tabletMatchView(m, lg, place);');
  has(src, ".filter(l => !place.centerId || tbLeagueCenters(l).includes(place.centerId));");
  has(src, '<select id="set-center"');
  has(src, '<select id="set-court"');
  has(src, 'centerId: tbId(selectedMatch.centerId) || tabletPlace.centerId');
  has(src, 'courtId: tbId(selectedMatch.courtId) || tabletPlace.courtId');
  has(src, '<div id="tablet-place"></div>');
});

if (fail) { console.log(`\n실패 ${fail}건`); process.exit(1); }
console.log('\n전부 통과');
