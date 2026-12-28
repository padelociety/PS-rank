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
  has(src, 'const view = tabletMatchView(m, lg, place) || otherCourtToday(m, lg, place);');
  has(src, ".filter(l => !place.centerId || tbLeagueCenters(l).includes(place.centerId));");
  has(src, '<select id="set-center"');
  has(src, '<select id="set-court"');
  has(src, 'centerId: tbId(selectedMatch.centerId) || tabletPlace.centerId');
  has(src, 'courtId: tbId(selectedMatch.courtId) || tabletPlace.courtId');
  has(src, '<div id="tablet-place"></div>');
});

// ── 점수판이 뜰 코트 (c32 · 2026-12-28) — 사용자: "라이브 중인데 … 스코어보드가 [안 뜨네]. 원래 2번 코트에서 예약을 잡았는데
//    1번 코트에 해가지고". 코트를 '모든 코트' 로 바꿔 그 매치를 열면 점수가 공용 칸으로 가 PSA 코트 1 TV·방송엔 안 떴다.
const HQ = { _id: 'HQ', name: '본점', courts: [{ _id: 'h1', label: '코트 1' }] };
const AC = { _id: 'AC', name: '아카데미', courts: [{ _id: 'k1', label: '코트 1' }, { _id: 'k2', label: '코트 2' }] };
const BOARD_FNS = ['psEsc', 'tbId', 'tbLeagueCenters', 'matchCenterOf', 'otherCourtToday', 'kstToday', 'courtLabelOf', 'boardCenter', 'boardCourts',
  'autoBoardCourt', 'moveBoard', 'askBoardCourt', 'onBoardCourt', 'boardLine', 'otherCourtText'];
