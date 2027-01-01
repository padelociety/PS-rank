"""
방송 PC 설치의 뒷부분(2026-12-30) — setup/install_live.ps1 이 프로그램을 깐 뒤 부른다.

    python live_setup.py --code <웹어드민 설치 코드>     처음 설치(코드 → 카메라 → 업로드 속도 → 유튜브 로그인 → OBS)
    python live_setup.py --camera                         카메라만 다시
    python live_setup.py --check                          점검만

사람이 하는 것은 카메라 고르기·비밀번호와 유튜브 로그인뿐이다. OBS 는 화면을 열지 않고 파일(프로필·첫 실행·웹소켓)과
웹소켓(장면·카메라·점수판)으로 맞춘다. 여러 번 돌려도 같다.
"""

import argparse
import concurrent.futures
import json
import logging
import os
import re
import secrets
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

import live_guard
from obs_controller import OBSController

_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG = os.path.join(_DIR, 'config.json')
API = 'https://api.padelsociety.co.kr'
OVERLAY = 'https://padelociety.github.io/ps-scoreboard/obs.html'
CAMERA, BOARD, SCENE = '카메라', '점수판', '코트'
WIN = os.name == 'nt'


def say(m): print(f'  {m}', flush=True)
def ok(m): print(f'  ✅ {m}', flush=True)
def step(m): print(f'\n■ {m}', flush=True)


class Stop(Exception):
    """사람이 읽을 이유로 멈춘다."""


# ── config.json ─────────────────────────────────────────────────
def read_config() -> dict:
    try:
        with open(CONFIG, encoding='utf-8-sig') as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def write_json(path, data):
    with open(path + '.tmp', 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(path + '.tmp', path)


def claim(code: str, api: str) -> dict:
    """설치 코드 → 이 PC 의 열쇠·센터·코트."""
    req = urllib.request.Request(f'{api}/api/stream-pc/claim', data=json.dumps({'code': code}).encode(),
                                 headers={'Content-Type': 'application/json'}, method='POST')
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.loads(r.read())['data']
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read()).get('message')
        except ValueError:
            msg = ''
        raise Stop(msg or f'서버 오류({e.code})')
    except OSError as e:
        raise Stop(f'Playus 서버에 연결하지 못했어요 — 인터넷을 확인해 주세요({e})')


def config_for(pc: dict, api: str, old: dict) -> dict:
    return {
        'server': {'port': 5000},
        'obs': {'host': '127.0.0.1', 'port': 4455, 'password': (old.get('obs') or {}).get('password') or secrets.token_urlsafe(18),
                'audio_sync_offset_ms': 0, 'audio_sync_inputs': [CAMERA], 'obs_task': 'Playus-Live-OBS'},
        'youtube': {'privacy': 'public', 'latency': 'normal'},
        'highlight': {'api_base': api, 'upload_key': pc['pcKey']},
        'control_auth': {'center_id': pc['centerId'], 'api_base': api},
        'link': {'pc_key': pc['pcKey']},
        'live_guard': {'managed': True, 'start_level': 1},
        'court': {'id': pc['courtId'], 'name': f"{pc['centerName']} {pc['courtName']}".strip()},
        'camera': (old.get('camera') or {}),
    }


# ── 카메라 ──────────────────────────────────────────────────────
# 회사마다 다른 주소 — 하나씩 열어 본다(하이크비전 · 다후아 · TP-Link · 그 밖).
RTSP_PATHS = ['/Streaming/Channels/101', '/cam/realmonitor?channel=1&subtype=0', '/stream1', '/h264/ch1/main/av_stream',
              '/live/ch0', '/profile1/media.smp', '/']


def ffmpeg() -> str:
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def probe_rtsp(url: str) -> str:
    """영상이 실제로 풀리면 '' · 아니면 까닭('auth' · 'path' · 'timeout')."""
    try:
        r = subprocess.run([ffmpeg(), '-hide_banner', '-rtsp_transport', 'tcp', '-i', url, '-frames:v', '1', '-f', 'null', '-'],
                           capture_output=True, timeout=15)
    except subprocess.TimeoutExpired:
        return 'timeout'
    text = (r.stderr or b'').decode('utf-8', 'ignore')
    if r.returncode == 0 and 'Video:' in text:
        return ''
    if re.search(r'refused|No route|timed out|unreachable', text):
        return 'timeout'
    return 'auth' if re.search(r'401|403|Unauthorized', text) else 'path'


