"""
끊김 방지(2026-12-30 · "라이브 자꾸 끊기거나 느려지는현상을 완전방지하기 위한 시스템을 다시 구축해줘. 다른곳에서도 설치하기 쉽게").

포털로 설치한 방송 PC(config `live_guard.managed: true` — live_setup.py 가 적는다)에서만 도는 것:
  · 화질 단계 — OBS 프로필 'Playus 1~4' 를 미리 써 두고, 인터넷·PC 가 못 따라가면 한 단계 내린다.
    방송 중 3분 안에 1분어치가 나쁘면 그 자리에서(5초쯤 끊기고 같은 유튜브 방송으로 이어진다), 여러 방송이 깨끗하면 다시 올린다.
  · OBS 가 꺼져 있으면 다시 켠다 · 새벽 5시에 OBS 를 새로 켜고 프로그램을 업데이트한다(못 켜지는 업데이트는 되돌린다).
1호점·PSA 처럼 손으로 설치한 PC 는 config 가 없으니 그대로다. **방송 중** OBS 가 꺼진 것만 그 PC 들도 다시 켠다.

위쪽은 순수 함수(테스트가 숫자만 넣는다), 아래 Guard 가 stream_server 에 붙는다.
"""

import collections
import json
import logging
import os
import subprocess
import sys
import socket
import urllib.parse
import threading
import time
from datetime import datetime, timedelta, timezone

logger = logging.getLogger(__name__)
_DIR = os.path.dirname(os.path.abspath(__file__))

# ── 화질 단계 ───────────────────────────────────────────────────
# (출력 가로, 세로, 영상 kbps) — 위에서부터 1단계.
LEVELS = [(1920, 1080, 4500), (1920, 1080, 3500), (1280, 720, 2500), (1280, 720, 1800)]
FPS = 30
COLLECTION = 'Playus'


def clamp_level(n) -> int:
    try:
        return min(len(LEVELS), max(1, int(n)))
    except (TypeError, ValueError):
        return 1


def profile_name(level) -> str:
    return f'Playus {clamp_level(level)}'


def quality_text(level) -> str:
    _w, h, kbps = LEVELS[clamp_level(level) - 1]
    return f'{h}p · {kbps / 1000:g}Mbps'


def level_for_upload(mbps) -> int:
    """잰 업로드(Mbps)의 60% 안에 들어가는 가장 높은 단계 — 남는 40% 는 흔들릴 때 몫(태블릿·손님 와이파이도 같이 쓴다)."""
    for i, (_w, _h, kbps) in enumerate(LEVELS, 1):
        if (kbps + 160) / 1000.0 <= float(mbps) * 0.6:
            return i
    return len(LEVELS)


# 화질을 내리면 나아지는 문제만 — 카메라 끊김·초록 화면은 아니다.
HEAVY = ('reconnecting', 'network', 'encoder', 'render')
WINDOW_TICKS = 18     # 10초 × 18 = 3분
DROP_TICKS = 6        # 그 안에 1분어치가 나쁘면 내린다
DROP_GAP_S = 300      # 한 번 내린 뒤 5분은 지켜본다
BACK_GAP_S = 60        # 인터넷이 돌아와 다시 보낸 뒤 또 보내기까지(초)
CLEAN_MIN_S = 15 * 60  # 이보다 짧은 방송은 '깨끗했다' 로 치지 않는다
CLEAN_NEED, CLEAN_NEED_MAX = 5, 40


def is_heavy(health) -> bool:
    return any(i in HEAVY for i in ((health or {}).get('issues') or []))


def after_stream(st: dict, *, bad_ticks: int, seconds: float) -> dict:
    """방송 하나가 끝난 뒤의 {level, clean, need}. 깨끗한 방송이 need 번 이어지면 한 단계 올린다."""
    st = {'level': clamp_level(st.get('level')), 'clean': int(st.get('clean') or 0), 'need': int(st.get('need') or CLEAN_NEED)}
    if bad_ticks:
        st['clean'] = 0
    elif seconds >= CLEAN_MIN_S and st['level'] > 1:
        st['clean'] += 1
        if st['clean'] >= st['need']:
            st.update(level=st['level'] - 1, clean=0)
    return st


