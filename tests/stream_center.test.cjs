// c26(2026-12-14) — 다른 센터 매치·자리는 이 방송 PC 를 켜지 않는다(사용자 "PS 리그 태블릿 점수 입력 시작하면 빠쏘 1호점 라이브가 빈 코트로").
// 실행: node ps-rank/tests/stream_center.test.cjs
'use strict';
const fs = require('fs');
const path = require('path');
const src = fs.readFileSync(path.join(__dirname, '../ps_court/ps_court_playus.html'), 'utf8');
function body(name) {
  const i = src.indexOf(`function ${name}(`);
  if (i < 0) throw new Error('없음 ' + name);
  let d = 0, j = src.indexOf('{', i);
  for (let k = j; k < src.length; k++) { if (src[k] === '{') d++; else if (src[k] === '}') { d--; if (d === 0) return src.slice(i, k + 1); } }
  throw new Error('끝 없음 ' + name);
}
let fail = 0;
const t = (n, fn) => { try { fn(); console.log('  ok', n); } catch (e) { fail++; console.log('  FAIL', n, '—', e.message); } };
const mk = (fl, hq) => new Function(`let _flCenterId = ${JSON.stringify(fl)}; let _hqCenterIds = ${JSON.stringify(hq)};
  ${['tbId', 'tbLeagueCenters', 'matchCenterOf', 'streamPcCenters', 'otherCenterThanStreamPc'].map(body).join('\n')}
  return { matchCenterOf, otherCenterThanStreamPc };`)();
const PS = 'a'.repeat(24), PSA = 'b'.repeat(24);
const lg = { centerId: PS, extraCenterIds: [PSA] };
t('방송 PC center_id 가 비면 본점(hqCenterIds) — PSA 매치는 막고 1호점 매치는 둔다', () => {
  const f = mk('', [PS]);
  if (!f.otherCenterThanStreamPc(f.matchCenterOf({ centerId: PSA }, lg))) throw new Error('PSA 안 막음');
  if (f.otherCenterThanStreamPc(f.matchCenterOf({ centerId: '' }, lg))) throw new Error('1호점 막음');
});
t('방송 PC 에 center_id 가 있으면 그것이 먼저', () => {
  const f = mk(PSA, [PS]);
  if (f.otherCenterThanStreamPc(PSA)) throw new Error('PSA PC 에서 PSA 막음');
  if (!f.otherCenterThanStreamPc(PS)) throw new Error('PSA PC 에서 1호점 안 막음');
});
t('모르면(옛 서버 · 센터 없음) 막지 않는다', () => {
  const f = mk('', null);
  if (f.otherCenterThanStreamPc(PSA)) throw new Error('본점 모르는데 막음');
  if (mk('', [PS]).otherCenterThanStreamPc('')) throw new Error('센터 없는데 막음');
});
t('배선 — 켜기 전에 매치 센터를 보고 · /health 에서 자리 센터를 본다 · 배지 c26', () => {
  if (!body('_startStreamOnce').includes('otherCenterThanStreamPc(matchCenterOf(forMatch, selectedLeague))')) throw new Error('켜기');
  if (!body('checkStreamServer').includes('otherCenterThanStreamPc(tabletPlace.centerId)')) throw new Error('health');
  if (!body('loadTabletPlaces').includes('hqCenterIds')) throw new Error('places');
  if (!src.includes('<!--COURTBUILD:c26-->')) throw new Error('배지');
});
if (fail) { console.log(`\n${fail} 실패`); process.exit(1); }
console.log('\nstream_center ok');
