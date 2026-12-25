"""
방송 화면 문제 푸시(2026-12-25 · 사용자 "PSA에서 리그 라이브 가끔 검은색화면으로 전환돼" → "푸시 알림 만들어줘") — OBS·백엔드 없이 돈다.

    python tests/test_stream_alert.py

  ① alert_step: 화면 문제가 60초 넘게 이어져야 한 번 'down' · 짧은 깨짐(서버가 저절로 고침)은 안 보낸다
  ② 풀리면 한 번 'up' · 재연결 중엔 기다린다 · 알리지 않은 문제는 풀려도 조용하다
  ③ _alert_tick 이 보낼 모양(센터 · 매치 · 카메라 · 서버) · 업로드 키로 /api/stream/alert · 방송이 끝나면 기억을 비운다
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
import stream_health as sh  # noqa: E402

fails = []


def check(cond, msg, detail=''):
    print(('  ok   ' if cond else '  FAIL ') + msg + (('\n        ' + str(detail)) if detail and not cond else ''))
    if not cond:
        fails.append(msg)


print('① 60초 넘게 이어져야 한 번')
m = {'since': None, 'sent': '', 'issue': ''}
check(sh.alert_step(m, 'frame', 0) is None, '처음 본 순간엔 안 보낸다')
check(sh.alert_step(m, 'frame', 40) is None, '40초(카메라 다시 열기 중)엔 안 보낸다')
out = sh.alert_step(m, 'frame', 61)
check(out and out[0] == 'down' and out[1] == 'frame', '61초에 down', out)
check(sh.alert_step(m, 'camera', 90) is None, '이미 알린 뒤엔 문제가 바뀌어도 또 안 보낸다')
m2 = {'since': None, 'sent': '', 'issue': ''}
sh.alert_step(m2, 'frame', 0)
check(sh.alert_step(m2, '', 30) is None, '짧게 깨졌다 돌아오면 아무것도 안 보낸다')
check(m2['since'] is None, '돌아오면 기억을 비운다')
check(sh.alert_step(m2, 'network', 10) is None, '업로드 불안정 같은 건 알리지 않는다')
check(sh.alert_step(m2, 'encoder', 200) is None and m2['since'] is None, 'PC 과부하도 알리지 않는다')

print('② 풀리면 한 번 up · 재연결 중엔 기다린다')
check(sh.alert_step(m, 'reconnecting', 120) is None and m['sent'] == 'frame', '재연결 중엔 풀린 것으로 안 친다')
up = sh.alert_step(m, '', 181)
check(up and up[0] == 'up' and up[1] == 'frame' and up[2] == 3, '풀리면 up · 이어진 분', up)
check(sh.alert_step(m, '', 200) is None, 'up 은 한 번')
m3 = {'since': None, 'sent': '', 'issue': ''}
sh.alert_step(m3, 'output', 0)
check(sh.alert_step(m3, 'output', 59) is None, '59초는 아직')
check(sh.alert_step(m3, 'output', 60)[0] == 'down', '60초 딱이면 down')
check(set(sh.ALERT_ISSUES) == {'output', 'camera', 'frame'}, '알리는 문제 셋')

print('③ 방송 서버 배선')
import test_stream_server as tss  # noqa: E402
ss = tss.load_server()
sent = []
ss._send_alert = lambda p: sent.append(p)


class _T:
    def __init__(self, target=None, args=(), daemon=None):
        self.f, self.a = target, args

    def start(self):
        self.f(*self.a)


ss.threading.Thread = _T
ss._alert_mem.update({'since': None, 'sent': '', 'issue': ''})
with ss.state_lock:
    ss.stream_state.update({'title': 'PSiL 26S3 [Gold+] Match41', 'match_number': 41})
    ss.camera_frame_state['sources'] = [{'name': '코트1 카메라', 'label': '단색 화면(#000000)'}]
ss._health_mem['frame'] = {'bad': ['코트1 카메라'], 'note': '카메라를 다시 열었어요(1번)'}
h = {'issue': 'frame', 'text': '방송 화면이 한 가지 색(초록 등)으로 나가요'}
check(ss._alert_tick(h, 100.0) is None and not sent, '처음엔 안 보낸다')
p = ss._alert_tick(h, 170.0)
check(p and sent and sent[0]['kind'] == 'down', '1분 뒤 down 을 보낸다', sent)
check(p['matchNumber'] == 41 and '코트1 카메라' in p['source'] and '단색' in p['source'], '매치 번호 · 카메라 이름 · 판정', p)
check(p['note'].startswith('카메라를 다시 열었어요'), '서버가 한 일', p)
check(p['centerId'] == (ss.CONTROL_CENTER_ID or '') and str(ss.SERVER_PORT) in p['server'], '센터 · 서버 포트', p)
ss._alert_tick({'issue': ''}, 300.0)
check(len(sent) == 2 and sent[1]['kind'] == 'up', '풀리면 up', sent)
src = open(os.path.join(os.path.dirname(HERE), 'stream_server.py'), encoding='utf-8').read()
check("/api/stream/alert" in src and "'x-upload-key': key" in src.split('def _send_alert')[1].split('def _alert_tick')[0],
      '업로드 키로 /api/stream/alert')
check("_alert_mem.update({'since': None, 'sent': '', 'issue': ''})" in src.split('def _health_tick')[1].split('snap = obs.stream_stats()')[0],
      '방송이 끝나면 기억을 비운다')
check("'stream_alert':" in src, '/health 에 마지막 알림')

print()
if fails:
    print(f'FAIL {len(fails)}')
    sys.exit(1)
print('모두 통과')