def step_down(st: dict) -> dict:
    """한 단계 내린다. 올렸다 또 내려오기를 되풀이하지 않게 다음 올림은 두 배 더 지켜본다."""
    return {'level': clamp_level(clamp_level(st.get('level')) + 1), 'clean': 0,
            'need': min(CLEAN_NEED_MAX, int(st.get('need') or CLEAN_NEED) * 2)}


# ── OBS 프로필 파일 ─────────────────────────────────────────────
def encoder_candidates(gpu_names) -> list:
    """그래픽 카드 이름들 → 시험해 볼 인코더(좋은 것부터). 이름은 OBS 버전마다 달라 둘 다 넣는다(31 이상 · 30 이하)."""
    g = ' '.join(str(x) for x in (gpu_names or [])).lower()
    out = []
    if any(w in g for w in ('nvidia', 'geforce', 'quadro', 'rtx')):
        out += ['obs_nvenc_h264_tex', 'jim_nvenc']
    if 'intel' in g:
        out += ['obs_qsv11_v2']
    if 'amd' in g or 'radeon' in g:
        out += ['h264_texture_amf']
    return out + ['obs_x264']


def encoder_settings(encoder: str, kbps: int) -> dict:
    s = {'rate_control': 'CBR', 'bitrate': kbps, 'keyint_sec': 2, 'profile': 'high'}
    if 'nvenc' in encoder:
        s.update(preset='p4', preset2='p4', tune='hq', multipass='disabled', lookahead=False, bf=2)
    elif 'qsv' in encoder:
        s.update(target_usage='TU4', max_bitrate=kbps)
    elif 'amf' in encoder:
        s.update(preset='balanced')
    else:
        s.update(preset='veryfast')
    return s


def profile_ini(level: int, encoder: str, rec_dir: str) -> str:
    w, h, _k = LEVELS[clamp_level(level) - 1]
    rec = rec_dir.replace('\\', '/')
    return f"""[General]
Name={profile_name(level)}

[Output]
Mode=Advanced
Reconnect=true
RetryDelay=2
MaxRetries=100
DynamicBitrate=true
DelayEnable=false

[AdvOut]
ApplyServiceSettings=false
UseRescale=false
TrackIndex=1
Encoder={encoder}
RecType=Standard
RecFilePath={rec}
RecFormat=mp4
RecFormat2=mp4
RecEncoder=none
RecTracks=1
RecRB=true
RecRBTime=90
RecRBSize=512
Track1Bitrate=128

[Video]
BaseCX=1920
BaseCY=1080
OutputCX={w}
OutputCY={h}
FPSType=0
FPSCommon={FPS}
ScaleType=bicubic
ColorFormat=NV12
ColorSpace=709
ColorRange=Partial

[Audio]
SampleRate=48000
ChannelSetup=Stereo
"""


def write_profiles(obs_dir: str, encoder: str, rec_dir: str):
    """'Playus 1~4' 프로필을 쓴다. ⚠️ OBS 가 꺼져 있을 때 — 켜져 있으면 목록에 안 보이고, 끌 때 덮어쓴다."""
    os.makedirs(rec_dir, exist_ok=True)
    for level, (_w, _h, kbps) in enumerate(LEVELS, 1):
        d = os.path.join(obs_dir, 'basic', 'profiles', f'Playus_{level}')
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, 'basic.ini'), 'w', encoding='utf-8') as f:
            f.write(profile_ini(level, encoder, rec_dir))
        with open(os.path.join(d, 'streamEncoder.json'), 'w', encoding='utf-8') as f:
            json.dump(encoder_settings(encoder, kbps), f)


# ── 새벽 업데이트 ───────────────────────────────────────────────
def _git(*args, timeout=180):
    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0) if os.name == 'nt' else 0
    r = subprocess.run(['git', '-C', _DIR, *args], capture_output=True, timeout=timeout, creationflags=flags)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or b'').decode('utf-8', 'ignore').strip()[:200])
    return (r.stdout or b'').decode('utf-8', 'ignore').strip()


def version() -> str:
    try:
        return _git('rev-parse', '--short', 'HEAD', timeout=10)
    except Exception:
        return ''


