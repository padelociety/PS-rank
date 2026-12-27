// c30 — 팀 [다시뽑기]는 같은 카테고리 매치에도 · 점수가 있으면 묻는다 · 화면 사본(점수·번호)도 비운다.
//   node ps-rank/tests/reshuffle_all.test.cjs
const fs = require('fs'); const path = require('path'); const vm = require('vm'); const assert = require('assert');
const src = fs.readFileSync(path.join(__dirname, '../ps_court/ps_court_playus.html'), 'utf8');
const fn = (name) => {
  const m = new RegExp('(async )?function ' + name + '\\(').exec(src); assert(m, name);
  let d = 0, j = src.indexOf('{', m.index);
  for (; j < src.length; j++) { if (src[j] === '{') d++; else if (src[j] === '}' && --d === 0) return src.slice(m.index, j + 1); }
};
const A = { teamA: [{ _id: '1' }, { _id: '2' }], teamB: [{ _id: '3' }, { _id: '4' }] };
const B = { teamA: [{ _id: '1' }, { _id: '3' }], teamB: [{ _id: '2' }, { _id: '4' }] };
function bench({ next = B, sets = [{ a: 0, b: 0 }], ok = true, fail = false } = {}) {
  const el = {}; const log = { toast: [], ask: 0, calls: 0 };
  const c = vm.createContext({
    document: { getElementById: (id) => (el[id] = el[id] || { classList: { add() {}, remove() {} } }), querySelectorAll: () => [] },
    confirm: () => { log.ask++; return ok; }, showToast: (t) => log.toast.push(t), openSettings() {},
    psFetch: async () => { log.calls++; if (fail) throw new Error('안 돼요'); return { data: { _id: 'm', matchNumber: null, ...next } }; },
    syncMatchRow() {}, applyTeams() {}, renderTeamDisplay() {}, renderParToggle() {}, psDenied: () => null, psEsc: String,
  });
  vm.runInContext(`let psToken='t', selectedLeague={_id:'l'}, selectedMatch=${JSON.stringify({ _id: 'm', categories: ['Gold+'], ...A })};
    let teamA=['a','b'], teamB=['c','d'], sets=${JSON.stringify(sets)}, curSet=1, matchNum=7, curStep=3, phase='', reshuffling=false;
    ${['doAssignTeams', 'reshuffleTeams', 'teamKeyOf', 'renderStep'].map(fn).join('\n')}`, c);
  return { log, el, run: (x) => vm.runInContext(x, c) };
}
(async () => {
  { const b = bench(); b.run('renderStep()'); assert(b.el.footer.innerHTML.includes('reshuffleTeams()'), '골드 매치에 다시뽑기'); assert(b.el.footer.innerHTML.includes('goToScore()')); }
  { const b = bench(); b.run('teamA=[];teamB=[];renderStep()'); assert(b.el.footer.innerHTML.includes('팀 랜덤생성하기') && !b.el.footer.innerHTML.includes('다시뽑기')); }
  { const b = bench(); await b.run('reshuffleTeams()'); assert.equal(b.log.ask, 0); assert.equal(b.log.toast.length, 0); assert.equal(b.run('matchNum'), 0); assert.equal(b.run('curSet'), 0); }
  { const b = bench({ sets: [{ a: 3, b: 2 }], ok: false }); await b.run('reshuffleTeams()'); assert.equal(b.log.ask, 1); assert.equal(b.log.calls, 0); assert.equal(b.run('sets[0].a'), 3); }
  { const b = bench({ sets: [{ a: 3, b: 2 }] }); await b.run('reshuffleTeams()'); assert.equal(b.log.calls, 1); assert.equal(b.run('sets[0].a'), 0); }
  { const b = bench({ next: { teamA: A.teamB, teamB: A.teamA } }); await b.run('reshuffleTeams()'); assert(b.log.toast[0].includes('그대로')); }
  { const b = bench(); await b.run('Promise.all([reshuffleTeams(), reshuffleTeams()])'); assert.equal(b.log.calls, 1); }
  { const b = bench({ sets: [{ a: 3, b: 2 }], fail: true }); await b.run('reshuffleTeams()'); assert.equal(b.run('sets[0].a'), 3); assert.equal(b.log.toast.length, 0); }
  console.log('reshuffle_all: 8 통과');
})().catch((e) => { console.error(e); process.exit(1); });
