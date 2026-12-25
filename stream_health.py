"""
방송 상태 판정 — OBS 송출 숫자 · 카메라 소스 · YouTube 스트림 건강을 '지금 무엇이 문제인가' 한 줄로 바꾼다.

2026-10-21 신고: *"요즘 유투브가 자주 끊긴대"*. 끊김은 원인이 여럿이고(인터넷 업로드 · PC 인코딩 · 카메라 · YouTube
쪽 설정) 그동안은 **어디서 끊겼는지 알 방법이 없었다** — 서버 로그엔 켜고 끈 것만 남았고 태블릿은 'LIVE' 만 그렸다.
stream_server 의 감시 루프가 방송 중 10초마다 OBS 숫자를 읽어 여기에 넘기고, 결과를 /health(`stream_health`)·로그·
태블릿 상태 줄에 싣는다.

2026-10-24 *"라이브 인코딩 문제 아직도 계속된다"* — 'PC 과부하' 만으로는 OBS 의 무엇을 고칠지 몰랐다.
encoding_advice 가 OBS 설정(obs_controller.refresh_encoding 이 읽는다)에서 고칠 칸을 골라 문장 끝에 붙인다.

2026-11-01 *"유투브 또 이러네ㅜㅜ 나 외부여서 가서 고치지도 못하는데"* — 유튜브에 **초록 화면만** 나갔다. 송출 숫자는
전부 정상(6,100kbps · 드롭 0 · YouTube good)이고 카메라 소스도 '재생 중' 이라 아무 경고가 없었다 — 영상을 푸는(디코딩)
쪽이 깨져 빈 프레임(YUV 0 = 초록)을 낸 것으로 봤다. frame_verdict 가 OBS 화면을 작게 찍어 '한 가지 색' 인지 보고,
camera_frame_step 이 그 카메라를 다시 열고(→ 그래도면 하드웨어 디코딩을 끈다) 를 정한다.

2026-11-11 *"obs 미리보기 화면은 유투브 초록화면 나와도 원래 정상이야"* · *"라이브 시작할때 초록색 되는거같아. 그 이후부터는
계속 새로운 라이브도 초록색이고"* — 11-01 의 짐작(카메라 디코더)은 틀렸다. OBS 화면(캔버스)은 멀쩡하고 **그 뒤 인코더 쪽**
(QuickSync 가 받는 NV12 버퍼가 빈 채 — 0 = 초록)이 깨진 채 굳어 OBS 를 다시 켜야 풀렸다. 그때 방송 PC 는 방송·녹화(리플레이
버퍼) 인코더가 **둘 다 QuickSync** 였다. OBS 스크린샷(frame_verdict 의 입력)은 인코더 **앞**이라 이걸 못 본다 —
output_verdict 가 리플레이 버퍼 파일(= 인코더가 낸 그대로)을 풀어 본 것을 판정하고 'output'(유튜브 초록 화면)을 낸다.

순수 모듈 — OBS·YouTube·Flask 를 import 하지 않는다(테스트가 숫자만 넣어 돌린다).
"""

# ── 문턱 ────────────────────────────────────────────────────────
# 10초 동안 보낸 프레임 중 버린 비율(%) — OBS 상태표시줄 '프레임 손실' 과 같은 셈.
NET_DROP_PCT = 2.0      # 인터넷(업로드)이 못 따라가 버린 프레임
ENCODE_SKIP_PCT = 2.0   # 인코더가 밀려 건너뛴 프레임(PC 과부하)
RENDER_SKIP_PCT = 5.0   # 화면 그리기가 밀려 건너뛴 프레임(GPU 과부하)
CONGESTION = 0.5        # OBS 가 재는 출력 혼잡(0~1)
CAMERA_GRACE_TICKS = 2  # 카메라가 이만큼 연속으로 안 돌아야 경고(장면 전환·잠깐 버퍼링은 넘긴다)