def rtsp_url(ip: str, user: str, pw: str, path: str) -> str:
    q = urllib.parse.quote
    return f"rtsp://{q(user, safe='')}:{q(pw, safe='')}@{ip}:554{path}"


def find_path(ip, user, pw, probe=probe_rtsp):
    """→ (주소, '') 또는 ('', 까닭). 비밀번호가 틀리면 다른 주소를 더 두드리지 않는다(카메라가 잠긴다)."""
    why = 'timeout'
    for p in RTSP_PATHS:
        url = rtsp_url(ip, user, pw, p)
        why = probe(url)
        if not why:
            return url, ''
        if why in ('auth', 'timeout'):
            break
    return '', why


def lan_ip() -> str:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(('8.8.8.8', 80))
        return s.getsockname()[0]
    except OSError:
        return ''
    finally:
        s.close()


def scan_cameras(my_ip: str, port=554) -> list:
    """같은 공유기에서 카메라 포트(554)가 열린 주소들."""
    if not my_ip:
        return []
    head = my_ip.rsplit('.', 1)[0]

    def opened(ip):
        try:
            with socket.create_connection((ip, port), timeout=0.8):
                return ip
        except OSError:
            return None
    with concurrent.futures.ThreadPoolExecutor(64) as ex:
        return [ip for ip in ex.map(opened, [f'{head}.{i}' for i in range(1, 255)]) if ip]


def ask_camera(ask=input) -> str:
    """카메라 주소가 될 때까지 묻는다."""
    say('같은 공유기에 연결된 카메라를 찾는 중…')
    found = scan_cameras(lan_ip())
    for i, ip in enumerate(found, 1):
        say(f'{i}) {ip}')
    if not found:
        say('카메라를 못 찾았어요. 카메라 전원과 랜선을 확인하고, 카메라 앱에서 IP 주소를 봐 주세요.')
    while True:
        pick = ask('  카메라 번호 또는 IP 주소: ').strip()
        if pick.isdigit() and 1 <= int(pick) <= len(found):
            pick = found[int(pick) - 1]
        if pick.startswith('rtsp://'):           # 주소를 통째로 아는 사람
            url, why = pick, probe_rtsp(pick)
        elif re.fullmatch(r'\d{1,3}(\.\d{1,3}){3}', pick):
            user = ask('  카메라 아이디 [admin]: ').strip() or 'admin'
            pw = ask('  카메라 비밀번호: ').strip()
            say('카메라 화면을 여는 중…')
            url, why = find_path(pick, user, pw)
        else:
            say('번호나 192.168.0.64 같은 주소를 적어 주세요.')
            continue
        if not why:
            ok('카메라 화면이 나와요')
            return url
        say({'auth': '아이디나 비밀번호가 틀렸어요. 여러 번 틀리면 카메라가 잠깐 잠겨요.',
             'timeout': '카메라가 답하지 않아요. 전원·랜선·IP 주소를 확인해 주세요.',
             'path': '카메라 영상 주소를 못 찾았어요. 카메라 설정에서 RTSP 를 켜거나, 제품 설명서의 rtsp:// 주소를 통째로 적어 주세요.'}[why])


# ── 업로드 속도 ─────────────────────────────────────────────────
def upload_mbps(url='https://speed.cloudflare.com/__up', mb=8):
    """업로드 속도(Mbps) · 못 재면 None."""
    data = b'0' * (mb * 1_000_000)
    try:
        t = time.time()
        req = urllib.request.Request(url, data=data, method='POST',
                                     headers={'Content-Type': 'application/octet-stream', 'User-Agent': 'Mozilla/5.0'})
        with urllib.request.urlopen(req, timeout=60) as r:
            r.read()
        return round(len(data) * 8 / 1e6 / (time.time() - t), 1)
    except OSError:
        return None


# ── OBS ─────────────────────────────────────────────────────────
def obs_dir() -> str:
    return os.path.join(os.environ['APPDATA'], 'obs-studio') if WIN else os.path.expanduser('~/.config/obs-studio')


