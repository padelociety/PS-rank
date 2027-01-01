"""
방송 PC ↔ Playus 서버(2026-12-30) — 터널·도메인 없이 태블릿의 요청을 받는다.

PC 가 밖으로만 묻는다: POST {api}/api/stream-pc/poll(최대 25초 기다림) → 받은 요청을 이 PC 의 stream_server 에 그대로 넣고
→ /reply 로 답을 보낸다. 물을 때마다 상태(버전·화질·문제)를 실어 웹어드민 '방송 PC' 가 그린다. 규칙은 서버 utils/streamPc.
⚠️ 넣을 때 X-Real-IP 를 붙인다 — 이게 있어야 stream_server 가 '이 PC 에서 직접' 으로 보지 않고 운영자 로그인을 확인한다.
"""

import json
import logging
import threading
import time
import urllib.error
import urllib.request

logger = logging.getLogger(__name__)


class PcLink:
    def __init__(self, api_base: str, key: str, local: str, report):
        self.api = api_base.rstrip('/') + '/api/stream-pc'
        self.key, self.local, self.report = key, local, report
        self.connected = None

    def _post(self, path, data, timeout):
        req = urllib.request.Request(self.api + path, data=json.dumps(data).encode('utf-8'), method='POST',
                                     headers={'Content-Type': 'application/json', 'x-stream-pc': self.key})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read() or b'{}')

    def _run(self, q):
        """태블릿 요청 하나를 이 PC 의 서버에 넣는다 → (상태, 본문)."""
        url = self.local + q['path'] + (f"?{q['query']}" if q.get('query') else '')
        headers = {'X-Real-IP': 'relay', 'Content-Type': 'application/json'}
        if q.get('authorization'):
            headers['Authorization'] = q['authorization']
        body = json.dumps(q.get('body') or {}).encode('utf-8') if q['method'] == 'POST' else None
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data=body, method=q['method'], headers=headers), timeout=50) as r:
                return r.status, json.loads(r.read() or b'{}')
        except urllib.error.HTTPError as e:
            try:
                return e.code, json.loads(e.read())
            except ValueError:
                return e.code, {'success': False, 'error': '방송 PC 오류'}
        except Exception as e:
            return 502, {'success': False, 'error': f'방송 프로그램이 답하지 않아요: {e}'}

    def _handle(self, q):
        status, body = self._run(q)
        try:
            self._post('/reply', {'rid': q['rid'], 'status': status, 'body': body}, 15)
        except Exception as e:
            logger.warning(f"태블릿에 답을 못 보냈어요({q['path']}): {e}")

    def once(self):
        """한 번 묻고, 받은 요청마다 따로 돌린다(방송 켜기 20초 동안에도 상태를 답하게)."""
        got = self._post('/poll', {'report': self.report()}, 40)
        for q in got.get('requests') or []:
            threading.Thread(target=self._handle, args=(q,), daemon=True, name='pc-link').start()

    def run(self):
        wait = 1
        while True:
            try:
                self.once()
                if self.connected is not True:
                    logger.info('🔗 Playus 서버에 연결됨')
                self.connected, wait = True, 1
            except Exception as e:
                if self.connected is not False:
                    logger.warning(f"⚠️ Playus 서버에 연결 안 됨 — 계속 다시 해 봐요: {e}")
                self.connected = False
                time.sleep(wait)
                wait = min(30, wait * 2)