# 문제 종류 → (태블릿 상태 줄 짧은 말, 로그·토스트 문장). 위에 있을수록 먼저 고친다(가장 큰 원인 하나만 싣는다).
ISSUES = [
    ('reconnecting', '재연결 중', '방송 재연결 중 — 인터넷(업로드)이 끊겼어요. 다시 붙으면 같은 방송으로 이어져요'),
    ('output', '유튜브 초록 화면', '유튜브로 나가는 영상이 한 가지 색(초록 등)이에요 — OBS 화면은 정상이라 카메라가 아니라 '
                              'OBS 인코더가 멈춘 거예요(OBS 를 다시 켜야 풀려요)'),
    ('camera', '카메라 끊김', '카메라 영상이 끊겼어요 — OBS 가 다시 연결하는 중이에요(카메라 전원·네트워크 확인)'),
    ('frame', '카메라 화면 깨짐', '방송 화면이 한 가지 색(초록 등)으로 나가요 — 서버가 카메라를 다시 여는 중이에요'),
    ('network', '업로드 불안정', '업로드가 불안정해요 — 인터넷이 영상을 다 못 보내 끊겨 보일 수 있어요'),
    ('encoder', 'PC 과부하', '방송 PC 인코딩이 밀려요 — 영상이 끊겨 보일 수 있어요'),
    ('render', '화면 밀림', 'OBS 화면 그리기가 밀려요 — 영상이 끊겨 보일 수 있어요'),
    ('youtube', '유튜브 경고', 'YouTube 가 받는 영상에 문제가 있다고 해요'),
]
_ISSUE_ORDER = [k for k, _s, _t in ISSUES]
_SHORT = {k: s for k, s, _t in ISSUES}
_TEXT = {k: t for k, _s, t in ISSUES}

# OBS 미디어 소스가 영상을 받는 중인 상태(그 밖은 끊김으로 본다).
MEDIA_OK = {'OBS_MEDIA_STATE_PLAYING'}
# 네트워크로 받는 미디어 소스(카메라)인가 — '입력' 칸이 이 주소로 시작하면.
NET_INPUT_PREFIXES = ('rtsp://', 'rtsps://', 'rtmp://', 'rtmps://', 'srt://', 'udp://', 'http://', 'https://')

# YouTube liveStreams.status.healthStatus.configurationIssues 의 type → 사람 말. 모르는 type 은 reason 그대로.
YT_ISSUE_TEXT = {
    'videoIngestionStarved': '영상 데이터가 끊겨 들어와요(업로드 부족)',
    'audioIngestionStarved': '소리 데이터가 끊겨 들어와요(업로드 부족)',
    'bitrateLow': '비트레이트가 낮아요',
    'bitrateHigh': '비트레이트가 너무 높아요',
    'videoBitrateMismatch': '비트레이트가 설정과 달라요',
    'gopSizeLong': '키프레임 간격이 너무 길어요(OBS 키프레임 간격 2초)',
    'gopSizeOver': '키프레임 간격이 너무 길어요(OBS 키프레임 간격 2초)',
    'gopMismatch': '키프레임 간격이 고르지 않아요(OBS 키프레임 간격 2초)',
    'frameRateHigh': '프레임이 너무 높아요',
    'frameRateMismatch': '프레임이 설정과 달라요',
    'resolutionMismatch': '해상도가 설정과 달라요',
    'noAudioStream': '소리가 없어요',
    'noVideoStream': '영상이 없어요',
    'videoCodec': '영상 코덱이 맞지 않아요',
    'audioCodec': '소리 코덱이 맞지 않아요',
}


# ── OBS 인코딩 설정 → 고칠 칸 (2026-10-24 — *"라이브 인코딩 문제 아직도 계속된다"*) ─────────────────
# '인코딩이 밀린다(PC 과부하)' 는 알려 줬지만 **왜** 밀리는지 — OBS 의 어느 설정이 PC 를 잡아먹는지 — 는 아무도 안 봤다.
# obs_controller.encoding_status 가 OBS 설정(웹소켓 + 프로필의 streamEncoder.json)을 읽어 cfg 로 넘기면, 여기서 고칠 칸을
# 큰 것부터 고른다. 순수 — 무엇을 읽었는지만 본다(못 읽은 칸은 판정하지 않는다).
X264_ENCODERS = {'obs_x264', 'x264', 'x264_lowcpu'}
X264_PRESETS = ['ultrafast', 'superfast', 'veryfast', 'faster', 'fast', 'medium', 'slow', 'slower', 'veryslow', 'placebo']
FPS_MAX = 30
OUTPUT_MAX = (1920, 1080)


