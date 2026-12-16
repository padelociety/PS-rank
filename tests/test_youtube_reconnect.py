"""
유튜브 연결이 끊겨 있으면 새로 붙어 한 번 더 보낸다(2026-12-16 · PSA 매치 336 — 'EOF occurred in violation of protocol').

    python tests/test_youtube_reconnect.py

  · 방송 만들기 첫 요청이 SSL EOF 로 실패하면 클라이언트를 새로 만들어 다시 보내 성공한다.
  · 유튜브가 답한 오류(HttpError)는 다시 보내지 않는다.
  · 두 번째도 끊기면 오류를 그대로 올린다(무한 반복 없음).
"""
import os
import ssl
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import youtube_api  # noqa: E402

ok = 0


def check(cond, msg):
    global ok
    if not cond:
        print('FAIL:', msg); sys.exit(1)
    ok += 1; print('ok  ', msg)


class Req:
    def __init__(self, fn): self.fn = fn
    def execute(self): return self.fn()


class FakeYT:
    """build() 가 돌려주는 클라이언트 흉내 — fails 번째 요청까지 던진다."""
    def __init__(self, plan, log):
        self.plan, self.log = plan, log

    def _req(self, name, result):
        def run():
            self.log.append(name)
            err = self.plan.pop(0) if self.plan else None
            if err:
                raise err
            return result
        return Req(run)

    def liveBroadcasts(self):
        yt = self
        class B:
            def insert(self, **k): return yt._req('b.insert', {'id': 'B1'})
            def bind(self, **k): return yt._req('bind', {})
        return B()

    def liveStreams(self):
        yt = self
        class S:
            def insert(self, **k): return yt._req('s.insert', {'id': 'S1', 'cdn': {'ingestionInfo': {
                'ingestionAddress': 'rtmp://a/live2', 'streamName': 'KEY'}}})
        return S()


def make_api(plans):
    api = youtube_api.YouTubeAPI({'youtube': {}})
    log, builds = [], []
    def ensure(interactive=True):
        if api.youtube is None:
            builds.append(1)
            api.youtube = FakeYT(plans.pop(0) if plans else [], log)
    api._ensure_auth = ensure
    return api, log, builds


eof = ssl.SSLEOFError(8, 'EOF occurred in violation of protocol (_ssl.c:2427)')

# ① 끊긴 연결 → 새 클라이언트로 한 번 더 → 성공
api, log, builds = make_api([[eof], []])
r = api.create_broadcast_and_stream('t', 'd')
check(r == ('B1', 'rtmp://a/live2', 'KEY'), '끊긴 연결이면 새로 붙어 방송을 만든다')
check(len(builds) == 2 and log == ['b.insert', 'b.insert', 's.insert', 'bind'], f'방송 만들기만 한 번 더 — {log}')

# ② 유튜브가 답한 오류는 다시 안 보낸다
class HttpError(Exception):
    pass
api, log, builds = make_api([[HttpError('liveStreamingNotEnabled')], []])
try:
    api.create_broadcast_and_stream('t', 'd'); check(False, 'HttpError 는 올라와야 한다')
except HttpError:
    check(log == ['b.insert'] and len(builds) == 1, 'HttpError 는 다시 보내지 않는다')

# ③ 두 번 다 끊기면 그대로 올린다
api, log, builds = make_api([[eof], [eof]])
try:
    api.create_broadcast_and_stream('t', 'd'); check(False, '두 번째 실패는 올라와야 한다')
except ssl.SSLError:
    check(log == ['b.insert', 'b.insert'], '한 번만 더 — 두 번째 실패는 그대로')

# ④ 판정
check(youtube_api.is_network_error(ConnectionResetError()), 'ConnectionReset = 네트워크')
check(not youtube_api.is_network_error(HttpError('x')), 'HttpError = 네트워크 아님')
check(not youtube_api.is_network_error(ValueError('x')), 'ValueError = 네트워크 아님')

print(f'\nALL OK — {ok} checks')
