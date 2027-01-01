"""
끊김 방지(live_guard) · 서버 연결(pc_link) · 설치(live_setup) — OBS·유튜브·카메라 없이.

    python tests/test_live_guard.py
"""
import http.server
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))

import live_guard as lg       # noqa: E402
import live_setup as ls       # noqa: E402
import pc_link                # noqa: E402
import stream_health          # noqa: E402
import urllib.request         # noqa: E402

real_urlopen = urllib.request.urlopen
fails = []


def check(cond, msg, detail=''):
    print(('  ok   ' if cond else '  FAIL ') + msg + ('' if cond or detail == '' else f'\n        {detail}'))
    if not cond:
        fails.append(msg)


print('① 화질 단계')
check([lg.level_for_upload(x) for x in (50, 8, 7, 5, 3, 1)] == [1, 1, 2, 3, 4, 4], '업로드의 60% 안에 드는 가장 좋은 화질')
st = {'level': 2, 'clean': 0, 'need': 5}
for _ in range(4):
    st = lg.after_stream(st, bad_ticks=0, seconds=3600)
check(st['level'] == 2, '네 번 깨끗해도 아직 그대로')
st = lg.after_stream(st, bad_ticks=0, seconds=60)
check(st['level'] == 2 and st['clean'] == 4, '1분짜리 방송은 세지 않는다')
st = lg.after_stream(st, bad_ticks=0, seconds=3600)
check(st['level'] == 1, '다섯 번 깨끗하면 올린다')
st = lg.step_down(st)
check(st == {'level': 2, 'clean': 0, 'need': 10}, '올렸다 또 나빠지면 다음엔 두 배 더 지켜본다', st)
check(lg.after_stream({'level': 3, 'clean': 4, 'need': 5}, bad_ticks=1, seconds=3600)['clean'] == 0, '나쁜 방송이면 처음부터 다시 센다')
check(lg.step_down({'level': 4})['level'] == 4, '가장 낮은 단계에서 멈춘다')


class Obs:
    def __init__(self): self.used, self.running, self.client = [], True, object()
    def use_profile(self, n): self.used.append(n)
    def _obs_running(self): return self.running


def guard(managed=True, **kw):
    g = {'live': None, 'busy': '', 'resend': [], 'revive': []}
    d = tempfile.mkdtemp()
    G = lg.Guard({'live_guard': {'managed': managed, 'start_level': kw.get('level', 1)}} if managed else {}, Obs(),
                 live=lambda: g['live'], busy=lambda: g['busy'], resend=lambda r, b: g['resend'].append(r),
                 revive=lambda r: g['revive'].append(r), path=os.path.join(d, 'g.json'), leave=lambda: g['revive'].append('leave'))
    return G, g


def h(*issues, rec=False): return {'issues': list(issues), 'reconnecting': rec, 'short': issues[0] if issues else ''}


print('② 방송 중 — 1분어치 나쁘면 한 단계 내린다')
G, g = guard()
g['live'] = {'id': 'b1'}
t = 1000.0
out = [G.on_health(h('network'), t + i * 10) for i in range(6)]
time.sleep(0.05)
check(out == [False] * 5 + [True] and g['resend'] == ['화질 낮추기'] and G.state['level'] == 2, '6번째에 한 번 내린다', (out, g))
out = [G.on_health(h('network'), t + 60 + i * 10) for i in range(20)]
check(not any(out), '내린 뒤 5분은 지켜본다')
G2, g2 = guard()
g2['live'] = {'id': 'b1'}
check(not any(G2.on_health(h('camera'), t + i * 10) for i in range(30)), '카메라 끊김은 화질 문제가 아니다')
check(not any(G2.on_health(h('reconnecting', rec=True), t + 300 + i * 10) for i in range(10)), '재연결 중에는 기다린다')
check(G2.on_health(h('network'), t + 410), '다시 붙은 뒤에 내린다')
g2['live'] = None
sent = []
B = lg.Guard({}, Obs(), live=lambda: {'id': 'b'}, busy=lambda: 'live', resend=lambda *x: sent.append(x), revive=None, ingest=lambda: 'rtmp://x/live2')
real, up = lg.reachable, [False]
lg.reachable = lambda u: up[0]
for i in range(6):
    B.on_health(h('reconnecting', rec=True), t + i * 10)