def encoder_kind(enc_id) -> str:
    """OBS 인코더 id → 'x264'|'nvenc'|'qsv'|'amf'|'other'('' = 모름)."""
    e = str(enc_id or '').strip().lower()
    if not e:
        return ''
    if e in X264_ENCODERS:
        return 'x264'
    if 'nvenc' in e:
        return 'nvenc'
    if 'qsv' in e or 'quicksync' in e:
        return 'qsv'
    if 'amf' in e or e == 'amd':
        return 'amf'
    return 'other'


_KIND_LABEL = {'x264': 'x264(CPU)', 'nvenc': 'NVENC', 'qsv': 'QuickSync', 'amf': 'AMD', 'other': '기타'}
HW_KINDS = ('nvenc', 'qsv', 'amf')   # 그래픽 카드 인코더 — 같은 것을 둘 돌리면 초록 화면 위험(2026-11-11)


def _num(v, default=0.0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _wh(v):
    """[가로, 세로] → (int, int) · 못 읽으면 (0, 0)."""
    try:
        w, h = v
        return int(w or 0), int(h or 0)
    except (TypeError, ValueError):
        return 0, 0


def encoding_advice(cfg: dict) -> list:
    """OBS 인코딩 설정 → 고칠 칸 [{key, text, render}] — 효과가 큰 것부터. render=True 는 '화면 밀림' 에도 듣는 칸.
    cfg(obs_controller.encoding_status 가 만든다 — 없는 칸은 판정하지 않는다):
      mode 'Advanced'|'Simple' · encoder(방송 인코더 id) · rec_encoder(고급 — '' / 'none' = 방송 인코더 사용) ·
      rec_quality(단순 — 'Stream' = 방송과 같음) · fps · base [w,h] · output [w,h] · scale(축소 필터) ·
      enc(방송 인코더 설정 — streamEncoder.json: preset · preset2 · multipass · lookahead · target_usage) ·
      sw_decode_cameras [하드웨어 디코딩을 안 켠 카메라 소스 이름]"""
    cfg = cfg if isinstance(cfg, dict) else {}
    out = []
    kind = encoder_kind(cfg.get('encoder'))
    enc = cfg.get('enc') if isinstance(cfg.get('enc'), dict) else {}
    mode = str(cfg.get('mode') or '').strip().lower()

    if kind == 'x264':
        out.append({'key': 'x264', 'render': False,
                    'text': '방송 인코더가 x264(CPU)예요 → 설정 → 출력 → 방송 → 인코더를 하드웨어(NVIDIA NVENC · '
                            'Intel QuickSync · AMD)로'})
        preset = str(enc.get('preset') or '').strip().lower()
        if preset in X264_PRESETS and X264_PRESETS.index(preset) > X264_PRESETS.index('veryfast'):
            out.append({'key': 'x264_preset', 'render': False,
                        'text': f"x264 프리셋 {preset} → veryfast(하드웨어 인코더가 없을 때 · 설정 → 출력 → 방송)"})

    rec = str(cfg.get('rec_encoder') or '').strip().lower()
    hw_double = (mode == 'advanced' and kind in HW_KINDS and rec and rec != 'none' and encoder_kind(rec) == kind)
    if hw_double:
        # 2026-11-11 — 방송·녹화가 둘 다 QuickSync 인 동안 유튜브가 초록 화면으로 굳었다(OBS 를 다시 켜야 풀렸다).
        #   느려지는 정도가 아니라 화면이 통째로 안 나가는 문제라 맨 앞에 둔다.
        out.insert(0, {'key': 'hw_double', 'render': False, 'green': True,
                       'text': f"방송·녹화(하이라이트) 인코더가 둘 다 {_KIND_LABEL[kind]}라 같은 그래픽 인코더가 두 개 돌아요 — "
                               "유튜브 초록 화면 의심 1순위 → 설정 → 출력 → 녹화 → 비디오 인코더 '(스트리밍 인코더 사용)'"
                               "(방송이 없을 때)"})
    elif mode == 'advanced' and rec and rec != 'none':
        out.append({'key': 'double_encode', 'render': False,
                    'text': '녹화(하이라이트) 인코더가 따로 돌아 방송 중엔 인코딩을 두 번 해요 → 설정 → 출력 → 녹화 → '
                            "인코더 '(방송 인코더 사용)'"})
    rq = str(cfg.get('rec_quality') or '').strip()
    if mode == 'simple' and rq and rq.lower() != 'stream':
        out.append({'key': 'double_encode', 'render': False,
                    'text': "단순 모드 녹화 품질이 '방송과 같음' 이 아니라 인코딩을 두 번 해요 → 출력 모드 '고급' + "
                            "녹화 인코더 '(방송 인코더 사용)'"})

    fps = round(_num(cfg.get('fps')), 2)
    if fps > FPS_MAX + 0.5:
        out.append({'key': 'fps', 'render': True,
                    'text': f"FPS {fps:g} → 30(설정 → 비디오)"})

    ow, oh = _wh(cfg.get('output'))
    bw, bh = _wh(cfg.get('base'))
    if ow * oh > OUTPUT_MAX[0] * OUTPUT_MAX[1]:
        out.append({'key': 'resolution', 'render': True,
                    'text': f"출력 해상도 {ow}x{oh} → 1920x1080(설정 → 비디오 → 출력(조정된) 해상도)"})
    elif bw * bh > OUTPUT_MAX[0] * OUTPUT_MAX[1]:
        out.append({'key': 'resolution', 'render': True,
                    'text': f"기본(캔버스) 해상도 {bw}x{bh} → 1920x1080(설정 → 비디오)"})
    if bw and ow and (bw, bh) != (ow, oh) and str(cfg.get('scale') or '').strip().lower() == 'lanczos':
        out.append({'key': 'scale', 'render': True,
                    'text': "축소 필터 란초스 → 바이큐빅(설정 → 비디오)"})

    if kind == 'nvenc':
        bits = []
        p2 = str(enc.get('preset2') or '').strip().lower()
        if p2 in ('p6', 'p7'):
            bits.append(f"프리셋 {p2.upper()} → P4")
        if str(enc.get('multipass') or '').strip().lower() == 'fullres':
            bits.append("2패스 '전체 해상도' → '1/4 해상도'")
        if enc.get('lookahead') is True:
            bits.append('룩어헤드 끄기')
        if bits:
            out.append({'key': 'preset', 'render': False,
                        'text': f"NVENC 설정이 무거워요 — {' · '.join(bits)}(설정 → 출력 → 방송)"})
    elif kind == 'qsv':
        tu = str(enc.get('target_usage') or '').strip().upper()
        if tu in ('TU1', 'TU2', 'QUALITY'):
            out.append({'key': 'preset', 'render': False,
                        'text': f"QuickSync 목표 사용 {tu} → balanced(TU4 · 설정 → 출력 → 방송)"})
    elif kind == 'amf':
        if str(enc.get('preset') or '').strip().lower() == 'quality':
            out.append({'key': 'preset', 'render': False,
                        'text': "AMD 프리셋 '품질' → '균형'(설정 → 출력 → 방송)"})

    # ⚠️ 카메라 '하드웨어 디코딩 켜기' 는 더 권하지 않는다(2026-11-01) — 켠 뒤 RTSP 카메라가 **초록 화면**을 냈다.
    #    그날 방송 PC CPU 는 3% 안팎이라 CPU 로 풀어도 여유가 있다. sw_decode_cameras 는 config 에 남는다(보기만).
    return out


def encoding_summary(cfg: dict) -> str:
    """로그·점검 한 줄 — '고급 · NVENC(P5) · 1920x1080@30 · 녹화=방송 인코더'. 못 읽은 칸은 빼고."""
    cfg = cfg if isinstance(cfg, dict) else {}
    parts = []
    mode = str(cfg.get('mode') or '').strip().lower()
    if mode:
        parts.append({'advanced': '고급', 'simple': '단순'}.get(mode, mode))
    kind = encoder_kind(cfg.get('encoder'))
    if kind:
        enc = cfg.get('enc') if isinstance(cfg.get('enc'), dict) else {}
        p = str(enc.get('preset2') or enc.get('preset') or enc.get('target_usage') or '').strip()
        parts.append(_KIND_LABEL[kind] + (f"({p.upper() if kind == 'nvenc' else p})" if p else '')
                     + (f" [{cfg.get('encoder')}]" if kind == 'other' else ''))
    ow, oh = _wh(cfg.get('output'))
    fps = round(_num(cfg.get('fps')), 2)
    if ow:
        parts.append(f"{ow}x{oh}" + (f"@{fps:g}" if fps else ''))
    rec = str(cfg.get('rec_encoder') or '').strip().lower()
    if mode == 'advanced':
        parts.append('녹화=방송 인코더' if rec in ('', 'none') else f"녹화=따로({cfg.get('rec_encoder')})")
    return ' · '.join(parts)


def is_network_input(settings: dict) -> bool:
    """미디어 소스 설정이 네트워크 카메라(RTSP 등)인가. 로컬 파일(인트로 영상 등)은 끝나는 게 정상이라 안 본다."""
    if not isinstance(settings, dict):
        return False
    if settings.get('is_local_file') is True:
        return False
    url = str(settings.get('input') or '').strip().lower()
    return url.startswith(NET_INPUT_PREFIXES)


def _pct(part, whole) -> float:
    try:
        part = float(part)
        whole = float(whole)
    except (TypeError, ValueError):
        return 0.0
    if whole <= 0 or part <= 0:
        return 0.0
    return round(min(100.0, part * 100.0 / whole), 1)


def _delta(cur: dict, prev: dict, key: str) -> float:
    """누적 숫자의 10초 차이. 송출을 다시 시작해 숫자가 0 으로 돌아가면(차이가 음수) 지금 값을 쓴다."""
    try:
        c = float((cur or {}).get(key) or 0)
    except (TypeError, ValueError):
        return 0.0
    try:
        p = float((prev or {}).get(key) or 0)
    except (TypeError, ValueError):
        p = 0.0
    d = c - p
    return c if d < 0 else d


def youtube_issue_lines(yt: dict) -> list:
    """YouTube 스트림 건강의 문제 줄(사람 말). severity 가 error/warning 인 것만 · 같은 말은 한 번."""
    out = []
    for it in (yt or {}).get('issues') or []:
        if not isinstance(it, dict):
            continue
        if str(it.get('severity') or '').lower() not in ('error', 'warning'):
            continue
        t = str(it.get('type') or '')
        line = YT_ISSUE_TEXT.get(t) or str(it.get('reason') or t or '').strip()
        if line and line not in out:
            out.append(line)
    return out


def evaluate(prev: dict, cur: dict, *, elapsed_s: float = 10.0, camera_bad_ticks: dict = None,
             youtube: dict = None, advice: list = None, frame: dict = None, output: dict = None) -> dict:
    """OBS 스냅샷 둘(10초 간격) → 지금 방송 상태.

    cur/prev 모양(obs_controller.stream_stats 가 만든다 — 없는 칸은 0):
      active · reconnecting · congestion · bytes · net_skipped · net_total
      enc_skipped · enc_total · render_skipped · render_total · cpu · fps
      media: {입력 이름: 'OBS_MEDIA_STATE_…'} — 네트워크 카메라만
    camera_bad_ticks: {입력 이름: 연속으로 안 돈 횟수} — 부르는 쪽이 들고 다닌다(여기서 고쳐 돌려준다).
    youtube: {'status': 'good'|'ok'|'bad'|'noData'|..., 'issues': [...]} — 1분마다 바뀐다(없으면 None).
    advice: encoding_advice 결과(OBS 설정에서 고칠 칸) — '인코딩 밀림'·'화면 밀림' 이면 문장 끝에 가장 큰 칸 하나를 붙인다
            (`fix`). [] = 설정은 권장값(PC 성능 한계) · None = 설정을 못 읽음(아무것도 안 붙인다).
    frame: 화면 검사 결과(부르는 쪽의 camera_frame 상태 — {'bad': [이름…], 'note': '다시 열었어요' 같은 한 줄}).
           bad 가 있으면 'frame'(카메라 화면 깨짐).
    output: 송출 영상 검사 결과(부르는 쪽 — {'bad': True|False, 'note': '서버가 OBS 를 다시 켜는 중' 같은 한 줄}).
            bad 면 'output'(유튜브 초록 화면) — 고칠 것은 OBS 다시 켜기 + (있으면) 'green' 권고.

    돌려주는 것: {issue, short, text, issues:[...], reconnecting, congestion, net_drop_pct, encode_skip_pct,
                 render_skip_pct, kbps, cpu, fps, camera:[이름…], youtube:{status, lines}}"""
    cur = cur or {}
    prev = prev or {}
    ticks = camera_bad_ticks if camera_bad_ticks is not None else {}
    found = []

    reconnecting = bool(cur.get('reconnecting'))
    if reconnecting:
        found.append('reconnecting')
    if (output or {}).get('bad'):
        found.append('output')

    # 카메라 — 연속 CAMERA_GRACE_TICKS 번 안 돌아야(장면 전환·잠깐 버퍼링은 넘긴다)
    media = cur.get('media') or {}
    bad_cams = []
    for name, state in media.items():
        if state in MEDIA_OK:
            ticks.pop(name, None)
            continue
        ticks[name] = ticks.get(name, 0) + 1
        if ticks[name] >= CAMERA_GRACE_TICKS:
            bad_cams.append(name)
    for name in list(ticks.keys()):
        if name not in media:
            ticks.pop(name, None)
    if bad_cams:
        found.append('camera')
    frame_bad = [str(n) for n in ((frame or {}).get('bad') or []) if str(n or '').strip()]
    if frame_bad:
        found.append('frame')

    net_drop = _pct(_delta(cur, prev, 'net_skipped'), _delta(cur, prev, 'net_total'))
    enc_skip = _pct(_delta(cur, prev, 'enc_skipped'), _delta(cur, prev, 'enc_total'))
    render_skip = _pct(_delta(cur, prev, 'render_skipped'), _delta(cur, prev, 'render_total'))
    try:
        congestion = round(float(cur.get('congestion') or 0), 2)
    except (TypeError, ValueError):
        congestion = 0.0
    if not reconnecting and (net_drop >= NET_DROP_PCT or congestion >= CONGESTION):
        found.append('network')
    if enc_skip >= ENCODE_SKIP_PCT:
        found.append('encoder')
    if render_skip >= RENDER_SKIP_PCT:
        found.append('render')

    yt_lines = youtube_issue_lines(youtube)
    yt_status = str((youtube or {}).get('status') or '')
    if yt_status == 'bad' or any(
            str(it.get('severity') or '').lower() == 'error'
            for it in ((youtube or {}).get('issues') or []) if isinstance(it, dict)):
        found.append('youtube')

    kbps = 0
    if elapsed_s and elapsed_s > 0 and not reconnecting:
        kbps = int(_delta(cur, prev, 'bytes') * 8 / 1000.0 / float(elapsed_s))

    found.sort(key=_ISSUE_ORDER.index)
    issue = found[0] if found else ''
    text = _TEXT.get(issue, '')
    if issue == 'camera' and bad_cams:
        text = f"{text} ({', '.join(bad_cams)})"
    if issue == 'frame':
        text = f"{text} ({', '.join(frame_bad)})"
        note = str((frame or {}).get('note') or '').strip()
        if note:
            text = f"{text} · {note}"
    if issue == 'youtube' and yt_lines:
        text = f"{text} — {yt_lines[0]}"
    fix = ''
    if issue == 'output':
        note = str((output or {}).get('note') or '').strip()
        if note:
            text = f"{text} · {note}"
        green = [a for a in (advice or []) if isinstance(a, dict) and a.get('green')]
        fix = str(green[0].get('text') or '') if green else ''
    if issue in ('encoder', 'render') and advice is not None:
        pick = [a for a in advice if isinstance(a, dict) and (issue == 'encoder' or a.get('render'))]
        if pick:
            fix = str(pick[0].get('text') or '')
        elif issue == 'encoder':
            fix = 'OBS 설정은 권장값이에요 — PC 성능 한계(다른 프로그램 끄기 · 출력 1280x720 검토)'
    if fix:
        text = f"{text} · 고칠 것: {fix}"
    try:
        cpu = round(float(cur.get('cpu') or 0), 1)
    except (TypeError, ValueError):
        cpu = 0.0
    try:
        fps = round(float(cur.get('fps') or 0), 1)
    except (TypeError, ValueError):
        fps = 0.0
    return {
        'issue': issue,
        'short': _SHORT.get(issue, ''),
        'text': text,
        'issues': found,
        'reconnecting': reconnecting,
        'congestion': congestion,
        'net_drop_pct': net_drop,
        'encode_skip_pct': enc_skip,
        'render_skip_pct': render_skip,
        'kbps': kbps,
        'cpu': cpu,
        'fps': fps,
        'camera': bad_cams,
        'frame': frame_bad,
        'output': bool((output or {}).get('bad')),
        'youtube': {'status': yt_status, 'lines': yt_lines},
        'fix': fix,
    }


# ── 방송 화면 검사 (2026-11-01 — 초록 화면) ─────────────────────────
# OBS 소스 스크린샷(32x18)을 RGB 점 목록으로 받아 '한 가지 색인가' 를 본다. 진짜 코트 화면은 조명·그물·사람 때문에
# 이렇게 작게 줄여도 칸마다 색이 다르다 — 거의 전부가 한 색이면 화면이 깨진 것이다(디코딩 실패의 초록 · 검정 · 회색).
FRAME_TOL = 12            # 이 차이(채널마다 0~255) 안이면 '같은 색'
FRAME_UNIFORM_SHARE = 0.92
FRAME_CHECK_EVERY = 2     # 감시 10초 × 2 = 20초마다 찍는다
FRAME_GRACE = 2           # 연속 이만큼 단색이어야 손댄다(장면 전환·카메라 켜지는 순간은 넘긴다)
FRAME_HW_OFF_AT = 4       # 다시 열어도 단색이면(연속 4번째) 하드웨어 디코딩을 끈다
FRAME_RETRY_EVERY = 9     # 그 뒤로도 단색이면 이만큼마다(3분) 다시 연다


def _hex(c):
    return '#%02x%02x%02x' % tuple(max(0, min(255, int(v))) for v in c[:3])


def frame_verdict(pixels) -> dict:
    """RGB 점 목록 → {'ok': 읽었나, 'uniform': 한 가지 색인가, 'green': 초록(디코딩 실패) 인가, 'color': '#rrggbb', 'share': 0~1}.
    점이 8개 미만이면 ok=False(판정 안 함)."""
    pts = []
    for p in pixels or []:
        try:
            pts.append((int(p[0]), int(p[1]), int(p[2])))
        except (TypeError, ValueError, IndexError):
            continue
    if len(pts) < 8:
        return {'ok': False, 'uniform': False, 'green': False, 'color': '', 'share': 0.0}
    # 기준색 = 채널마다 가운데 값(겹쳐 그린 점수판 같은 작은 조각에 안 끌려간다)
    ref = tuple(sorted(c[i] for c in pts)[len(pts) // 2] for i in range(3))
    same = sum(1 for c in pts if max(abs(c[i] - ref[i]) for i in range(3)) <= FRAME_TOL)
    share = round(same / len(pts), 3)
    uniform = share >= FRAME_UNIFORM_SHARE
    r, g, b = ref
    green = uniform and g >= 40 and g - r >= 40 and g - b >= 40
    return {'ok': True, 'uniform': uniform, 'green': green, 'color': _hex(ref), 'share': share}


def frame_label(v: dict) -> str:
    """'초록 화면' · '단색 화면(#101010)' · ''."""
    v = v or {}
    if not v.get('uniform'):
        return ''
    return '초록 화면' if v.get('green') else f"단색 화면({v.get('color') or '?'})"


OUTPUT_LAST_FRAMES = 3   # 송출 영상 검사 — 파일 끝쪽 키프레임 이만큼이 전부 한 가지 색이면 '깨짐'


def output_verdict(frames) -> dict:
    """인코더가 낸 영상(리플레이 버퍼 파일의 키프레임들을 32x18 로 푼 것) → {'ok', 'bad', 'green', 'label', 'frames',
    'uniform', 'color'}. 끝쪽 OUTPUT_LAST_FRAMES 장이 **전부** 한 가지 색이면 bad — 점수판·배너가 겹친 진짜 방송 화면은
    한 가지 색일 수 없다(인코더가 빈 버퍼를 내면 점수판까지 통째로 초록). 읽은 장이 없으면 ok=False(판정 안 함)."""
    vs = [frame_verdict(f) for f in (frames or [])]
    ok = [v for v in vs if v.get('ok')]
    if not ok:
        return {'ok': False, 'bad': False, 'green': False, 'label': '', 'frames': 0, 'uniform': 0, 'color': ''}
    tail = ok[-OUTPUT_LAST_FRAMES:]
    bad = all(v['uniform'] for v in tail)
    last = tail[-1]
    return {'ok': True, 'bad': bad, 'green': bad and all(v['green'] for v in tail),
            'label': frame_label(last) if bad else '', 'frames': len(ok),
            'uniform': sum(1 for v in ok if v['uniform']), 'color': last.get('color') or ''}


def camera_frame_step(bad_count: int, hw_decode) -> str:
    """연속 단색 횟수 → 이번에 할 일: '' · 'restart'(카메라 다시 열기) · 'hw_off'(하드웨어 디코딩 끄기 — 다시 열린다).
    hw_decode: 그 소스의 하드웨어 디코딩이 켜져 있나(True) · 꺼짐(False) · 모름(None)."""
    n = int(bad_count or 0)
    if n < FRAME_GRACE:
        return ''
    if n == FRAME_GRACE:
        return 'restart'
    if n == FRAME_HW_OFF_AT:
        return 'hw_off' if hw_decode is True else 'restart'
    if n > FRAME_HW_OFF_AT and (n - FRAME_HW_OFF_AT) % FRAME_RETRY_EVERY == 0:
        return 'restart'
    return ''


def transition_line(before: str, after: str, health: dict) -> str:
    """문제가 생기거나 풀렸을 때 남길 로그 한 줄. 바뀐 게 없으면 ''."""
    if before == after:
        return ''
    nums = (f"드롭 {health.get('net_drop_pct', 0)}% · 혼잡 {health.get('congestion', 0)} · "
            f"인코딩 밀림 {health.get('encode_skip_pct', 0)}% · {health.get('kbps', 0)}kbps · CPU {health.get('cpu', 0)}%")
    if after:
        return f"⚠️ 방송 상태: {health.get('text') or after} [{nums}]"
    return f"✅ 방송 상태 정상으로 돌아옴 (전: {_SHORT.get(before, before)}) [{nums}]"

# ── 방송 화면 문제 알림 (2026-12-25 · 사용자 "PSA에서 리그 라이브 가끔 검은색화면으로 전환돼" → "푸시 알림 만들어줘") ──
# 화면이 안 나가는 문제(카메라 화면 깨짐 · 카메라 끊김 · 유튜브 초록 화면)가 ALERT_AFTER_S 넘게 이어지면 한 번 'down',
# 풀리면 한 번 'up'. 서버가 저절로 고치는 짧은 깨짐(카메라 다시 열기 · 약 40초)은 알리지 않는다.
# '재연결 중' 은 그 셋보다 앞서 화면 상태를 가린다 — 그동안은 기다린다(풀린 것으로 치지 않는다).
ALERT_ISSUES = ('output', 'camera', 'frame')
ALERT_AFTER_S = 60


def alert_step(mem: dict, issue: str, now_s: float):
    """감시 한 바퀴의 문제(issue) → 보낼 것 None 또는 (kind 'down'|'up', 문제, 이어진 분).
    mem = {'since': 시작 초|None, 'sent': 알린 문제|'' , 'issue': 지금 문제} — 이 함수가 고친다."""
    issue = issue or ''
    if issue in ALERT_ISSUES:
        if mem.get('since') is None:
            mem['since'] = now_s
        mem['issue'] = issue
        if not mem.get('sent') and now_s - mem['since'] >= ALERT_AFTER_S:
            mem['sent'] = issue
            return ('down', issue, int(round((now_s - mem['since']) / 60.0)))
        return None
    if issue == 'reconnecting':
        return None
    out = None
    if mem.get('sent'):
        out = ('up', mem['sent'], int(round((now_s - (mem['since'] if mem.get('since') is not None else now_s)) / 60.0)))
    mem.update({'since': None, 'sent': '', 'issue': ''})
    return out
