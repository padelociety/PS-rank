"""
stream_server 자유 라이브 규칙 — OBS·YouTube 없이 돈다(둘 다 가짜로 바꿔 끼운다).

    python tests/test_stream_server.py

여기서 못 박는 것:
  · 자유 라이브는 90/120/180분만 받는다(그 외 400). 팀 이름은 없어도 된다.
  · 시작하면 ends_at 이 정확히 그만큼 뒤고, /health 가 mode·ends_at 을 준다(태블릿 복원용).
  · 자유 라이브 중 또 자유 라이브 → 409 (남은 분 안내). 리그 방송 중 자유 라이브 → 409.
  · 자유 라이브 중 **리그 경기가 오면 자유 라이브를 끄고 리그 방송을 연다**(리그 우선).
  · 시간이 지나면 워치독 한 바퀴가 방송을 끈다(태블릿 없이).
  · 자유 라이브 중 🎬 하이라이트 메타 제목이 자유 라이브 제목이다.
  · (2026-10-19) 방송을 바꾸는 요청은 이 PC 직접 요청이거나 운영자 토큰이어야 한다(터널·LAN·다른 출처 → 401/403/503).
  · (2026-11-09) 운영자 토큰은 **이 방송 PC 의 센터**로 본다(백엔드 /api/stream/operator-check) — 다른 센터 관리자는 403 ·
    옛 백엔드(404)면 myProfile 역할(기본에 center_admin 없음).
"""
import io
import json
import os
import shutil
import sys
import tempfile
import types
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


class FakeOBS:
    """실물 obs_controller 와 같은 약속: start_stream 은 **이미 송출 중이면 던진다**(지난 방송 키에 붙지
    않는다) · stop_stream 은 꺼진 걸 확인했으면 True. key 는 지금 송출이 나가는 방송 키다."""
    def __init__(self, cfg):
        self.streaming = False
        self.stops = 0
        self.key = None          # 송출이 실제로 나가는 키(= 그 방송)
        self.pending_key = None  # 넣어 둔 키 — 송출을 다시 시작해야 먹는다(실물 OBS 와 같다)
        self.calls = []          # 부른 순서
        self.stop_fail = False   # True 면 끄기가 안 먹는다(연결 끊김 흉내)
        self.stop_delay = 0.0    # 끄는 데 걸리는 시간(겹침 흉내)

    def connect(self, *a, **k): pass
    def set_stream_settings(self, rtmp, key):
        self.calls.append('set'); self.pending_key = key
    def refresh_cameras(self):
        self.calls.append('refresh'); return {'restarted': [], 'ready': [], 'error': '', 'seconds': 0}
    def start_stream(self):
        self.calls.append('start')
        if self.streaming:
            raise RuntimeError('OBS 가 이미 다른 방송을 내보내는 중이에요')
        self.streaming = True; self.key = self.pending_key
    def stop_stream(self, timeout=10.0, grace=None):
        self.calls.append('stop')
        if self.stop_delay:
            import time as _t; _t.sleep(self.stop_delay)
        if self.stop_fail:
            return False
        self.streaming = False; self.stops += 1; self.key = None
        return True
    def is_streaming(self): return self.streaming
    def use_profile(self, name): self.calls.append(name); return True
    def wait_until_streaming(self, timeout=8.0): return self.streaming
    def start_replay_buffer(self): pass
    def ensure_replay_buffer(self): return True
    def save_replay_buffer(self): return ''
    # 방송 화면 검사(2026-11-01) — 기본은 카메라 없음 · 못 찍음(test_camera_frame.py 가 바꿔 끼운다)
    def camera_sources(self): return []
    def program_scene(self): return ''
    def frame_pixels(self, source, width=32, height=18): return None
    def restart_camera(self, name): return True
    def set_hw_decode(self, name, on): return True


class FakeYT:
    thumbnails = []          # (broadcast_id, 파일경로) — 썸네일이 실제로 올라갔는지
    def __init__(self, cfg):
        self.n = 0
        self.ended = []
        self.retitled = []   # (broadcast_id, 제목, 설명) — 같은 매치를 이어 쓰며 고친 것
        self.titles = {}     # broadcast_id → 만들 때 제목
        self.calls = []      # 부른 순서('create:bid' · 'end:bid')
        self.end_delays = [] # 끝내기마다 하나씩 꺼내 쓰는 지연(유튜브 응답 지연 흉내) — 비면 바로

    def create_broadcast_and_stream(self, title, desc):
        self.n += 1
        bid = f'bcast{self.n}'
        self.calls.append(f'create:{bid}')
        self.titles[bid] = title
        return (bid, 'rtmp://x/live2', f'key-{bid}')

    def ingest_of(self, bid): return 'rtmp://x/live2', f'key-{bid}'

    def update_snippet(self, bid, title, desc):
        self.retitled.append((bid, title, desc))
        return True

    def end_broadcast(self, bid):
        self.calls.append(f'end:{bid}')
        if self.end_delays:
            import time as _t; _t.sleep(self.end_delays.pop(0))
        self.ended.append(bid)
        self.calls.append(f'ended:{bid}')   # **끝난** 순서 — 뒤 스레드로 닫으면 만들기보다 늦게 찍힌다
        return True

    @staticmethod
    def get_watch_url(bid): return f'https://www.youtube.com/watch?v={bid}'

    def set_thumbnail(self, broadcast_id, path):
        FakeYT.thumbnails.append((broadcast_id, path))
        return True

    voided = []              # [무효] 를 붙인 영상 id
    def mark_void(self, vid):
        FakeYT.voided.append(vid)
        return True


def load_server():
    # config.json 이 있어야 import 가 된다 — 임시 폴더에 사본을 만들어 거기서 읽힌다.
    tmp = tempfile.mkdtemp(prefix='ss_')
    shutil.copy(os.path.join(ROOT, 'stream_server.py'), tmp)
    # stream_server 가 직접 import 하는 우리 모듈은 같이 옮겨 놓는다 (OBS·YouTube 는
    # 아래에서 가짜로 바꿔 끼우지만, 썸네일은 실물이 돌아도 되고 돌아야 한다).
    shutil.copy(os.path.join(ROOT, 'thumbnail.py'), tmp)
    shutil.copy(os.path.join(ROOT, 'stream_health.py'), tmp)   # 방송 상태 판정(순수) — 실물이 돈다
    for f in ('live_guard.py', 'pc_link.py'):                  # 끊김 방지 · 서버 연결(2026-12-30)
        shutil.copy(os.path.join(ROOT, f), tmp)
    shutil.copy(os.path.join(ROOT, 'rally_cut.py'), tmp)       # 인스타 스토리 — 마지막 랠리 찾기
    with io.open(os.path.join(tmp, 'config.json'), 'w', encoding='utf-8') as f:
        json.dump({'obs': {}, 'youtube': {}, 'highlight': {}}, f)
    # 시작 시 GitHub 에서 페이지를 받는다 — 네트워크 없이도 되게 로컬 파일을 둔다.
    court = os.path.join(ROOT, 'ps_court', 'ps_court_playus.html')
    if os.path.exists(court):
        shutil.copy(court, os.path.join(tmp, 'ps_court_playus.html'))
    fake_obs = types.ModuleType('obs_controller'); fake_obs.OBSController = FakeOBS
    fake_yt = types.ModuleType('youtube_api'); fake_yt.YouTubeAPI = FakeYT
    sys.modules['obs_controller'] = fake_obs
    sys.modules['youtube_api'] = fake_yt
    # 페이지 다운로드는 건너뛴다(15초 타임아웃을 기다릴 이유가 없다)
    import urllib.request
    urllib.request.urlopen = lambda *a, **k: (_ for _ in ()).throw(OSError('offline'))
    sys.path.insert(0, tmp)
    import stream_server
    return stream_server