check(not sent and not B.ticks, '인터넷이 끊긴 동안엔 OBS 를 안 건드리고 화질 탓으로도 안 센다')
up[0] = True
B.on_health(h('reconnecting', rec=True), t + 60); B.on_health(h('reconnecting', rec=True), t + 70); time.sleep(.05)
check(sent == [('인터넷이 돌아옴',)], '돌아오면 20초 안에 바로 다시 보낸다')
B.on_health({**h(''), 'sending': False}, t + 80); B.on_health({**h(''), 'sending': False}, t + 90); time.sleep(.05)
check(len(sent) == 1, '1분 안에는 또 보내지 않는다')
B.on_health({**h(''), 'sending': False}, t + 140); time.sleep(.05)
check(len(sent) == 2, 'OBS 가 재연결을 포기하고 송출이 멎어 있어도 다시 보낸다')
lg.reachable = real
check(real('') is False and real('rtmp://127.0.0.1:9/x') is False, '닿지 않는 주소')
G2.on_health(None, t + 5000)
check(lg.Guard({'live_guard': {'managed': True}}, Obs(), live=0, busy=0, resend=0, revive=0, path=G2.path).state['level'] == 2, '단계는 다시 켜도 기억한다')
G3, g3 = guard(managed=False)
g3['live'] = {'id': 'x'}
check(not any(G3.on_health(h('network'), t + i * 10) for i in range(30)), '손으로 설치한 PC(1호점)는 화질을 안 건드린다')
G3.use_level()
check(G3.obs.used == [] and G3.quality() == '', '프로필도 안 바꾼다')

print('③ OBS 가 꺼지면 다시 켠다')
G, g = guard()
G.obs.running = False
check([G.watch_obs() for _ in range(3)] == [False, False, True] and g['revive'] == ['OBS 가 꺼짐'], '1분째면 켠다')
g['busy'] = 'op'
check(not any(G.watch_obs() for _ in range(9)), '방송을 켜고 끄는 중엔 손대지 않는다')
g['busy'] = ''
G.obs.running, G.obs.client = True, None
check([G.watch_obs() for _ in range(6)][-1] and g['revive'][-1] == 'OBS 가 답하지 않음', '떠 있는데 2분째 답이 없어도')
G3.obs.running = False
g3['live'] = None
check(not any(G3.watch_obs() for _ in range(9)), '손으로 설치한 PC 는 방송이 없으면 그대로(사람이 끈 것)')
g3['live'] = {'id': 'x'}
check(G3.watch_obs(), '방송 중이면 바로 켠다')

print('④ 새벽 점검 · 업데이트')
five = datetime(2026, 12, 30, 20, 5, tzinfo=timezone.utc)      # KST 05:05
check(lg.night_due(five, '') == '2026-12-31' and lg.night_due(five, '2026-12-31') == '' and lg.night_due(five + timedelta(hours=1), '') == '', '5시에 하루 한 번')
G, g = guard()
g['busy'] = 'live'
check(not G.night(five) and not g['revive'], '방송 중이면 안 한다')

d = tempfile.mkdtemp()
run = lambda *a, cwd=None: subprocess.run(a, cwd=cwd, check=True, capture_output=True)  # noqa: E731
run('git', 'init', '-q', '-b', 'main', d + '/src')
def commit(body):
    io.open(d + '/src/stream_server.py', 'w').write(body)
    run('git', 'add', '.', cwd=d + '/src')
    run('git', '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-qm', 'x', cwd=d + '/src')