/** 태블릿 한 대 — 점수판에 적는 것(어느 코트 칸 · 무엇)을 순서대로 모은다. */
function tablet({ centers = [HQ, AC], centerId = 'AC', courtId = '', booked = null, step = 4 } = {}) {
  const ctx = { booked, log: [], els: {}, centers, place: { centerId, centerName: '', courtId, courtLabel: courtId ? '코트 2' : '' }, step };
  ctx.document = { getElementById: (id) => (ctx.els[id] = ctx.els[id] || { innerHTML: '', shown: false, classList: { add: () => { ctx.els[id].shown = true; }, remove: () => { ctx.els[id].shown = false; } } }) };
  return Object.assign(new Function('ctx', `
    const document = ctx.document, tabletPlaces = ctx.centers;
    let tabletPlace = ctx.place, curStep = ctx.step, boardPick = '', boardCourt = '';
    const selectedLeague = { centerId: 'HQ', extraCenterIds: ['AC'] }, selectedMatch = { centerId: ctx.place.centerId || 'AC', courtId: ctx.booked };
    const slot = () => boardCourt || tabletPlace.courtId || '공용';
    function hideScoreboard() { ctx.log.push('끔 ' + slot()); }
    function pushToFirebase(o) { ctx.log.push((o && o.fresh ? '새 경기 ' : '점수 ') + slot()); }
    function renderScoreBoard() { ctx.log.push('화면'); }
    ${BOARD_FNS.map(pick).join('\n')}
    boardCourt = autoBoardCourt(); // [매치 시작하기]
    return { otherCourtToday, boardCourts, autoBoardCourt, askBoardCourt, onBoardCourt, boardLine, otherCourtText, place: () => tabletPlace, today: kstToday };
  `)(ctx), { ctx });
}
t('코트를 고르는 건 코트가 둘 이상인 센터만 — 하나뿐이면 예전처럼 공용 칸', () => {
  eq(tablet({ centerId: 'HQ' }).boardCourts(), []);
  eq(tablet({ centerId: 'HQ' }).boardLine(), '');
  eq(tablet().boardCourts().map((k) => k._id), ['k1', 'k2']);
  eq(tablet({ centers: [] }).boardCourts(), []); // 자리 목록을 못 읽은 날은 묻지 않는다
  eq(tablet({ centerId: '' }).boardCourts().map((k) => k._id), ['k1', 'k2']); // 자리를 안 정했으면 매치의 센터
});
t('묻지 않고 정한다 — 태블릿의 코트 · 모든 코트 태블릿이면 매치가 잡힌 코트 · 모르면 공용 칸', () => {
  eq(tablet({ courtId: 'k1', booked: 'k2' }).autoBoardCourt(), 'k1');
  eq(tablet({ booked: { _id: 'k2' } }).autoBoardCourt(), 'k2'); // 2026-12-28: 예전엔 공용 칸으로 가 TV·방송에 안 떴다
  eq(tablet().autoBoardCourt(), '');
  eq(tablet({ centerId: 'HQ', booked: 'h1' }).autoBoardCourt(), ''); // 코트 하나인 센터는 공용 칸
});
t('[코트 바꾸기] — 앞 칸은 끄고 새 칸에 지금 점수 · 태블릿 자리는 그대로 · 취소나 같은 코트면 아무 일도 없다', () => {
  const tab = tablet({ booked: 'k2' });
  tab.askBoardCourt();
  eq(tab.ctx.els['board-court-modal'].shown, true);
  tab.onBoardCourt('');
  tab.onBoardCourt('k2');
  eq([tab.ctx.log, tab.ctx.els['board-court-modal'].shown], [[], false]);
  tab.onBoardCourt('k1');
  eq(tab.ctx.log, ['끔 k2', '새 경기 k1', '화면']);
  eq(tab.place().courtId, '');
});
t('점수 화면의 한 줄 — 어느 코트에 뜨는지 늘 보인다', () => {
  has(tablet({ courtId: 'k2' }).boardLine(), '점수판 · 코트 2');
  has(tablet({ booked: 'k1' }).boardLine(), '점수판 · 코트 1');
  has(tablet().boardLine(), '점수판이 아직 어느 코트에도 안 떠요');
  has(tablet().boardLine(), 'onclick="askBoardCourt()"');
});
t('다른 코트로 잡힌 오늘 매치도 보인다 — 같은 센터 · 오늘이거나 라이브일 때만', () => {
  const tab = tablet({ courtId: 'k1' });
  const view = (m, p) => tab.otherCourtToday({ centerId: 'AC', status: 'scheduled', date: tab.today(), ...m }, lg, p || tab.place());
  eq(view({ courtId: 'k2' }), 'other');
  eq(view({ courtId: 'k2', date: '2020-01-01' }), '');
  eq(view({ courtId: 'k2', date: '2020-01-01', status: 'live' }), 'other');
  eq(view({ courtId: 'h1', centerId: 'HQ' }), '');       // 다른 센터는 안 섞는다
  eq(view({ courtId: null }), '');                        // 코트 미정은 원래 목록(tbd)
  eq(view({ courtId: 'k2' }, { centerId: 'AC', courtId: '' }), ''); // 모든 코트로 보는 중이면 이미 보인다
});
t('다른 코트 매치를 열 때 묻는 글 — 점수판은 여기로 · 예약은 그대로', () => {
  const tab = tablet({ courtId: 'k1' });
  tab.place().courtLabel = '코트 1';
  const ask = tab.otherCourtText({ courtId: 'k2', status: 'scheduled' });
  has(ask, '코트 2로 잡힌 매치예요. 지금 코트 1에서 치나요?');
  has(ask, '점수판과 방송은 코트 1로 나가요.');
  has(ask, '예약은 코트 2 그대로예요');
  if (ask.includes('이미 시작한')) throw new Error('시작 전인데 시작했다고 말한다');
  has(tab.otherCourtText({ courtId: 'k2', status: 'live' }), '이미 시작한 매치예요');
});
t('배선 — 시작할 때 묻지 않고 · 다른 코트 매치는 물은 뒤 연다', () => {
  has(pick('goToScore'), 'boardCourt = autoBoardCourt();');
  if (pick('goToScore').includes('askBoardCourt')) throw new Error('시작할 때 코트를 묻는다');
  has(pick('selectMatch'), "boardPick = '';");
  has(src, "if (row.view === 'other' && !confirm(otherCourtText(row.m))) return;");
  has(pick('renderScoreBoard'), '${boardLine()}');
  has(pick('onTabletCourtPick'), 'moveBoard();');
});

if (fail) { console.log(`\n실패 ${fail}건`); process.exit(1); }
console.log('\n전부 통과');