def update_code() -> bool:
    """새 코드가 있으면 받는다 → 받았고 켜지는 것까지 확인했으면 True(부르는 쪽이 서버를 다시 켠다). 안 켜지면 되돌리고 False."""
    before = _git('rev-parse', 'HEAD')
    _git('fetch', '--quiet', 'origin', 'main')
    if _git('rev-parse', 'FETCH_HEAD') == before:
        return False
    _git('merge', '--ff-only', '--quiet', 'FETCH_HEAD')
    try:
        if 'requirements.txt' in _git('diff', '--name-only', before, 'HEAD').split():
            subprocess.run([sys.executable, '-m', 'pip', 'install', '-q', '-r', os.path.join(_DIR, 'requirements.txt')],
                           check=True, capture_output=True, timeout=600)
        # 서버를 켜지 않고 읽어만 본다(stream_server 의 __main__ 은 안 돈다)
        subprocess.run([sys.executable, '-c', 'import stream_server'], cwd=_DIR, check=True, capture_output=True, timeout=120)
    except Exception as e:
        detail = (getattr(e, 'stderr', None) or b'').decode('utf-8', 'ignore').strip()[-300:]
        logger.error(f"❌ 새 버전이 켜지지 않아 되돌렸어요: {e} {detail}")
        _git('reset', '--hard', '--quiet', before)
        return False
    logger.info(f"⬆️ 업데이트 받음: {before[:7]} → {version()}")
    return True


KST = timezone(timedelta(hours=9))
NIGHT_HOUR = 5


def night_due(now_utc: datetime, last_day: str) -> str:
    """새벽 점검을 할 때면 오늘 날짜(KST), 아니면 ''."""
    k = now_utc.astimezone(KST)
    day = k.strftime('%Y-%m-%d')
    return day if k.hour == NIGHT_HOUR and day != last_day else ''


# ── stream_server 에 붙는 것 ────────────────────────────────────
def reachable(rtmp: str, timeout: float = 2.0) -> bool:
    """rtmp://호스트[:포트]/… 에 지금 닿나."""
    u = urllib.parse.urlparse(rtmp or '')
    if not u.hostname:
        return False
    try:
        socket.create_connection((u.hostname, u.port or (443 if u.scheme == 'rtmps' else 1935)), timeout=timeout).close()
        return True
    except (OSError, ValueError):
        return False