commit('v = 1\n')
run('git', 'clone', '-q', d + '/src', d + '/pc')
lg._DIR = d + '/pc'
src = lambda: io.open(d + '/pc/stream_server.py').read()  # noqa: E731
check(lg.update_code() is False, '새 코드가 없으면 그대로')
commit('v = 2\n')
check(lg.update_code() is True and src() == 'v = 2\n', '새 코드를 받는다')
commit('raise SystemExit(3)\n')
check(lg.update_code() is False and src() == 'v = 2\n', '켜지지 않는 코드면 되돌린다', src())

print('⑤ OBS 프로필 — 우리 권장값을 그대로 통과한다')
root = tempfile.mkdtemp()
for gpu, enc in (('NVIDIA GeForce RTX 3060', 'obs_nvenc_h264_tex'), ('Intel(R) UHD Graphics 730', 'obs_qsv11_v2'), ('AMD Radeon(TM) Graphics', 'h264_texture_amf')):
    c = lg.encoder_candidates([gpu])
    check(c[0] == enc and c[-1] == 'obs_x264', f'{gpu} → {enc}', c)
    lg.write_profiles(root, enc, root + '/rec')
    ini = io.open(root + '/basic/profiles/Playus_1/basic.ini', encoding='utf-8').read()
    e = json.load(io.open(root + '/basic/profiles/Playus_1/streamEncoder.json'))
    adv = stream_health.encoding_advice({'mode': 'Advanced', 'encoder': enc, 'rec_encoder': 'none', 'fps': 30, 'base': [1920, 1080], 'output': [1920, 1080], 'scale': 'bicubic', 'enc': e})
    check(adv == [], '고칠 칸 없음', adv)
check('DynamicBitrate=true' in ini and 'RecRBTime=90' in ini and e['bitrate'] == 4500, '동적 비트레이트 · 하이라이트 90초')
check(sorted(os.listdir(root + '/basic/profiles')) == ['Playus_1', 'Playus_2', 'Playus_3', 'Playus_4'], '네 단계')

print('⑥ 설치 — OBS 파일 · 카메라')
p = root + '/global.ini'
io.open(p, 'w', encoding='utf-8-sig').write('[General]\nFirstRun=false\nLanguage=ko-KR\n\n[Basic]\nProfile=Mine\n')
for _ in range(2):
    ls.prepare_obs_files(root, 'pw', 4455)
body = io.open(p, encoding='utf-8').read()
check(body.count('FirstRun=true') == 1 and 'FirstRun=false' not in body and 'Language=ko-KR' in body and 'Profile=Mine' in body and body.count('[OBSWebSocket]') == 1, '쓰던 설정은 두고 우리 칸만', body)
check(json.load(io.open(root + '/plugin_config/obs-websocket/config.json'))['server_password'] == 'pw', '웹소켓 비밀번호')
tried = []
url, why = ls.find_path('192.168.0.64', 'admin', 'p@ss/1', probe=lambda u: tried.append(u) or ('' if 'realmonitor' in u else 'path'))
check(url.startswith('rtsp://' + 'admin:p%40ss%2F1' + '@192.168.0.64:554/cam/') and len(tried) == 2, '회사마다 다른 주소를 차례로 · 비밀번호 특수문자', url)
tried.clear()
check(ls.find_path('1.1.1.1', 'a', 'b', probe=lambda u: tried.append(u) or 'auth') == ('', 'auth') and len(tried) == 1, '비밀번호가 틀리면 한 번만 두드린다(카메라 잠김)')
cfg = ls.config_for({'pcKey': 'pc:x:y', 'centerId': 'c', 'courtId': 'k', 'centerName': '대전', 'courtName': '코트 1'}, 'https://a', {'obs': {'password': 'keep'}, 'camera': {'url': 'u'}})
check(cfg['obs']['password'] == 'keep' and cfg['camera']['url'] == 'u' and cfg['highlight']['upload_key'] == 'pc:x:y' and cfg['live_guard']['managed'], '다시 설치해도 OBS 비밀번호·카메라는 그대로')