def main():
    ss = load_server()
    app = ss.app
    c = app.test_client()
    ok = 0

    def check(cond, msg, detail=''):
        nonlocal ok
        if not cond:
            print('FAIL:', msg, ('\n      ' + detail) if detail else '')
            sys.exit(1)
        ok += 1
        print('  ✓', msg)

    # 1) 시간 검증
    r = c.post('/start-stream', json={'mode': 'free', 'durationMinutes': 45})
    check(r.status_code == 400, '자유 라이브 45분은 거절(60/90/120/180 만)')
    check(not ss.stream_state['active'], '거절된 요청이 자리를 차지하지 않는다')

    # 2) 시작 — 이름 없이도 된다
    before = datetime.now(timezone.utc)
    r = c.post('/start-stream', json={'mode': 'free', 'durationMinutes': 90})
    d = r.get_json()
    check(r.status_code == 200 and d['success'] and d['mode'] == 'free', '자유 라이브 90분 시작')
    ends = datetime.fromisoformat(d['ends_at'])
    check(timedelta(minutes=89) < (ends - before) <= timedelta(minutes=91), 'ends_at 이 90분 뒤')
    check('Padel Society 라이브' in d['title'], '제목이 자유 라이브 제목')

    h = c.get('/health').get_json()
    check(h['streaming'] and h['mode'] == 'free' and h['ends_at'] == d['ends_at'] and h['duration_minutes'] == 90,
          '/health 가 mode·ends_at·duration 을 준다(태블릿 복원)')

    # 3) 겹침
    r = c.post('/start-stream', json={'mode': 'free', 'durationMinutes': 120})
    check(r.status_code == 409 and '자유 라이브가 진행 중' in r.get_json()['error'], '자유 라이브 중 또 자유 라이브 → 409')

    # 4) 🎬 메타 — 자유 라이브 제목
    captured = {}
    ss._save_and_upload_highlight = lambda meta, seconds=0, mode='seconds': captured.update(meta)
    r = c.post('/highlight', json={'seconds': 60})
    import time; time.sleep(0.2)
    check(r.get_json()['success'] and 'Padel Society 라이브' in captured.get('title', ''), '하이라이트 메타 제목 = 자유 라이브 제목')
    check(bool(captured.get('recordedAt')), '하이라이트 메타에 recordedAt')

    # 5) 리그 경기가 오면 자유 라이브를 끄고 리그 방송
    r = c.post('/start-stream', json={'teamA': ['a', 'b'], 'teamB': ['c', 'd'], 'league': 'PS iLeague 26S3', 'category': 'B&S', 'matchNumber': 3})
    d2 = r.get_json()
    check(r.status_code == 200 and d2['mode'] == 'league', '리그 경기 시작이 자유 라이브를 넘겨받는다')
    check(ss.youtube.ended == ['bcast1'], '넘겨받을 때 자유 라이브 유튜브 방송을 닫는다')
    check(ss.stream_state['ends_at'] is None and ss.stream_state['duration_minutes'] == 0, '리그 방송엔 만료 시각이 없다')

    r = c.post('/start-stream', json={'mode': 'free', 'durationMinutes': 90})
    check(r.status_code == 409 and '리그 경기 방송 중' in r.get_json()['error'], '리그 방송 중 자유 라이브 → 409')

    # 6) 종료
    r = c.post('/stop-stream')
    check(r.get_json()['success'] and not ss.stream_state['active'], '/stop-stream')
    check(c.get('/health').get_json()['mode'] == '', '끝나면 mode 가 빈다')
    j = c.post('/stop-stream', json={'void': True, 'matchId': 'mX'}).get_json()
    check(j['success'] and j.get('idle') is True and 'voided' not in j,
          '방송이 없을 때 끄기는 idle 로 답한다(태블릿이 [무효] 를 직접 붙이라고 하지 않게 — 검토 2차)')

    # 7) 워치독 — 시간이 지나면 끈다(태블릿 없이)
    c.post('/start-stream', json={'mode': 'free', 'durationMinutes': 180, 'teamA': ['김빠델', '이소사']})
    check(ss.stream_state['active'] and ss.stream_state['team_a'] == ['김빠델', '이소사'], '이름 있는 자유 라이브 시작')
    check(not ss._auto_stop_once(), '아직 시간 전이면 워치독이 안 끈다')
    late = datetime.now(timezone.utc) + timedelta(minutes=181)
    check(ss._auto_stop_once(now=late), '시간이 지나면 워치독이 끈다')
    check(not ss.stream_state['active'] and ss.obs.stops >= 2, '워치독 종료 뒤 OBS 송출도 꺼진다')

    # 8) 리그 방송은 워치독이 건드리지 않는다
    c.post('/start-stream', json={'teamA': ['a', 'b'], 'teamB': ['c', 'd']})
    check(not ss._auto_stop_once(now=datetime.now(timezone.utc) + timedelta(hours=9)), '리그 방송은 9시간 뒤에도 워치독이 안 끈다(점수 저장이 끝낸다)')
    c.post('/stop-stream')

    # 9) 썸네일 — 선수 사진·등급이 실린 rosterA/rosterB 를 받는다
    #    ⚠️ **이름만 보내는 구버전 태블릿도 그대로 돌아야 한다.** 새 칸을 필수로 만들면
    #       업데이트 전 태블릿이 그날 저녁 방송을 통째로 못 켠다.
    import time
    FakeYT.thumbnails.clear()
    r = c.post('/start-stream', json={
        'teamA': ['김하경', '이준우'], 'teamB': ['박서연', '최나래'],
        'rosterA': [{'name': '김하경', 'photo': '', 'par': 4.2, 'tier': 'gold'},
                    {'name': '이준우', 'photo': '', 'par': 3.4, 'tier': 'silver'}],
        'rosterB': [{'name': '박서연', 'photo': '', 'par': 5.6, 'tier': 'platinum'},
                    {'name': '최나래', 'photo': '', 'par': 2.8, 'tier': 'bronze'}],
        'league': 'PS iLeague 26S3', 'category': 'G&P', 'matchNumber': 7,
    })
    check(r.status_code == 200 and r.get_json()['success'], 'roster 를 함께 보내도 방송이 시작된다')
    bid = r.get_json()['broadcast_id']
    # 썸네일은 별도 스레드다 — **그 방송 것이** 올라올 때까지 기다린다.
    # (앞 경기의 늦은 스레드가 먼저 들어올 수 있어서 '뭐라도 오면 끝'으로 기다리면 놓친다.)
    for _ in range(80):
        if any(t[0] == bid for t in FakeYT.thumbnails):
            break
        time.sleep(0.05)
    try:
        import PIL                            # noqa: F401
        # ⚠️ **그 방송의** 썸네일인지 본다. 앞 경기의 늦은 스레드가 섞여 들어올 수 있어서
        #    개수로 세면 테스트가 이유 없이 빨개진다(실제로 그랬다).
        mine = [t for t in FakeYT.thumbnails if t[0] == bid]
        check(len(mine) == 1, '썸네일이 그 방송에 올라간다', str(FakeYT.thumbnails))
        check(os.path.exists(mine[0][1]), '올린 썸네일 파일이 실제로 있다')
        check(bid in mine[0][1], '썸네일 파일 이름이 방송마다 다르다 (겹쳐 써서 얼굴이 바뀌지 않게)', mine[0][1])
    except ImportError:
        check(FakeYT.thumbnails == [], 'Pillow 가 없으면 썸네일만 조용히 건너뛴다')
    c.post('/stop-stream')

    # 구버전 태블릿 — roster 없이 이름만
    FakeYT.thumbnails.clear()
    r = c.post('/start-stream', json={'teamA': ['가', '나'], 'teamB': ['다', '라'], 'league': 'PS iLeague 26S3'})
    check(r.status_code == 200 and r.get_json()['success'], '이름만 보내는 구버전 태블릿도 그대로 시작된다')
    c.post('/stop-stream')

    # 10) 끝까지 못 친 경기 — 영상은 지우지 않고 [무효] (태블릿 '매치 취소')
    import time
    FakeYT.voided.clear()
    r = c.post('/start-stream', json={'teamA': ['a', 'b'], 'teamB': ['c', 'd'], 'league': 'PS iLeague 26S3'})
    bid = r.get_json()['broadcast_id']
    r = c.post('/stop-stream', json={'void': True})
    d = r.get_json()
    check(d['success'] and d.get('voided') == bid and not ss.stream_state['active'], '/stop-stream {void} — 끄고 voided 를 돌려준다')
    for _ in range(40):
        if bid in FakeYT.voided: break
        time.sleep(0.05)
    check(FakeYT.voided == [bid], '그 방송 영상에 [무효] 가 붙는다', str(FakeYT.voided))
    check(bid in ss.youtube.ended, '영상은 지우지 않고 방송만 끝낸다(end_broadcast)')

    # 평범한 종료엔 붙이지 않는다
    FakeYT.voided.clear()
    c.post('/start-stream', json={'teamA': ['a', 'b'], 'teamB': ['c', 'd']})
    r = c.post('/stop-stream')
    time.sleep(0.2)
    check('voided' not in r.get_json() and FakeYT.voided == [], '보통 종료(점수 저장)엔 [무효] 가 없다')

    # 이미 끝난 방송 — /void-video
    FakeYT.voided.clear()
    r = c.post('/void-video', json={'watchUrl': 'https://www.youtube.com/watch?v=abcDEF_12-x'})
    for _ in range(40):
        if FakeYT.voided: break
        time.sleep(0.05)
    check(r.get_json().get('voided') == 'abcDEF_12-x' and FakeYT.voided == ['abcDEF_12-x'], '/void-video — 주소에서 id 를 읽어 붙인다')
    r = c.post('/void-video', json={'watchUrl': 'https://evil.example/<x>'})
    check(r.status_code == 400, '알아볼 수 없는 주소는 400')
    check(ss._video_id_of('https://youtu.be/abcDEF123') == 'abcDEF123', 'youtu.be 짧은 주소도 읽는다')

    # 송출 중인 그 방송에 /void-video 가 오면 끄면서 붙인다
    FakeYT.voided.clear()
    r = c.post('/start-stream', json={'teamA': ['a', 'b'], 'teamB': ['c', 'd']})
    bid = r.get_json()['broadcast_id']
    c.post('/void-video', json={'videoId': bid})
    check(not ss.stream_state['active'], '송출 중인 영상이면 방송도 끈다')

    # 제목·설명 바꾸기 규칙(순수 함수 — 실물 youtube_api)
    import importlib.util
    spec = importlib.util.spec_from_file_location('yt_real', os.path.join(ROOT, 'youtube_api.py'))
    yt = importlib.util.module_from_spec(spec); spec.loader.exec_module(yt)
    sn = yt.void_snippet({'title': 'PSiL 26S3 [Gold+] Match 1 | A vs B', 'description': '설명', 'categoryId': '17',
                          'tags': ['파델'], 'thumbnails': {}, 'channelId': 'x', 'publishedAt': 'y'})
    check(sn['title'].startswith('[무효] PSiL 26S3'), '제목 앞에 [무효]')
    check(sn['description'].startswith('[무효]') and sn['description'].endswith('설명'), '설명 앞에 [무효] 안내 + 원래 설명')
    check(sn['tags'] == ['파델'] and 'thumbnails' not in sn and 'channelId' not in sn, '태그는 지키고 읽기 전용 칸은 뺀다')
    check(yt.void_snippet({'title': '[무효] 이미'}) is None, '이미 붙었으면 다시 안 붙인다')
    long = yt.void_snippet({'title': 'x' * 100, 'description': '가' * 3000})
    check(len(long['title']) == 100 and len(long['description'].encode('utf-8')) <= 5000, 'YouTube 한도(제목 100자 · 설명 5000바이트)')

    # 11) 다음 경기 — 지난 경기 방송을 끝내고 새로 연다 (2026-10-08 · 26S3 Match39 제목 방송에 Match 41)
    import threading, time
    for _ in range(3):
        c.post('/stop-stream')
    yt = ss.youtube
    L = 'PS iLeague 26S3'
    r = c.post('/start-stream', json={'teamA': ['구하경', '성유나'], 'teamB': ['문서영', '안리나'],
                                      'league': L, 'category': 'Bridge', 'matchNumber': 39, 'matchId': 'm39'})
    d39 = r.get_json()
    check(d39['success'] and not d39['reused'] and ss.stream_state['match_id'] == 'm39', 'Match39 방송 시작 — 매치 id 를 기억한다')
    check(ss.obs.key == f"key-{d39['broadcast_id']}", 'OBS 가 Match39 키로 송출')
    h = c.get('/health').get_json()
    check(h['match_id'] == 'm39' and h['match_number'] == 39, '/health 가 지금 방송의 매치(번호)를 준다')

    r = c.post('/start-stream', json={'teamA': ['임우재', '조준희'], 'teamB': ['이준우', '설정수'],
                                      'league': L, 'category': 'Gold+', 'matchNumber': 41, 'matchId': 'm41'})
    d41 = r.get_json()
    check(r.status_code == 200 and d41['success'] and d41['took_over'] and not d41['reused'],
          '다른 매치가 오면 409 가 아니라 넘겨받는다', str(d41))
    check(d41['broadcast_id'] != d39['broadcast_id'] and 'Match41' in d41['title'], '새 방송 — 제목이 Match41')
    check(d39['broadcast_id'] in yt.ended, '지난 경기(Match39) 방송은 끝낸다')
    check(ss.obs.key == f"key-{d41['broadcast_id']}", '영상이 새 방송 키로 나간다 — 지난 경기 제목 방송에 안 이어진다')
    check(ss.stream_state['match_id'] == 'm41' and ss.stream_state['match_number'] == 41, '상태가 새 매치를 가리킨다')

    # 12) 같은 매치 — 태블릿을 다시 열어 이어서 하기 · 켜기 두 번
    n_before, stops_before = yt.n, ss.obs.stops
    r = c.post('/start-stream', json={'teamA': ['임우재', '조준희'], 'teamB': ['이준우', '설정수'],
                                      'league': L, 'category': 'Gold+', 'matchNumber': 41, 'matchId': 'm41'})
    d = r.get_json()
    check(r.status_code == 200 and d['success'] and d['reused'] and d['broadcast_id'] == d41['broadcast_id'],
          '같은 매치는 그 방송을 그대로 쓴다(예전엔 409 오류 토스트)', str(d))
    check(yt.n == n_before and ss.obs.stops == stops_before, '새 방송도, 끄기도 없다')
    check(yt.retitled == [], '바뀐 게 없으면 제목·썸네일을 건드리지 않는다')

    # 같은 매치인데 팀을 다시 뽑았다 → 제목·설명·썸네일만 고친다
    FakeYT.thumbnails.clear()
    r = c.post('/start-stream', json={'teamA': ['임우재', '이준우'], 'teamB': ['조준희', '설정수'],
                                      'league': L, 'category': 'Gold+', 'matchNumber': 41, 'matchId': 'm41'})
    d = r.get_json()
    check(d['reused'] and yt.n == n_before, '팀을 다시 뽑아도 같은 매치면 새 방송을 안 연다(한 경기가 영상 둘로 안 쪼개진다)')
    for _ in range(60):
        if yt.retitled: break
        time.sleep(0.05)
    check(len(yt.retitled) == 1 and yt.retitled[0][0] == d41['broadcast_id'] and '임우재 / 이준우' in yt.retitled[0][2],
          '그 방송의 설명을 새 팀으로 고친다', str(yt.retitled))
    check(ss.stream_state['team_a'] == ['임우재', '이준우'], '상태의 팀도 새 팀')

    # 옛 태블릿(매치 id 없음) — 리그 + 번호로 가린다
    yt.retitled.clear()
    r = c.post('/start-stream', json={'teamA': ['임우재', '이준우'], 'teamB': ['조준희', '설정수'],
                                      'league': L, 'category': 'Gold+', 'matchNumber': 41})
    check(r.get_json()['reused'], '옛 태블릿 — 같은 번호면 이어 쓴다')
    r = c.post('/start-stream', json={'teamA': ['가', '나'], 'teamB': ['다', '라'],
                                      'league': L, 'category': 'Silver', 'matchNumber': 42})
    d42 = r.get_json()
    check(d42['success'] and d42['took_over'] and d41['broadcast_id'] in yt.ended, '옛 태블릿 — 번호가 다르면 넘겨받는다')

    # 13) 끄기 — 다른 매치의 끝내기 요청은 지금 방송을 안 건드린다
    r = c.post('/stop-stream', json={'matchId': 'whatever'})
    check(not r.get_json().get('skipped') and not ss.stream_state['active'],
          'id 를 모르는 방송(옛 태블릿이 켠 Match42)은 예전처럼 끈다')
    c.post('/start-stream', json={'teamA': ['가', '나'], 'teamB': ['다', '라'], 'league': L,
                                  'category': 'Silver', 'matchNumber': 43, 'matchId': 'm43'})
    r = c.post('/stop-stream', json={'matchId': 'm39', 'void': True})
    d = r.get_json()
    check(d['success'] and d.get('skipped') and 'voided' not in d and ss.stream_state['active'],
          '앞 매치(m39) [매치 취소] 가 지금 경기(m43) 방송을 끄거나 [무효] 를 붙이지 않는다', str(d))
    r = c.post('/stop-stream', json={'matchId': 'm43'})
    check(not r.get_json().get('skipped') and not ss.stream_state['active'], '그 매치의 끝내기는 끈다')
    c.post('/start-stream', json={'mode': 'free', 'durationMinutes': 90})
    r = c.post('/stop-stream', json={'matchId': 'm41'})
    check(r.get_json().get('skipped') and ss.stream_state['active'], '리그 매치 끝내기가 자유 라이브를 끄지 않는다')
    r = c.post('/stop-stream')
    check(not ss.stream_state['active'], 'id 없이 끄면 무엇이든 끈다(자유 라이브 종료 버튼)')

    # 14) 서버는 '방송 없음' 인데 OBS 가 지난 키로 송출 중 — 먼저 끄고 새 키로
    ss.obs.streaming = True; ss.obs.key = 'key-old'; ss.obs.calls.clear()
    r = c.post('/start-stream', json={'teamA': ['a', 'b'], 'teamB': ['c', 'd'], 'league': L,
                                      'matchNumber': 50, 'matchId': 'm50'})
    d = r.get_json()
    check(d['success'] and ss.obs.key == f"key-{d['broadcast_id']}", 'OBS 를 먼저 끄고 새 방송 키로 송출한다', str(ss.obs.calls))
    check(ss.obs.calls.index('stop') < ss.obs.calls.index('set'), '끄기가 새 키 넣기보다 먼저')
    c.post('/stop-stream')

    # 못 끄면 시작하지 않는다 — 빈 방송도 안 남긴다
    ss.obs.streaming = True; ss.obs.key = 'key-old'; ss.obs.stop_fail = True
    n_before = yt.n
    r = c.post('/start-stream', json={'teamA': ['a', 'b'], 'teamB': ['c', 'd'], 'league': L,
                                      'matchNumber': 51, 'matchId': 'm51'})
    d = r.get_json()
    check(r.status_code == 500 and 'OBS' in d['error'] and '방송 중단' in d['error'], '못 끄면 이유를 말하고 멈춘다', str(d))
    check(yt.n == n_before and not ss.stream_state['active'] and ss.stream_state['match_id'] == '',
          '유튜브 방송을 만들지 않고 상태도 비운다(지난 키에 이어 붙지 않는다)')
    ss.obs.stop_fail = False; ss.obs.streaming = False; ss.obs.key = None

    # 15) 끄기와 켜기가 겹친다 — 경기 저장(끄기)이 끝나기 전에 '다른 페어로 다시하기'(켜기)
    r = c.post('/start-stream', json={'teamA': ['a', 'b'], 'teamB': ['c', 'd'], 'league': L,
                                      'matchNumber': 60, 'matchId': 'm60'})
    b60 = r.get_json()['broadcast_id']
    ss.obs.stop_delay = 0.4
    res = {}
    def stopper():
        res['stop'] = app.test_client().post('/stop-stream', json={'matchId': 'm60'}).get_json()
    def starter():
        time.sleep(0.1)
        res['start'] = app.test_client().post('/start-stream', json={
            'teamA': ['a', 'c'], 'teamB': ['b', 'd'], 'league': L, 'matchNumber': 61, 'matchId': 'm61'}).get_json()
    t1 = threading.Thread(target=stopper); t2 = threading.Thread(target=starter)
    t1.start(); t2.start(); t1.join(5); t2.join(5)
    ss.obs.stop_delay = 0.0
    st = res.get('start') or {}
    check(st.get('success') and not st.get('reused'), '끄는 중에 온 켜기는 기다렸다가 새 방송을 연다(예전엔 409 또는 상태 덮어쓰기)', str(res))
    check(ss.stream_state['active'] and ss.stream_state['match_id'] == 'm61' and ss.stream_state['broadcast_id'] == st.get('broadcast_id'),
          '끄기의 정리가 새 방송 상태를 지우지 않는다', str(ss.stream_state))
    check(ss.obs.key == f"key-{st.get('broadcast_id')}" and b60 in yt.ended, '영상은 새 방송으로 · 지난 방송은 끝')
    c.post('/stop-stream')
    check(c.get('/health').get_json()['match_id'] == '', '끄면 매치 id 도 빈다')

    # 15-2) 같은 겹침인데 **유튜브 끝내기가 느린** 경우 — OBS 는 바로 멈춘다(실제로 흔한 쪽).
    #   켜기가 잠금 없이 들어오면 OBS 가 이미 조용하니 '상태만 남은 방송' 으로 보고 새 방송을 열고, 그 뒤 끄기의
    #   마지막 정리가 새 상태를 지운다 — 서버는 '방송 없음', OBS 는 새 키로 송출(신고의 모양). 위 15) 는 OBS 끄기가
    #   느린 경우라 켜기가 넘겨받기 길로 빠져 잠금이 없어도 통과했다(검토 2026-10-08) — 이건 잠금이 없으면 실패한다.
    r = c.post('/start-stream', json={'teamA': ['a', 'b'], 'teamB': ['c', 'd'], 'league': L,
                                      'matchNumber': 70, 'matchId': 'm70'})
    b70 = r.get_json()['broadcast_id']
    # ⚠️ 끄기 쪽 끝내기 **하나만** 느리게 — 켜기 쪽 정리(상태만 남은 방송 닫기)까지 느리면 우연히 순서가 맞아
    #    잠금 없이도 통과한다(실제로 그랬다).
    yt.end_delays = [0.4]
    res = {}
    def stopper2():
        res['stop'] = app.test_client().post('/stop-stream', json={'matchId': 'm70'}).get_json()
    def starter2():
        time.sleep(0.1)
        res['start'] = app.test_client().post('/start-stream', json={
            'teamA': ['a', 'c'], 'teamB': ['b', 'd'], 'league': L, 'matchNumber': 71, 'matchId': 'm71'}).get_json()
    t1 = threading.Thread(target=stopper2); t2 = threading.Thread(target=starter2)
    t1.start(); t2.start(); t1.join(5); t2.join(5)
    yt.end_delays = []
    st = res.get('start') or {}
    check(st.get('success') and ss.stream_state['active'] and ss.stream_state['match_id'] == 'm71'
          and ss.stream_state['broadcast_id'] == st.get('broadcast_id'),
          '유튜브 끝내기가 느려도 끄기의 정리가 새 방송 상태를 지우지 않는다(잠금)', str(res) + ' ' + str(ss.stream_state))
    check(ss.obs.streaming and ss.obs.key == f"key-{st.get('broadcast_id')}" and b70 in yt.ended, '영상은 새 방송으로')
    c.post('/stop-stream')

    # 15-3) 상태만 남은 방송(OBS 는 이미 안 보냄)은 새 방송을 만들기 **전에** 같은 줄에서 닫는다 —
    #   뒤 스레드로 닫으면 같은 유튜브 연결을 동시에 써서 만들기가 실패했다(검토 2026-10-08).
    r = c.post('/start-stream', json={'teamA': ['a', 'b'], 'teamB': ['c', 'd'], 'league': L,
                                      'matchNumber': 80, 'matchId': 'm80'})
    b80 = r.get_json()['broadcast_id']
    ss.obs.streaming = False; ss.obs.key = None     # OBS 가 스스로 멈췄다(서버는 아직 방송 중이라 믿음)
    yt.calls.clear()
    yt.end_delays = [0.3]   # 닫기가 느려도 만들기는 그 **뒤**여야 한다(뒤 스레드로 닫으면 만들기가 먼저 찍힌다)
    r = c.post('/start-stream', json={'teamA': ['e', 'f'], 'teamB': ['g', 'h'], 'league': L,
                                      'matchNumber': 81, 'matchId': 'm81'})
    d81 = r.get_json()
    yt.end_delays = []
    seq = [x for x in yt.calls if x.startswith('ended:') or x.startswith('create:')]
    check(d81['success'] and seq[:2] == [f'ended:{b80}', f"create:{d81['broadcast_id']}"],
          '남은 방송을 다 닫은 뒤에 새 방송 만들기(동시에 쓰지 않는다)', str(yt.calls))
    c.post('/stop-stream')

    # 16) 같은 매치 판정(순수 함수)
    sm = ss._same_match
    cur = {'match_id': 'x', 'league': L, 'match_number': 3, 'team_a': ['a', 'b'], 'team_b': ['c', 'd']}
    check(sm(cur, 'x', L, 9, [], []) and not sm(cur, 'y', L, 3, ['a', 'b'], ['c', 'd']), 'id 가 둘 다 있으면 id 만 본다')
    cur_old = dict(cur, match_id='')
    check(sm(cur_old, 'y', L, 3, [], []) and not sm(cur_old, 'y', L, 4, [], []), '한쪽 id 가 없으면 리그 + 번호')
    check(not sm(cur_old, '', 'PS iLeague 26S2', 3, [], []), '리그가 다르면 다른 매치')
    cur_nono = dict(cur_old, match_number=0)
    check(sm(cur_nono, '', L, 0, ['d', 'c'], ['b', 'a']) and not sm(cur_nono, '', L, 0, ['a', 'b'], ['c', 'e']),
          '번호도 없으면 네 사람으로(팀을 다시 뽑아도 같은 매치)')

    # 17) 제목 바꾸기 규칙(순수 함수 — 실물 youtube_api)
    sn = yt_mod_retitle = None
    import importlib.util as _iu
    spec2 = _iu.spec_from_file_location('yt_real2', os.path.join(ROOT, 'youtube_api.py'))
    yt2 = _iu.module_from_spec(spec2); spec2.loader.exec_module(yt2)
    sn = yt2.retitle_snippet({'title': 'PSiL 26S3 [Gold+] Match41', 'description': 'A', 'categoryId': '17', 'tags': ['파델']},
                             'PSiL 26S3 [Gold+] Match41', 'B')
    check(sn['description'] == 'B' and sn['tags'] == ['파델'] and sn['categoryId'] == '17', '설명만 바뀌어도 태그·분류를 지킨다')
    check(yt2.retitle_snippet({'title': 'T', 'description': 'D'}, 'T', 'D') is None, '같으면 안 고친다(API 호출 없음)')
    check(yt2.retitle_snippet({'title': '[무효] T', 'description': 'D'}, 'T2', 'D')['title'] == '[무효] T2', '[무효] 표시는 지킨다')

    # 17-2) 유튜브 클라이언트는 스레드에 안전하지 않다 — 방송 만들기 · 끝내기 · 제목 고치기 · 썸네일 · [무효] 가
    #   동시에 불려도 실제 API 호출은 한 줄로 선다(실물 YouTubeAPI · 가짜 클라이언트로 동시 실행 수를 잰다).
    import threading as _th, time as _tm
    api = yt2.YouTubeAPI({})
    live = [0]; peak = [0]
    owned = []
    class _Req:
        def __init__(s, ret): s.ret = ret
        def execute(s):
            owned.append(api._lock._is_owned())   # 시점이 아니라 '잠금을 쥐고 부르나' 를 본다(메서드 하나만 빠져도 잡힌다)
            live[0] += 1; peak[0] = max(peak[0], live[0]); _tm.sleep(0.03); live[0] -= 1; return s.ret
    class _Col:
        def insert(s, **k): return _Req({'id': 'b1', 'cdn': {'ingestionInfo': {'ingestionAddress': 'rtmp://x', 'streamName': 'k'}}})
        def bind(s, **k): return _Req({})
        def transition(s, **k): return _Req({})
        def list(s, **k): return _Req({'items': [{'snippet': {'title': 'T', 'description': 'D', 'categoryId': '17'}}]})
        def update(s, **k): return _Req({})
        def set(s, **k): return _Req({})
    class _YT:
        def liveBroadcasts(s): return _Col()
        def liveStreams(s): return _Col()
        def videos(s): return _Col()
        def thumbnails(s): return _Col()
    api.youtube = _YT()
    thumb = os.path.join(tempfile.mkdtemp(), 't.jpg'); open(thumb, 'wb').write(b'x')
    jobs = [lambda: api.create_broadcast_and_stream('t', 'd'), lambda: api.end_broadcast('b0'),
            lambda: api.update_snippet('b1', 'T2', 'D2'), lambda: api.set_thumbnail('b1', thumb),
            lambda: api.mark_void('b1')]
    ths = [_th.Thread(target=j) for j in jobs]
    [x.start() for x in ths]; [x.join(5) for x in ths]
    check(peak[0] == 1, '유튜브 API 호출은 동시에 하나만(잠금)', f'peak={peak[0]}')
    check(len(owned) >= 8 and all(owned), '모든 API 호출이 잠금을 쥐고 나간다(만들기·끝내기·제목·썸네일·[무효])', str(owned))

    # 18) 썸네일 임시 파일은 부를 때마다 다른 이름 — 같은 방송 썸네일을 두 스레드가 만들어도 덮어쓰지 않는다
    import tempfile as _tf
    made = []
    real_build = ss.thumbnail.build
    ss.thumbnail.build = lambda *a, **k: made.append(k.get('out_path')) or None
    try:
        ss.push_thumbnail('bcastX', [{'name': 'a'}], [{'name': 'b'}], league=L)
        ss.push_thumbnail('bcastX', [{'name': 'a'}], [{'name': 'b'}], league=L)
    finally:
        ss.thumbnail.build = real_build
    check(len(made) == 2 and made[0] != made[1] and all('bcastX' in m for m in made), '썸네일 파일 이름이 부를 때마다 다르다', str(made))

    # 19) 운영자 확인 (2026-10-19) — obs.padelsociety.co.kr 터널은 127.0.0.1 로 들어오지만 X-Real-IP 를 단다.
    #   예전엔 인증이 없어 인터넷의 누구나 방송을 켜고 끌 수 있었다. 백엔드 확인(_fetch_operator_verdict)은 가짜로.
    #   (2026-11-09) 역할이 아니라 **센터**로 본다 — 백엔드 /api/stream/operator-check 가 ok 를 준 토큰만. 옛 백엔드(404 → 'old')면 myProfile 역할.
    for _ in range(3):
        c.post('/stop-stream')
    calls = []
    other_msg = '이 계정은 다른 센터 계정이라 이 방송 PC 를 조작할 수 없어요 — 이 센터 운영자 계정으로 ⚙ 설정에서 다시 로그인해 주세요.'
    verdict = {'tok-op': ('ok', 'operator'), 'tok-admin': ('ok', 'center_admin'),
               'tok-other': ('forbidden', other_msg), 'tok-user': ('forbidden', ''), 'tok-bad': ('invalid', '')}
    down = {'on': False}
    def fake_verify(token):
        calls.append(token)
        if down['on']:
            return ('down', 'timeout')
        if token.startswith('old-'):
            return ('old', '')
        return verdict.get(token, ('invalid', ''))
    profile_calls = []
    old_roles = {'old-op': 'league_operator', 'old-sa': 'super_admin', 'old-admin': 'center_admin', 'old-user': 'user'}
    def fake_profile(token):
        profile_calls.append(token)
        return ('ok', old_roles.get(token, 'user'))
    real_verify = ss._fetch_operator_verdict
    real_profile = ss._fetch_profile_role
    ss._fetch_operator_verdict = fake_verify
    ss._fetch_profile_role = fake_profile
    ss._auth_cache.clear()
    TUN = {'X-Real-IP': '203.0.113.9', 'X-Forwarded-For': '203.0.113.9'}
    def bearer(t, extra=None):
        h = dict(TUN); h['Authorization'] = f'Bearer {t}'
        h.update(extra or {})
        return h
    try:
        r = c.post('/stop-stream')
        check(r.status_code == 200 and r.get_json()['success'], '이 PC 에서 직접(127.0.0.1 · 프록시 머리 없음) — 토큰 없이 통과')
        check(calls == [], '직접 요청은 백엔드에 묻지도 않는다')

        n_yt = yt.n
        r = c.post('/start-stream', json={'mode': 'free', 'durationMinutes': 90}, headers=TUN)
        j = r.get_json()
        check(r.status_code == 401 and j['auth'] == 'required' and j['success'] is False
              and '운영자 로그인이 필요해요' in j['error'], '터널(X-Real-IP)로 온 토큰 없는 켜기 → 401', str(j))
        check(not ss.stream_state['active'] and yt.n == n_yt, '거절된 켜기는 방송을 만들지 않는다')
        for path in ('/stop-stream', '/void-video', '/highlight'):
            check(c.post(path, json={}, headers=TUN).status_code == 401, f'터널 {path} 토큰 없음 → 401')
        # /reload-html 은 잠그지 않는다(배포 절차가 폰 브라우저로 연다 · GitHub 의 파일만 다시 받는다) — 대신 20초에 한 번
        _real_load, loads = ss._load_court_html, []
        ss._load_court_html = lambda: loads.append(1)
        ss._last_reload[0] = 0.0
        try:
            r1 = c.get('/reload-html', headers=TUN)
            r2 = c.get('/reload-html', headers=TUN)
            check(r1.status_code == 200 and not r1.get_json().get('throttled'), '터널 /reload-html — 토큰 없이도 페이지 다시 받기')
            check(r2.status_code == 200 and r2.get_json().get('throttled') is True and loads == [1],
                  '20초 안에 또 부르면 받지 않는다(GitHub 를 두드리지 못하게)', str(loads))
        finally:
            ss._load_court_html = _real_load
        h = c.get('/health', headers=TUN)
        check(h.status_code == 200 and h.get_json()['ok'], '/health 는 읽기 전용 — 토큰 없이 그대로(태블릿 서버 감지)')
        check(c.get('/status', headers=TUN).status_code == 200, '/status 도 읽기 전용')

        r = c.post('/start-stream', json={'mode': 'free', 'durationMinutes': 90}, headers=bearer('tok-op'))
        check(r.status_code == 200 and r.get_json()['success'], '리그 운영자 토큰 → 켜기 통과', str(r.get_json()))
        r = c.post('/stop-stream', headers=bearer('tok-op'))
        check(r.status_code == 200 and not ss.stream_state['active'], '같은 토큰으로 끄기')
        check(calls.count('tok-op') == 1, '통과한 토큰은 10분 동안 다시 안 묻는다(캐시)', str(calls))
        check('tok-op' not in ''.join(ss._auth_cache.keys()), '캐시 키는 토큰 원문이 아니라 해시')
        check(c.post('/stop-stream', headers=bearer('tok-admin')).status_code == 200, '이 센터(본점) 관리자도 통과')
        r = c.post('/stop-stream', headers=bearer('tok-other'))
        j = r.get_json()
        check(r.status_code == 403 and j['auth'] == 'forbidden' and j['error'] == other_msg,
              '다른 센터 관리자·태블릿 → 403 + 백엔드 문장 그대로(예전엔 역할만 봐서 통과 — S4-04)', str(j))
        check(profile_calls == [], '새 백엔드면 myProfile 역할을 묻지 않는다', str(profile_calls))

        r = c.post('/stop-stream', headers=bearer('tok-user'))
        j = r.get_json()
        check(r.status_code == 403 and j['auth'] == 'forbidden' and '운영자 권한이 없어요' in j['error'],
              '일반 회원 토큰 → 403(운영자 권한 없음)', str(j))
        r = c.post('/stop-stream', headers=bearer('tok-bad'))
        check(r.status_code == 401 and r.get_json()['auth'] == 'required', '틀린·만료 토큰 → 401')
        n = len(calls)
        c.post('/stop-stream', headers=bearer('tok-bad'))
        check(len(calls) == n, '거절도 잠깐(30초) 기억한다 — 같은 토큰으로 백엔드를 두드리지 않는다')
        check(c.post('/stop-stream', headers=bearer('x' * 5000)).status_code == 401, '터무니없이 긴 토큰은 묻지도 않고 401')

        # 출처 — 이 PC 에서 왔어도 다른 사이트 페이지면 토큰이 있어야 한다(브라우저가 대신 보낸 요청)
        r = c.post('/stop-stream', headers={'Origin': 'https://evil.example'})
        check(r.status_code == 401, '127.0.0.1 이어도 다른 출처(Origin) → 토큰 필요')
        r = c.post('/stop-stream', headers={'Origin': 'https://padelociety.github.io'})
        check(r.status_code == 200, '127.0.0.1 + 허용 출처(github.io 태블릿) → 토큰 없이 통과')
        r = c.post('/stop-stream', headers={'Origin': 'http://localhost:5000'})
        check(r.status_code == 200, '127.0.0.1 + 이 서버 자기 출처 → 통과')
        r = c.post('/stop-stream', headers={'Sec-Fetch-Site': 'cross-site'})
        check(r.status_code == 401, '출처(Origin) 없는 요청이라도 다른 사이트가 보낸 것(Sec-Fetch-Site) → 토큰 필요')
        r = c.post('/stop-stream', environ_base={'REMOTE_ADDR': '192.168.0.31'})
        check(r.status_code == 401, 'LAN 태블릿(다른 IP)도 토큰 필요')
        r = c.post('/stop-stream', environ_base={'REMOTE_ADDR': '192.168.0.31'},
                   headers={'Authorization': 'Bearer tok-op'})
        check(r.status_code == 200, 'LAN 태블릿 + 운영자 토큰 → 통과')

        # 백엔드가 안 닿을 때 — 12시간 안에 통과했던 토큰은 들이고, 처음 보는 토큰은 503
        down['on'] = True
        for v in ss._auth_cache.values():
            v['until'] = 0          # 10분이 지났다고 치고 다시 묻게 한다
        r = c.post('/stop-stream', headers=bearer('tok-op'))
        check(r.status_code == 200, '백엔드가 안 닿아도 최근(12시간 안) 통과한 토큰은 들인다(경기장 인터넷 끊김)', str(r.get_json()))
        n = len(calls)
        c.post('/stop-stream', headers=bearer('tok-op'))
        check(len(calls) == n, '그렇게 들인 뒤 1분은 다시 안 묻는다(요청마다 5초씩 멈추지 않게)')
        r = c.post('/stop-stream', headers=bearer('tok-new'))
        j = r.get_json()
        check(r.status_code == 503 and j['auth'] == 'unavailable' and j['success'] is False,
              '백엔드가 안 닿는데 처음 보는 토큰 → 503(닫힌 채로)', str(j))
        for v in ss._auth_cache.values():
            v['until'] = 0
        r = c.post('/stop-stream', headers=bearer('tok-user'))
        check(r.status_code == 503, '역할이 없던 토큰은 백엔드가 끊겨도 들이지 않는다')
        k_op = [k for k, v in ss._auth_cache.items() if v.get('last_ok')]
        for k in k_op:
            ss._auth_cache[k]['last_ok'] = __import__('time').time() - 13 * 3600
            ss._auth_cache[k]['until'] = 0
        check(c.post('/stop-stream', headers=bearer('tok-op')).status_code == 503, '12시간이 지난 확인은 쓰지 않는다')
        down['on'] = False
        verdict['tok-op'] = ('invalid', '')      # 토큰 회수(로그아웃·비밀번호 변경)
        for v in ss._auth_cache.values():
            v['until'] = 0
        check(c.post('/stop-stream', headers=bearer('tok-op')).status_code == 401, '회수된 토큰은 401')
        down['on'] = True
        for v in ss._auth_cache.values():
            v['until'] = 0
        check(c.post('/stop-stream', headers=bearer('tok-op')).status_code == 503,
              '회수된 뒤엔 백엔드가 끊겨도 옛 통과 기록으로 들이지 않는다')
        down['on'] = False

        # 옛 백엔드(확인 주소 없음 404 → 'old') — myProfile 역할로 떨어진다 · 기본 역할에 center_admin 이 없다(센터를 못 가린다)
        check(ss.CONTROL_ROLES == frozenset(['league_operator', 'super_admin']), '옛 길 기본 역할 = league_operator · super_admin', str(ss.CONTROL_ROLES))
        ss._old_backend_warned[0] = False
        check(c.post('/stop-stream', headers=bearer('old-op')).status_code == 200, '옛 백엔드 — 태블릿 계정 역할이면 통과')
        check(ss._old_backend_warned[0] is True, '옛 백엔드면 로그에 한 번 알린다')
        check(c.post('/stop-stream', headers=bearer('old-sa')).status_code == 200, '옛 백엔드 — 슈퍼어드민 통과')
        r = c.post('/stop-stream', headers=bearer('old-admin'))
        check(r.status_code == 403 and r.get_json()['error'] == ss.AUTH_FORBIDDEN_MSG,
              '옛 백엔드 — center_admin 은 기본 역할에서 빠져 403', str(r.get_json()))
        check(c.post('/stop-stream', headers=bearer('old-user')).status_code == 403, '옛 백엔드 — 일반 회원 403')
        check(profile_calls == ['old-op', 'old-sa', 'old-admin', 'old-user'], '옛 길에서만 myProfile 을 묻는다', str(profile_calls))

        # CORS — 허용 출처만, 미리 묻기(preflight)에 Authorization 이 들어간다
        r = c.open('/start-stream', method='OPTIONS', headers={
            'Origin': 'https://padelociety.github.io', 'Access-Control-Request-Method': 'POST',
            'Access-Control-Request-Headers': 'content-type,authorization'})
        allow_h = (r.headers.get('Access-Control-Allow-Headers') or '').lower()
        check(r.headers.get('Access-Control-Allow-Origin') == 'https://padelociety.github.io' and 'authorization' in allow_h,
              'preflight: github.io 허용 + Authorization 머리 허용', str(dict(r.headers)))
        r = c.open('/start-stream', method='OPTIONS', headers={
            'Origin': 'https://evil.example', 'Access-Control-Request-Method': 'POST'})
        check(not r.headers.get('Access-Control-Allow-Origin'), '다른 출처엔 CORS 를 열지 않는다(예전 *)')
        check('https://obs.padelsociety.co.kr' in ss.CORS_ORIGINS and 'http://localhost:5000' in ss.CORS_ORIGINS,
              '기본 허용 출처에 obs 터널·이 서버 자기 주소')
        # 2026-12-11 — 포트는 config.json server.port(한 PC 에 코트마다 서버 하나 · 2호점 5000·5001)
        check(ss.SERVER_PORT == 5000, '포트를 안 적으면 5000')
        check(ss.server_port_of({'server': {'port': 5001}}) == 5001, 'server.port 5001')
        check(ss.server_port_of({'server': {'port': '80'}}) == 5000 and ss.server_port_of({'server': {'port': 'x'}}) == 5000,
              '이상한 포트(1024 아래·글자)는 5000')

        # 끄는 스위치 — 점검용
        ss.CONTROL_AUTH_ENABLED = False
        check(c.post('/stop-stream', headers=TUN).status_code == 200, 'control_auth.enabled=false 면 확인하지 않는다')
        ss.CONTROL_AUTH_ENABLED = True
    finally:
        ss._fetch_operator_verdict = real_verify
        ss._fetch_profile_role = real_profile
        ss.CONTROL_AUTH_ENABLED = True
        ss._auth_cache.clear()

    # 20) 진짜 확인 함수 — 백엔드 응답 모양 읽기(urlopen 을 가짜로)
    import urllib.request as _ur, urllib.error as _ue
    real_open = _ur.urlopen
    seen_req = {}
    class _Resp:
        def __init__(s, body): s.body = body
        def read(s, n=-1): return s.body
        def __enter__(s): return s
        def __exit__(s, *a): return False
    def opener(body=None, code=None):
        def f(req, timeout=None):
            seen_req['url'] = req.full_url; seen_req['auth'] = req.get_header('Authorization'); seen_req['timeout'] = timeout
            if code:
                raise _ue.HTTPError(req.full_url, code, 'x', {}, None)
            return _Resp(body)
        return f
    try:
        _ur.urlopen = opener(json.dumps({'isSuccess': True, 'data': {'role': 'league_operator'}}).encode())
        check(ss._fetch_profile_role('T1') == ('ok', 'league_operator'), 'myProfile 의 data.role 을 읽는다')
        check(seen_req['url'].endswith('/api/user/myProfile') and seen_req['auth'] == 'Bearer T1' and seen_req['timeout'] == 5,
              'GET {api_base}/api/user/myProfile · Bearer · 5초', str(seen_req))
        _ur.urlopen = opener(json.dumps({'isSuccess': True, 'data': {}}).encode())
        check(ss._fetch_profile_role('T1') == ('ok', 'user'), '역할이 없으면 user')
        for code in (401, 403, 433):
            _ur.urlopen = opener(code=code)
            check(ss._fetch_profile_role('T1')[0] == 'invalid', f'HTTP {code} → invalid(토큰이 틀렸다)')
        _ur.urlopen = opener(code=502)
        check(ss._fetch_profile_role('T1')[0] == 'down', 'HTTP 502 → down(못 물어봤다)')
        _ur.urlopen = lambda *a, **k: (_ for _ in ()).throw(OSError('offline'))
        check(ss._fetch_profile_role('T1')[0] == 'down', '네트워크 오류 → down')

        # 센터 대조 주소(2026-11-09) — GET {api_base}/api/stream/operator-check[?centerId=…]
        ok_body = json.dumps({'isSuccess': True, 'data': {'ok': True, 'reason': 'operator', 'message': 'x'}}).encode()
        _ur.urlopen = opener(ok_body)
        check(ss._fetch_operator_verdict('T1') == ('ok', 'operator'), 'data.ok=true → ok(통과 이유)')
        check(seen_req['url'].endswith('/api/stream/operator-check') and seen_req['auth'] == 'Bearer T1' and seen_req['timeout'] == 5,
              'center_id 를 비우면 센터 없이 묻는다(= 본점) · Bearer · 5초', str(seen_req))
        real_center = ss.CONTROL_CENTER_ID
        ss.CONTROL_CENTER_ID = '64e000000000000000000002'
        try:
            ss._fetch_operator_verdict('T1')
            check(seen_req['url'].endswith('/api/stream/operator-check?centerId=64e000000000000000000002'),
                  'center_id 를 적으면 그 센터로 묻는다', seen_req['url'])
        finally:
            ss.CONTROL_CENTER_ID = real_center
        _ur.urlopen = opener(json.dumps({'isSuccess': True, 'data': {'ok': False, 'reason': 'other_center',
                                                                     'message': '다른 센터 계정이에요'}}).encode())
        check(ss._fetch_operator_verdict('T1') == ('forbidden', '다른 센터 계정이에요'), 'data.ok=false → forbidden + 서버 문장')
        _ur.urlopen = opener(json.dumps({'isSuccess': True, 'data': {}}).encode())
        check(ss._fetch_operator_verdict('T1') == ('forbidden', ''), 'ok 가 없으면 거절(닫힌 채로)')
        _ur.urlopen = opener(json.dumps({'isSuccess': False}).encode())
        check(ss._fetch_operator_verdict('T1')[0] == 'invalid', 'isSuccess=false → invalid')
        _ur.urlopen = opener(code=404)
        check(ss._fetch_operator_verdict('T1') == ('old', ''), 'HTTP 404 → old(옛 백엔드 — myProfile 역할로 떨어진다)')
        for code in (401, 403, 433):
            _ur.urlopen = opener(code=code)
            check(ss._fetch_operator_verdict('T1')[0] == 'invalid', f'확인 주소 HTTP {code} → invalid')
        _ur.urlopen = opener(code=422)
        check(ss._fetch_operator_verdict('T1') == ('forbidden', ss.AUTH_CENTER_CFG_MSG), 'HTTP 422 → center_id 설정 오타 안내')
        _ur.urlopen = opener(code=502)
        check(ss._fetch_operator_verdict('T1')[0] == 'down', '확인 주소 HTTP 502 → down')
        _ur.urlopen = lambda *a, **k: (_ for _ in ()).throw(OSError('offline'))
        check(ss._fetch_operator_verdict('T1')[0] == 'down', '확인 주소 네트워크 오류 → down')
    finally:
        _ur.urlopen = real_open

    # 자유 라이브 제목(c22 · 2026-11-17) — 적은 그대로 유튜브 제목 · 비면 예전 제목 · 60분
    t, d = ss.build_free_title_and_desc([], [], 60, '  2026.11.17 (화)\n김민준 코치 <개인 레슨> ')
    check(t == '2026.11.17 (화) 김민준 코치 개인 레슨', f'자유 라이브 제목 그대로(줄바꿈·<> 정리) — {t!r}')
    check(t in d and '⏱ 60분' in d, '설명에 제목·시간')
    t2, _ = ss.build_free_title_and_desc([], [], 90, '   ')
    check(t2.startswith('Padel Society 라이브 '), '빈 제목이면 예전 제목')
    check(len(ss.clean_free_title('가' * 150)) == 100, '제목 100자')
    check(60 in ss.FREE_LIVE_MINUTES, '60분 방송')

    # 마지막 라이브 시작 실패(2026-12-16 · PSA 매치 336) — /health 에 남는다 · 반쯤 연 방송 없음
    if ss.stream_state['active']:
        c.post('/stop-stream', json={})
    h0 = c.get('/health').get_json()
    check('last_start_error' in h0, '/health 에 last_start_error 칸')
    real_create = ss.youtube.create_broadcast_and_stream
    def boom(title, desc):
        raise RuntimeError('The user is not enabled for live streaming.')
    ss.youtube.create_broadcast_and_stream = boom
    try:
        r = c.post('/start-stream', json={'teamA': ['a', 'b'], 'teamB': ['c', 'd'],
                                          'league': 'PS iLeague 26S3', 'matchNumber': 336, 'matchId': 'm336'})
        check(r.status_code == 500, '유튜브 실패 → 500', r.status_code)
        h = c.get('/health').get_json()
        e = h['last_start_error']
        check(e['at'] and 'not enabled for live' in e['error'], '실패 이유·시각이 /health 에', e)
        check(e['match_number'] == 336 and e['match_id'] == 'm336' and e['mode'] == 'league', '어느 매치였나', e)
        check(h['streaming'] is False, '실패하면 방송 중 아님')
    finally:
        ss.youtube.create_broadcast_and_stream = real_create
    r = c.post('/start-stream', json={'teamA': ['a', 'b'], 'teamB': ['c', 'd'], 'league': 'PS iLeague 26S3', 'matchNumber': 337})
    check(r.status_code == 200, '다시 하면 켜진다', r.status_code)
    check(c.get('/health').get_json()['last_start_error']['match_number'] == 336, '성공해도 마지막 실패 기록은 남는다(at 으로 가른다)')
    c.post('/stop-stream', json={})

    print(f'\nALL OK — {ok} checks')


if __name__ == '__main__':
    main()