def set_ini(path, section, values: dict):
    """ini 의 몇 칸만 바꾼다(나머지는 그대로)."""
    try:
        with open(path, encoding='utf-8-sig') as f:
            lines = f.read().splitlines()
    except OSError:
        lines = []
    try:
        at = next(i for i, l in enumerate(lines) if l.strip().lower() == f'[{section.lower()}]')
    except StopIteration:
        lines += [f'[{section}]']
        at = len(lines) - 1
    end = next((i for i in range(at + 1, len(lines)) if lines[i].strip().startswith('[')), len(lines))
    keep = [l for l in lines[at + 1:end] if l.split('=', 1)[0].strip() not in values and l.strip()]
    lines[at + 1:end] = keep + [f'{k}={v}' for k, v in values.items()] + ['']
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines) + '\n')


def prepare_obs_files(root: str, password: str, port: int):
    """첫 실행 마법사·업데이트 창 끄기 + 웹소켓 켜기(OBS 가 꺼져 있을 때). 30 이하 global.ini · 31 이상 user.ini + json 둘 다 쓴다."""
    for name in ('global.ini', 'user.ini'):
        set_ini(os.path.join(root, name), 'General', {'FirstRun': 'true', 'EnableAutoUpdates': 'false'})
    set_ini(os.path.join(root, 'global.ini'), 'OBSWebSocket',
            {'FirstLoad': 'false', 'ServerEnabled': 'true', 'ServerPort': port, 'AlertsEnabled': 'false',
             'AuthRequired': 'true', 'ServerPassword': password})
    d = os.path.join(root, 'plugin_config', 'obs-websocket')
    os.makedirs(d, exist_ok=True)
    write_json(os.path.join(d, 'config.json'), {
        'alerts_enabled': False, 'auth_required': True, 'first_load': False,
        'server_enabled': True, 'server_password': password, 'server_port': port})


def gpu_names() -> list:
    if not WIN:
        return []
    try:
        r = subprocess.run(['powershell', '-NoProfile', '-Command', '(Get-CimInstance Win32_VideoController).Name'],
                           capture_output=True, timeout=30)
        return [x.strip() for x in r.stdout.decode('utf-8', 'ignore').splitlines() if x.strip()]
    except (OSError, subprocess.TimeoutExpired):
        return []


def stop_obs(obs):
    """OBS 를 끈다 — 프로필 파일은 꺼져 있을 때 써야 한다. (강제로 — 저장할 것은 전부 파일과 웹소켓으로 다시 넣는다)"""
    obs.disconnect()
    try:
        obs._run(['taskkill', '/IM', obs.OBS_EXE, '/F'] if WIN else ['pkill', '-x', obs.OBS_EXE])
    except Exception:
        pass
    for _ in range(20):
        if not obs._obs_running():
            return
        time.sleep(0.5)


def start_obs(obs):
    err = obs._launch_obs()
    if err:
        raise Stop(err)
    try:
        obs.connect(retries=20, delay=3)
    except RuntimeError:
        raise Stop('OBS 가 켜지지 않았어요 — OBS 화면에 떠 있는 창이 있으면 닫고 다시 해 주세요.')


def encoder_works(obs) -> bool:
    """리플레이를 켜 몇 초 담고 저장해 본다 — 인코더가 실제로 영상을 내는지는 파일로만 안다."""
    obs.start_replay_buffer()
    time.sleep(4)
    if not obs.is_replay_buffer_active():
        return False
    path = obs.save_replay_buffer()
    if not path or not os.path.isfile(path):
        return False
    r = subprocess.run([ffmpeg(), '-v', 'error', '-i', path, '-frames:v', '30', '-f', 'null', '-'], capture_output=True, timeout=60)
    good = r.returncode == 0 and os.path.getsize(path) > 10_000
    try:
        os.remove(path)
    except OSError:
        pass
    return good