print('⑦ 서버 연결 — 받은 요청을 이 PC 서버에 넣고 답을 보낸다')
got, replies = [], []


class H(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        b = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        if self.path.endswith('/poll'):
            got.append((self.headers['x-stream-pc'], b['report']))
            out = {'requests': [{'rid': '1', 'method': 'POST', 'path': '/start-stream', 'query': '', 'body': {'a': 1}, 'authorization': 'Bearer T'},
                                {'rid': '2', 'method': 'GET', 'path': '/health', 'query': 'x=1'}]} if len(got) == 1 else {'requests': []}
            code = 200
        elif self.path.endswith('/reply'):
            replies.append(b); out, code = {}, 200
        else:
            got.append((self.path, b, self.headers['Authorization'], self.headers['X-Real-IP'])); out, code = {'success': False, 'error': '이미'}, 409
        self._send(out, code)
    def do_GET(self): self._send({'path': self.path}, 200)
    def _send(self, out, code):
        self.send_response(code); self.end_headers(); self.wfile.write(json.dumps(out).encode())
    def log_message(self, *a): pass


srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
base = f'http://127.0.0.1:{srv.server_port}'
link = pc_link.PcLink(base, 'KEY', base, lambda: {'obs': True})
link.once()
time.sleep(0.5)
by = {r['rid']: r for r in replies}
check(got[0] == ('KEY', {'obs': True}), '열쇠와 상태를 보낸다')
check(('/start-stream', {'a': 1}, 'Bearer T', 'relay') in got, '로그인 토큰을 그대로 + 바깥 요청 표시(운영자 확인을 건너뛰지 않게)', got)
check(by['1']['status'] == 409 and by['1']['body']['error'] == '이미' and by['2']['body']['path'] == '/health?x=1', '거절도 그대로 돌려준다', replies)

print('⑧ 정전 뒤 이어 보내기')
from test_stream_server import load_server  # noqa: E402
ss = load_server()
urllib.request.urlopen = real_urlopen


def leftover(age, **kw):
    with ss.state_lock:
        ss._clear_state_locked()
    ss.obs.streaming = False
    ss._live_file_set_current({'mode': 'league', 'broadcast_id': 'bX', 'title': 'M', 'match_id': 'm1', 'match_number': 3, **kw})
    os.utime(ss.LIVE_FILE, (time.time() - age,) * 2)
    ss.youtube.ended.clear()
    ss._recover_leftover()


leftover(300)
check(ss.stream_state['active'] and ss.stream_state['match_id'] == 'm1' and ss.obs.key == 'key-bX' and not ss.youtube.ended, '5분 전에 끊겼으면 같은 유튜브 방송으로 이어 보낸다')
left = datetime.fromisoformat(ss.stream_state['ends_at']) - datetime.now(timezone.utc)
check(timedelta(minutes=80) < left < timedelta(minutes=91), '아무도 안 끄면 90분 뒤 스스로 끝난다', left)
leftover(3600)
check(not ss.stream_state['active'] and ss.youtube.ended == ['bX'], '한 시간 전이면 끝낸다')
leftover(60, mode='free', ends_at=(datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat())
check(not ss.stream_state['active'] and ss.youtube.ended == ['bX'], '끝날 시각이 지난 자유 라이브는 끝낸다')

leftover(5, broadcast_id='bNew')
ss.youtube.ended.clear()
ss._recover_leftover()
check(ss.stream_state['active'] and not ss.youtube.ended, '방금 켠 방송을 남은 방송으로 알고 끝내지 않는다')

print(f'FAIL {len(fails)}건' if fails else '전부 통과')
sys.stdout.flush()
os._exit(1 if fails else 0)