class Guard:
    """obs = OBSController · live() = 지금 방송 {id} 또는 None · busy() = 'op'(켜고 끄는 중) · 'live'(방송 중) · ''
    resend(reason, before) = 같은 유튜브 방송으로 송출만 다시(before 는 끈 뒤 켜기 전에) · revive(reason) = OBS 를 켜고 방송을 잇는다"""

    def __init__(self, config, obs, *, live, busy, resend, revive, ingest=None, path=None, leave=None):
        cfg = config.get('live_guard') or {}
        self.managed = cfg.get('managed') is True
        self.obs, self.live, self.busy, self.resend, self.revive = obs, live, busy, resend, revive
        self.ingest = ingest or (lambda: '')
        self.leave = leave or (lambda: os._exit(0))   # run_stream_server.ps1 이 다시 켠다
        self.path = path or os.path.join(_DIR, 'live_guard.json')
        self.state = {'level': clamp_level(cfg.get('start_level')), 'clean': 0, 'need': CLEAN_NEED, 'night': ''}
        try:
            with open(self.path, encoding='utf-8') as f:
                self.state.update(json.load(f))
        except (OSError, ValueError):
            pass
        self.ticks = collections.deque(maxlen=WINDOW_TICKS)
        self.stream = {'id': None, 'bad': 0, 'at': 0.0, 'dropped_at': 0.0}
        self.back = {'ticks': 0, 'at': 0.0}
        self.obs_missing = 0
        self.last = ''

    def _save(self, **kw):
        self.state.update(kw)
        try:
            with open(self.path + '.tmp', 'w', encoding='utf-8') as f:
                json.dump(self.state, f)
            os.replace(self.path + '.tmp', self.path)
        except OSError as e:
            logger.warning(f"화질 단계를 못 적었어요(무시): {e}")

    def quality(self) -> str:
        return quality_text(self.state['level']) if self.managed else ''

    def use_level(self):
        """송출·리플레이가 꺼진 자리에서 부른다 — 지금 단계의 프로필로. 못 바꿔도 방송은 그대로 켠다."""
        if self.managed:
            self.obs.use_profile(profile_name(self.state['level']))

    def on_health(self, health, now: float):
        """방송 감시(10초)마다 · health 가 None 이면 방송이 없다."""
        live = self.live()
        if not live:
            s = self.stream
            if s['id']:
                self._save(**after_stream(self.state, bad_ticks=s['bad'], seconds=now - s['at']))
                self.stream = {'id': None, 'bad': 0, 'at': 0.0, 'dropped_at': 0.0}
                self.ticks.clear()
            return False
        if self.stream['id'] != live['id']:
            self.stream = {'id': live['id'], 'bad': 0, 'at': now, 'dropped_at': 0.0}
            self.ticks.clear()
        if health is None:
            return False
        bad = is_heavy(health)
        if self._offline(health, now):
            return False                     # 회선이 느린 게 아니라 끊긴 것 — 화질 탓으로 세지 않는다
        self.ticks.append(bad)
        self.stream['bad'] += bad
        if not self.managed or sum(self.ticks) < DROP_TICKS or self.state['level'] >= len(LEVELS):
            return False
        # 재연결 중엔 OBS 가 붙기를 기다린다 — 끊긴 인터넷에 새로 켜면 더 늦다.
        if health.get('reconnecting') or now - self.stream['dropped_at'] < DROP_GAP_S:
            return False
        self._save(**step_down(self.state))
        self.stream['dropped_at'] = now
        self.ticks.clear()
        self.last = f"인터넷이나 PC 가 못 따라가 화질을 {self.quality()} 로 낮췄어요"
        logger.warning(f"⬇️ {self.last} (까닭: {health.get('short') or health.get('issue')})")
        threading.Thread(target=self.resend, args=('화질 낮추기', self.use_level), daemon=True, name='step-down').start()
        return True

    def _offline(self, health, now: float) -> bool:
        """OBS 는 재연결을 2·3·5·8 … 51초로 점점 늦춘다 — 인터넷이 돌아와도 1분 넘게 안 나간다(2026-12-30 시험에서 확인).
        송출이 멎었는데 유튜브 서버에 닿으면(두 번 연속) 기다리지 않고 바로 다시 보낸다. 모든 PC."""
        down = health.get('reconnecting') or health.get('sending') is False
        if not down or self.busy() == 'op' or not self.ingest():
            self.back['ticks'] = 0
            return False
        if not reachable(self.ingest()):
            self.back['ticks'] = 0
            return True
        self.back['ticks'] += 1
        if self.back['ticks'] < 2 or now - self.back['at'] < BACK_GAP_S:
            return False
        self.back = {'ticks': 0, 'at': now}
        logger.info('🌐 인터넷이 돌아왔어요 — 바로 다시 보내요')
        threading.Thread(target=self.resend, args=('인터넷이 돌아옴',), daemon=True, name='back-online').start()
        return True

    def watch_obs(self):
        """20초마다 — OBS 가 꺼져 있으면(방송 중엔 바로 · 아니면 1분째) 또는 2분째 답이 없으면(대화상자에 멈춤) 다시 켠다.
        손으로 설치한 PC 는 방송 중일 때만."""
        live = self.live()
        if self.busy() == 'op' or not (self.managed or live):
            return False                     # 켜고 끄는 중이면 그쪽이 OBS 를 다룬다
        running = self.obs._obs_running()
        if running is None or (running and self.obs.client):
            self.obs_missing = 0
            return False
        self.obs_missing += 1
        if self.obs_missing < (6 if running else 1 if live else 3):
            return False
        self.obs_missing = 0
        why = 'OBS 가 답하지 않음' if running else 'OBS 가 꺼짐'
        logger.warning(f'⚠️ {why} — 다시 켭니다')
        self.revive(why)
        return True

    def night(self, now_utc=None):
        """새벽 5시(방송이 없을 때) 하루 한 번 — OBS 새로 켜기 + 업데이트."""
        day = night_due(now_utc or datetime.now(timezone.utc), self.state.get('night') or '')
        if not self.managed or not day or self.busy():
            return False
        self._save(night=day)
        self.revive('새벽 점검')
        try:
            if update_code() and not self.busy():
                logger.info('🔄 새 버전으로 다시 켭니다')
                self.leave()
        except Exception as e:
            logger.warning(f"업데이트 확인 실패(내일 다시): {e}")
        return True

    def run(self):
        while True:
            time.sleep(20)
            try:
                if not self.watch_obs():
                    self.night()
            except Exception as e:
                logger.warning(f"끊김 방지 점검 오류(무시): {e}")