def set_scene(obs, camera_url: str, court_id: str):
    """장면 '코트' = 카메라(전체 화면) + 점수판. 다시 돌려도 하나씩만."""
    c = obs.client
    cols = c.get_scene_collection_list()
    if live_guard.COLLECTION not in cols.scene_collections:
        c.create_scene_collection(live_guard.COLLECTION)
        time.sleep(3)
    elif cols.current_scene_collection_name != live_guard.COLLECTION:
        c.set_current_scene_collection(live_guard.COLLECTION)
        time.sleep(3)
    scenes = [s['sceneName'] for s in c.get_scene_list().scenes]
    if SCENE not in scenes:
        c.create_scene(SCENE)
    c.set_current_program_scene(SCENE)
    have = {i['inputName'] for i in c.get_input_list().inputs}

    def put(name, kind, settings, place):
        if name in have:
            c.set_input_settings(name, settings, True)
        else:
            c.create_input(SCENE, name, kind, settings, True)
        item = c.get_scene_item_id(SCENE, name).scene_item_id
        c.set_scene_item_transform(SCENE, item, place)

    fit = lambda x, y, w, h: {'positionX': x, 'positionY': y, 'boundsType': 'OBS_BOUNDS_SCALE_INNER',  # noqa: E731
                              'boundsWidth': w, 'boundsHeight': h, 'boundsAlignment': 0, 'alignment': 5}
    put(CAMERA, 'ffmpeg_source', {
        'is_local_file': False, 'input': camera_url, 'input_format': '', 'ffmpeg_options': 'rtsp_transport=tcp',
        'reconnect_delay_sec': 3, 'buffering_mb': 2, 'hw_decode': False,
        'restart_on_activate': False, 'close_when_inactive': False, 'clear_on_media_end': False}, fit(0, 0, 1920, 1080))
    try:
        put(BOARD, 'browser_source', {'url': f'{OVERLAY}?court={court_id}', 'width': 680, 'height': 300,
                                      'reroute_audio': False, 'shutdown': False, 'restart_when_active': False},
            {'positionX': 40, 'positionY': 40, 'alignment': 5, 'boundsType': 'OBS_BOUNDS_NONE'})
    except Exception as e:
        say(f'⚠️ 점수판을 못 넣었어요(방송은 돼요): {e}')
    # PC 소리·마이크는 방송에 안 나가게
    sp = c.get_special_inputs()
    for k in ('desktop1', 'desktop2', 'mic1', 'mic2', 'mic3', 'mic4'):
        if getattr(sp, k, None):
            c.set_input_mute(getattr(sp, k), True)


def setup_obs(cfg: dict, obs=None):
    """OBS 를 처음부터 맞춘다 → 고른 인코더."""
    obs = obs or OBSController(cfg)
    root = obs_dir()
    rec = os.path.join(os.path.expanduser('~'), 'Videos', 'Playus')
    prepare_root = True
    for enc in live_guard.encoder_candidates(gpu_names()):
        say(f'인코더 시험: {enc}')
        stop_obs(obs)
        if prepare_root:
            prepare_obs_files(root, cfg['obs']['password'], cfg['obs']['port'])
            prepare_root = False
        live_guard.write_profiles(root, enc, rec)
        start_obs(obs)
        set_scene(obs, cfg['camera']['url'], cfg['court']['id'])
        if obs.use_profile(live_guard.profile_name(cfg['live_guard']['start_level'])) and encoder_works(obs):
            obs.apply_audio_sync()
            ok(f'OBS 준비됨 · {enc}')
            return enc
    raise Stop('이 PC 에서 영상을 만들지 못했어요 — 그래픽 드라이버를 업데이트하고 다시 해 주세요.')


# ── 유튜브 · 점검 ───────────────────────────────────────────────
def youtube_login(cfg):
    from youtube_api import YouTubeAPI
    yt = YouTubeAPI(cfg)
    say('브라우저가 열려요. 방송할 유튜브 채널의 구글 계정으로 로그인해 주세요.')
    say("'Google에서 확인하지 않은 앱' 이 뜨면 [고급] → [이동]을 누르면 돼요.")
    yt._ensure_auth()
    items = yt.youtube.channels().list(part='snippet', mine=True).execute().get('items') or []
    if not items:
        raise Stop('이 구글 계정엔 유튜브 채널이 없어요 — 채널이 있는 계정으로 다시 해 주세요.')
    ok(f"유튜브 채널: {items[0]['snippet']['title']}")
    say('라이브를 처음 쓰는 채널이면 유튜브 스튜디오 › 라이브 스트리밍에서 [사용 설정]을 눌러 주세요. 켜지는 데 하루가 걸려요.')


def check(cfg) -> list:
    """안 된 것들(문장). 비면 다 됐다. 방송 프로그램이 켜져 있어야 한다."""
    bad = []
    try:
        with urllib.request.urlopen('http://127.0.0.1:%s/health' % cfg['server']['port'], timeout=10) as r:
            h = json.loads(r.read())
    except OSError:
        return ['방송 프로그램이 켜지지 않았어요 — PC 를 다시 켜 주세요.']
    ok('방송 프로그램')
    if h.get('buffer_ready'):
        ok('OBS · 하이라이트')
    else:
        bad.append('OBS 가 아직 준비되지 않았어요.')
    if not probe_rtsp(cfg['camera']['url']):
        ok('카메라')
    else:
        bad.append('카메라 화면이 안 나와요 — 카메라 전원과 랜선을 확인해 주세요.')
    if os.path.isfile(os.path.join(_DIR, 'youtube_token.pickle')):
        ok('유튜브 로그인')
    else:
        bad.append('유튜브 로그인이 안 됐어요.')
    return bad


def wait_and_check(cfg, wait_s=60) -> bool:
    """방송 프로그램이 뜰 때까지 기다렸다 점검한다."""
    end = time.time() + wait_s
    while time.time() < end:
        try:
            with urllib.request.urlopen('http://127.0.0.1:%s/health' % cfg['server']['port'], timeout=5) as r:
                if json.loads(r.read()).get('buffer_ready'):
                    break
        except OSError:
            pass
        time.sleep(3)
    bad = check(cfg)
    for b in bad:
        print(f'  ❌ {b}')
    return not bad


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--code')
    ap.add_argument('--camera', action='store_true')
    ap.add_argument('--check', action='store_true')
    ap.add_argument('--api', default=API)
    a = ap.parse_args(argv)
    logging.getLogger('obsws_python').setLevel(logging.CRITICAL)   # 안 되는 요청마다 영어 오류를 길게 찍는다
    cfg = read_config()
    try:
        if a.check:
            step('점검')
            return 0 if wait_and_check(cfg) else 1
        if a.code:
            step('이 PC 를 코트에 연결')
            pc = claim(a.code, a.api)
            if not pc.get('clientSecrets'):
                raise Stop('본사가 유튜브 연동 파일을 아직 안 올렸어요 — 올린 뒤 설치 파일을 다시 받아 주세요.')
            cfg = config_for(pc, a.api, cfg)
            write_json(CONFIG, cfg)
            write_json(os.path.join(_DIR, 'client_secrets.json'), pc['clientSecrets'])
            ok(cfg['court']['name'])
        if not cfg.get('link'):
            raise Stop('먼저 웹어드민 › 방송 PC 에서 설치 파일을 받아 실행해 주세요.')
        step('카메라')
        url = (cfg.get('camera') or {}).get('url')
        if url and not a.camera and not probe_rtsp(url):
            ok('지난번에 넣은 카메라가 나와요')
        else:
            cfg['camera'] = {'url': ask_camera()}
        if a.code:
            step('인터넷 업로드 속도')
            up = upload_mbps()
            if up is None:
                say('속도를 못 쟀어요 — 가장 좋은 화질로 시작하고, 끊기면 스스로 낮춰요.')
            else:
                cfg['live_guard']['start_level'] = live_guard.level_for_upload(up)
                ok(f"업로드 {up:g}Mbps → {live_guard.quality_text(cfg['live_guard']['start_level'])} 로 시작")
                if up < 6:
                    say('⚠️ 업로드가 느려요. 인터넷 회사에 업로드 속도를 문의하거나, 손님 와이파이와 회선을 나눠 주세요.')
        write_json(CONFIG, cfg)
        step('OBS 설정')
        setup_obs(cfg)
        if a.code:
            step('유튜브 로그인')
            youtube_login(cfg)
        return 0
    except Stop as e:
        print(f'\n  ❌ {e}\n')
        return 1


if __name__ == '__main__':
    sys.exit(main())
