#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
교회 행사 영상 자동 정리·구성 프로그램 (시범판)

  1) organize : 받은 자료를 날짜(1일차, 2일차…) 또는 받은 폴더 이름(행사/주제)별로 복사·정리
  2) sort     : 각 폴더에서 중복·흐림·저화질 자료를 _제외로 빼고,
                가로_근접 / 가로_전체 / 세로 / 영상_가로 / 영상_세로 로 분류
  -- (사람이 폴더를 열어 확인: 잘못 분류된 건 옮기고, 행사와 무관한 건 _제외로) --
  3) build    : 기본 프레임 규칙대로 샷 구성 → 프리미어용 XML, 순서표 CSV,
                스토리보드 이미지, (선택) 미리보기 MP4 생성

  python church_auto_edit.py organize 받은자료 수련회2026
  python church_auto_edit.py sort  수련회2026            (모든 하위 폴더)
  python church_auto_edit.py build 수련회2026 --preview  (모든 하위 폴더)
  python church_auto_edit.py all   받은자료 수련회2026 --preview   (사람 확인 없이 한 번에)

필요: Python 3.9+, pip install -r requirements.txt  (opencv는 4.x — 5.x엔 얼굴인식이 빠짐)
"""
import argparse, csv, datetime as dt, json, math, re, shutil, subprocess, sys
from pathlib import Path
from urllib.parse import quote
from xml.sax.saxutils import escape

import numpy as np
from PIL import Image, ImageOps, ImageDraw, ImageFont

try:
    import pillow_heif
    pillow_heif.register_heif_opener()
except ImportError:
    pass
try:
    import cv2
except ImportError:
    cv2 = None

# ============================ 설정 (여기만 바꾸면 됨) ============================
W, H = 1920, 1080          # 시퀀스 해상도
TIMEBASE, NTSC = 30, True  # 29.97fps. 30fps 정수면 NTSC=False
FADE = 13                  # 페이드 인/아웃 길이 & 사진 간 등장 간격 (프레임)
STILL = 90                 # 스틸 이미지 지속시간 (3초)
SECTION_SHOTS = 3          # 연속샷 하나에 들어가는 샷 수 (3 → 가로 12장 / 세로 9장)
SINGLE_EVERY = 0           # 0 = 한장샷 최소(첫 샷·남은 영상만). N이면 연속샷 N개마다 한장샷 1개 + 같은 종류가 붙는 곳에도
OPEN_WITH_SINGLE = True    # 첫 샷을 한장샷(전체/풍경)으로 시작
GAP = 0                    # 분할 칸 사이 여백(px)
# 사분면 번호(수학식: 1=우상, 2=좌상, 3=좌하, 4=우하) → (열, 행)
QUAD_POS = {1: (1, 0), 2: (0, 0), 3: (0, 1), 4: (1, 1)}
GRID4_ORDER = [2, 1, 3, 4]  # 가로4장 등장 순서 (좌상→우상→좌하→우하)
VIDEO_QUADRANT = 1          # 가로 연속샷에서 영상이 1개일 때 차지할 사분면
VIDEO_PAIR = True           # 가로 연속샷에 영상 2개를 대칭으로 배치하는 것 허용
VIDEO_PAIRS = [(2, 4), (1, 3)]  # 영상 2개일 때 자리 (섹션마다 번갈아 사용)
VIDEO_EXIT = "last"        # 연속샷 영상 퇴장: "first"=사진보다 먼저, "last"=사진보다 나중 (등장은 항상 영상 먼저)
LETTERBOX = 2.35            # 단독샷 위아래 검은 여백 비율 (영화 비율). 0이면 여백 없음
CAPTION = True              # 세션 첫 단독샷에 세션 자막(1일차 …) 넣기
CAPTION_POS = "하단 왼쪽"    # 상단/하단 + 왼쪽/중앙/오른쪽
CAPTION_SIZE = 58           # 자막 글자 크기(px, 1080p 기준)
CAPTION_FONT = ""           # 자막 글꼴 파일 경로 ("" = 기본: 맑은 고딕 굵게 등)
CAPTION_SPACING = 0         # 자간(px, 1080p 기준). 음수면 좁게
CAPTION_DX = 0              # 위치 미세 조정: 가로(px, +면 오른쪽)
CAPTION_DY = 0              # 위치 미세 조정: 세로(px, +면 아래)
CAPTION_COLOR = "#ffffff"   # 자막 색
CAPTION_SHADOW = False      # 자막 그림자
CAPTION_SEC = 3.0             # 자막 길이(초). 한장샷·연속샷 상관없이 모든 자막에 똑같이 (샷마다 text_sec로 따로 정할 수 있음)
CAPTION_TEXTS = {}          # 폴더별 자막 글자 바꾸기 {"1일차": "첫째 날 · 여는 예배"} (없으면 폴더 이름)
# 전환 효과 (TRANSITIONS 표의 이름). 등장·퇴장 = 칸/한장샷이 나타나고 사라질 때, 교체 = 연속샷 칸 안에서 사진이 바뀔 때
# '폴더 이름 그대로' 방식에서 하위 폴더에 안 들어 있는(받은 자료 폴더 바로 아래) 파일 처리
#   "breather" = 카테고리 상관없이 모든 영상 중간중간에 환기·전환용 한장샷으로 한 번씩
#   "date"     = 촬영 날짜가 같은 폴더로 넣기 (예전 방식)
LOOSE_MODE = "breather"
BREATHER = "_환기용"
TRANS_IN = "디졸브 (기본)"
TRANS_CHANGE = "디졸브 (기본)"
GRID3_ORDER = [0, 1, 2]     # 세로3장 등장 순서 (왼→오)
VIDEO_COLUMN = 1            # 세로 연속샷에서 영상이 차지할 칸 (1=가운데, 항상 중앙)
KB_ZOOM = 1.12              # 한장샷 줌 배율
SINGLE_RENDER = 1.5         # 한장샷 이미지를 시퀀스의 몇 배 해상도로 준비할지 (줌 화질용)
SINGLE_VIDEO_MAX = 150      # 연속샷에 못 들어간 영상을 한장샷으로 쓸 때 최대 길이(프레임)
DAY_START_HOUR = 4          # 새벽 4시 전 촬영분은 전날로 침
DUP_HAMMING = 5             # 중복 판정 민감도 (작을수록 엄격)
BURST_SEC = 600             # 이 시간(초) 안에 찍힌 사진끼리 '비슷한 컷'인지 비교
SCENE_SIM = 0.85            # 장면 유사도(AI, 0~1). 이 이상 + 같은 사람이면 비슷한 컷
SCENE_SIM_NOFACE = 0.93     # 얼굴 없는 사진(풍경 등)은 이 이상이면 비슷한 컷
SAME_FACE = 0.45            # 얼굴 유사도(0~1). 이 이상이면 같은 사람 (다른 사람은 보통 0.3 이하)
ZOOM_SEC = 180              # 같은 사람을 가까이/멀리서 찍은 사진인지 비교하는 시간 범위(초)
SHOT_COMP = 0.5             # 얼굴 있는 '비슷한 컷'의 최소 구도 유사도 (같은 아이를 다른 장면에서 찍은 사진은 보통 0.4 이하)
ZOOM_FACE = 0.6             # 가까이/멀리 컷: 얼굴 유사도가 이 이상이어야 같은 사람
ZOOM_INLIERS = 30           # 두 사진에서 같은 지점으로 맞춰지는 특징점이 이만큼 이상이면 같은 장면
BURST_SIM = 0.80            # 썸네일 구도(화면 배치) 유사도 기준 — 얼굴 없는 사진, 또는 AI 모델이 없을 때
AI_FILTER = True            # 내 컴퓨터 안 AI 모델(CLIP)로 주제와 무관한 사진 골라내기
AI_UNRELATED = 0.65         # 무관 판정 기준(0~1). 낮추면 더 많이 걸러냄(행사 사진도 걸릴 수 있음)
GROUP_GAP = 90              # 같은 내용 묶음: 이 시간(초) 안에 이어서 찍힌 사진을 한 덩어리로
GROUP_MERGE = 600           # 이 시간(초) 안의 이웃 덩어리는 장면이 아주 비슷하면 합침
GROUP_MERGE_SIM = 0.85      # 덩어리 합치는 장면 유사도 기준
GROUP_CORE_SIM = 0.80       # 묶음 평균과 이만큼 비슷해야 '확실', 아니면 '불확실'
DARK_MEAN = 22              # 평균 밝기가 이보다 낮으면 '너무 어두움(오촬영)'
BLUR_REL = 0.30             # 폴더 평균 선명도 대비 이 비율 미만이면 흐림
MIN_LONG_SIDE = 1000        # 긴 변이 이보다 작으면 저화질
CLOSE_FACE_RATIO = 0.09     # 얼굴 폭이 사진 폭의 9% 이상이면 '근접'
PREVIEW_W = 960             # 미리보기 해상도(가로)
FINAL_CRF = 18              # 최종 MP4 화질 (낮을수록 고화질·큰 파일)
# ===============================================================================

IMG_EXT = {".jpg", ".jpeg", ".png", ".heic", ".heif", ".webp", ".tif", ".tiff"}
VID_EXT = {".mp4", ".mov", ".m4v", ".avi", ".mts", ".mkv"}
DIRS = {"H_close": "가로_근접", "H_wide": "가로_전체", "V": "세로",
        "HV": "영상_가로", "VV": "영상_세로", "X": "_제외", "XQ": "_제외_확인필요"}
CACHE = "_분석.json"
FPS = TIMEBASE * 1000 / 1001 if NTSC else TIMEBASE


UNREL_KO = {"a screenshot of a phone screen": "휴대폰 화면 캡처", "a screenshot of a chat app": "채팅 캡처",
            "a screenshot of a computer screen": "컴퓨터 화면 캡처",
            "a photo of a printed document with text": "문서·인쇄물", "a photo of a receipt": "영수증",
            "an internet meme with text": "인터넷 짤", "a blurry accidental photo of the floor": "바닥 오촬영",
            "a completely dark black photo": "검은 화면", "a photo of a QR code": "QR코드",
            "a close-up photo of a product label": "물건 라벨", "a photo of a dog": "강아지",
            "a photo of a cat": "고양이"}
_clip = None


def clip_model():
    """(세션, 관련 임베딩, 무관 임베딩, 무관 문구) — 모델이나 onnxruntime이 없으면 None."""
    global _clip
    if _clip is None:
        _clip = False
        try:
            import onnxruntime as ort
            m, pj = resource_dir() / "clip_vision.onnx", resource_dir() / "clip_prompts.json"
            if not m.exists():
                m, pj = Path(sys.argv[0]).resolve().parent / m.name, Path(sys.argv[0]).resolve().parent / pj.name
            P = json.loads(pj.read_text(encoding="utf-8"))
            so = ort.SessionOptions()
            so.log_severity_level = 3
            sess = ort.InferenceSession(str(m), so, providers=["CPUExecutionProvider"])
            _clip = (sess, np.array(P["rel_emb"], np.float32), np.array(P["unrel_emb"], np.float32), P["unrelated"])
        except Exception as e:
            log(f"  ※ AI 사진 판별 모델을 못 불러와서 '주제 무관' 걸러내기는 건너뜀 ({e.__class__.__name__})")
    return _clip or None


def clip_unrelated(e):
    """CLIP 임베딩 → (무관 확률, 가장 가까운 무관 문구)."""
    sess, R, U, labels = clip_model()
    e = np.asarray(e, np.float32)
    lg = 100 * np.concatenate([R @ e, U @ e])
    ex = np.exp(lg - lg.max())
    return float(ex[len(R):].sum() / ex.sum()), labels[int(np.argmax(U @ e))]


def clip_embed(im):
    """사진 → 정규화된 CLIP 임베딩(512)."""
    sess = clip_model()[0]
    im = im.copy()
    im.thumbnail((640, 640))
    w, h = im.size
    sc = 224 / min(w, h)
    im = im.resize((max(224, round(w * sc)), max(224, round(h * sc))), Image.BICUBIC)
    w, h = im.size
    l, t = (w - 224) // 2, (h - 224) // 2
    a = np.asarray(im.crop((l, t, l + 224, t + 224)), np.float32) / 255
    a = (a - [0.48145466, 0.4578275, 0.40821073]) / [0.26862954, 0.26130258, 0.27577711]
    e = sess.run(None, {"pixel_values": a.transpose(2, 0, 1)[None].astype(np.float32)})[0][0]
    e = e / (np.linalg.norm(e) + 1e-9)
    return [round(float(v), 4) for v in e]


def apply_settings(fade=None, still_sec=None, section_shots=None, single_every=None, fps=None,
                   video_quadrant=None, video_pair=None, video_exit=None, letterbox=None,
                   caption=None, caption_pos=None, ai_filter=None, ai_level=None, caption_style=None,
                   trans_in=None, trans_change=None, loose_mode=None):
    """GUI에서 바꾼 설정 반영. fps: '29.97' | '30' | '24' | '25' | '59.94' | '60'
    caption_style: dict(font, size, spacing, dx, dy, color, shadow, sec, texts)"""
    global FADE, STILL, SECTION_SHOTS, SINGLE_EVERY, TIMEBASE, NTSC, FPS, VIDEO_QUADRANT, VIDEO_PAIR
    global VIDEO_EXIT, LETTERBOX, CAPTION, CAPTION_POS, AI_FILTER, AI_UNRELATED
    global CAPTION_FONT, CAPTION_SIZE, CAPTION_SPACING, CAPTION_DX, CAPTION_DY, CAPTION_COLOR, CAPTION_SHADOW
    global CAPTION_TEXTS, CAPTION_SEC, TRANS_IN, TRANS_CHANGE, LOOSE_MODE
    if loose_mode in ("breather", "date"):
        LOOSE_MODE = loose_mode
    if caption_style:
        cs = caption_style
        CAPTION_FONT = cs.get("font", CAPTION_FONT) or ""
        CAPTION_SIZE = int(cs.get("size", CAPTION_SIZE))
        CAPTION_SPACING = int(cs.get("spacing", CAPTION_SPACING))
        CAPTION_DX, CAPTION_DY = int(cs.get("dx", CAPTION_DX)), int(cs.get("dy", CAPTION_DY))
        CAPTION_COLOR = cs.get("color", CAPTION_COLOR) or "#ffffff"
        CAPTION_SHADOW = bool(cs.get("shadow", CAPTION_SHADOW))
        CAPTION_SEC = float(cs.get("sec", CAPTION_SEC) or 3.0)
        CAPTION_TEXTS = dict(cs.get("texts", CAPTION_TEXTS) or {})
    if trans_in in TRANSITIONS or trans_in == RANDOM_FX:
        TRANS_IN = trans_in
    if trans_change in TRANSITIONS or trans_change == RANDOM_FX:
        TRANS_CHANGE = trans_change
    if ai_filter is not None:
        AI_FILTER = bool(ai_filter)
    if ai_level is not None:
        AI_UNRELATED = float(ai_level)
    if video_pair is not None:
        VIDEO_PAIR = bool(video_pair)
    if video_exit is not None:
        VIDEO_EXIT = video_exit
    if letterbox is not None:
        LETTERBOX = float(letterbox)
    if caption is not None:
        CAPTION = bool(caption)
    if caption_pos is not None:
        CAPTION_POS = caption_pos
    if fps is not None:
        f = float(fps)
        TIMEBASE, NTSC = (round(f * 1001 / 1000), True) if abs(f - round(f)) > 0.01 else (int(round(f)), False)
        FPS = TIMEBASE * 1000 / 1001 if NTSC else TIMEBASE
    if fade is not None:
        FADE = int(fade)
    if still_sec is not None:
        STILL = int(round(float(still_sec) * TIMEBASE))
    if section_shots is not None:
        SECTION_SHOTS = int(section_shots)
    if single_every is not None:
        SINGLE_EVERY = int(single_every)
    if video_quadrant is not None:
        VIDEO_QUADRANT = int(video_quadrant)


LOG_SINK = None   # GUI가 여기에 함수를 넣으면 화면에 로그가 찍힘


def log(*a):
    msg = " ".join(str(x) for x in a)
    if LOG_SINK:
        LOG_SINK(msg)
    elif sys.stdout:
        print(msg, flush=True)


# ------------------------------- 분석 -------------------------------
def is_media(p):
    return p.is_file() and not p.name.startswith(".") and p.suffix.lower() in IMG_EXT | VID_EXT


def kind_of(p):
    return "video" if p.suffix.lower() in VID_EXT else "image"


def resource_dir():
    """실행 파일(PyInstaller)로 묶였을 때는 내부 임시 폴더, 아니면 이 파일이 있는 폴더."""
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))


def find_ffmpeg():
    try:
        import imageio_ffmpeg          # 실행 파일에 ffmpeg가 함께 들어 있음
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return shutil.which("ffmpeg") or "ffmpeg"


FFMPEG = None
NO_WINDOW = {"creationflags": 0x08000000} if sys.platform == "win32" else {}   # 윈도우에서 검은 창 안 뜨게


def ffmpeg_exe():
    global FFMPEG
    if FFMPEG is None:
        FFMPEG = find_ffmpeg()
    return FFMPEG


def ffprobe(p):
    """ffmpeg -i 출력에서 해상도·회전·길이·촬영시각을 읽음 (ffprobe 없이)."""
    import re
    try:
        r = subprocess.run([ffmpeg_exe(), "-hide_banner", "-i", str(p)], capture_output=True,
                           encoding="utf-8", errors="replace", **NO_WINDOW)
    except OSError:
        return None
    txt = r.stderr
    m = re.search(r"Stream #\S+.*?Video: .*?, (\d{2,5})x(\d{2,5})[ ,\[]", txt)
    if not m:
        return None
    w, h = int(m.group(1)), int(m.group(2))
    rot = 0
    m2 = re.search(r"rotation of (-?[\d.]+) degrees", txt) or re.search(r"rotate\s*:\s*(-?\d+)", txt)
    if m2:
        rot = int(round(float(m2.group(1))))
    if abs(rot) % 180 == 90:
        w, h = h, w
    dur = 0.0
    m3 = re.search(r"Duration: (\d+):(\d+):([\d.]+)", txt)
    if m3:
        dur = int(m3.group(1)) * 3600 + int(m3.group(2)) * 60 + float(m3.group(3))
    t = None
    m4 = re.search(r"creation_time\s*:\s*(\S+)", txt)
    if m4:
        try:
            t = dt.datetime.fromisoformat(m4.group(1).replace("Z", "+00:00"))
            t = t.astimezone().replace(tzinfo=None) if t.tzinfo else t
            if t.year < 2000:
                t = None
        except ValueError:
            t = None
    return dict(w=w, h=h, dur=dur, time=t)


def exif_time(im):
    try:
        ex = im.getexif()
        s = ex.get_ifd(0x8769).get(36867) or ex.get(306)
        return dt.datetime.strptime(str(s).strip()[:19], "%Y:%m:%d %H:%M:%S") if s else None
    except Exception:
        return None


_NAME_TIME = None


def name_time(p):
    """파일 이름 속 날짜·시각 (예: 20261030_103406, IMG_20261030_103406, KakaoTalk_20261030_103406123,
    Screenshot_2026-10-30-10-34-06, 2026-10-30 10.34.06). 시각이 없으면 그날 정오."""
    import re
    global _NAME_TIME
    if _NAME_TIME is None:
        _NAME_TIME = re.compile(r"(?<!\d)(20\d{2})[-_.]?(0[1-9]|1[0-2])[-_.]?(0[1-9]|[12]\d|3[01])"
                                r"(?:[ _\-T.]?([01]\d|2[0-3])[-_.:]?([0-5]\d)[-_.:]?([0-5]\d))?")
    for m in _NAME_TIME.finditer(Path(p).stem):
        try:
            y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
            if m.group(4):
                return dt.datetime(y, mo, d, int(m.group(4)), int(m.group(5)), int(m.group(6)))
            return dt.datetime(y, mo, d, 12, 0, 0)
        except ValueError:
            continue
    return None


def fallback_time(p):
    """촬영 정보가 없을 때: 파일 이름의 날짜 → 없으면 파일 수정 시각."""
    return name_time(p) or dt.datetime.fromtimestamp(Path(p).stat().st_mtime)


_face = None


def detect_faces(im):
    """얼굴 위치 (정규화된 cx, cy, w, h) 목록. OpenCV 없으면 빈 목록."""
    global _face
    if cv2 is None or _face is False or not hasattr(cv2, "CascadeClassifier"):
        return []
    if _face is None:
        name = "haarcascade_frontalface_default.xml"
        cands = [resource_dir() / name, Path(sys.argv[0]).resolve().parent / name]
        if hasattr(cv2, "data"):
            cands.insert(0, Path(cv2.data.haarcascades) / name)
        _face = False
        for c in cands:
            if c.exists():
                clf = cv2.CascadeClassifier(str(c))
                if not clf.empty():
                    _face = clf
                    break
        if _face is False:
            log(f"  ※ 얼굴 인식 파일({name})을 못 찾음 → 가로 사진은 전부 '가로_전체'로 분류. "
                "이 파일을 프로그램 옆에 두면 됨")
            return []
    g = im.convert("L")
    g.thumbnail((900, 900))
    a = np.asarray(g)
    found = _face.detectMultiScale(a, scaleFactor=1.1, minNeighbors=6,
                                   minSize=(max(20, a.shape[1] // 40),) * 2)
    gw, gh = g.size
    return [((x + w / 2) / gw, (y + h / 2) / gh, w / gw, h / gh) for (x, y, w, h) in found]


_eye = None


def eyes_open(im, faces):
    """얼굴마다 눈이 보이는지(뜬 눈) 검사 → 눈이 2개 잡힌 얼굴 수. OpenCV 없으면 None."""
    global _eye
    if not faces or cv2 is None or _eye is False or not hasattr(cv2, "CascadeClassifier"):
        return None
    if _eye is None:
        name = "haarcascade_eye.xml"
        cands = [resource_dir() / name, Path(sys.argv[0]).resolve().parent / name]
        if hasattr(cv2, "data"):
            cands.insert(0, Path(cv2.data.haarcascades) / name)
        _eye = False
        for c in cands:
            if c.exists():
                clf = cv2.CascadeClassifier(str(c))
                if not clf.empty():
                    _eye = clf
                    break
        if _eye is False:
            return None
    g = np.asarray(im.convert("L"))
    H0, W0 = g.shape
    n = 0
    for cx, cy, fw, fh in faces:
        x0, y0 = int((cx - fw / 2) * W0), int((cy - fh / 2) * H0)
        x1, y1 = int((cx + fw / 2) * W0), int((cy) * H0)          # 얼굴 위쪽 절반
        roi = g[max(0, y0):max(0, y1), max(0, x0):max(0, x1)]
        if roi.shape[0] < 12 or roi.shape[1] < 24:
            continue
        if roi.shape[1] > 300:
            sc = 300 / roi.shape[1]
            roi = cv2.resize(roi, (300, max(12, int(roi.shape[0] * sc))))
        found = _eye.detectMultiScale(roi, scaleFactor=1.1, minNeighbors=5,
                                      minSize=(max(6, roi.shape[1] // 8),) * 2)
        if len(found) >= 2:
            n += 1
    return n


_fid = None


def face_ids(im):
    """얼굴 인식(YuNet 검출 + SFace 특징) → 큰 얼굴 순 최대 3개 [얼굴폭비율, 특징128]. 모델 없으면 None."""
    global _fid
    if cv2 is None or _fid is False or not hasattr(cv2, "FaceDetectorYN"):
        return None
    if _fid is None:
        _fid = False
        for base in (resource_dir(), Path(sys.argv[0]).resolve().parent):
            d, r = base / "face_detect_yunet.onnx", base / "face_recog_sface.onnx"
            if d.exists() and r.exists():
                try:
                    _fid = (cv2.FaceDetectorYN.create(str(d), "", (320, 320), 0.8, 0.3, 5000),
                            cv2.FaceRecognizerSF.create(str(r), ""))
                except Exception:
                    _fid = False
                break
        if _fid is False:
            log("  ※ 얼굴 인식 모델을 못 찾아서 '같은 사람' 비교 없이 구도만으로 비슷한 컷을 판단")
            return None
    det, rec = _fid
    small = im.copy()
    small.thumbnail((1280, 1280))
    bgr = cv2.cvtColor(np.asarray(small), cv2.COLOR_RGB2BGR)
    det.setInputSize((bgr.shape[1], bgr.shape[0]))
    _, faces = det.detect(bgr)
    out = []
    if faces is not None:
        for fc in sorted(faces, key=lambda r: -r[2] * r[3])[:3]:
            if fc[2] / bgr.shape[1] < 0.02:
                continue
            ft = rec.feature(rec.alignCrop(bgr, fc)).flatten()
            ft = ft / (np.linalg.norm(ft) + 1e-9)
            out.append([round(float(fc[2] / bgr.shape[1]), 4), [round(float(v), 4) for v in ft]])
    return out


def signature(im):
    """구도 비교용 작은 흑백 썸네일(24x24, 평균0·분산1로 정규화)."""
    g = np.asarray(im.convert("L").resize((24, 24), Image.BILINEAR), dtype=np.float32)
    g = (g - g.mean()) / (g.std() + 1e-6)
    return [round(float(v), 3) for v in g.flatten()]


def analyze(p):
    if kind_of(p) == "video":
        info = ffprobe(p) or dict(w=1920, h=1080, dur=0, time=None)
        t = info["time"] or fallback_time(p)
        return dict(kind="video", w=info["w"], h=info["h"], dur=info["dur"], time=t.isoformat())
    with Image.open(p) as raw:
        t = exif_time(raw) or fallback_time(p)
        im = ImageOps.exif_transpose(raw).convert("RGB")
    w, h = im.size
    g = im.convert("L")
    g.thumbnail((512, 512))
    a = np.asarray(g, dtype=np.float32)
    lap = -4 * a[1:-1, 1:-1] + a[:-2, 1:-1] + a[2:, 1:-1] + a[1:-1, :-2] + a[1:-1, 2:]
    d = np.asarray(im.convert("L").resize((9, 8), Image.LANCZOS), dtype=np.int16)
    bits = (d[:, 1:] > d[:, :-1]).flatten()
    faces = detect_faces(im)
    return dict(kind="image", w=w, h=h, time=t.isoformat(), sharp=float(lap.var()),
                hash=int("".join("1" if b else "0" for b in bits), 2), faces=faces,
                eyes=eyes_open(im, faces), sig=signature(im), bright=float(a.mean()))


def load_cache(folder):
    f = folder / CACHE
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


def save_cache(folder, c):
    (folder / CACHE).write_text(json.dumps(c, ensure_ascii=False, indent=1), encoding="utf-8")


def unique_dest(d, name):
    p = d / name
    i = 2
    while p.exists():
        p = d / f"{Path(name).stem}_{i}{Path(name).suffix}"
        i += 1
    return p


# ------------------------- 1. 카테고리별 정리 -------------------------
UNSURE = "_날짜확인필요"

# ------------------------------- 월·행사별 (두 단계 폴더) -------------------------------
# 받은 자료가 '01월/목장 대심방/사진' 구조면 결과 폴더는 '01월__목장 대심방' 하나로 만들고, 이름에서 월과 행사를 다시 읽음
GROUP_SEP = "__"
NO_EVENT = "기타"               # 월 폴더 바로 안에 있던 파일 (행사 이름 자막 없음, 그 달의 맨 뒤)


def split_cat(name):
    """결과 폴더 이름 → (월, 행사). 한 단계 폴더면 (None, 이름)."""
    g, sep, ev = str(name).partition(GROUP_SEP)
    return (g, ev) if sep and g and ev and not g.startswith("_") else (None, str(name))


def group_title(g):
    """오른쪽 위에 나올 글자: 01월 → 1월."""
    return re.sub(r"^0+(?=\d)", "", g.strip())


def folder_title(name):
    """폴더의 제목 자막: 편집에서 정한 글자 → 행사 이름(앞의 정렬용 번호 '1. '은 뺌) → 폴더 이름."""
    if CAPTION_TEXTS.get(name):
        return CAPTION_TEXTS[name]
    g, ev = split_cat(name)
    if g is None:
        return name
    return "" if ev == NO_EVENT else re.sub(r"^\d+\.\s+", "", ev)


def month_starts(names):
    """영상 순서대로 놓인 폴더 이름 → {폴더 이름: 월 글자}. 월이 새로 시작되는 폴더만."""
    out, prev = {}, None
    for n in names:
        g = split_cat(n)[0]
        if g and g != prev:
            out[n] = group_title(g)
        prev = g
    return out


def looks_monthly(src):
    """받은 자료가 '월 폴더 › 행사 폴더' 구조인지."""
    try:
        subs = [p for p in Path(src).iterdir() if p.is_dir() and not p.name.startswith((".", "_"))]
        months = [p for p in subs if re.match(r"^\s*(\d{4}\s*년\s*)?\d{1,2}\s*월", p.name)]
        return bool(months) and len(months) * 2 > len(subs) and any(
            q.is_dir() and not q.name.startswith(".") for p in months for q in p.iterdir())
    except OSError:
        return False


ORIGIN_FILE = "_원본기록.json"     # 파일마다 받은 자료의 어느 폴더에서 왔는지 (행사 나누기에 씀)


def load_origins(root):
    """{결과 폴더 이름: {파일 이름: 받은 자료 경로}}. 예전 결과 폴더는 _정리기록.csv에서 읽음."""
    root, out = Path(root), {}
    try:
        with open(root / "_정리기록.csv", newline="", encoding="utf-8-sig") as f:
            for row in list(csv.reader(f))[1:]:
                if len(row) >= 4:
                    out.setdefault(row[1], {})[row[3]] = row[0]
    except Exception:
        pass
    try:
        for cat, names in json.loads((root / ORIGIN_FILE).read_text(encoding="utf-8")).items():
            out.setdefault(cat, {}).update(names)
    except Exception:
        pass
    return out


def cmd_organize(src, out, by="date", label_fmt="{n}일차"):
    """label_fmt: {n}=일차 번호, {m}=월, {d}=일, {date}=YYYY-MM-DD"""
    src, out = Path(src), Path(out)
    files = sorted(p for p in src.rglob("*") if is_media(p))
    if not files:
        sys.exit(f"{src} 에 사진/영상이 없습니다.")
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    day = lambda t: (t - dt.timedelta(hours=DAY_START_HOUR)).date()
    if by == "date":
        times = {p: shot_time(p) for p in files}
        sure_days = {day(t) for t, ok in times.values() if ok}
        days = sorted({day(t) for t, ok in times.values() if ok or not sure_days or day(t) in sure_days})
        label = {d: label_fmt.format(n=i, m=d.month, d=d.day, date=d.isoformat()) for i, d in enumerate(days, 1)}
        for p in files:
            d = day(times[p][0])
            # 촬영 정보도 이름 속 날짜도 없고, 파일 날짜가 행사 날짜와 안 맞으면 → 사람이 확인
            rows.append((p, label.get(d, UNSURE), d.isoformat()))
    else:  # folder: 보낸 사람이 만든 첫 번째 하위 폴더 이름 = 행사/주제
        loose = []
        when = {}
        for p in files:
            rel = p.relative_to(src).parts
            if len(rel) > 1 and by == "folder2":      # 월/행사/… → '월__행사'
                rows.append((p, rel[0] + GROUP_SEP + (rel[1] if len(rel) > 2 else NO_EVENT), ""))
            elif len(rel) > 1:
                rows.append((p, rel[0], ""))
            else:
                loose.append(p)
        if loose and rows and LOOSE_MODE == "breather":
            # 폴더 밖 파일 → 환기용: 카테고리 상관없이 모든 영상 중간중간에 한 번씩 들어감
            for p in loose:
                rows.append((p, BREATHER, ""))
            log(f"  폴더 밖 파일 {len(loose)}개 → {BREATHER} (모든 영상 중간에 환기·전환용으로)")
            loose = []
        if loose:
            # 폴더 밖에 흩어진 파일 → 촬영 날짜가 같은 폴더로 (같은 날 폴더가 여럿이면 시각이 가장 가까운 폴더)
            def when_of(p):
                if p not in when:
                    when[p] = shot_time(p)
                return when[p]
            spans = {}
            for p, cat, _ in rows:
                t, ok = when_of(p)
                if ok:
                    spans.setdefault(cat, []).append(t)
            for p in loose:
                t, ok = when_of(p)
                cand = [(min(abs((t - x).total_seconds()) for x in ts), c)
                        for c, ts in spans.items() if any(day(x) == day(t) for x in ts)]
                cat = min(cand)[1] if cand else ("기타" if ok else UNSURE)
                rows.append((p, cat, day(t).isoformat()))
                log(f"  폴더 밖 파일 {p.name} → {cat}")
    log_rows = []
    for p, cat, d in rows:
        dest_dir = out / cat
        dest_dir.mkdir(exist_ok=True)
        dest = unique_dest(dest_dir, p.name)
        shutil.copy2(p, dest)
        log_rows.append([str(p), cat, d, dest.name])
    origins = load_origins(out)
    for orig, cat, _, name in log_rows:
        origins.setdefault(cat, {})[name] = orig
    (out / ORIGIN_FILE).write_text(json.dumps(origins, ensure_ascii=False), encoding="utf-8")
    with open(out / "_정리기록.csv", "w", newline="", encoding="utf-8-sig") as f:
        csv.writer(f).writerows([["원본", "카테고리", "날짜", "파일명"]] + log_rows)
    cats = sorted({r[1] for r in rows}, key=natural_key)
    for c in cats:
        log(f"  {c}: {sum(1 for r in rows if r[1] == c)}개")
    if UNSURE in cats:
        log(f"  ※ 촬영 날짜를 알 수 없는 파일은 {UNSURE} 폴더에 모았습니다. 맞는 폴더로 옮겨 주세요.")
    return [out / c for c in cats if c != UNSURE]


def shot_time(p):
    """(촬영 시각, 믿을 만한지). 사진 정보/영상 정보 → 파일 이름 날짜 → 파일 수정 시각(믿기 어려움)."""
    t = None
    try:
        if kind_of(p) == "video":
            info = ffprobe(p)
            t = info and info["time"]
        else:
            with Image.open(p) as im:
                t = exif_time(im)
    except Exception:
        t = None
    t = t or name_time(p)
    if t:
        return t, True
    return dt.datetime.fromtimestamp(p.stat().st_mtime), False


def analyze_time_only(p):
    return shot_time(p)[0].isoformat()


def natural_key(s):
    import re
    return [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", str(s))]


# ------------------- 2. 선별(중복/흐림/저화질) + 분류 -------------------
def content_groups(items):
    """같은 날 연속으로 찍힌 같은 내용(순서) 사진 묶기. items: [(이름, 분석정보)] (CLIP 있는 사진).
    반환: {이름: (묶음번호, 확실여부)}. 2장 이상인 묶음만."""
    items = sorted(items, key=lambda x: x[1]["time"])
    t = {n: dt.datetime.fromisoformat(a["time"]) for n, a in items}
    bursts = []
    for n, a in items:
        if bursts and (t[n] - t[bursts[-1][-1][0]]).total_seconds() <= GROUP_GAP:
            bursts[-1].append((n, a))
        else:
            bursts.append([(n, a)])

    def cent(b):
        c = np.mean([np.asarray(a["clip"]) for _, a in b], 0)
        return c / (np.linalg.norm(c) + 1e-9)
    merged = []
    for b in bursts:
        if merged:
            prev = merged[-1]
            gap = (t[b[0][0]] - t[prev[-1][0]]).total_seconds()
            if gap <= GROUP_MERGE and float(cent(prev) @ cent(b)) >= GROUP_MERGE_SIM:
                merged[-1] = prev + b
                continue
        merged.append(b)
    out, gno = {}, 0
    for g in merged:
        if len(g) < 2:
            continue
        gno += 1
        c = cent(g)
        for n, a in g:
            out[n] = (gno, float(np.asarray(a["clip"]) @ c) >= GROUP_CORE_SIM)
    return out


def similar_shot(a, b):
    """같은 사람이 같은 구도로 찍힌 사진인지. 구도가 같아도 사람이 다르면 False."""
    if (a["w"] >= a["h"]) != (b["w"] >= b["h"]):
        return False
    fa, fb = a.get("fid"), b.get("fid")
    if a.get("clip") and b.get("clip") and fa is not None and fb is not None:
        scene = float(np.dot(a["clip"], b["clip"]))
        if fa and fb:
            same = float(np.dot(fa[0][1], fb[0][1])) >= SAME_FACE        # 가장 큰 얼굴이 같은 사람?
            # 아이들 얼굴은 서로 비슷하게 나와서, 화면 배치(구도)도 비슷해야 같은 컷으로 봄
            # (구도가 바뀐 가까이/멀리 컷은 same_person_zoom 이 특징점으로 따로 확인)
            sa, sb = a.get("sig"), b.get("sig")
            comp = float(np.dot(np.asarray(sa), np.asarray(sb)) / len(sa)) if sa and sb else 0
            return same and scene >= SCENE_SIM and abs(len(fa) - len(fb)) <= 1 and comp >= SHOT_COMP
        if fa or fb:
            return False
        # 얼굴 없는 사진(뒷모습·풍경)은 장면도 같고 화면 배치(구도)까지 거의 같아야 함
        sa, sb = a.get("sig"), b.get("sig")
        comp = float(np.dot(np.asarray(sa), np.asarray(sb)) / len(sa)) if sa and sb else 0
        return scene >= SCENE_SIM_NOFACE and comp >= BURST_SIM
    # AI 모델이 없을 때: 썸네일 구도 + 얼굴 위치
    sa, sb = a.get("sig"), b.get("sig")
    if not sa or not sb:
        return False
    sim = float(np.dot(np.asarray(sa), np.asarray(sb)) / len(sa))
    if sim < BURST_SIM:
        return False
    fa, fb = a.get("faces") or [], b.get("faces") or []
    if abs(len(fa) - len(fb)) > 1:
        return False
    if fa and fb:
        ma, mb = max(fa, key=lambda f: f[2]), max(fb, key=lambda f: f[2])
        if abs(ma[0] - mb[0]) > 0.12 or abs(ma[1] - mb[1]) > 0.12:
            return False
        if not 0.7 <= ma[2] / max(mb[2], 1e-6) <= 1.43:
            return False
    elif fa or fb:
        return sim >= BURST_SIM + 0.08
    return True


_ORB = {}


def _orb(path):
    """사진의 특징점(ORB) — 가까이/멀리서 찍은 같은 장면인지 비교용. 이번 실행 동안만 기억."""
    key = str(path)
    if key not in _ORB:
        try:
            with Image.open(path) as im:
                im.draft("L", (1000, 1000))
                im = ImageOps.exif_transpose(im).convert("L")
                im.thumbnail((900, 900))
                g = np.asarray(im)
            orb = cv2.ORB_create(2000)
            kp, des = orb.detectAndCompute(g, None)
            _ORB[key] = (np.float32([k.pt for k in kp]) if kp else None, des, g.shape)
        except Exception:
            _ORB[key] = (None, None, None)
    return _ORB[key]


def zoom_match(pa, pb):
    """두 사진이 같은 장면을 가까이/멀리서(또는 거의 같은 자리에서) 찍은 것인지.
    한 사진이 다른 사진의 일부를 확대한 모양으로 특징점이 맞으면 (맞은 수, 비율, 배율)을 돌려줌."""
    if cv2 is None:
        return None
    ka, da, sa = _orb(pa)
    kb, db, sb = _orb(pb)
    if da is None or db is None or len(da) < 50 or len(db) < 50:
        return None
    m = cv2.BFMatcher(cv2.NORM_HAMMING).knnMatch(da, db, k=2)
    good = [x[0] for x in m if len(x) == 2 and x[0].distance < 0.75 * x[1].distance]
    if len(good) < ZOOM_INLIERS:
        return None
    src = ka[[g.queryIdx for g in good]]
    dst = kb[[g.trainIdx for g in good]]
    M, inl = cv2.estimateAffinePartial2D(src, dst, method=cv2.RANSAC, ransacReprojThreshold=6.0)
    if M is None or inl is None:
        return None
    n = int(inl.sum())
    scale = float(math.hypot(M[0, 0], M[1, 0])) * (max(sa) / max(sb))   # 원본 크기 기준 배율 보정
    return n, n / max(1, len(good)), scale


def same_person_zoom(a, b, pa, pb):
    """같은 사람을 같은 구도로 가까이서/멀리서 찍은 사진인지 (사람 다르면 False)."""
    if (a["w"] >= a["h"]) != (b["w"] >= b["h"]):
        return False
    fa, fb = a.get("fid"), b.get("fid")
    if fa and fb:
        # 가까운 사진의 주인공 얼굴이 먼 사진 속 얼굴 중 하나와 같은 사람이어야 함 (양쪽으로 확인)
        best = max(max(float(np.dot(fa[0][1], f[1])) for f in fb), max(float(np.dot(fb[0][1], f[1])) for f in fa))
        if best < ZOOM_FACE:
            return False
        if a.get("clip") and b.get("clip") and float(np.dot(a["clip"], b["clip"])) < 0.70:
            return False
        r = zoom_match(pa, pb)
        return bool(r and r[0] >= ZOOM_INLIERS * 2 and r[1] >= 0.3)
    if fa or fb:
        return False
    # 얼굴 없는 사진은 더 엄격하게
    if a.get("clip") and b.get("clip") and float(np.dot(a["clip"], b["clip"])) < 0.85:
        return False
    r = zoom_match(pa, pb)
    return bool(r and r[0] >= ZOOM_INLIERS * 2 and r[1] >= 0.45)


def cmd_sort(folder):
    folder = Path(folder)
    cache = load_cache(folder)
    files = [p for p in sorted(folder.iterdir()) if is_media(p)]
    if not files:
        log(f"  {folder.name}: 분류할 새 파일 없음")
        return
    for i, p in enumerate(files, 1):
        old = cache.get(p.name)
        if old is None or (old.get("kind") == "image" and "sig" not in old):
            cache[p.name] = analyze(p)
        if i % 25 == 0:
            log(f"  분석 {i}/{len(files)}")
    imgs = [p for p in files if cache[p.name]["kind"] == "image"]

    # 주제와 무관해 보이는 사진 → _제외_확인필요 (삭제 아님, 사람이 확인)
    suspect = {}
    for p in imgs:
        a = cache[p.name]
        if a.get("bright", 255) < DARK_MEAN:
            suspect[p] = "너무 어두움(오촬영?)"
    # AI 분석 (장면 임베딩 + 얼굴 인식) — 한 번 하면 _분석.json에 저장
    have_clip = bool(imgs) and clip_model() is not None
    todo = [p for p in imgs if (have_clip and "clip" not in cache[p.name]) or "fid" not in cache[p.name]]
    if todo:
        log(f"  AI로 사진 내용·얼굴 분석 중… ({len(todo)}장)")
    for i, p in enumerate(todo, 1):
        a = cache[p.name]
        try:
            with Image.open(p) as raw:
                im = ImageOps.exif_transpose(raw).convert("RGB")
            if have_clip and "clip" not in a:
                a["clip"] = clip_embed(im)
            if "fid" not in a:
                a["fid"] = face_ids(im)
        except Exception as e:
            log(f"  ※ {p.name} 분석 실패: {e.__class__.__name__}")
            a.setdefault("fid", None)
        if i % 50 == 0:
            log(f"  AI 분석 {i}/{len(todo)}")
    if AI_FILTER and have_clip:
        for p in imgs:
            a = cache[p.name]
            if "clip" not in a:
                continue
            a["ai_pu"], a["ai_top"] = clip_unrelated(a["clip"])
            if a["ai_pu"] >= AI_UNRELATED and p not in suspect:
                suspect[p] = f"주제 무관 의심({UNREL_KO.get(a['ai_top'], a['ai_top'])}, {a['ai_pu']:.0%})"
    reason = dict(suspect)

    # 저화질 / 흐림
    sharp = [cache[p.name]["sharp"] for p in imgs]
    med = float(np.median(sharp)) if sharp else 0
    for p in imgs:
        a = cache[p.name]
        if p in suspect:
            continue
        if max(a["w"], a["h"]) < MIN_LONG_SIDE:
            reason[p] = "저화질"
        elif a["sharp"] < BLUR_REL * med:
            reason[p] = "흐림"
    for p in files:
        if cache[p.name]["kind"] == "video" and cache[p.name]["dur"] < 1.0:
            reason[p] = "너무 짧은 영상"

    # 중복 (비슷한 사진 묶음 중 가장 선명한 것만 남김)
    cand = [p for p in imgs if p not in reason]
    parent = {p: p for p in cand}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for i, a in enumerate(cand):
        for b in cand[i + 1:]:
            if bin(cache[a.name]["hash"] ^ cache[b.name]["hash"]).count("1") <= DUP_HAMMING:
                parent[find(a)] = find(b)
    same_group = {p: find(p) for p in cand}
    # 비슷한 컷: 짧은 시간 안에 같은 방향·비슷한 구도·비슷한 얼굴 배치
    by_time = sorted(cand, key=lambda p: cache[p.name]["time"])
    tparse = {p: dt.datetime.fromisoformat(cache[p.name]["time"]) for p in cand}
    for i, a in enumerate(by_time):
        for b in by_time[i + 1:]:
            if (tparse[b] - tparse[a]).total_seconds() > BURST_SEC:
                break
            if similar_shot(cache[a.name], cache[b.name]):
                parent[find(a)] = find(b)
            elif (tparse[b] - tparse[a]).total_seconds() <= ZOOM_SEC and find(a) != find(b) and \
                    same_person_zoom(cache[a.name], cache[b.name], a, b):     # 가까이/멀리서 찍은 같은 장면
                parent[find(a)] = find(b)
    # 아이폰 원본/편집본 (IMG_1234 ↔ IMG_E1234), 복사본 (IMG_1234 2.jpg, IMG_1234-1.jpg, IMG_1234 (1).jpg)
    # → 같은 사진 → 1장만, 편집본·원래 이름을 남김
    def base_name(p):
        st = p.stem.upper().strip()
        nocopy = re.sub(r"(\s*\(\d+\)|\s+\d{1,2}|-\d{1,2})$", "", st)
        if nocopy == st or not re.search(r"\d{3,}$", nocopy):   # '사진 1', '사진 2' 같은 이름은 그대로
            return st, False
        return nocopy, True
    edited, copies, by_base = set(), set(), {}
    for p in cand:
        st, is_copy = base_name(p)
        if is_copy:
            copies.add(p)
        mt = re.match(r"^IMG_E(\d+)$", st)
        if mt:
            edited.add(p)
            st = f"IMG_{mt.group(1)}"
        by_base.setdefault(st, []).append(p)
    for g in by_base.values():
        for p in g[1:]:
            parent[find(p)] = find(g[0])
    groups = {}
    for p in cand:
        groups.setdefault(find(p), []).append(p)

    def score(p):
        a = cache[p.name]
        nf = len(a.get("faces") or [])
        eyes = (a["eyes"] / nf) if (nf and a.get("eyes") is not None) else 0
        return (p in edited, p not in copies, eyes, a["sharp"], a["w"] * a["h"])
    for g in groups.values():
        if len(g) > 1:
            best = max(g, key=score)
            for p in g:
                if p != best:
                    exact = same_group[p] == same_group[best] and \
                        bin(cache[p.name]["hash"] ^ cache[best.name]["hash"]).count("1") <= DUP_HAMMING
                    reason[p] = f"{'중복' if exact else '비슷한 컷'}({best.name})"

    # 같은 내용 묶음 (남는 사진만, 영상은 가까운 시각의 묶음에 붙임)
    kept = [p for p in imgs if p not in suspect and "clip" in cache[p.name]]   # 비슷한 컷도 묶음 판단엔 씀
    groups = content_groups([(p.name, cache[p.name]) for p in kept])
    for p in files:
        cache[p.name].pop("group", None)
    for n, (g, sure) in groups.items():
        cache[n]["group"] = g if sure else None
    gt = {}
    for n, (g, sure) in groups.items():
        gt.setdefault(g, []).append(dt.datetime.fromisoformat(cache[n]["time"]))
    for p in files:
        a = cache[p.name]
        if a["kind"] == "video" and p not in reason:
            vt = dt.datetime.fromisoformat(a["time"])
            for g, ts in gt.items():
                if min(ts) - dt.timedelta(seconds=GROUP_GAP) <= vt <= max(ts) + dt.timedelta(seconds=GROUP_GAP):
                    a["group"] = g
                    groups[p.name] = (g, True)
                    break
    if groups:
        log(f"  같은 내용 묶음 {len(gt)}개 (확실 {sum(1 for v in groups.values() if v[1])}장, "
            f"불확실 {sum(1 for v in groups.values() if not v[1])}장)")

    rows = []
    for p in files:
        a = cache[p.name]
        if p in suspect:
            cat = "XQ"
        elif p in reason:
            cat = "X"
        elif a["kind"] == "video":
            cat = "HV" if a["w"] >= a["h"] else "VV"
        elif a["w"] < a["h"]:
            cat = "V"
        else:
            big = max((f[2] for f in a["faces"]), default=0)
            cat = "H_close" if big >= CLOSE_FACE_RATIO else "H_wide"
        d = folder / DIRS[cat]
        d.mkdir(exist_ok=True)
        shutil.move(str(p), str(d / p.name))
        g = groups.get(p.name)
        rows.append([p.name, DIRS[cat], reason.get(p, ""),
                     "" if not g else f"묶음{g[0]}" + ("" if g[1] else "(불확실)"),
                     round(a.get("sharp", 0), 1), len(a.get("faces", [])), a["time"]])
    save_cache(folder, cache)
    with open(folder / "_분류결과.csv", "w", newline="", encoding="utf-8-sig") as f:
        csv.writer(f).writerows([["파일", "분류", "제외사유", "내용묶음", "선명도", "얼굴수", "촬영시각"]] + rows)
    cnt = {}
    for r in rows:
        cnt[r[1]] = cnt.get(r[1], 0) + 1
    log(f"  {folder.name}: " + ", ".join(f"{k} {v}" for k, v in cnt.items()))
    if cv2 is None:
        log("  ※ opencv-python 미설치 → 가로 사진이 전부 '가로_전체'로 분류됨")


# ----------------------------- 3. 샷 구성 -----------------------------
class Item:
    def __init__(self, path, a, cat):
        self.path, self.a, self.cat = path, a, cat
        self.time = dt.datetime.fromisoformat(a["time"])
        self.is_video = a["kind"] == "video"
        self.frames = int(a.get("dur", 0) * FPS)
        self.group = a.get("group")

    @property
    def name(self):
        return self.path.name


def gather(folder):
    cache = load_cache(folder)
    pools = {k: [] for k in DIRS if k not in ("X", "XQ")}
    changed = False
    for k in pools:
        d = folder / DIRS[k]
        if not d.is_dir():
            continue
        for p in sorted(d.iterdir()):
            if not is_media(p):
                continue
            if p.name not in cache:
                cache[p.name] = analyze(p)
                changed = True
            a = cache[p.name]
            # 사용자가 폴더를 옮겼으면 폴더 기준을 따름 (사진/영상 종류는 실제 파일 기준)
            if (a["kind"] == "video") != (k in ("HV", "VV")):
                k2 = ("HV" if a["w"] >= a["h"] else "VV") if a["kind"] == "video" else ("V" if a["w"] < a["h"] else "H_wide")
                pools[k2].append(Item(p, a, k2))
            else:
                pools[k].append(Item(p, a, k))
    if changed:
        save_cache(folder, cache)
    for v in pools.values():
        v.sort(key=lambda it: it.time)
    return pools


def video_need(k, n_slots):
    """연속샷 k샷 동안 칸을 지키려면 영상이 몇 프레임 필요한지."""
    return k * STILL + (0 if VIDEO_EXIT == "first" else n_slots * FADE)


def make_sections(photos, videos, orient, n_slots):
    """사진·영상을 시간순으로 연속샷 섹션으로 묶음.
    영상은 섹션 내내 칸을 차지(가로 연속샷은 1개 또는 대칭 2개). 연속샷에 못 들어간 영상은 한장샷으로."""
    photos, videos = list(photos), list(videos)
    secs, leftover_v = [], []
    # 가장 짧은 구성(1샷)도 못 채우는 짧은 영상은 한장샷으로
    min_len = video_need(1, n_slots)
    leftover_v += [v for v in videos if v.frames < min_len]
    videos = [v for v in videos if v.frames >= min_len]
    max_v = 2 if (orient == "H" and VIDEO_PAIR) else 1
    i, pair_no = 0, 0
    while i < len(photos):
        rest = len(photos) - i
        need_plain = n_slots * SECTION_SHOTS
        last_chunk = i + need_plain >= len(photos)
        t_end = photos[min(i + need_plain, len(photos)) - 1].time
        nv = 0
        est_secs = max(1, rest // ((n_slots - 1) * SECTION_SHOTS))
        # 세로 연속샷은 '가운데 영상' 구성이 가장 보기 좋아서, 영상이 남아 있으면 최대한 매 섹션에 넣음
        prefer = orient == "V" and len(videos) >= 1
        if videos and (videos[0].time <= t_end or last_chunk or prefer):
            nv = 1
            if max_v == 2 and len(videos) >= 2:
                in_time = videos[1].time <= t_end or last_chunk
                if in_time or len(videos) > est_secs:   # 영상이 남아돌면 2개씩
                    nv = 2
        while True:
            vids = videos[:nv]
            per = n_slots - nv
            k = SECTION_SHOTS
            for v in vids:
                k = min(k, (v.frames - video_need(0, n_slots)) // STILL)
            k = min(k, rest // per)
            if k >= 1 or nv == 0:
                break
            nv -= 1
        if k < 1:
            break
        # 같은 내용 묶음이 바뀌는 곳에서 연속샷을 끊어, 한 연속샷엔 가능한 한 한 묶음만
        g0 = photos[i].group
        if g0 is not None:
            b = next((j for j in range(per * k) if photos[i + j].group != g0), None)
            if b is not None and b >= per:
                k = b // per
        del videos[:nv]
        if nv == 2:
            vslots = list(VIDEO_PAIRS[pair_no % len(VIDEO_PAIRS)])
            pair_no += 1
        elif nv == 1:
            vslots = [VIDEO_QUADRANT if orient == "H" else VIDEO_COLUMN]
        else:
            vslots = []
        take = photos[i:i + per * k]
        i += per * k
        gs = [x.group for x in take if x.group is not None]
        secs.append(dict(kind="grid", orient=orient, n=n_slots, k=k, videos=vids, vslots=vslots,
                         photos=take, time=take[len(take) // 2].time,
                         group=max(set(gs), key=gs.count) if gs else None))
    leftover_v.extend(videos)
    leftover_v.sort(key=lambda it: it.time)
    return secs, photos[i:], leftover_v


def interleave(a, b):
    """두 섹션 목록을 최대한 번갈아 섞음 (개수가 다르면 적은 쪽을 많은 쪽 사이사이에 고르게)."""
    if len(a) < len(b):
        a, b = b, a
    if not b:
        return list(a)
    gaps = len(a) - 1
    if len(b) > gaps:                       # 거의 같은 개수 → 그냥 교대로
        out = []
        for i in range(len(a)):
            out.append(a[i])
            if i < len(b):
                out.append(b[i])
        return out + b[len(a):]
    pos = sorted({min(gaps, max(1, round((j + 1) * (gaps + 1) / (len(b) + 1)))) for j in range(len(b))})
    while len(pos) < len(b):                # 반올림 충돌 시 빈 틈 채우기
        pos.append(next(g for g in range(1, gaps + 1) if g not in pos))
        pos.sort()
    out, j = [], 0
    for i, s in enumerate(a):
        if j < len(b) and i == pos[j]:
            out.append(b[j])
            j += 1
        out.append(s)
    return out


def plan(folder):
    pools = gather(folder)
    est = len(pools["H_close"] + pools["H_wide"]) / (4 * SECTION_SHOTS) + len(pools["V"]) / (3 * SECTION_SHOTS)
    n_open = 1 if OPEN_WITH_SINGLE else 0
    n_single = min(len(pools["H_wide"]), (math.ceil(est / SINGLE_EVERY) if SINGLE_EVERY > 0 else 0) + n_open)
    # 한장샷 확보 수·방식을 바꿔 가며 가장 좋은 구성을 고름.
    # 점수: 꼭 필요한 한장샷 자리(맨 앞·같은 종류 사이) 비움 3점, 못 쓴 사진·영상 2점, 한장샷 1개 0.4점 (낮을수록 좋음)
    best = None
    for ns in range(n_single, -1, -1):
        for extra_ok in (False, True):
            final, unused, extra, missing = _plan(pools, ns, extra_ok)
            n_single_used = sum(1 for x in final if x["kind"] != "grid")
            if SINGLE_EVERY > 0:
                score = 3 * missing + 2 * len(unused) + 0.4 * n_single_used
            else:   # 한장샷 최소: 남는 사진은 한장샷 대신 '안 쓴 자료'로 (편집 화면 자료함에서 직접 넣을 수 있음)
                score = 3 * missing + sum(2 if x.is_video else 1 for x in unused) + 1.5 * n_single_used
            if best is None or score < best[0]:
                best = (score, final, unused)
    return best[1], best[2]


def content_blocks(items):
    """시간순 자료를 '같은 내용 묶음' 단위 블록으로 나눔. 묶음 없는 자료는 이웃끼리 한 블록.
    묶음 사이에 끼인 불확실/묶음없음 자료가 앞뒤 같은 묶음이면 그 묶음으로 봄."""
    items = sorted(items, key=lambda it: it.time)
    g = [it.group for it in items]
    for i in range(len(items)):
        if g[i] is None:
            prev = next((g[j] for j in range(i - 1, -1, -1) if g[j] is not None), None)
            nxt = next((g[j] for j in range(i + 1, len(items)) if g[j] is not None), None)
            if prev is not None and prev == nxt:
                g[i] = prev
    blocks = []
    for it, gi in zip(items, g):
        if blocks and blocks[-1][0] == gi:
            blocks[-1][1].append(it)
        else:
            blocks.append([gi, [it]])
    return [b[1] for b in blocks]


def layout_blocks(hp, vp, hv, vv):
    """같은 내용끼리 붙어 나오도록 블록(묶음)마다 가로·세로 연속샷을 만들어 시간순으로 이어 붙임.
    블록에서 샷 하나를 못 채우고 남은 사진은 다음 블록으로 넘겨 함께 씀."""
    seq, h_single = [], []
    ch, cv, chv, cvv = [], [], [], []
    blocks = content_blocks(list(hp) + list(vp) + list(hv) + list(vv))
    hset, vset, hvset = set(map(id, hp)), set(map(id, vp)), set(map(id, hv))
    for bi, b in enumerate(blocks):
        last = bi == len(blocks) - 1
        cv_prev, cvv_prev, ch_prev, chv_prev = list(cv), list(cvv), list(ch), list(chv)
        bh = ch + [x for x in b if id(x) in hset]
        bv = cv + [x for x in b if id(x) in vset]
        bhv = chv + [x for x in b if id(x) in hvset]
        bvv = cvv + [x for x in b if x.is_video and id(x) not in hvset]
        if not last and len(bh) < 4 and len(bv) < 3:      # 너무 작은 블록은 다음 블록과 함께
            ch, cv, chv, cvv = bh, bv, bhv, bvv
            continue
        hsec, ch, chv = make_sections(sorted(bh, key=lambda it: it.time), sorted(bhv, key=lambda it: it.time), "H", 4)
        # 남은 가로 사진(샷 하나 못 채움)은 다음 묶음 맨 앞 연속샷에 함께 (한장샷을 늘리지 않으려고)
        vsec, cv, cvv = make_sections(sorted(bv, key=lambda it: it.time), sorted(bvv, key=lambda it: it.time), "V", 3)
        part = interleave(hsec, vsec)
        carried = set(map(id, cv_prev + cvv_prev + ch_prev + chv_prev))
        first = [x for x in part if any(id(y) in carried for y in x["photos"] + x["videos"])]
        if first:      # 앞 묶음에서 넘어온 사진이 든 연속샷은 앞 묶음 바로 뒤(블록 맨 앞)에
            part = first + [x for x in part if x not in first]
        elif part and seq and part[0]["orient"] == seq[-1]["orient"]:     # 블록 경계에서도 가로·세로 번갈아
            k = next((i for i, x in enumerate(part) if x["orient"] != seq[-1]["orient"]), None)
            if k is not None:
                part.insert(0, part.pop(k))
        seq += part
    return seq, h_single + ch, cv, chv, cvv


def _plan(pools, n_single, extra_ok=False):
    hp = pools["H_close"] + pools["H_wide"]
    vp = pools["V"]
    # 한장샷용으로 '가로_전체' 사진을 미리 일부 확보
    wide = pools["H_wide"]
    # 같은 내용 묶음마다 크기에 비례해 고르게 (묶음 근처에 그 묶음 사진이 한장샷으로 나오도록)
    reserve = []
    if n_single and wide:
        wset = set(map(id, wide))
        allp = hp + vp
        for b in content_blocks(allp):
            bw = [x for x in b if id(x) in wset]
            if not bw:
                continue
            k = min(len(bw), max(1, round(n_single * len(b) / max(1, len(allp)))))
            # 한장샷은 여러 사람이 나온 단체 사진 우선 (얼굴 수 많은 순), 같으면 시간상 고르게
            spread = {id(x): abs(i / max(1, len(bw) - 1) - 0.5) for i, x in enumerate(bw)}
            pick = sorted(bw, key=lambda x: (-min(len(x.a.get("faces") or []), 6), spread[id(x)]))[:k]
            reserve += sorted(pick, key=lambda x: x.time)
        if len(reserve) > n_single:      # 많으면 고르게 줄임
            reserve = [reserve[round(j * (len(reserve) - 1) / max(1, n_single - 1))] for j in range(n_single)]
    reserve = list(dict.fromkeys(reserve))
    hp = sorted([x for x in hp if x not in reserve], key=lambda it: it.time)

    seq, h_left, v_left, hv_left, vv_left = layout_blocks(hp, vp, pools["HV"], pools["VV"])
    singles = sorted(reserve + h_left, key=lambda it: it.time)
    rset = set(map(id, reserve))
    singles = [dict(kind="single", item=s, time=s.time, reserve=id(s) in rset) for s in singles]
    singles += [dict(kind="single_video", item=v, time=v.time) for v in hv_left + vv_left]
    singles.sort(key=lambda s: s["time"])
    # 한장샷 끼워 넣을 자리: ①같은 종류가 붙은 곳 ②SINGLE_EVERY 간격 ③맨 앞
    slots = set()
    if SINGLE_EVERY > 0:
        for i in range(1, len(seq)):
            if seq[i]["orient"] == seq[i - 1]["orient"]:
                slots.add(i)
        for i in range(SINGLE_EVERY, len(seq), SINGLE_EVERY):
            slots.add(i)
    if OPEN_WITH_SINGLE:
        slots.add(0)
    if not seq:
        slots = {0}
    order = sorted(slots, key=lambda i: (0 if i == 0 and OPEN_WITH_SINGLE else 1 if i < len(seq) and i > 0 and seq[i]["orient"] == seq[i - 1]["orient"] else 2, i))
    chosen = {}
    remaining = list(singles)
    for i in order:
        if not remaining:
            break
        ref = seq[i]["time"] if i < len(seq) else seq[-1]["time"] if seq else remaining[0]["time"]
        near = {seq[j].get("group") for j in (i - 1, i) if 0 <= j < len(seq)} - {None}
        # 점수 = 시간 차(초) − 같은 묶음 보너스(1시간) − 영상 보너스(10분): 같은 내용 > 영상 > 가까운 시간
        best = min(remaining, key=lambda s: abs((s["time"] - ref).total_seconds())
                   - (3600 if getattr(s["item"], "group", None) in near else 0)
                   - (600 if s["kind"] == "single_video" else 0))
        remaining.remove(best)
        chosen[i] = best
    must = {i for i in slots if (i == 0 and OPEN_WITH_SINGLE) or (SINGLE_EVERY > 0 and 0 < i < len(seq) and seq[i]["orient"] == seq[i - 1]["orient"])}
    missing = len(must - set(chosen))          # 꼭 필요한 자리(맨 앞·같은 종류 사이)를 못 채운 수
    final = []
    for i in range(len(seq) + 1):
        if i in chosen:
            final.append(chosen[i])
        if i < len(seq):
            final.append(seq[i])
    # 남은 한장샷: 영상(또는 extra_ok일 때 사진)만 연속샷 사이 빈자리 중 시간이 가장 가까운 곳에 추가.
    # 사진은 되도록 한장샷을 늘리지 않고 '남음'으로 처리 → plan()이 확보 수를 줄여 연속샷에 돌려보냄
    for s in remaining:
        if s["kind"] == "single" and not extra_ok and (s.get("reserve") or SINGLE_EVERY == 0):
            s["unused"] = True
            continue
        cands = [j for j in range(1, len(final)) if final[j - 1]["kind"] == "grid" and final[j]["kind"] == "grid"]
        if final and final[-1]["kind"] == "grid":
            cands.append(len(final))
        if not cands:
            s["unused"] = True
            continue
        pos = min(cands, key=lambda j: abs((final[min(j, len(final) - 1)]["time"] - s["time"]).total_seconds()))
        final.insert(pos, s)
    extra = sum(1 for s in remaining if s.get("unused") and s["kind"] == "single")
    missing = (1 if OPEN_WITH_SINGLE and final and final[0]["kind"] == "grid" else 0) + (SINGLE_EVERY > 0) * sum(
        1 for j in range(1, len(final)) if final[j]["kind"] == "grid" and final[j - 1]["kind"] == "grid"
        and final[j]["orient"] == final[j - 1]["orient"])
    unused = [s["item"] for s in remaining if s.get("unused")] + v_left
    motions = ["zoom_in", "pan_lr", "zoom_out", "pan_rl"]
    m = 0
    for s in final:
        if s["kind"] == "single":
            s["motion"] = motions[m % 4]
            m += 1
    return final, unused, extra, missing


# -------------------------- 전환 효과 --------------------------
# 화면에 보이는 이름 → 내부 효과 코드. 프리미어 XML에는 프리미어 기본 전환 이름으로 들어가고(PREMIERE_FX),
# 완성 MP4는 Previewer가 같은 모양을 직접 그림. 프리미어가 모르는 이름은 프리미어가 디졸브로 바꿔 넣음.
# 프리미어 '비디오 전환' 폴더 순서대로. (화면 이름, 내부 코드, 프리미어 이름, 프리미어 분류)
FI = "Film Impact"
FX_CATEGORIES = [
    ("그런지 및 왜곡", [
        ("지진 (Earthquake)", "earthquake", "Earthquake Impacts", FI),
        ("깜빡임 (Flicker)", "flicker", "Flicker Impacts", FI),
        ("유리 (Glass)", "glass", "Glass Impacts", FI),
        ("글리치 (Glitch)", "glitch", "Glitch 2.0 Impacts", FI),
        ("그런지 (Grunge)", "grunge", "Grunge Impacts", FI),
        ("만화경 (Kaleidoscope)", "kaleidoscope", "Kaleidoscope Impacts", FI),
        ("액체 왜곡 (Liquid Distortion)", "liquid", "Liquid Distortion Impacts", FI),
        ("TV 전원 (TV Power)", "tv_power", "TV Power Impacts", FI),
        ("VHS 손상 (VHS Damage)", "vhs", "VHS Damage Impacts", FI),
        ("혼돈 (Chaos)", "chaos", "Chaos Impacts", FI),
    ]),
    ("닦아내기", [
        ("와이프", "wipe", "Wipe", "Wipe"),
        ("직선 와이프 (Linear Wipe)", "linear_wipe", "Linear Wipe Impacts", FI),
        ("부드러운 와이프 (Soft Wipe)", "soft_wipe", "Soft Wipe Impacts", FI),
        ("네온 와이프 (Neon Wipe)", "neon_wipe", "Neon Wipe Impacts", FI),
        ("별 와이프 (Star Wipe)", "star_wipe", "Star Wipe Impacts", FI),
        ("그라데이션 와이프", "gradient_wipe", "Gradient Wipe", "Wipe"),
        ("띠 와이프", "band_wipe", "Band Wipe", "Wipe"),
        ("문 열기 (반 도어)", "barn_doors", "Barn Doors", "Wipe"),
        ("시계 방향 와이프", "clock_wipe", "Clock Wipe", "Wipe"),
        ("방사형 와이프", "radial_wipe", "Radial Wipe", "Wipe"),
        ("쐐기 와이프", "wedge_wipe", "Wedge Wipe", "Wipe"),
        ("바람개비", "pinwheel", "Pinwheel", "Wipe"),
        ("인셋", "inset", "Inset", "Wipe"),
        ("베니션 블라인드", "venetian", "Venetian Blinds", "Wipe"),
        ("바둑판 와이프", "checker_wipe", "Checker Wipe", "Wipe"),
        ("체커보드", "checkerboard", "CheckerBoard", "Wipe"),
        ("무작위 블록", "random_blocks", "Random Blocks", "Wipe"),
        ("무작위 와이프", "random_wipe", "Random Wipe", "Wipe"),
        ("나선형 상자", "spiral_boxes", "Spiral Boxes", "Wipe"),
        ("지그재그 블록", "zigzag", "Zig-Zag Blocks", "Wipe"),
        ("물감 튀기기", "paint_splatter", "Paint Splatter", "Wipe"),
    ]),
    ("디졸브", [
        ("디졸브 (기본)", "fade", "Cross Dissolve", "Dissolve"),
        ("필름 디졸브", "film", "Film Dissolve", "Dissolve"),
        ("가산 디졸브", "additive", "Additive Dissolve", "Dissolve"),
        ("비가산 디졸브", "nonadd", "Non-Additive Dissolve", "Dissolve"),
        ("검정으로 물들이기", "dip_black", "Dip to Black", "Dissolve"),
        ("흰색으로 물들이기", "dip_white", "Dip to White", "Dissolve"),
        ("부드러운 디졸브 (Dissolve Impacts)", "dissolve_impacts", "Dissolve Impacts", FI),
        ("흐림 디졸브 (Blur Dissolve)", "blur_dissolve", "Blur Dissolve Impacts", FI),
        ("흐림 후 색 (Blur to Color)", "blur_to_color", "Blur to Color Impacts", FI),
        ("타들어 가기 (Burn Alpha)", "burn_alpha", "Burn Alpha Impacts", FI),
        ("색 번짐 타기 (Burn Chroma)", "burn_chroma", "Burn Chroma Impacts", FI),
        ("밝기 페이드 (Luma Fade)", "luma_fade", "Luma Fade Impacts", FI),
        ("플래시 (Flash)", "flash", "Flash Impacts", FI),
    ]),
    ("밀기", [
        ("밀기", "push", "Push", "Slide"),
        ("밀기 임팩트 (Push Impacts)", "push_impacts", "Push Impacts", FI),
        ("슬라이드", "slide", "Slide", "Slide"),
        ("띠 슬라이드", "band_slide", "Band Slide", "Slide"),
        ("가운데 분할", "center_split", "Center Split", "Slide"),
        ("좌우 분할", "split", "Split", "Slide"),
    ]),
    ("스마트 도구", [
        ("모양 흐름 (Shape Flow)", "shape_flow", "Shape Flow", FI),
    ]),
    ("애니메이션", [
        ("블록 모션 (Block Motion)", "block_motion", "Block Motion Impacts", FI),
        ("뒤집기 모션 (Flip Motion)", "flip_motion", "Flip Motion Impacts", FI),
        ("접기 모션 (Fold Motion)", "fold_motion", "Fold Motion Impacts", FI),
        ("팝 모션 (Pop Motion)", "pop_motion", "Pop Motion Impacts", FI),
        ("당기기 모션 (Pull Motion)", "pull_motion", "Pull Motion Impacts", FI),
        ("회전 모션 (Spin Motion)", "spin_motion", "Spin Motion Impacts", FI),
        ("스프링 모션 (Spring Motion)", "spring_motion", "Spring Motion Impacts", FI),
        ("이동 모션 (Travel Motion)", "travel_motion", "Travel Motion Impacts", FI),
        ("타자기 (Typewriter)", "typewriter", "Typewriter Impacts", FI),
    ]),
    ("조명 및 흐름 효과", [
        ("색 빛샘 (Chroma Leak)", "chroma_leak", "Chroma Leak Impacts", FI),
        ("빛샘 (Light Leak)", "light_leak", "Light Leak Impacts", FI),
        ("빛 쓸기 (Light Sweep)", "light_sweep", "Light Sweep Impacts", FI),
        ("플레어 (Flare)", "flare", "Flare Impacts", FI),
        ("글로우 (Glow)", "glow", "Glow Impacts", FI),
        ("빛줄기 (Ray)", "ray", "Ray Impacts", FI),
        ("줄무늬 빛 (Stripe)", "stripe", "Stripe Impacts", FI),
        ("형광 (Phosphor)", "phosphor", "Phosphor Impacts", FI),
        ("솔라라이즈 (Solarize)", "solarize", "Solarize Impacts", FI),
        ("방향 흐림 (Directional Blur)", "directional_blur", "Directional Blur Impacts", FI),
        ("렌즈 흐림 (Lens Blur)", "lens_blur", "Lens Blur Impacts", FI),
        ("회전 흐림 (Radial Blur)", "radial_blur", "Radial Blur Impacts", FI),
        ("확대 흐림 (Zoom Blur)", "zoom_blur", "Zoom Blur Impacts", FI),
    ]),
    ("트랜스포머", [
        ("3D 롤 (3D Roll)", "3d_roll", "3D Roll Impacts", FI),
        ("3D 스핀 (3D Spin)", "3d_spin", "3D Spin Impacts", FI),
        ("필름 롤 (Film Roll)", "film_roll", "Film Roll Impacts", FI),
        ("루버 (Louver)", "louver", "Louver Impacts", FI),
        ("거울 (Mirror)", "mirror", "Mirror Impacts", FI),
        ("페이지 벗기기 임팩트 (Page Peel)", "page_peel_fi", "Page Peel Impacts", FI),
        ("패널 와이프 (Panel Wipe)", "panel_wipe", "Panel Wipe Impacts", FI),
        ("고원 와이프 (Plateau Wipe)", "plateau_wipe", "Plateau Wipe Impacts", FI),
        ("조각 (Slice)", "slice", "Slice Impacts", FI),
        ("늘이기 와이프 (Stretch Wipe)", "stretch_wipe", "Stretch Wipe Impacts", FI),
        ("물결 (Wave)", "wave", "Wave Impacts", FI),
        ("늘이기 (Stretch)", "stretch", "Stretch Impacts", FI),
        ("굴리기 (Roll)", "roll", "Roll Impacts", FI),
        ("모자이크 (Mosaic)", "mosaic", "Mosaic Impacts", FI),
        ("프레임 (Frame)", "frame_impacts", "Frame Impacts", FI),
    ]),
    ("확대·페이지 (기본)", [
        ("확대 디졸브", "zoom", "Cross Zoom", "Zoom"),
        ("원형 열기 (아이리스)", "iris", "Iris Round", "Iris"),
        ("사각형 열기 (아이리스)", "iris_box", "Iris Box", "Iris"),
        ("다이아몬드 열기 (아이리스)", "iris_diamond", "Iris Diamond", "Iris"),
        ("십자 열기 (아이리스)", "iris_cross", "Iris Cross", "Iris"),
        ("페이지 벗기기", "page_peel", "Page Peel", "Page Peel"),
        ("페이지 넘기기", "page_turn", "Page Turn", "Page Peel"),
        ("컷 (효과 없음)", "cut", None, None),
    ]),
]
TRANSITIONS = {name: code for _, items in FX_CATEGORIES for name, code, _, _ in items}
PREMIERE_FX = {code: (pn, pn, pc) for _, items in FX_CATEGORIES for _, code, pn, pc in items if pn}
RANDOM_FX = "섞어서 (무작위)"
# '섞어서'는 너무 요란하지 않은 것들 중에서만 고름
RANDOM_POOL = ["fade", "film", "dip_black", "push", "slide", "wipe", "gradient_wipe", "iris", "iris_box",
               "barn_doors", "clock_wipe", "zoom", "dissolve_impacts", "blur_dissolve", "light_leak", "soft_wipe"]


def assign_fx(clips):
    """클립마다 등장(fx_in)·퇴장(fx_out) 효과를 정함. 무작위는 같은 구성이면 항상 같은 결과."""
    import random
    rnd = random.Random(7)

    def pick(name):
        return rnd.choice(RANDOM_POOL) if name == RANDOM_FX else TRANSITIONS.get(name, "fade")
    starts = {}
    for c in clips:
        if c["kind"] == "overlay":                 # 자막은 항상 페이드, 레터박스는 효과 없음
            c["fx_in"] = c["fx_out"] = "fade"
            continue
        sfx = c.get("sfx") or {}                    # 편집 화면에서 샷마다 정한 효과 (없으면 전체 설정)
        t_in, t_out, t_ch = sfx.get("in") or TRANS_IN, sfx.get("out") or TRANS_IN, sfx.get("change") or TRANS_CHANGE
        c["fx_in"] = pick(t_in if c["head"] == "black" else t_ch)
        c["fx_out"] = pick(t_out) if c["tail"] == "black" else None
        starts[(c["track"], c["start"])] = c
    for c in clips:                                # 칸 안 교체: 나가는 사진은 들어오는 사진의 효과를 따름
        if c.get("fx_out") is None:
            nxt = starts.get((c["track"], c["end"]))
            c["fx_out"] = nxt["fx_in"] if nxt and nxt["head"] == "cut" else "fade"
    return clips


def _smooth(p):
    p = min(max(p, 0.0), 1.0)
    return p * p * (3 - 2 * p)


def _zoomed(src, scale):
    """가운데 기준으로 scale배 확대한 같은 크기 이미지."""
    h, w = src.shape[:2]
    cw, ch = max(1, int(round(w / scale))), max(1, int(round(h / scale)))
    x0, y0 = (w - cw) // 2, (h - ch) // 2
    crop = src[y0:y0 + ch, x0:x0 + cw]
    if cv2 is not None:
        return cv2.resize(crop, (w, h), interpolation=cv2.INTER_LINEAR)
    return np.asarray(Image.fromarray(crop.astype(np.uint8)).resize((w, h), Image.BILINEAR), np.float32)


_FX_FIELD = {}


def _field(kind, h, w):
    """모양 효과용 '언제 열리는지' 지도(0~1, 작을수록 먼저 보임). 크기마다 한 번만 계산."""
    key = (kind, h, w)
    if key in _FX_FIELD:
        return _FX_FIELD[key]
    yy, xx = np.mgrid[:h, :w].astype(np.float32)
    nx, ny = (xx + 0.5) / w, (yy + 0.5) / h            # 0~1
    cx, cy = nx - 0.5, (ny - 0.5) * h / w               # 가운데 기준 (가로 비율 맞춤)
    rng = np.random.RandomState(11)

    def cells(n_x):
        n_y = max(1, int(round(n_x * h / w)))
        return np.minimum((nx * n_x).astype(int), n_x - 1), np.minimum((ny * n_y).astype(int), n_y - 1), n_x, n_y
    if kind == "iris":
        f = np.hypot(cx, cy) / math.hypot(0.5, 0.5 * h / w)
    elif kind == "iris_box":
        f = np.maximum(np.abs(nx - 0.5), np.abs(ny - 0.5)) * 2
    elif kind == "iris_diamond":
        f = (np.abs(nx - 0.5) + np.abs(ny - 0.5))
    elif kind == "iris_cross":
        f = np.minimum(np.abs(nx - 0.5), np.abs(ny - 0.5)) * 2
    elif kind == "wipe":
        f = nx
    elif kind == "gradient_wipe":
        f = (nx * 0.8 + ny * 0.2)
    elif kind == "band_wipe":
        band = (ny * 6).astype(int) % 2
        f = np.where(band == 0, nx, 1 - nx)
    elif kind == "barn_doors":
        f = np.abs(nx - 0.5) * 2
    elif kind == "clock_wipe":
        f = (np.arctan2(cx, -cy) / (2 * math.pi)) % 1.0
    elif kind == "radial_wipe":
        f = np.arctan2(ny, nx) / (math.pi / 2)
    elif kind == "wedge_wipe":
        f = np.abs(np.arctan2(cx, -cy)) / math.pi
    elif kind == "pinwheel":
        f = ((np.arctan2(cy, cx) / (2 * math.pi)) * 8) % 1.0
    elif kind == "page":
        f = (nx + ny) / 2
    elif kind == "inset":
        f = np.maximum(nx, ny)
    elif kind == "venetian":
        f = (ny * 10) % 1.0
    elif kind in ("checker_wipe", "checkerboard"):
        ix, iy, n_x, n_y = cells(8)
        odd = (ix + iy) % 2
        if kind == "checker_wipe":          # 칸마다 왼→오 와이프, 홀짝 칸이 반 박자 차이
            fx_ = (nx * n_x) % 1.0
            f = (fx_ + odd) / 2
        else:                               # 칸이 위→아래로 채워짐, 홀짝 칸 번갈아
            fy_ = (ny * n_y) % 1.0
            f = (fy_ + odd) / 2
    elif kind == "random_blocks":
        ix, iy, n_x, n_y = cells(16)
        f = rng.rand(n_y, n_x)[iy, ix]
    elif kind == "random_wipe":
        ix, iy, n_x, n_y = cells(16)
        f = (iy / n_y) * 0.6 + rng.rand(n_y, n_x)[iy, ix] * 0.4
    elif kind in ("spiral_boxes", "zigzag"):
        ix, iy, n_x, n_y = cells(8)
        order = np.zeros((n_y, n_x))
        if kind == "zigzag":
            k = 0
            for r in range(n_y):
                for c in (range(n_x) if r % 2 == 0 else range(n_x - 1, -1, -1)):
                    order[r, c] = k
                    k += 1
        else:                               # 바깥 테두리부터 시계 방향으로 안쪽까지
            t, b, l, r_, k = 0, n_y - 1, 0, n_x - 1, 0
            while t <= b and l <= r_:
                for c in range(l, r_ + 1):
                    order[t, c] = k; k += 1
                for r in range(t + 1, b + 1):
                    order[r, r_] = k; k += 1
                if t < b:
                    for c in range(r_ - 1, l - 1, -1):
                        order[b, c] = k; k += 1
                if l < r_:
                    for r in range(b - 1, t, -1):
                        order[r, l] = k; k += 1
                t, b, l, r_ = t + 1, b - 1, l + 1, r_ - 1
        f = order[iy, ix] / max(1, n_x * n_y - 1)
    elif kind == "paint_splatter":          # 물감 방울이 여기저기서 번지는 모양
        f = np.ones((h, w), np.float32)
        for _ in range(26):
            bx, by, rad, t0 = rng.rand(), rng.rand() * h / w, 0.12 + rng.rand() * 0.25, rng.rand() * 0.6
            d = np.hypot(nx - bx, (ny * h / w) - by) / rad
            wob = 1 + 0.25 * np.sin(np.arctan2(ny * h / w - by, nx - bx) * (5 + _ % 4) + _)
            f = np.minimum(f, t0 + (1 - t0) * np.clip(d * wob, 0, 1))
    else:
        f = nx
    f = np.clip(f.astype(np.float32), 0, 1)
    _FX_FIELD[key] = f
    return f


def _reveal(region, src, f, p, soft=0.04):
    """f(지도)에서 p보다 작은 곳부터 src가 보이게. soft: 경계 부드러움."""
    if soft:
        m = np.clip((p * (1 + soft) - f) / soft, 0, 1)[..., None]
        region[:] = region * (1 - m) + src * m
    else:
        m = f < p
        region[m] = src[m]


def _shift(region, src, dx, dy):
    """src를 (dx, dy)만큼 옮겨 region 위에 그림 (화면 밖은 버림)."""
    h, w = region.shape[:2]
    dx, dy = int(round(dx)), int(round(dy))
    x0, x1 = max(0, dx), min(w, w + dx)
    y0, y1 = max(0, dy), min(h, h + dy)
    if x1 > x0 and y1 > y0:
        region[y0:y1, x0:x1] = src[y0 - dy:y1 - dy, x0 - dx:x1 - dx]


_BASIC_FX = {"fade", "film", "additive", "nonadd", "dip_black", "dip_white", "zoom", "push", "slide", "band_slide",
             "center_split", "split", "page_peel", "page_turn", "iris", "iris_box", "iris_diamond", "iris_cross",
             "wipe", "gradient_wipe", "band_wipe", "barn_doors", "clock_wipe", "radial_wipe", "wedge_wipe", "pinwheel",
             "inset", "venetian", "checker_wipe", "checkerboard", "random_blocks", "random_wipe", "spiral_boxes",
             "zigzag", "paint_splatter", "cut"}


def apply_fx(region, src, fx, p, entering):
    """region(캔버스의 칸 부분)에 src를 효과 fx로 그림. p: 0=안 보임 → 1=다 보임.
    entering=True면 들어오는 중, False면 나가는 중 (p가 1→0으로 줄어듦).
    나갈 때는 같은 무늬로 검은 화면이 덮듯이(들어올 때의 반대 방향이 아니라 같은 방향으로) 사라짐."""
    h, w = region.shape[:2]
    if fx == "cut" or p >= 1:
        if fx == "cut" and p <= 0:
            return
        region[:] = src
        return
    if p <= 0:
        return
    if fx not in _BASIC_FX and apply_fx2(region, src, fx, p, entering):
        return
    if fx in ("dip_black", "dip_white"):
        col = 0.0 if fx == "dip_black" else 255.0
        if p < 0.5:
            a = p * 2
            region[:] = region * (1 - a) + col * a
        else:
            b = p * 2 - 1
            region[:] = col * (1 - b) + src * b
        return
    if fx == "film":                       # 필름 디졸브: 빛 기준(감마)으로 섞어 더 자연스럽게
        a = (np.clip(region, 0, 255) / 255.0) ** 2.2
        b = (np.clip(src, 0, 255) / 255.0) ** 2.2
        region[:] = ((a * (1 - p) + b * p) ** (1 / 2.2)) * 255
        return
    if fx == "additive":                   # 가산 디졸브: 두 화면을 더해 가운데가 밝아짐
        region[:] = np.clip(region * min(1.0, 2 * (1 - p)) + src * min(1.0, 2 * p), 0, 255)
        return
    if fx == "nonadd":                     # 비가산 디졸브: 밝은 부분부터 먼저 나타남
        lum = src.mean(axis=2, keepdims=True) / 255.0
        m = np.clip((p * 1.6 - (1 - lum) * 0.6), 0, 1)
        region[:] = region * (1 - m) + src * m
        return
    if fx == "zoom":                       # 살짝 크게 시작해 제자리로 + 디졸브
        img = _zoomed(src, 1 + 0.25 * (1 - _smooth(p)))
        region *= (1 - p)
        region += img * p
        return
    sp = _smooth(p)
    if fx in ("push", "slide", "band_slide", "center_split", "split"):
        if entering:
            prev = region.copy()
            out = 1 - sp                   # 남은 이동 거리 비율
        else:
            out = -(1 - sp)                # 나갈 때는 같은 방향(왼쪽)으로 빠져나감
            prev = region.copy()
        if fx in ("push", "slide"):        # 오른쪽에서 들어와 왼쪽으로
            _shift(region, src, out * w, 0)
            if fx == "push" and entering:  # 밀기: 앞 화면도 같이 밀려 나감
                tmp = region.copy()
                region[:] = 0
                _shift(region, prev, (out - 1) * w, 0)
                m = np.zeros((h, w), bool)
                x0 = int(round(max(0, out * w)))
                m[:, x0:] = True
                region[m] = tmp[m]
        elif fx == "band_slide":           # 띠마다 좌우 번갈아 미끄러져 들어옴
            nb = 6
            for b in range(nb):
                y0, y1 = b * h // nb, (b + 1) * h // nb
                d = out * w * (1 if b % 2 == 0 else -1)
                _shift(region[y0:y1], src[y0:y1], d, 0)
        elif fx == "split":                # 왼쪽 반, 오른쪽 반이 양옆에서 들어옴
            hw = w // 2
            _shift(region[:, :hw], src[:, :hw], -abs(out) * hw, 0)
            _shift(region[:, hw:], src[:, hw:], abs(out) * (w - hw), 0)
        else:                              # 가운데 분할: 네 조각이 모서리에서 모임
            hw, hh = w // 2, h // 2
            a = abs(out)
            _shift(region[:hh, :hw], src[:hh, :hw], -a * hw, -a * hh)
            _shift(region[:hh, hw:], src[:hh, hw:], a * (w - hw), -a * hh)
            _shift(region[hh:, :hw], src[hh:, :hw], -a * hw, a * (h - hh))
            _shift(region[hh:, hw:], src[hh:, hw:], a * (w - hw), a * (h - hh))
        return
    if fx in ("page_peel", "page_turn"):   # 대각선으로 종이가 넘어가는 모양 (넘어가는 선에 그림자/빛)
        diag = _field("page", h, w)
        if entering:
            edge = 1 - sp                  # 오른쪽 아래부터 새 화면
            m = diag >= edge
        else:
            edge = sp                      # 같은 방향으로 검게 덮임
            m = diag < edge
        region[m] = src[m]
        band = np.abs(diag - edge) < 0.03
        if fx == "page_peel":
            region[band] *= 0.45
        else:
            region[band] = region[band] * 0.5 + 127
        return
    if fx in ("iris", "iris_box", "iris_diamond", "iris_cross", "wipe", "gradient_wipe", "band_wipe", "barn_doors",
              "clock_wipe", "radial_wipe", "wedge_wipe", "pinwheel", "inset", "venetian", "checker_wipe",
              "checkerboard", "random_blocks", "random_wipe", "spiral_boxes", "zigzag", "paint_splatter"):
        f = _field(fx, h, w)
        soft = 0.25 if fx == "gradient_wipe" else 0.0 if fx in ("random_blocks", "random_wipe", "spiral_boxes",
                                                                "zigzag", "checkerboard", "checker_wipe") else 0.02
        if entering:
            _reveal(region, src, f, sp, soft)
        else:                              # 같은 무늬로 검게 덮임: 아직 덮이지 않은 곳만 src
            tmp = region.copy()
            region[:] = src
            _reveal(region, tmp, f, 1 - sp, soft)
        return
    region *= (1 - p)                      # fade (디졸브)
    region += src * p


# ---------------- 프리미어 최신 전환 (Film Impact 계열) 따라 만들기 ----------------
# 미리보기·완성 MP4에서는 아래 함수로 비슷한 모양을 직접 그림. XML에는 프리미어 이름으로 들어감.
def _u8(a):
    return np.clip(a, 0, 255)


def _ease_out_back(p, s=1.7):
    p = min(max(p, 0.0), 1.0) - 1
    return 1 + p * p * ((s + 1) * p + s)


def _spring(p):
    p = min(max(p, 0.0), 1.0)
    return 1 - math.exp(-6 * p) * math.cos(10 * p)


def _rnd(seed):
    return np.random.RandomState(int(seed) % (2 ** 31))


def _blur(img, r):
    """가우시안 흐림 (크면 작게 줄여서 흐린 뒤 키움 → 빠름)."""
    if r < 0.6:
        return img
    h, w = img.shape[:2]
    f = 1
    while r / f > 12 and min(h, w) / (f * 2) > 16:
        f *= 2
    small = cv2.resize(img, (max(1, w // f), max(1, h // f)), interpolation=cv2.INTER_AREA) if f > 1 else img
    k = int(r / f) * 2 + 1
    small = cv2.GaussianBlur(small, (k, k), 0)
    return cv2.resize(small, (w, h), interpolation=cv2.INTER_LINEAR) if f > 1 else small


def _dir_blur(img, length, angle=0.0):
    """한 방향으로 번지는 흐림 (움직임 흐림)."""
    n = int(length)
    if n < 2:
        return img
    h, w = img.shape[:2]
    f = max(1, n // 24)
    small = cv2.resize(img, (max(1, w // f), max(1, h // f)), interpolation=cv2.INTER_AREA) if f > 1 else img
    n2 = max(2, n // f)
    k = np.zeros((n2, n2), np.float32)
    c = n2 // 2
    dx, dy = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    for i in range(n2):
        t = i - c
        k[int(round(c + t * dy)) % n2, int(round(c + t * dx)) % n2] = 1
    k /= k.sum()
    out = cv2.filter2D(small, -1, k)
    return cv2.resize(out, (w, h), interpolation=cv2.INTER_LINEAR) if f > 1 else out


def _zoom_blur(img, amount):
    """가운데로 빨려 들어가는 듯한 흐림."""
    if amount < 0.01:
        return img
    acc = img.astype(np.float32).copy()
    n = 6
    for i in range(1, n):
        acc += _zoomed(img, 1 + amount * i / n)
    return acc / n


def _spin_blur(img, deg):
    if abs(deg) < 0.5:
        return img
    h, w = img.shape[:2]
    acc = img.astype(np.float32).copy()
    n = max(6, min(16, int(abs(deg) / 2.5)))
    for i in range(1, n):
        M = cv2.getRotationMatrix2D((w / 2, h / 2), deg * i / n, 1.0)
        acc += cv2.warpAffine(img, M, (w, h), borderMode=cv2.BORDER_REFLECT)
    return acc / n


def _affine(img, angle=0.0, scale=1.0, dx=0.0, dy=0.0, sx=None, sy=None, border=cv2.BORDER_CONSTANT if cv2 else 0):
    h, w = img.shape[:2]
    sx = scale if sx is None else sx
    sy = scale if sy is None else sy
    a = math.radians(angle)
    ca, sa = math.cos(a), math.sin(a)
    M = np.float32([[ca * sx, -sa * sy, 0], [sa * sx, ca * sy, 0]])
    M[0, 2] = w / 2 - (M[0, 0] * w / 2 + M[0, 1] * h / 2) + dx
    M[1, 2] = h / 2 - (M[1, 0] * w / 2 + M[1, 1] * h / 2) + dy
    return cv2.warpAffine(img, M, (w, h), borderMode=border)


def _persp(img, quad):
    """사각형 네 꼭짓점(왼위, 오위, 오아래, 왼아래)으로 그림을 비틀어 놓음 (3D 회전 흉내). 바깥은 검정."""
    h, w = img.shape[:2]
    src = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
    M = cv2.getPerspectiveTransform(src, np.float32(quad))
    out = cv2.warpPerspective(img, M, (w, h), borderMode=cv2.BORDER_CONSTANT)
    m = cv2.warpPerspective(np.ones((h, w), np.float32), M, (w, h), borderMode=cv2.BORDER_CONSTANT)
    return out, m


def _over(region, img, m):
    m = m[..., None] if m.ndim == 2 else m
    region[:] = region * (1 - m) + img * m


def _rot_y(img, deg, depth=0.35):
    """세로축으로 deg도 돌린 모양 (0=정면, 90=옆으로 다 돌아감)."""
    h, w = img.shape[:2]
    c = math.cos(math.radians(deg))
    s = math.sin(math.radians(deg))
    half = abs(c) * w / 2
    near = h * depth * s / 2
    xl, xr = w / 2 - half, w / 2 + half
    if c < 0:
        xl, xr = xr, xl
    return _persp(img, [[xl, -near], [xr, near], [xr, h - near], [xl, h + near]])


def _rot_x(img, deg, depth=0.35):
    h, w = img.shape[:2]
    c = math.cos(math.radians(deg))
    s = math.sin(math.radians(deg))
    half = abs(c) * h / 2
    near = w * depth * s / 2
    yt, yb = h / 2 - half, h / 2 + half
    if c < 0:
        yt, yb = yb, yt
    return _persp(img, [[-near, yt], [w + near, yt], [w - near, yb], [near, yb]])


_NOISE = {}


def _noise(h, w, scale=8, seed=3):
    """부드러운 얼룩 무늬 (0~1)."""
    key = (h, w, scale, seed)
    if key not in _NOISE:
        r = _rnd(seed)
        acc = np.zeros((h, w), np.float32)
        amp, tot = 1.0, 0.0
        for o in range(4):
            gh, gw = max(2, int(h / max(1, h) * scale * 2 ** o * h / w) + 2), max(2, scale * 2 ** o + 2)
            g = r.rand(gh, gw).astype(np.float32)
            acc += cv2.resize(g, (w, h), interpolation=cv2.INTER_CUBIC) * amp
            tot += amp
            amp *= 0.5
        acc /= tot
        acc = (acc - acc.min()) / (acc.max() - acc.min() + 1e-6)
        _NOISE[key] = acc
    return _NOISE[key]


def _remap(img, dx, dy):
    h, w = img.shape[:2]
    yy, xx = np.mgrid[:h, :w].astype(np.float32)
    return cv2.remap(img, xx + dx.astype(np.float32), yy + dy.astype(np.float32), cv2.INTER_LINEAR,
                     borderMode=cv2.BORDER_REFLECT)


def _distort_swap(region, src, p, fn):
    """앞 화면은 점점 일그러지며 사라지고, 새 화면은 일그러진 상태에서 제자리로 (가운데에서 바뀜)."""
    if p < 0.5:
        a = p * 2
        region[:] = fn(region, a, 0)
        m = _smooth(max(0.0, (p - 0.35) / 0.15))
        if m > 0:
            region[:] = region * (1 - m) + fn(src, 1.0, 1) * m
    else:
        b = (1 - p) * 2
        region[:] = fn(src, b, 1)


def _fx_earthquake(img, a, k):
    r = _rnd(a * 997 + k * 13)
    h, w = img.shape[:2]
    amp = a * 0.08
    out = _affine(img, angle=(r.rand() - 0.5) * 6 * a, scale=1 + a * 0.12,
                  dx=(r.rand() - 0.5) * 2 * amp * w, dy=(r.rand() - 0.5) * 2 * amp * h, border=cv2.BORDER_REFLECT)
    return _dir_blur(out, a * w * 0.04, r.rand() * 180)


def _fx_flicker(img, a, k):
    r = _rnd(a * 733 + k)
    g = 1 + (r.rand() - 0.5) * 2.4 * a
    if r.rand() < a * 0.35:
        g *= 0.15
    return _u8(img * g + (r.rand() * 60 * a))


def _fx_glass(img, a, k):
    h, w = img.shape[:2]
    n = _noise(h, w, 10, 5)
    gy, gx = np.gradient(n)
    s = a * w * 1.2
    return _blur(_remap(img, gx * s, gy * s), a * 3)


def _fx_glitch(img, a, k):
    h, w = img.shape[:2]
    r = _rnd(a * 4211 + k * 7)
    out = img.copy()
    bands = int(4 + a * 14)
    for _ in range(bands):
        y0 = r.randint(0, h)
        bh = max(1, int(r.rand() * h * 0.08))
        sh = int((r.rand() - 0.5) * w * 0.3 * a)
        out[y0:y0 + bh] = np.roll(out[y0:y0 + bh], sh, axis=1)
    d = int(a * w * 0.02) + 1
    out[..., 0] = np.roll(out[..., 0], d, axis=1)
    out[..., 2] = np.roll(out[..., 2], -d, axis=1)
    return out


def _fx_kaleido(img, a, k):
    h, w = img.shape[:2]
    z = _zoomed(img, 1 + a * 1.2)
    out = z.copy()
    hw, hh = w // 2, h // 2
    q = z[:hh, :hw]
    blend = _smooth(a * 1.4)
    k4 = np.vstack([np.hstack([q, q[:, ::-1]]), np.hstack([q[::-1], q[::-1, ::-1]])])
    k4 = cv2.resize(k4, (w, h))
    out = z * (1 - blend) + k4 * blend
    return _spin_blur(out, a * 25)


def _fx_liquid(img, a, k):
    h, w = img.shape[:2]
    yy, xx = np.mgrid[:h, :w].astype(np.float32)
    ph = a * 6 + k * 2
    dx = np.sin(yy / h * 9 + ph) * w * 0.05 * a + (_noise(h, w, 6, 9) - 0.5) * w * 0.15 * a
    dy = np.cos(xx / w * 7 + ph) * h * 0.05 * a
    return _remap(img, dx, dy)


def _fx_vhs(img, a, k):
    h, w = img.shape[:2]
    r = _rnd(a * 1913 + k * 3)
    out = img.copy()
    d = int(a * w * 0.025) + 1
    out[..., 0] = np.roll(img[..., 0], d, axis=1)
    out[..., 2] = np.roll(img[..., 2], -d // 2, axis=1)
    jit = (r.rand(h) - 0.5) * w * 0.03 * a
    rows = np.arange(h)
    for y0 in range(0, h, max(1, h // 40)):
        out[y0:y0 + h // 40] = np.roll(out[y0:y0 + h // 40], int(jit[y0]), axis=1)
    out = out * (1 - 0.25 * a * ((rows % 4) < 2)[:, None, None])
    out = out + (r.rand(h, w, 1) - 0.5) * 90 * a
    return _u8(_blur(out, a * 1.5))


def _fx_chaos(img, a, k):
    return _fx_glitch(_fx_earthquake(_zoomed(img, 1 + a * 0.4), a, k), a * 0.8, k)


def _fx_mosaic(img, a, k):
    h, w = img.shape[:2]
    bs = max(1, int(1 + a * w / 14))
    small = cv2.resize(img, (max(1, w // bs), max(1, h // bs)), interpolation=cv2.INTER_AREA)
    return cv2.resize(small, (w, h), interpolation=cv2.INTER_NEAREST)


def _fx_roll(img, a, k):
    out = _affine(img, angle=a * 90 * (1 if k else -1), scale=1 + a * 0.6, border=cv2.BORDER_REFLECT)
    return _spin_blur(out, a * 20)


def _fx_stretch(img, a, k):
    return _dir_blur(_affine(img, sx=1 + a * 3, sy=1, border=cv2.BORDER_REFLECT), a * img.shape[1] * 0.1)


def _fx_blurdis(img, a, k):
    return _blur(img, a * img.shape[1] * 0.04)


def _fx_dirblur(img, a, k):
    return _dir_blur(img, a * img.shape[1] * 0.25, 0)


def _fx_radblur(img, a, k):
    return _spin_blur(img, a * 40 * (1 if k else -1))


def _fx_zoomblur(img, a, k):
    return _zoom_blur(_zoomed(img, 1 + a * 0.5 if k else 1 + a * 0.1), a * 0.7)


def _fx_lensblur(img, a, k):
    out = _blur(img, a * img.shape[1] * 0.05)
    return _u8(out * (1 + 0.15 * a))


def _fx_glow(img, a, k):
    b = _blur(img, img.shape[1] * 0.03 * (0.3 + a))
    return _u8(img * (1 - 0.3 * a) + b * (0.9 * a) + 200 * a * a)


def _fx_solarize(img, a, k):
    th = 255 * (1 - 0.55 * a)
    sol = np.where(img > th, 255 - img, img)
    return img * (1 - a) + sol * a


def _fx_phosphor(img, a, k):
    g = _blur(img, img.shape[1] * 0.02 * (0.5 + a))
    tint = np.float32([0.8, 1.2, 0.9]).reshape(1, 1, 3)
    return _u8(img * (1 - 0.5 * a) + g * tint * a * 1.1 + 40 * a)


_DIST = {"earthquake": _fx_earthquake, "flicker": _fx_flicker, "glass": _fx_glass, "glitch": _fx_glitch,
         "kaleidoscope": _fx_kaleido, "liquid": _fx_liquid, "vhs": _fx_vhs, "chaos": _fx_chaos,
         "mosaic": _fx_mosaic, "roll": _fx_roll, "stretch": _fx_stretch, "blur_dissolve": _fx_blurdis,
         "directional_blur": _fx_dirblur, "radial_blur": _fx_radblur, "zoom_blur": _fx_zoomblur,
         "lens_blur": _fx_lensblur, "glow": _fx_glow, "solarize": _fx_solarize, "phosphor": _fx_phosphor}


def _light(h, w, kind, p):
    """빛 무늬 (0~1, 더해 줄 밝기). kind: leak/chroma/sweep/flare/ray/stripe"""
    yy, xx = np.mgrid[:h, :w].astype(np.float32)
    nx, ny = xx / w, yy / h
    if kind in ("leak", "chroma"):
        cx = -0.3 + 1.6 * p
        d = np.hypot((nx - cx) * 1.2, (ny - 0.3) * 0.9)
        m = np.clip(1 - d / 0.9, 0, 1) ** 1.5
        col = np.float32([255, 170, 90]) if kind == "leak" else None
        if col is None:
            hue = (nx * 2 + ny + p * 2) % 1.0
            col = np.stack([0.5 + 0.5 * np.cos(2 * math.pi * (hue + s)) for s in (0, 1 / 3, 2 / 3)], -1) * 255
            return m[..., None] * col
        return m[..., None] * col.reshape(1, 1, 3)
    if kind == "sweep":
        pos = -0.4 + 1.8 * p
        d = np.abs((nx + ny * 0.5) / 1.5 - pos)
        return (np.clip(1 - d / 0.12, 0, 1) ** 2)[..., None] * 255
    if kind == "flare":
        cx, cy = 0.15 + 0.7 * p, 0.35
        d = np.hypot((nx - cx) * w / h, ny - cy)
        core_ = np.clip(1 - d / 0.25, 0, 1) ** 2
        streak = np.clip(1 - np.abs(ny - cy) / 0.015, 0, 1) * np.clip(1 - np.abs(nx - cx) / 0.6, 0, 1)
        return (core_ + streak * 0.8)[..., None] * np.float32([255, 230, 200]).reshape(1, 1, 3)
    if kind == "ray":
        ang = np.arctan2(ny - 0.5, (nx - 0.5) * w / h)
        rays = (np.sin(ang * 14 + p * 3) * 0.5 + 0.5) ** 6
        d = np.hypot((nx - 0.5) * w / h, ny - 0.5)
        return (rays * np.clip(1 - d / 1.2, 0, 1) + np.clip(1 - d / 0.3, 0, 1))[..., None] * 255
    if kind == "stripe":
        bands = (np.sin((nx * 3 + ny * 0.5 - p * 2) * 2 * math.pi * 3) * 0.5 + 0.5) ** 8
        return bands[..., None] * 150
    return np.zeros((h, w, 1), np.float32)


def apply_fx2(region, src, fx, p, entering):
    """프리미어 최신 전환을 흉내. 처리했으면 True."""
    if cv2 is None:
        return False
    h, w = region.shape[:2]
    sp = _smooth(p)
    k = 1 if entering else 0
    if fx in _DIST:
        fn = _DIST[fx]
        _distort_swap(region, src, p, fn)
        return True
    if fx == "tv_power":                   # TV 켜지듯: 가로선 → 세로로 펴짐
        a = min(1.0, p * 2.2)
        b = max(0.0, (p - 0.35) / 0.65)
        sx = max(0.01, _smooth(a))
        sy = max(0.006, _smooth(b) ** 1.3)
        img = _affine(src, sx=sx, sy=sy)
        m = _affine(np.ones((h, w), np.float32), sx=sx, sy=sy)
        bright = (1 - b) * 180
        region[:] = region * 0 + _u8(img + bright) * m[..., None]
        return True
    if fx in ("dissolve_impacts", "flash", "blur_to_color", "luma_fade"):
        if fx == "dissolve_impacts":
            e = _smooth(sp)
            region[:] = _u8(region * (1 - e) + src * e + 25 * math.sin(math.pi * p))
        elif fx == "flash":
            fl = math.exp(-((p - 0.5) / 0.12) ** 2)
            base = region * (1 - sp) + src * sp if p > 0.5 else region
            if p > 0.5:
                base = src * min(1.0, (p - 0.4) * 3) + region * max(0.0, 1 - (p - 0.4) * 3)
            region[:] = _u8(base + 255 * fl)
        elif fx == "blur_to_color":
            col = np.float32([255, 245, 235]).reshape(1, 1, 3)
            if p < 0.5:
                a = p * 2
                region[:] = _blur(region, a * w * 0.04) * (1 - a) + col * a
            else:
                b = (1 - p) * 2
                region[:] = _blur(src, b * w * 0.04) * (1 - b) + col * b
        else:
            lum = cv2.cvtColor(_u8(src).astype(np.uint8), cv2.COLOR_RGB2GRAY).astype(np.float32) / 255
            _reveal(region, src, 1 - lum, sp, 0.15)
        return True
    if fx in ("burn_alpha", "burn_chroma", "grunge"):
        n = _noise(h, w, 7, 21 if fx != "grunge" else 33)
        if fx == "grunge":
            n = np.clip(n * 0.7 + _rnd(5).rand(h, w).astype(np.float32) * 0.3, 0, 1)
        q = sp if entering else 1 - sp
        tmp = region.copy()
        if entering:
            _reveal(region, src, n, q * 1.05, 0.03)
        else:
            region[:] = src
            _reveal(region, tmp, n, q * 1.05, 0.03)
        edge = np.clip(1 - np.abs(n - q * 1.05) / 0.05, 0, 1)
        if fx == "burn_alpha":
            glow = edge[..., None] * np.float32([255, 140, 30]).reshape(1, 1, 3)
        elif fx == "burn_chroma":
            hue = (n * 3 + p) % 1.0
            glow = edge[..., None] * np.stack([0.5 + 0.5 * np.cos(2 * math.pi * (hue + s)) for s in (0, 1 / 3, 2 / 3)], -1) * 255
        else:
            glow = edge[..., None] * 40
        region[:] = _u8(region + glow)
        return True
    if fx in ("light_leak", "chroma_leak", "light_sweep", "flare", "ray", "stripe"):
        kind = {"light_leak": "leak", "chroma_leak": "chroma", "light_sweep": "sweep"}.get(fx, fx)
        lg = _light(h, w, kind, p)
        peak = math.sin(math.pi * p)
        mix = _smooth(min(1.0, max(0.0, (p - 0.3) / 0.4)))
        base = region * (1 - mix) + src * mix
        if fx == "ray":
            base = _zoom_blur(base, 0.25 * peak)
        region[:] = _u8(base + lg * peak * 1.2)
        return True
    if fx == "soft_wipe":                  # 아주 부드러운 경계로 닦임
        if entering:
            _reveal(region, src, _field("wipe", h, w), sp, 0.4)
        else:
            tmp = region.copy()
            region[:] = src
            _reveal(region, tmp, _field("wipe", h, w), 1 - sp, 0.4)
        return True
    if fx in ("linear_wipe", "neon_wipe", "star_wipe", "stretch_wipe"):
        if fx == "star_wipe":
            yy, xx = np.mgrid[:h, :w].astype(np.float32)
            ang = np.arctan2(yy - h / 2, xx - w / 2) + math.pi / 2
            r = np.hypot(xx - w / 2, yy - h / 2) / math.hypot(w / 2, h / 2)
            star = 0.55 + 0.45 * np.cos(ang * 5)
            f = np.clip(r / (0.45 + 0.55 * star) * 0.55, 0, 1)
            soft = 0.02
        else:
            f = _field("gradient_wipe", h, w) if fx == "linear_wipe" else _field("wipe", h, w)
            soft = 0.03
        if fx == "stretch_wipe":           # 경계 근처가 늘어나며 닦임
            e = sp
            img = _affine(src, sx=1 + (1 - e) * 1.5, sy=1, dx=-(1 - e) * w * 0.4, border=cv2.BORDER_REFLECT)
            src = _dir_blur(img, (1 - e) * w * 0.08)
        if entering:
            _reveal(region, src, f, sp, soft)
        else:
            tmp = region.copy()
            region[:] = src
            _reveal(region, tmp, f, 1 - sp, soft)
        if fx == "neon_wipe":
            q = sp if entering else 1 - sp
            edge = np.clip(1 - np.abs(f - q) / 0.02, 0, 1)[..., None]
            region[:] = _u8(region + edge * np.float32([120, 220, 255]).reshape(1, 1, 3) * 1.5)
        return True
    if fx in ("push_impacts", "travel_motion"):
        off = (1 - sp) * w
        img = _dir_blur(src, (1 - sp) * w * 0.15 * math.sin(math.pi * min(1, p * 1.2)))
        if fx == "push_impacts" and entering:
            prev = _dir_blur(region.copy(), (1 - sp) * w * 0.15)
            region[:] = 0
            _shift(region, prev, off - w, 0)
        _shift(region, img, off if entering else -off, 0)
        return True
    if fx == "frame_impacts":
        sc = 0.55 + 0.45 * sp
        img = _affine(src, scale=sc)
        m = _affine(np.ones((h, w), np.float32), scale=sc)
        border = _affine(np.ones((h, w), np.float32), scale=min(1.0, sc + 0.03)) - m
        region[:] = region * (1 - sp) * (1 - m[..., None])
        _over(region, img, m)
        region[:] = _u8(region + border[..., None] * 255 * (1 - sp))
        return True
    if fx in ("block_motion", "typewriter", "plateau_wipe", "shape_flow"):
        n_x = 6 if fx == "block_motion" else 16 if fx == "typewriter" else 8
        n_y = max(1, int(round(n_x * h / w)))
        cw, ch = w / n_x, h / n_y
        r = _rnd(7)
        for iy in range(n_y):
            for ix in range(n_x):
                x0, x1, y0, y1 = int(ix * cw), int((ix + 1) * cw), int(iy * ch), int((iy + 1) * ch)
                if fx == "typewriter":
                    t0 = (iy * n_x + ix) / (n_x * n_y)
                    q = 1.0 if sp >= t0 + 1 / (n_x * n_y) else 0.0
                    if q:
                        region[y0:y1, x0:x1] = src[y0:y1, x0:x1]
                    continue
                t0 = (ix + iy) / (n_x + n_y) * 0.6 if fx != "block_motion" else r.rand() * 0.5
                q = _smooth((sp - t0) / 0.4)
                if q <= 0:
                    continue
                if fx == "block_motion":       # 조각이 아래에서 올라옴
                    tile = region[y0:y1, x0:x1]
                    _shift(tile, src[y0:y1, x0:x1], 0, (1 - q) * (y1 - y0))
                elif fx == "plateau_wipe":     # 칸이 가운데에서 커짐
                    tile = region[y0:y1, x0:x1]
                    th_, tw_ = y1 - y0, x1 - x0
                    hh, hw = int(th_ * q / 2), int(tw_ * q / 2)
                    cy, cx = th_ // 2, tw_ // 2
                    tile[cy - hh:cy + hh, cx - hw:cx + hw] = src[y0:y1, x0:x1][cy - hh:cy + hh, cx - hw:cx + hw]
                else:                          # 모양 흐름: 동그라미가 커짐
                    tile = region[y0:y1, x0:x1]
                    yy, xx = np.ogrid[:y1 - y0, :x1 - x0]
                    rr = q * math.hypot(cw, ch) * 0.75
                    mm = (xx - cw / 2) ** 2 + (yy - ch / 2) ** 2 <= rr * rr
                    tile[mm] = src[y0:y1, x0:x1][mm]
        return True
    if fx in ("flip_motion", "3d_spin", "3d_roll", "fold_motion", "spin_motion", "pop_motion", "pull_motion",
              "spring_motion", "film_roll", "louver", "mirror", "panel_wipe", "slice", "wave"):
        if fx in ("flip_motion", "3d_spin"):
            deg = (1 - sp) * (90 if fx == "flip_motion" else 180)
            if fx == "3d_spin" and deg > 90:
                prev = region.copy()
                region[:] = 0
                img, m = _rot_y(prev, 180 - deg)
                _over(region, img, m)
                return True
            img, m = _rot_y(src, deg)
            region[:] = region * (1 - sp)
            _over(region, img, m)
        elif fx == "3d_roll":
            img, m = _rot_x(src, (1 - sp) * 90)
            region[:] = region * (1 - sp)
            _over(region, img, m)
        elif fx == "fold_motion":
            hw = w // 2
            deg = (1 - sp) * 90
            l, ml = _rot_y(src[:, :hw].copy(), deg)
            r_, mr = _rot_y(src[:, hw:].copy(), -deg)
            region[:] = region * (1 - sp)
            _over(region[:, :hw], l, ml)
            _over(region[:, hw:], r_, mr)
        elif fx == "spin_motion":
            sc = max(0.01, sp)
            img = _spin_blur(_affine(src, angle=(1 - sp) * 360, scale=sc), (1 - sp) * 30)
            m = _affine(np.ones((h, w), np.float32), angle=(1 - sp) * 360, scale=sc)
            region[:] = region * (1 - sp)
            _over(region, img, m)
        elif fx == "pop_motion":
            sc = max(0.01, _ease_out_back(min(1.0, p * 1.15)))
            img = _affine(src, scale=sc)
            m = _affine(np.ones((h, w), np.float32), scale=sc)
            _over(region, img, m)
        elif fx == "pull_motion":
            sc = 1 + (1 - sp) * 1.5
            img = _zoom_blur(_zoomed(src, sc), (1 - sp) * 0.5)
            region[:] = region * (1 - sp) + img * sp
        elif fx == "spring_motion":
            off = (1 - _spring(p)) * h
            _shift(region, src, 0, off)
        elif fx == "film_roll":            # 필름처럼 위로 감김 (칸 사이 검은 띠)
            off = (1 - sp) * (h + h * 0.08)
            prev = region.copy()
            region[:] = 0
            _shift(region, prev, 0, off - h - h * 0.08)
            _shift(region, src, 0, off)
            region[:] = _dir_blur(region, math.sin(math.pi * p) * h * 0.12, 90)
        elif fx == "louver":               # 세로 블라인드가 돌며 열림
            n = 8
            for b in range(n):
                x0, x1 = b * w // n, (b + 1) * w // n
                img, m = _rot_y(src[:, x0:x1].copy(), (1 - sp) * 90, depth=0.2)
                _over(region[:, x0:x1], img, m)
        elif fx == "mirror":               # 양쪽에서 거울처럼 접혀 들어옴
            hw = w // 2
            q = 1 - sp
            region[:] = region * (1 - sp)
            _shift(region[:, :hw], src[:, :hw], -q * hw, 0)
            _shift(region[:, hw:], src[:, hw:], q * (w - hw), 0)
            if q > 0.02:                   # 가운데 이음매에 거울 반사처럼 밝은 선
                c0 = max(0, int(hw - q * hw) - 2)
                region[:, c0:c0 + 3] = _u8(region[:, c0:c0 + 3] + 120 * q)
        elif fx == "panel_wipe":           # 세로 판넬이 차례로 내려옴
            n = 5
            for b in range(n):
                x0, x1 = b * w // n, (b + 1) * w // n
                q = _smooth((sp - b * 0.1) / 0.6)
                if q > 0:
                    _shift(region[:, x0:x1], src[:, x0:x1], 0, -(1 - q) * h)
        elif fx == "slice":                # 비스듬한 조각이 번갈아 미끄러져 들어옴
            n = 7
            yy, xx = np.mgrid[:h, :w]
            band = ((yy + xx * 0.35) / (h + w * 0.35) * n).astype(int)
            tmp = region.copy()
            for b in range(n):
                q = _smooth((sp - b * 0.06) / 0.6)
                moved = np.zeros_like(src)
                _shift(moved, src, (1 - q) * w * (1 if b % 2 else -1), 0)
                mm = (band == b)
                if q > 0:
                    tmp[mm] = moved[mm]
            region[:] = tmp
        elif fx == "wave":
            img = _fx_liquid(src, (1 - sp), 1)
            _reveal(region, img, _field("wipe", h, w), sp, 0.15)
        return True
    if fx == "page_peel_fi":
        apply_fx(region, src, "page_peel", p, entering)
        return True
    return False


# -------------------------- 타임라인 변환 --------------------------
def slot_rects(orient):
    if orient == "H":
        cw, ch = (W - GAP) // 2, (H - GAP) // 2
        rects = {q: (c * (cw + GAP), r * (ch + GAP), cw, ch) for q, (c, r) in QUAD_POS.items()}
        return [(q, rects[q]) for q in GRID4_ORDER]
    cw = (W - 2 * GAP) // 3
    rects = {i: (i * (cw + GAP), 0, cw, H) for i in range(3)}
    return [(i, rects[i]) for i in GRID3_ORDER]


def corner_texts(shots, month=None):
    """샷마다 오른쪽(제목 반대쪽) 위에 나올 월 글자. 직접 정한 글자(text2)가 우선,
    아니면 제목이 있는 첫 샷에 월을 함께 넣음 (제목을 다른 샷으로 옮기면 월도 따라감)."""
    auto = next((i for i, s in enumerate(shots) if (s.get("text") or "").strip()), 0)
    return [(s["text2"] if s.get("text2") is not None else (month or "") if i == auto else "").strip()
            for i, s in enumerate(shots)]


def timeline(shots, caption=None, month=None):
    """샷 목록 → 클립 목록. track 1~4, start/end(프레임), head/tail: black|cut."""
    clips, t, rows = [], 0, []
    # 제목(세션 자막)이 들어갈 샷: 편집 화면에서 정했으면(caption 표시) 그 샷, 아니면 첫 샷
    explicit = any("caption" in s or "text" in s for s in shots)
    bars = {}                                # 샷 번호 → 위아래 검은 여백이 있는 샷인지
    corners = corner_texts(shots, month) if CAPTION else [""] * len(shots)

    def add_corner(no, st, en, it, bh):      # 월 글자: 제목과 따로 움직일 수 있게 V7 트랙에
        if corners[no - 1]:
            clips.append(dict(track=7, start=st, end=en, item=it, kind="overlay", head="black", tail="black",
                              rect=(0, 0, W, H), shot=no, caption=corners[no - 1], corner=True,
                              name=f"월_{corners[no - 1]}", bh=bh))
    for no, s in enumerate(shots, 1):
        # 샷 글자: 편집 화면에서 샷마다 넣은 글자(text) → 없으면 예전 방식(첫 샷에 폴더 제목)
        if "text" in s:
            txt = (s.get("text") or "").strip() or None
        elif explicit:
            txt = caption if s.get("caption") else None
        else:
            txt = caption if no == 1 else None
        has_cap = bool(CAPTION and txt)
        if s["kind"] in ("single", "single_video"):
            it = s["item"]
            dur = shot_frames(s)
            if s["kind"] == "single_video" and it.a["h"] > it.a["w"]:
                # 세로 영상 한장샷: 화면을 억지로 채우지 않고, 흐린 배경 위에 영상 전체가 보이게
                clips.append(dict(track=1, start=t, end=t + dur, item=it, kind="blurbg", head="black",
                                  tail="black", rect=(0, 0, W, H), shot=no, name=f"배경_{it.name}"))
                clips.append(dict(track=2, start=t, end=t + dur, item=it, kind="single_video", head="black",
                                  tail="black", rect=(0, 0, W, H), motion=None, shot=no, fit=True))
            else:
                clips.append(dict(track=1, start=t, end=t + dur, item=it, kind=s["kind"], head="black",
                                  tail="black", rect=(0, 0, W, H), motion=s.get("motion"), shot=no))
            cap = txt if has_cap else None
            portrait = it.a.get("h", 0) > it.a.get("w", 0)
            bars[no] = bool(LETTERBOX and not portrait)
            if bars[no]:   # 검은 여백: 페이드 없이 그대로 (원래 그 비율인 것처럼). 세로 자료는 여백 없이 꽉 차게
                clips.append(dict(track=5, start=t, end=t + dur, item=it, kind="overlay", head="none",
                                  tail="none", rect=(0, 0, W, H), shot=no, caption=None, name="레터박스"))
            if cap:                # 자막은 사진과 같이 페이드
                clips.append(dict(track=6, start=t, end=t + dur, item=it, kind="overlay", head="black",
                                  tail="black", rect=(0, 0, W, H), shot=no, caption=cap, name=f"자막_{cap}",
                                  bh=0 if portrait else None))
            add_corner(no, t, t + dur, it, 0 if portrait else None)
            rows.append([no, ("한장샷" if s["kind"] == "single" else "한장샷(영상)") + (" 환기용" if s.get("breather") else ""),
                         tc(t), "전체", it.name, s.get("motion") or ""])
            s["start"], s["end"] = t, t + dur
            t += dur
            continue
        order = slot_rects(s["orient"])
        n, k = s["n"], s["k"]
        photos = list(s["photos"])
        label = "가로4장" if s["orient"] == "H" else "세로3장"
        vids, vslots = s["videos"], s["vslots"]
        track_of = {sid: r + 1 for r, (sid, _) in enumerate(order)}
        rect_of = dict(order)

        def slot_name(sid):
            return f"{sid}사분면" if s["orient"] == "H" else ["왼쪽", "가운데", "오른쪽"][sid]
        photo_slots = [sid for sid, _ in order if sid not in vslots]
        m, nv = len(photo_slots), len(vids)
        # 등장: 영상1 → 영상2 → 사진 칸들, 모두 FADE 간격으로 순서대로
        # 퇴장: VIDEO_EXIT="first"면 같은 순서(영상 먼저), "last"면 사진 다 나간 뒤 영상1 → 영상2
        lens = screen_frames(s)
        cum = [sum(lens[:j]) for j in range(k + 1)]      # 화면이 바뀌는 때 (칸별 등장 간격 빼고)
        photo_end_last = t + cum[k] + (nv + m - 1) * FADE
        for i, (v, sid) in enumerate(zip(vids, vslots)):
            st = t + i * FADE
            en = t + cum[k] + i * FADE if VIDEO_EXIT == "first" else photo_end_last + (i + 1) * FADE
            clips.append(dict(track=track_of[sid], start=st, end=en, item=v, kind="slot_video",
                              head="black", tail="black", rect=rect_of[sid], shot=no))
            rows.append([no, f"{label} 연속x{k}", tc(st), slot_name(sid), v.name,
                         f"영상 고정({i + 1}번째 등장)"])
        cells = grid_cells(s)
        n_added = nv
        for p, sid in enumerate(photo_slots):
            base = t + (nv + p) * FADE
            bounds = [base + x for x in slot_bounds(s, sid)]
            runs = slot_runs(cells.get(sid, []), k)
            for r, (it, j0, j1) in enumerate(runs):
                st, en = bounds[j0], bounds[j1]
                clips.append(dict(track=track_of[sid], start=st, end=en, item=it, kind="slot",
                                  head="black" if r == 0 else "cut",
                                  tail="black" if r == len(runs) - 1 else "cut", rect=rect_of[sid], shot=no))
                n_added += 1
                rows.append([no, f"{label} 연속x{k} ({j0 + 1}/{k})", tc(st), slot_name(sid), it.name,
                             f"묶음{it.group}" if it.group else ""])
        sec_end = max([c["end"] for c in clips[-n_added:]] + [t + 1]) if n_added else t + 1
        it0 = (vids or photos or [None])[0]
        add_corner(no, t, sec_end, it0, 0)
        if has_cap:            # 연속샷 위 제목: 검은 여백이 없으니 화면 안쪽에 테두리 글씨로
            clips.append(dict(track=6, start=t, end=sec_end, item=it0, kind="overlay", head="black",
                              tail="black", rect=(0, 0, W, H), shot=no, caption=txt, name=f"자막_{txt}", bh=0))
        s["start"], s["end"] = t, sec_end
        t = sec_end
    fit_captions(clips, t, shots, bars)
    rows.sort(key=lambda r: (r[0], r[2]))
    sfx = {no: dict(sh.get("fx") or {}) for no, sh in enumerate(shots, 1)}
    for c in clips:
        c["sfx"] = sfx.get(c["shot"])
    assign_fx(clips)
    return clips, t, rows


def fit_captions(clips, total, shots, bars):
    """자막·월 글자를 정한 길이로 맞춤. 샷이 자막보다 짧으면 다음 샷 위까지 이어지고,
    같은 자리에 다음 글자가 나오거나 영상이 끝나면 거기서 끝남."""
    for tr in (6, 7):
        caps = sorted((c for c in clips if c["track"] == tr), key=lambda c: c["start"])
        for c, nxt in zip(caps, caps[1:] + [None]):
            c["end"] = min(c["start"] + caption_frames(shots[c["shot"] - 1]), nxt["start"] if nxt else total)
            if c.get("bh") is None and any(s["start"] < c["end"] and s["end"] > c["start"] and not bars.get(no)
                                           for no, s in enumerate(shots, 1)):
                c["edge"] = True           # 검은 여백이 없는 샷까지 이어지면 사진 위에서도 읽히게 테두리


# ---- 길이 (편집 화면에서 정한 값은 초로 저장: sec=한장샷, secs=연속샷 화면별, shift=칸별 바뀌는 때, text_sec=자막)
def min_frames():
    """샷·화면·자막의 최소 길이: 나타나고 사라질 시간은 있어야 함."""
    return FADE * 2 + 1


def sec_frames(sec):
    return max(min_frames(), int(round(float(sec) * TIMEBASE)))


def caption_frames(s):
    return sec_frames(s.get("text_sec") or CAPTION_SEC)


def screen_frames(s):
    """연속샷의 화면별 길이(프레임) k개. 따로 정하지 않은 화면은 '사진 지속' 설정."""
    secs = list(s.get("secs") or [])[:s["k"]]
    secs += [None] * (s["k"] - len(secs))
    return [sec_frames(x) if x else STILL for x in secs]


def slot_bounds(s, sid):
    """연속샷 한 칸에서 사진이 바뀌는 때 k+1개 (칸 시작 기준 프레임). 칸별로 앞뒤로 민 값(shift, 초)을 더함."""
    lens = screen_frames(s)
    k = s["k"]
    out = [sum(lens[:j]) for j in range(k + 1)]
    shift = list((s.get("shift") or {}).get(sid) or [])
    if any(shift):
        lo = min([min_frames()] + lens)
        for j in range(1, k):
            want = out[j] + int(round((shift[j - 1] if j <= len(shift) else 0) * TIMEBASE))
            out[j] = max(out[j - 1] + lo, min(want, out[k] - (k - j) * lo))
    return out


def slot_runs(items, k):
    """한 칸의 사진 목록 [[사진, 시작 화면, 끝 화면]] (빈 자리는 앞 사진을 늘려서 채움)."""
    runs = []
    for j, it in enumerate(items[:k]):
        if it is None:
            if runs:
                runs[-1][2] = j + 1
            continue
        runs.append([it, j, j + 1])
    if runs:
        runs[0][1] = 0
        runs[-1][2] = k
    return runs


def grid_extra(s):
    """연속샷 길이에서 화면 길이 합을 뺀 나머지 (칸별 등장·퇴장 간격)."""
    return (s["n"] - 1) * FADE + (len(s["vslots"]) * FADE if VIDEO_EXIT == "last" else 0)


def shot_frames(s):
    """샷 길이(프레임)."""
    if s["kind"] == "single":
        return sec_frames(s["sec"]) if s.get("sec") else STILL
    if s["kind"] == "single_video":
        want = sec_frames(s["sec"]) if s.get("sec") else SINGLE_VIDEO_MAX
        return max(min_frames(), min(want, s["item"].frames))
    return sum(screen_frames(s)) + grid_extra(s)


def video_room(s):
    """연속샷 화면 길이 합의 최대치(프레임): 칸의 영상이 먼저 끝나 멈추지 않는 한도. 영상이 없으면 None."""
    if not s["videos"]:
        return None
    return min(v.frames for v in s["videos"]) - video_need(0, s["n"])


def shot_video_need(s):
    """이 연속샷의 영상 칸에 들어가려면 필요한 영상 길이(프레임)."""
    return sum(screen_frames(s)) + video_need(0, s["n"])


MAX_SEC = 120               # 편집 화면에서 정할 수 있는 최대 길이(초)


def _secs(frames):
    return round(frames / TIMEBASE, 4)


def set_shot_len(s, sec):
    """샷 전체 길이(초)를 바꿈. 연속샷은 화면마다 같은 비율로. 정한 대로 못 하면 이유를 돌려줌."""
    want = int(round(min(MAX_SEC, sec) * TIMEBASE))
    if s["kind"] == "single":
        s["sec"] = _secs(max(min_frames(), want))
        return None if want >= min_frames() else f"가장 짧게는 {min_frames() / TIMEBASE:.1f}초예요."
    if s["kind"] == "single_video":
        top = max(min_frames(), s["item"].frames)
        s["sec"] = _secs(max(min_frames(), min(top, want)))
        return (f"이 영상은 {top / TIMEBASE:.1f}초까지만 있어요." if want > top else
                None if want >= min_frames() else f"가장 짧게는 {min_frames() / TIMEBASE:.1f}초예요.")
    lens, room, why = screen_frames(s), video_room(s), None
    total = want - grid_extra(s)
    if room is not None and total > room:
        total, why = room, f"칸의 영상이 짧아서 {(room + grid_extra(s)) / TIMEBASE:.1f}초까지만 늘릴 수 있어요."
    low = min_frames() * s["k"]
    if total < low:
        total, why = low, f"이 연속샷은 가장 짧게 {(low + grid_extra(s)) / TIMEBASE:.1f}초예요."
    old = sum(lens)
    new = [max(min_frames(), int(x * total / old)) for x in lens]
    while sum(new) != total:                 # 반올림으로 남거나 모자란 프레임은 가장 긴 화면에서 맞춤
        new[new.index(max(new))] += 1 if sum(new) < total else -1
    s["secs"] = [_secs(x) for x in new]
    if s.get("shift"):
        s["shift"] = {sid: [x * total / old for x in v] for sid, v in s["shift"].items()}
    return why


def set_screen_len(s, j, sec):
    """연속샷 j번째 화면 길이(초)를 바꿈 (샷 전체 길이도 그만큼 달라짐)."""
    lens, room, why = screen_frames(s), video_room(s), None
    want = int(round(min(MAX_SEC, sec) * TIMEBASE))
    if room is not None and want > room - (sum(lens) - lens[j]):
        want = room - (sum(lens) - lens[j])
        why = f"칸의 영상이 짧아서 이 화면은 {max(want, min_frames()) / TIMEBASE:.1f}초까지만 늘릴 수 있어요."
    if want < min_frames():
        want, why = min_frames(), why or f"가장 짧게는 {min_frames() / TIMEBASE:.1f}초예요."
    secs = list(s.get("secs") or [])[:s["k"]]
    secs += [None] * (s["k"] - len(secs))
    secs[j] = _secs(want)
    s["secs"] = secs
    return why


def photo_frames(s, sid, j):
    """연속샷 칸(sid)의 j번째 화면에 보이는 사진의 길이(프레임)."""
    b = slot_bounds(s, sid)
    j0, j1 = next(((a, z) for _, a, z in slot_runs(grid_cells(s)[sid], s["k"]) if a <= j < z), (j, j + 1))
    return b[j1] - b[j0]


def set_photo_len(s, sid, j, sec):
    """연속샷 안의 사진 한 장 길이(초)만 바꿈. 샷 길이는 그대로고 같은 칸의 이웃 사진이 그만큼 짧아지거나 길어짐."""
    k, lens = s["k"], screen_frames(s)
    runs = slot_runs(grid_cells(s)[sid], k)
    r = next((n for n, (_, a, z) in enumerate(runs) if a <= j < z), None)
    if r is None:
        return "빈 칸이에요."
    if len(runs) == 1:                       # 이 칸에 한 장뿐 → 샷 길이를 바꿈
        return set_shot_len(s, (int(round(sec * TIMEBASE)) + grid_extra(s)) / TIMEBASE)
    b = slot_bounds(s, sid)
    o = r + 1 if r + 1 < len(runs) else r - 1               # 길이를 주고받을 이웃 사진 (다음 사진, 마지막이면 앞 사진)
    (_, a0, a1), (_, o0, o1) = runs[r], runs[o]
    both = b[a1] - b[a0] + b[o1] - b[o0]
    want = int(round(sec * TIMEBASE))
    low, top = min_frames() * (a1 - a0), both - min_frames() * (o1 - o0)
    n = max(low, min(top, want))
    first, second = (a0, a1, o1) if o > r else (o0, o1, a1), n if o > r else both - n
    x, y, z = first
    start, end = b[x], b[z]
    cut = start + second
    for i in range(x + 1, z):                # 한 사진이 여러 화면에 걸친 경우 그 안은 고르게 나눔
        b[i] = cut if i == y else round(start + (cut - start) * (i - x) / (y - x)) if i < y else \
            round(cut + (end - cut) * (i - y) / (z - y))
    base = [sum(lens[:i]) for i in range(k + 1)]
    s["shift"] = {**(s.get("shift") or {}), sid: [_secs(b[i] - base[i]) for i in range(1, k)]}
    if want > top:
        return f"{'다음' if o > r else '앞'} 사진이 나올 시간이 있어야 해서 {top / TIMEBASE:.1f}초까지예요. 화면이나 샷 길이를 먼저 늘려 주세요."
    return f"가장 짧게는 {low / TIMEBASE:.1f}초예요." if want < low else None


def shot_clips(shots, i, month=None):
    """i번째 샷이 나오는 동안의 클립들 (샷 시작을 0으로). 앞 샷에서 이어지는 자막도 들어감. (클립들, 길이)."""
    shots = [dict(s) for s in shots]
    clips, _, _ = timeline(shots, month=month)
    st, en = shots[i]["start"], shots[i]["end"]
    out = [c for c in clips if c["shot"] == i + 1 or (c["track"] in (6, 7) and c["start"] < en and c["end"] > st)]
    for c in out:
        c["start"], c["end"] = c["start"] - st, c["end"] - st
    return out, en - st


def prepare_preview(clips, scale=0.5):
    """편집 화면 '샷 미리보기'용: 파일을 만들지 않고 Previewer가 쓸 그림만 작게 준비."""
    def small(path):
        with Image.open(path) as im:
            im.draft("RGB", (int(W * scale) * 2, int(H * scale) * 2))
            im = ImageOps.exif_transpose(im).convert("RGB")
            im.thumbnail((int(W * scale) * 2, int(W * scale) * 2))
            return im
    for c in clips:
        it = c["item"]
        if c["kind"] == "slot":
            x, y, w, h = c["rect"]
            c["preview_crop"] = smart_crop(small(it.path), max(2, int(w * scale)), max(2, int(h * scale)), it.a.get("faces"))
        elif c["kind"] == "overlay":
            c["preview_overlay"] = make_overlay(c["caption"], c.get("bh"), c.get("corner"), c.get("edge"))
        elif c["kind"] == "single":
            im = small(it.path)
            sw, sh = int(W * scale * SINGLE_RENDER), int(H * scale * SINGLE_RENDER)
            c["preview_img"] = fit_blur(im, sw, sh) if im.width < im.height else smart_crop(im, sw, sh, it.a.get("faces"))
        elif c["kind"] == "blurbg":
            fr = video_frame(it.path) or Image.new("RGB", (W, H), (20, 20, 20))
            c["preview_img"] = blur_bg(fr, int(W * scale), int(H * scale))
    bgs = {(c["shot"], c["start"]): c for c in clips if c["kind"] == "blurbg"}
    for c in clips:
        if c.get("fit") and (c["shot"], c["start"]) in bgs:
            c["bg_img"] = bgs[(c["shot"], c["start"])]["preview_img"]
    return clips


def grid_cells(s):
    """연속샷의 사진 칸 구성 {칸번호: [k개 사진(빈 자리는 None)]}. 편집 화면에서 바꾼 값(cells)이 있으면 그걸 씀."""
    if s.get("cells") is not None:
        return {int(sid): list(v) for sid, v in s["cells"].items()}
    order = [sid for sid, _ in slot_rects(s["orient"]) if sid not in s["vslots"]]
    m, k = len(order), s["k"]
    out = {}
    for p, sid in enumerate(order):
        items = list(s["photos"][p::m][:k])
        out[sid] = items + [None] * (k - len(items))
    return out


MERGE_MAX = 6               # 손으로 합칠 때 연속샷 하나에 들어가는 최대 화면 수 (자동 구성은 SECTION_SHOTS)


def shot_items(s):
    """샷에 든 자료를 화면에 나오는 순서대로 (사진들, 영상들)."""
    if s["kind"] != "grid":
        return ([], [s["item"]]) if s["item"].is_video else ([s["item"]], [])
    cells = grid_cells(s)
    order = [sid for sid, _ in slot_rects(s["orient"]) if sid in cells]
    return [cells[sid][j] for j in range(s["k"]) for sid in order if j < len(cells[sid]) and cells[sid][j] is not None], list(s["videos"])


def shot_orient(s):
    """합칠 때의 방향: 가로 'H' / 세로 'V'."""
    if s["kind"] == "grid":
        return s["orient"]
    it = s["item"]
    return ("H" if it.a["w"] >= it.a["h"] else "V") if it.is_video else ("V" if it.cat == "V" else "H")


def merge_shots(shots):
    """여러 샷(한장샷·연속샷)을 연속샷 하나로. 돌려주는 값: (연속샷, 칸에 못 들어간 영상들, 사진이 없어 검게 나올 칸 수).
    가로·세로가 섞였거나 너무 많으면 ValueError(화면에 보여 줄 이유)."""
    if len(shots) < 2:
        raise ValueError("합칠 샷을 2개 이상 골라 주세요.")
    orients = {shot_orient(s) for s in shots}
    if len(orients) > 1:
        raise ValueError("가로와 세로는 한 연속샷으로 합칠 수 없어요. 같은 방향끼리 골라 주세요.")
    orient = orients.pop()
    n = 4 if orient == "H" else 3
    photos, videos = [], []
    for s in shots:
        ps, vs = shot_items(s)
        photos += ps
        videos += vs
    # 영상은 연속샷이 끝날 때까지 칸을 지켜야 하므로, 길이가 되는 영상만 칸에 넣음 (되도록 많이)
    for nv in range(min(len(videos), 2 if orient == "H" and VIDEO_PAIR else 1), -1, -1):
        per = n - nv
        k = max(1, math.ceil(len(photos) / per))
        fit = [v for v in videos if v.frames >= video_need(k, n)][:nv]
        if len(fit) == nv:
            break
    if not photos and not fit:
        raise ValueError("영상이 너무 짧아서 연속샷 칸에 넣을 수 없어요.")
    if k > MERGE_MAX:
        raise ValueError(f"너무 많아요. 연속샷 하나에는 화면 {MERGE_MAX}개(사진 {MERGE_MAX * per}장)까지 들어가요.")
    if nv == 2:
        vslots = next((list(s["vslots"]) for s in shots if s["kind"] == "grid" and len(s["vslots"]) == 2), list(VIDEO_PAIRS[0]))
    elif nv == 1:
        vslots = [VIDEO_QUADRANT if orient == "H" else VIDEO_COLUMN]
    else:
        vslots = []
    first, last = shots[0].get("fx") or {}, shots[-1].get("fx") or {}
    fx = {"in": first.get("in"), "out": last.get("out"),
          "change": next((x for x in ((s.get("fx") or {}).get("change") for s in shots) if x), None)}
    gs = [x.group for x in photos if x.group is not None]
    out = dict(kind="grid", orient=orient, n=n, k=k, videos=fit, vslots=vslots, photos=photos,
               time=shots[0].get("time") or (photos + fit)[0].time, group=max(set(gs), key=gs.count) if gs else None,
               fx={a: b for a, b in fx.items() if b},
               text=next((s["text"] for s in shots if (s.get("text") or "").strip()), ""))
    sec = next((s.get("text_sec") for s in shots if (s.get("text") or "").strip()), None)
    if sec:
        out["text_sec"] = sec
    corner = next((s["text2"] for s in shots if s.get("text2")), None)
    if corner is None and any(s.get("text2") is not None for s in shots):
        corner = ""                          # 월 글자를 일부러 지운 샷이면 지운 그대로
    if corner is not None:
        out["text2"] = corner
    out["cells"] = grid_cells(out)
    return out, [v for v in videos if v not in fit], max(0, per - len(photos))   # 마지막 화면의 빈 자리는 앞 사진이 이어짐


def tc(f):
    fr = int(f) % TIMEBASE
    s = int(f) // TIMEBASE
    return f"{s // 3600:02d}:{s // 60 % 60:02d}:{s % 60:02d}:{fr:02d}"


# ---------------------------- 소스 이미지 준비 ----------------------------
def open_rgb(p):
    with Image.open(p) as im:
        return ImageOps.exif_transpose(im).convert("RGB")


def smart_crop(im, tw, th, faces):
    w, h = im.size
    ta = tw / th
    cw, ch = (h * ta, h) if w / h > ta else (w, w / ta)
    if faces:
        tot = sum(f[2] * f[3] for f in faces)
        fx = sum(f[0] * f[2] * f[3] for f in faces) / tot
        fy = sum(f[1] * f[2] * f[3] for f in faces) / tot
        cx, cy = fx * w, fy * h + ch * 0.12       # 얼굴이 화면 위쪽 1/3 쯤 오도록
    else:
        cx, cy = w / 2, h * 0.47
    cx = min(max(cx, cw / 2), w - cw / 2)
    cy = min(max(cy, ch / 2), h - ch / 2)
    box = (cx - cw / 2, cy - ch / 2, cx + cw / 2, cy + ch / 2)
    return im.resize((int(tw), int(th)), Image.LANCZOS, box=box)


def blur_bg(im, tw, th):
    """같은 그림을 화면 가득 크게, 흐리고 어둡게 (세로 사진·영상 뒤에 까는 배경)."""
    from PIL import ImageFilter, ImageEnhance
    bg = ImageOps.fit(im, (tw // 4, th // 4), Image.BILINEAR).filter(ImageFilter.GaussianBlur(12))
    return ImageEnhance.Brightness(bg).enhance(0.6).resize((tw, th), Image.BILINEAR)


def video_frame(path, sec=1.0):
    """영상에서 한 장면을 그림으로 (회전 정보 반영)."""
    import io
    try:
        r = subprocess.run([ffmpeg_exe(), "-v", "error", "-ss", f"{sec}", "-i", str(path), "-frames:v", "1",
                            "-f", "image2pipe", "-vcodec", "png", "-"], capture_output=True, timeout=30, **NO_WINDOW)
        if not r.stdout:
            r = subprocess.run([ffmpeg_exe(), "-v", "error", "-i", str(path), "-frames:v", "1",
                                "-f", "image2pipe", "-vcodec", "png", "-"], capture_output=True, timeout=30, **NO_WINDOW)
        return Image.open(io.BytesIO(r.stdout)).convert("RGB")
    except Exception:
        return None


def fit_box(aw, ah):
    """세로 영상을 넣을 크기: 화면 높이에 맞춰 영상 전체가 들어가게 (세로 한장샷은 검은 여백 없음)."""
    sc = min(W / aw, H / ah)
    return sc, int(round(aw * sc)) // 2 * 2, int(round(ah * sc)) // 2 * 2


def fit_blur(im, tw, th):
    """세로 사진을 가로 화면에: 같은 사진을 크게 흐리게 깔고 그 위에 사진 전체를 가운데."""
    bg = blur_bg(im, tw, th)
    fg = im.copy()
    fg.thumbnail((tw, th), Image.LANCZOS)
    bg.paste(fg, ((tw - fg.width) // 2, (th - fg.height) // 2))
    return bg


def prepare_assets(clips, outdir):
    """분할 칸 사진은 칸 크기로 잘라 전체화면 투명 PNG로, 한장샷은 16:9 고해상도 JPG로 저장.
    → 프리미어에서 위치를 따로 잡을 필요 없음 (영상 칸만 크기/위치 값 사용)."""
    rd = outdir / "소스"
    rd.mkdir(parents=True, exist_ok=True)
    overlays = {}
    for i, c in enumerate(clips, 1):
        it = c["item"]
        if c["kind"] == "slot":
            x, y, w, h = c["rect"]
            crop = smart_crop(open_rgb(it.path), w, h, it.a.get("faces"))
            canvas = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            canvas.paste(crop, (x, y))
            c["asset"] = rd / f"{c['shot']:03d}_{c['track']}_{it.path.stem}.png"
            canvas.save(c["asset"], optimize=False, compress_level=3)
            c["preview_crop"] = crop
            c["asset_wh"] = (W, H)
        elif c["kind"] == "overlay":
            key = (c["caption"] or "", c.get("bh"), bool(c.get("corner")), bool(c.get("edge")))
            if key not in overlays:
                img = make_overlay(c["caption"], c.get("bh"), c.get("corner"), c.get("edge"))
                safe = "".join(ch if ch.isalnum() or ch in " _-·" else "_" for ch in key[0])[:40]
                f = rd / (f"{'월' if key[2] else '자막'}_{safe}{'_세로' if key[1] == 0 else ''}{'_테두리' if key[3] else ''}.png" if key[0] else "레터박스.png")
                img.save(f)
                overlays[key] = (f, img)
            c["asset"], c["preview_overlay"] = overlays[key]
            c["asset_wh"] = (W, H)
        elif c["kind"] == "blurbg":
            frame = video_frame(it.path) or Image.new("RGB", (W, H), (20, 20, 20))
            img = blur_bg(frame, W, H)
            c["asset"] = rd / f"{c['shot']:03d}_배경_{it.path.stem}.jpg"
            img.save(c["asset"], quality=90)
            c["preview_img"] = img
            c["asset_wh"] = (W, H)
        elif c["kind"] == "single":
            sw, sh = int(W * SINGLE_RENDER), int(H * SINGLE_RENDER)
            src_img = open_rgb(it.path)
            if src_img.width < src_img.height:      # 세로 사진(환기용 등) → 흐린 배경 위에 사진 전체
                img = fit_blur(src_img, sw, sh)
            else:
                img = smart_crop(src_img, sw, sh, it.a.get("faces"))
            c["asset"] = rd / f"{c['shot']:03d}_한장_{it.path.stem}.jpg"
            img.save(c["asset"], quality=93)
            c["preview_img"] = img
            c["asset_wh"] = (sw, sh)
        else:
            c["asset"] = it.path.resolve()
            c["asset_wh"] = (it.a["w"], it.a["h"])
        if i % 20 == 0:
            log(f"  소스 준비 {i}/{len(clips)}")
    bgs = {(c["shot"], c["start"]): c for c in clips if c["kind"] == "blurbg"}
    for c in clips:
        if c.get("fit") and (c["shot"], c["start"]) in bgs:
            c["bg_img"] = bgs[(c["shot"], c["start"])]["preview_img"]


def letterbox_h():
    """위·아래 검은 여백 각각의 높이(px)."""
    if not LETTERBOX:
        return 0
    return max(0, int(round((H - W / LETTERBOX) / 2)))


def make_overlay(caption, bh=None, corner=False, edge=False):
    """단독샷 위에 얹는 전체화면 투명 PNG: caption이 없으면 위아래 검은 여백, 있으면 자막 글자만."""
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    bh = letterbox_h() if bh is None else bh
    if bh and not caption:
        d.rectangle([0, 0, W, bh - 1], fill=(0, 0, 0, 255))
        d.rectangle([0, H - bh, W, H], fill=(0, 0, 0, 255))
    if caption:
        draw_caption(img, caption, bh, corner=corner, edge=edge)
    return img


_FONTS = None


def _glyph(ft, ch):
    im = Image.new("L", (48, 48))
    ImageDraw.Draw(im).text((2, 0), ch, font=ft, fill=255)
    return im.tobytes()


def list_fonts():
    """이 컴퓨터에 설치된 한글 글꼴 [(보이는 이름, 파일 경로)]. 처음 한 번만 찾아서 기억."""
    global _FONTS
    if _FONTS is not None:
        return _FONTS
    import os
    dirs = []
    if sys.platform == "win32":
        dirs += [Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts",
                 Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft/Windows/Fonts"]
    elif sys.platform == "darwin":
        dirs += [Path("/System/Library/Fonts"), Path("/Library/Fonts"), Path.home() / "Library/Fonts"]
    else:
        dirs += [Path("/usr/share/fonts"), Path.home() / ".fonts", Path.home() / ".local/share/fonts"]
    seen, out = set(), []
    for d in dirs:
        if not d.is_dir():
            continue
        for f in sorted(d.rglob("*")):
            if f.suffix.lower() not in (".ttf", ".otf", ".ttc"):
                continue
            try:
                ft = ImageFont.truetype(str(f), 40)
                if _glyph(ft, "가") == _glyph(ft, "힣"):      # 한글 글자가 없는 글꼴 (둘 다 빈 네모로 나옴)
                    continue
                fam, style = ft.getname()
            except Exception:
                continue
            name = fam if style in ("Regular", "Normal", "보통") else f"{fam} {style}"
            if name in seen:
                continue
            seen.add(name)
            out.append((name, str(f)))
    out.sort(key=lambda x: x[0].lower())
    _FONTS = out
    return out


def caption_font(size):
    if CAPTION_FONT:
        try:
            return ImageFont.truetype(CAPTION_FONT, size)
        except OSError:
            pass
    return font(size, bold=True)


def _hex_rgb(c):
    c = (c or "#ffffff").lstrip("#")
    try:
        return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))
    except ValueError:
        return (255, 255, 255)


def caption_box(text, bh=None, scale=1.0, corner=False):
    """자막이 놓일 자리 (x, y, 글자폭, 글자높이, 글꼴, bbox 위쪽 보정) — 1080p 기준 좌표 × scale.
    corner=True면 제목의 좌우 반대쪽 (월 글자). 가로 위치 조정도 좌우 대칭으로."""
    if bh is None:
        bh = letterbox_h()
    f = caption_font(max(6, int(round(CAPTION_SIZE * scale))))
    sp = CAPTION_SPACING * scale
    ws = [f.getlength(ch) for ch in text]
    tw = sum(ws) + sp * max(0, len(text) - 1)
    _, y0, _, y1 = f.getbbox(text or " ")
    th = y1 - y0
    w, h = W * scale, H * scale
    bhs = bh * scale
    margin = int(w * 0.045)
    top = CAPTION_POS.startswith("상단")
    band = bhs if bhs >= th + 20 * scale else int(h * 0.14)      # 여백이 없거나 좁으면 화면 안쪽에
    y = (band - th) / 2 if top else h - band + (band - th) / 2
    side, dx = ("왼" if "왼" in CAPTION_POS else "중앙" if "중앙" in CAPTION_POS else "오른"), CAPTION_DX
    if corner:
        side, dx = ("왼", -dx) if side == "오른" else ("오른", -dx if side == "왼" else 0)
    x = margin if side == "왼" else (w - tw) / 2 if side == "중앙" else w - margin - tw
    return x + dx * scale, y + CAPTION_DY * scale, tw, th, f, y0, ws, sp


def draw_caption(img, text, bh=None, scale=1.0, corner=False, edge=False):
    """img(RGBA 또는 RGB)에 자막을 그림. 자간·크기·위치·색·그림자 설정 반영."""
    d = ImageDraw.Draw(img)
    x, y, tw, th, f, y0, ws, sp = caption_box(text, bh, scale, corner)
    bhs = (letterbox_h() if bh is None else bh) * scale
    stroke = max(1, int(round(3 * scale))) if edge or not (bhs >= th + 20 * scale) else 0   # 사진 위에 올라가면 테두리
    rgb = _hex_rgb(CAPTION_COLOR)
    fill = rgb + (255,) if img.mode == "RGBA" else rgb
    black = (0, 0, 0, 255) if img.mode == "RGBA" else (0, 0, 0)
    if CAPTION_SHADOW:
        off = max(1, int(round(4 * scale)))
        shadow = (0, 0, 0, 170) if img.mode == "RGBA" else (0, 0, 0)
        cx = x
        for ch, w in zip(text, ws):
            d.text((cx + off, y - y0 + off), ch, font=f, fill=shadow)
            cx += w + sp
    cx = x
    for ch, w in zip(text, ws):
        d.text((cx, y - y0), ch, font=f, fill=fill, stroke_width=stroke, stroke_fill=black)
        cx += w + sp


def ken_burns(c, local):
    """한장샷 움직임: (줌배율, 가로이동, 세로이동) — 이동은 화면 폭/높이 대비 비율."""
    d = max(1, c["end"] - c["start"])
    u = min(max(local / d, 0), 1)
    m = c.get("motion")
    pan = (KB_ZOOM - 1) / 2 * 0.75
    if m == "zoom_in":
        return 1 + (KB_ZOOM - 1) * u, 0, 0
    if m == "zoom_out":
        return KB_ZOOM - (KB_ZOOM - 1) * u, 0, 0
    if m == "pan_lr":
        return KB_ZOOM, -pan + 2 * pan * u, 0
    if m == "pan_rl":
        return KB_ZOOM, pan - 2 * pan * u, 0
    return 1, 0, 0


# ---------------------------- Premiere XML ----------------------------
def rate_xml():
    return f"<rate><timebase>{TIMEBASE}</timebase><ntsc>{'TRUE' if NTSC else 'FALSE'}</ntsc></rate>"


def path_url(p):
    s = Path(p).resolve().as_posix()
    if not s.startswith("/"):
        s = "/" + s
    return "file://localhost" + quote(s)


def motion_xml(scale_kf, center_kf):
    def param(pid, name, kfs, is_point):
        def val(v):
            return f"<value><horiz>{v[0]:.5f}</horiz><vert>{v[1]:.5f}</vert></value>" if is_point else f"<value>{v:.3f}</value>"
        if len(kfs) == 1:
            body = val(kfs[0][1])
        else:
            body = "".join(f"<keyframe><when>{w}</when>{val(v)}</keyframe>" for w, v in kfs)
        rng = "" if is_point else "<valuemin>0</valuemin><valuemax>1000</valuemax>"
        return f"<parameter><parameterid>{pid}</parameterid><name>{name}</name>{rng}{body}</parameter>"
    return ("<filter><effect><name>Basic Motion</name><effectid>basic</effectid>"
            "<effectcategory>motion</effectcategory><effecttype>motion</effecttype><mediatype>video</mediatype>"
            + param("scale", "Scale", scale_kf, False) + param("center", "Center", center_kf, True)
            + "</effect></filter>")


def crop_xml(l, r, t, b):
    ps = "".join(f"<parameter><parameterid>{k}</parameterid><name>{k.title()}</name><valuemin>0</valuemin>"
                 f"<valuemax>100</valuemax><value>{v:.3f}</value></parameter>"
                 for k, v in (("left", l), ("right", r), ("top", t), ("bottom", b)))
    return ("<filter><effect><name>Crop</name><effectid>crop</effectid><effectcategory>motion</effectcategory>"
            f"<effecttype>motion</effecttype><mediatype>video</mediatype>{ps}</effect></filter>")


def transition_xml(start, end, align, fx="fade"):
    pr = PREMIERE_FX.get(fx)
    if not pr:                       # 컷: 전환 없음
        return ""
    name, eid, cat = pr
    return (f"<transitionitem><start>{start}</start><end>{end}</end><alignment>{align}</alignment>{rate_xml()}"
            f"<effect><name>{name}</name><effectid>{eid}</effectid>"
            f"<effectcategory>{cat}</effectcategory><effecttype>transition</effecttype>"
            "<mediatype>video</mediatype><wipecode>0</wipecode><wipeaccuracy>100</wipeaccuracy>"
            "<startratio>0</startratio><endratio>1</endratio><reverse>FALSE</reverse></effect></transitionitem>")


def write_xml(clips, total, name, path):
    files_done = set()
    tracks = {}
    for c in clips:
        tracks.setdefault(c["track"], []).append(c)
    half = FADE // 2
    out_tracks = []
    cid = 0
    for tr in sorted(tracks):
        items = []
        for c in sorted(tracks[tr], key=lambda c: c["start"]):
            cid += 1
            dur = c["end"] - c["start"]
            fid = f"file-{abs(hash(str(c['asset']))) % 10**9}"
            aw, ah = c["asset_wh"]
            is_vid = c["kind"] in ("slot_video", "single_video")
            media_dur = c["item"].frames if is_vid else 100000
            handle = 0 if c["kind"] == "single" or is_vid else 30   # 스틸 클립은 디졸브용 여유분
            if fid in files_done:
                file_xml = f'<file id="{fid}"/>'
            else:
                files_done.add(fid)
                file_xml = (f'<file id="{fid}"><name>{escape(Path(c["asset"]).name)}</name>'
                            f'<pathurl>{escape(path_url(c["asset"]))}</pathurl>{rate_xml()}'
                            f'<duration>{media_dur}</duration><media><video><samplecharacteristics>'
                            f'<width>{aw}</width><height>{ah}</height></samplecharacteristics></video></media></file>')
            # 모션
            if c["kind"] in ("slot", "overlay", "blurbg"):
                fx = motion_xml([(0, 100)], [(0, (0, 0))])
            elif c.get("fit"):
                sc, _, _ = fit_box(aw, ah)
                fx = motion_xml([(0, sc * 100)], [(0, (0, 0))])
            elif c["kind"] == "single":
                base = 100 * W / aw
                sk, ck = [], []
                for w in (0, dur):
                    z, ox, oy = ken_burns(c, w)
                    sk.append((w, base * z))
                    ck.append((w, (ox, oy)))
                if sk[0][1] == sk[1][1]:
                    sk = sk[:1]
                if ck[0][1] == ck[1][1]:
                    ck = ck[:1]
                fx = motion_xml(sk, ck)
            else:
                x, y, sw, sh = c["rect"]
                sc = max(sw / aw, sh / ah)
                fx = motion_xml([(0, sc * 100)], [(0, ((x + sw / 2 - W / 2) / W, (y + sh / 2 - H / 2) / H))])
                # 칸 밖으로 넘치는 부분 자르기 (화면 밖은 자를 필요 없음)
                ox = max(0, (aw * sc - sw) / 2) / (aw * sc) * 100
                oy = max(0, (ah * sc - sh) / 2) / (ah * sc) * 100
                if (ox > 0.01 and sw < W) or (oy > 0.01 and sh < H):
                    fx += crop_xml(ox if sw < W else 0, ox if sw < W else 0, oy if sh < H else 0, oy if sh < H else 0)
            fx_in = c.get("fx_in", "fade")
            if c["head"] == "black":
                items.append((c["start"], transition_xml(c["start"], c["start"] + FADE, "start-black", fx_in)))
            elif c["head"] == "cut":
                items.append((c["start"] - half, transition_xml(c["start"] - half, c["start"] - half + FADE, "center", fx_in)))
            items.append((c["start"] + 0.1, (
                f'<clipitem id="clipitem-{cid}"><name>{escape(c.get("name") or c["item"].name)}</name><enabled>TRUE</enabled>'
                f'<duration>{media_dur}</duration>{rate_xml()}<start>{c["start"]}</start><end>{c["end"]}</end>'
                f'<in>{handle}</in><out>{handle + dur}</out>{file_xml}{fx}'
                f'<labels><label2>{"Iris" if c["kind"].startswith("single") else "Mango"}</label2></labels></clipitem>')))
            if c["tail"] == "black":
                items.append((c["end"] - FADE + 0.2, transition_xml(c["end"] - FADE, c["end"], "end-black",
                                                                     c.get("fx_out", "fade"))))
        items.sort(key=lambda x: x[0])
        out_tracks.append("<track>" + "".join(x[1] for x in items) + "<enabled>TRUE</enabled><locked>FALSE</locked></track>")
    xml = ('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>\n<xmeml version="4">'
           f'<sequence id="sequence-1"><name>{escape(name)}</name><duration>{total}</duration>{rate_xml()}'
           f'<media><video><format><samplecharacteristics>{rate_xml()}<width>{W}</width><height>{H}</height>'
           '<anamorphic>FALSE</anamorphic><pixelaspectratio>square</pixelaspectratio>'
           '<fielddominance>none</fielddominance></samplecharacteristics></format>'
           + "".join(out_tracks) + "</video><audio></audio></media></sequence></xmeml>")
    Path(path).write_text(xml, encoding="utf-8")


# ---------------------------- 미리보기 렌더 ----------------------------
def fps_str():
    return f"{TIMEBASE * 1000}/1001" if NTSC else str(TIMEBASE)


class VideoReader:
    def __init__(self, path, w, h):
        self.path, self.w, self.h = path, w, h
        self.proc, self.pos, self.last = None, 0, np.zeros((h, w, 3), np.uint8)

    def _open(self, start):
        if self.proc:
            self.proc.kill()
        vf = f"scale={self.w}:{self.h}:force_original_aspect_ratio=increase,crop={self.w}:{self.h}"
        self.proc = subprocess.Popen([ffmpeg_exe(), "-v", "error", "-ss", f"{start / FPS:.3f}", "-i", str(self.path),
                                      "-vf", vf, "-r", fps_str(), "-an", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                                     stdout=subprocess.PIPE, **NO_WINDOW)
        self.pos = start

    def get(self, i):
        if self.proc is None or i < self.pos or i > self.pos + 30:
            self._open(i)
        while self.pos <= i:
            buf = self.proc.stdout.read(self.w * self.h * 3)
            if len(buf) < self.w * self.h * 3:
                return self.last
            self.last = np.frombuffer(buf, np.uint8).reshape(self.h, self.w, 3)
            self.pos += 1
        return self.last

    def close(self):
        if self.proc:
            self.proc.kill()


class Previewer:
    def __init__(self, clips, width=None):
        self.s = (width or PREVIEW_W) / W
        self.pw, self.ph = int(round(W * self.s)), int(round(H * self.s))
        self.clips = sorted(clips, key=lambda c: (c["track"], c["start"]))
        self.cache, self.readers = {}, {}
        half = FADE // 2
        for c in self.clips:
            c["vis0"] = c["start"] - (half if c["head"] == "cut" else 0)
            c["vis1"] = c["end"] + (FADE - half if c["tail"] == "cut" else 0)

    def rect(self, c):
        x, y, w, h = c["rect"]
        x0, y0 = int(round(x * self.s)), int(round(y * self.s))
        return x0, y0, max(1, int(round((x + w) * self.s)) - x0), max(1, int(round((y + h) * self.s)) - y0)

    def alpha(self, c, t):
        a = 1.0
        if c["head"] == "black":
            a = min(a, (t - c["start"] + 1) / FADE)
        elif c["head"] == "cut":
            a = min(a, (t - c["vis0"] + 1) / FADE)
        if c["tail"] == "black":
            a = min(a, (c["end"] - t) / FADE)
        return max(0.0, min(1.0, a))

    def content(self, c, t):
        x, y, w, h = self.rect(c)
        key = id(c)
        local = max(0, t - c["start"])
        if c["kind"] == "slot":
            if key not in self.cache:
                self.cache[key] = np.asarray(c["preview_crop"].resize((w, h), Image.BILINEAR), np.float32)
            return self.cache[key]
        if c["kind"] == "overlay":
            okey = ("ov", c["caption"], c.get("bh"), bool(c.get("corner")), bool(c.get("edge")))
            if okey not in self.cache:
                self.cache[okey] = np.asarray(c["preview_overlay"].resize((w, h), Image.BILINEAR), np.float32)
            return self.cache[okey]
        if c["kind"] == "blurbg":
            if key not in self.cache:
                self.cache[key] = np.asarray(c["preview_img"].resize((w, h), Image.BILINEAR), np.float32)
            return self.cache[key]
        if c.get("fit"):                     # 세로 영상: 흐린 배경 위 가운데에 영상 전체
            if key not in self.cache:
                sc, fw, fh = fit_box(c["item"].a["w"], c["item"].a["h"])
                fw, fh = max(2, int(fw * self.s)) // 2 * 2, max(2, int(fh * self.s)) // 2 * 2
                bg = c.get("bg_img")
                base = np.asarray(bg.resize((w, h), Image.BILINEAR), np.float32) if bg is not None else np.zeros((h, w, 3), np.float32)
                self.cache[key] = (base, fw, fh)
                self.readers[key] = VideoReader(c["item"].path, fw, fh)
            base, fw, fh = self.cache[key]
            fr = self.readers[key].get(min(local, max(0, c["item"].frames - 1))).astype(np.float32)
            out = base.copy()
            x0, y0 = (w - fw) // 2, (h - fh) // 2
            out[y0:y0 + fh, x0:x0 + fw] = fr[:h - y0, :w - x0]
            return out
        if c["kind"] == "single":
            img = c["preview_img"]
            z, ox, oy = ken_burns(c, local)
            iw, ih = img.size
            cw, ch = iw / z, ih / z
            cx, cy = iw / 2 - ox * iw / z, ih / 2 - oy * ih / z
            box = (cx - cw / 2, cy - ch / 2, cx + cw / 2, cy + ch / 2)
            return np.asarray(img.resize((w, h), Image.BILINEAR, box=box), np.float32)
        if key not in self.readers:
            self.readers[key] = VideoReader(c["item"].path, w, h)
        return self.readers[key].get(min(local, max(0, c["item"].frames - 1))).astype(np.float32)

    def phase(self, c, t):
        """(효과, 진행도 0~1, 들어오는 중?) — 전환 중이 아니면 (None, 1, True)."""
        half = FADE // 2
        if c["head"] == "black" and t < c["start"] + FADE:
            return c.get("fx_in", "fade"), (t - c["start"] + 1) / FADE, True
        if c["head"] == "cut" and t < c["vis0"] + FADE:
            if c.get("fx_in") == "cut":                    # 컷: 정확히 시작 프레임에서 바뀜
                return "cut", (1.0 if t >= c["start"] else 0.0), True
            return c.get("fx_in", "fade"), (t - c["vis0"] + 1) / FADE, True
        if c["tail"] == "black" and t >= c["end"] - FADE:
            return c.get("fx_out", "fade"), (c["end"] - t) / FADE, False
        if c["tail"] == "cut" and t >= c["end"] - half and c.get("fx_out") == "push":
            return "push", 1 - (t - (c["end"] - half) + 1) / FADE, False   # 밀기: 나가는 사진도 밀려남
        return None, 1.0, True

    def frame(self, t):
        canvas = np.zeros((self.ph, self.pw, 3), np.float32)
        for c in self.clips:
            if not (c["vis0"] <= t < c["vis1"]):
                continue
            x, y, w, h = self.rect(c)
            if c["kind"] == "overlay":
                a = self.alpha(c, t)
                if a <= 0:
                    continue
                img = self.content(c, t)
                region = canvas[y:y + h, x:x + w]
                src = img[:region.shape[0], :region.shape[1]]
                al = src[..., 3:4] / 255.0 * a
                region[:] = region * (1 - al) + src[..., :3] * al
                continue
            fx, p, entering = self.phase(c, t)
            if fx is not None and p <= 0 and fx != "cut":
                continue
            img = self.content(c, t)
            region = canvas[y:y + h, x:x + w]
            src = img[:region.shape[0], :region.shape[1]]
            if fx is None:
                region[:] = src
            else:
                apply_fx(region, src, fx, max(0.0, min(1.0, p)), entering)
        return canvas.clip(0, 255).astype(np.uint8)

    def close(self):
        for r in self.readers.values():
            r.close()


def write_video(clips, total, path, width=None, crf=23, preset="veryfast", label="미리보기"):
    pv = Previewer(clips, width)
    proc = subprocess.Popen([ffmpeg_exe(), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
                             "-s", f"{pv.pw}x{pv.ph}", "-r", fps_str(), "-i", "-", "-c:v", "libx264",
                             "-preset", preset, "-crf", str(crf), "-pix_fmt", "yuv420p",
                             "-movflags", "+faststart", str(path)],
                            stdin=subprocess.PIPE, **NO_WINDOW)
    for t in range(total):
        proc.stdin.write(pv.frame(t).tobytes())
        if t % (TIMEBASE * 20) == 0:
            log(f"  {label} {tc(t)} / {tc(total)}")
    proc.stdin.close()
    proc.wait()
    pv.close()
    if proc.returncode != 0:
        raise RuntimeError(f"{label} 영상 만들기 실패 ({Path(path).name})")


def write_preview(clips, total, path):
    write_video(clips, total, path)


def write_final(clips, total, path):
    write_video(clips, total, path, width=W, crf=FINAL_CRF, preset="fast", label="최종 영상")


def concat_videos(parts, path):
    """같은 설정으로 만든 MP4들을 다시 인코딩 없이 이어 붙임."""
    lst = Path(path).with_suffix(".txt")
    lst.write_text("".join("file '" + Path(p).resolve().as_posix().replace("'", "'\\''") + "'\n" for p in parts),
                   encoding="utf-8")
    r = subprocess.run([ffmpeg_exe(), "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lst),
                        "-c", "copy", "-movflags", "+faststart", str(path)], **NO_WINDOW)
    lst.unlink(missing_ok=True)
    if r.returncode != 0:
        raise RuntimeError("전체 영상 이어 붙이기 실패")


def font(size, bold=False):
    bolds = ["C:/Windows/Fonts/malgunbd.ttf", "/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf",
             "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"] if bold else []
    for f in bolds + ["C:/Windows/Fonts/malgun.ttf", "/System/Library/Fonts/AppleSDGothicNeo.ttc",
              "/usr/share/fonts/truetype/nanum/NanumGothic.ttf",
              "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"]:
        try:
            return ImageFont.truetype(f, size)
        except OSError:
            continue
    return ImageFont.load_default()


def write_storyboard(shots, clips, path):
    pv = Previewer(clips)
    frames = []
    for no, s in enumerate(shots, 1):
        if s["kind"] != "grid":
            frames.append((s["start"] + (s["end"] - s["start"]) // 2,
                           f"#{no} 한장샷 {'영상' if s['kind'] == 'single_video' else s.get('motion', '')}"
                           + (" 환기" if s.get("breather") else "")))
            continue
        lab = "가로4장" if s["orient"] == "H" else "세로3장"
        lens = screen_frames(s)
        for j in range(s["k"]):
            t = s["start"] + (s["n"] - 1) * FADE + sum(lens[:j]) + min(2 * FADE, lens[j] // 2)
            nv = len(s["videos"])
            frames.append((t, f"#{no} {lab} {j + 1}/{s['k']}" + (f" +영상{nv}" if nv else "")))
    tw, th, cols, lh = 320, 180, 6, 26
    rows = math.ceil(len(frames) / cols)
    sheet = Image.new("RGB", (cols * (tw + 10) + 10, rows * (th + lh + 10) + 10), (24, 24, 28))
    d = ImageDraw.Draw(sheet)
    f = font(16)
    for i, (t, label) in enumerate(frames):
        im = Image.fromarray(pv.frame(t)).resize((tw, th), Image.BILINEAR)
        x, y = 10 + (i % cols) * (tw + 10), 10 + (i // cols) * (th + lh + 10)
        sheet.paste(im, (x, y))
        d.text((x, y + th + 4), f"{label}  {tc(t)}", fill=(230, 230, 230), font=f)
    sheet.save(path, quality=88)
    pv.close()


# ------------------------------- 구성 저장/불러오기 (편집 화면용) -------------------------------
PLAN_FILE = "_구성.json"


def _rel(folder, it):
    import os
    return Path(os.path.relpath(it.path, folder)).as_posix()


def item_index(folder):
    """폴더 안 자료(+ 함께 쓰는 환기용 자료): 상대경로 → Item"""
    folder = Path(folder)
    idx = {}
    for k, items in gather(folder).items():
        for it in items:
            idx[_rel(folder, it)] = it
    for it in breather_items(folder.parent):
        idx[_rel(folder, it)] = it
    return idx


# ------------------------------- 환기용 (폴더 밖 파일) -------------------------------
def breather_items(root):
    """결과 폴더의 _환기용 자료 전부 (사진·영상, 시간순)."""
    d = Path(root) / BREATHER
    if not d.is_dir():
        return []
    items = [it for v in gather(d).values() for it in v]
    return sorted(items, key=lambda it: it.time)


def breather_shares(root, folders):
    """환기용 자료를 영상(폴더)마다 고르게 나눔 — 시간순으로 돌아가며 하나씩 (각 자료는 한 번만)."""
    items = breather_items(root)
    folders = [Path(f) for f in folders if Path(f).name != BREATHER]
    shares = {f: [] for f in folders}
    if folders:
        for i, it in enumerate(items):
            shares[folders[i % len(folders)]].append(it)
    return shares


def insert_breathers(final, items):
    """완성된 샷 목록 사이사이에 환기용 한장샷을 고르게 끼워 넣음 (맨 앞·맨 뒤·연달아는 피함)."""
    if not items or not final:
        return final
    m, n = len(items), len(final)
    motions = ["zoom_in", "pan_lr", "zoom_out", "pan_rl"]
    gaps = list(range(1, n)) or [n]          # gap g = final[g] 바로 앞

    def lonely(g):                           # 앞뒤가 연속샷이면 좋은 자리 (한장샷끼리 붙지 않게)
        return (g - 1 < 0 or final[g - 1]["kind"] == "grid") and (g >= n or final[g]["kind"] == "grid")
    taken = {}
    for j in range(m):
        target = (j + 1) * n / (m + 1)
        free = [g for g in gaps if g not in taken]
        if not free:
            free = gaps
        g = min(free, key=lambda g: (0 if lonely(g) else 1, abs(g - target)) if len(taken) < len(gaps) else abs(g - target))
        taken.setdefault(g, []).append(j)
    out = []
    for i in range(n + 1):
        for j in taken.get(i, []):
            it = items[j]
            out.append(dict(kind="single_video" if it.is_video else "single", item=it, time=it.time,
                            motion=motions[j % 4], breather=True))
        if i < n:
            out.append(final[i])
    return out


def save_plan(folder, shots, unused, edited=False):
    folder = Path(folder)
    out = []
    for s in shots:
        d = dict(kind=s["kind"], time=s["time"].isoformat() if s.get("time") else None,
                 fx={k: v for k, v in (s.get("fx") or {}).items() if v})
        if s["kind"] == "grid":
            d.update(orient=s["orient"], n=s["n"], k=s["k"], vslots=list(s["vslots"]),
                     videos=[_rel(folder, v) for v in s["videos"]], group=s.get("group"),
                     cells={str(sid): [_rel(folder, x) if x is not None else None for x in v]
                            for sid, v in grid_cells(s).items()})
        else:
            d.update(item=_rel(folder, s["item"]), motion=s.get("motion"), breather=bool(s.get("breather")))
        if "caption" in s:
            d["caption"] = bool(s["caption"])
        if "text" in s:
            d["text"] = s.get("text") or ""
        if s.get("text2") is not None:
            d["text2"] = s["text2"]
        for key in ("sec", "text_sec"):
            if s.get(key):
                d[key] = s[key]
        if any(s.get("secs") or []):
            d["secs"] = list(s["secs"])
        shift = {str(sid): list(v) for sid, v in (s.get("shift") or {}).items() if any(v)}
        if shift:
            d["shift"] = shift
        out.append(d)
    data = dict(version=1, edited=bool(edited), shots=out, unused=[_rel(folder, x) for x in unused])
    (folder / PLAN_FILE).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def load_plan(folder):
    """저장된 구성을 불러옴. 그 뒤 사라진 파일은 빼고, 새로 생긴 파일은 '안 쓴 자료'에 넣음. 없으면 None."""
    folder = Path(folder)
    f = folder / PLAN_FILE
    if not f.exists():
        return None
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
    except Exception:
        return None
    idx = item_index(folder)
    used = set()
    shots = []

    def get(rel):
        it = idx.get(rel) if rel else None
        if it is not None:
            used.add(rel)
        return it
    for d in data.get("shots", []):
        t = dt.datetime.fromisoformat(d["time"]) if d.get("time") else None
        n_before = len(shots)
        if d["kind"] == "grid":
            vids, vslots, cells = [], [], {}
            for rel, sid in zip(d.get("videos", []), d.get("vslots", [])):
                v = get(rel)
                if v is not None:
                    vids.append(v)
                    vslots.append(sid)
                else:
                    cells[sid] = [None] * d["k"]
            for sid, v in d.get("cells", {}).items():
                cells[int(sid)] = [get(x) for x in v]
            if not vids and not any(x for v in cells.values() for x in v):
                continue
            photos = [x for v in cells.values() for x in v if x is not None]
            shots.append(dict(kind="grid", orient=d["orient"], n=d["n"], k=d["k"], videos=vids, vslots=vslots,
                              cells=cells, photos=photos, group=d.get("group"), fx=d.get("fx") or {},
                              time=t or (photos[0].time if photos else vids[0].time)))
        else:
            it = get(d.get("item"))
            if it is None:
                continue
            shots.append(dict(kind=d["kind"], item=it, motion=d.get("motion"), time=t or it.time,
                              breather=bool(d.get("breather")), fx=d.get("fx") or {}))
        if "caption" in d and len(shots) > n_before:
            shots[-1]["caption"] = bool(d["caption"])
        if "text" in d and len(shots) > n_before:
            shots[-1]["text"] = d["text"] or ""
        if d.get("text2") is not None and len(shots) > n_before:
            shots[-1]["text2"] = d["text2"]
        if len(shots) > n_before:
            shots[-1].update({key: d[key] for key in ("sec", "text_sec", "secs") if d.get(key)})
            if d.get("shift"):
                shots[-1]["shift"] = {int(sid): v for sid, v in d["shift"].items()}
    unused = [idx[r] for r in data.get("unused", []) if r in idx and r not in used]
    used |= {_rel(folder, x) for x in unused}
    unused += sorted((it for r, it in idx.items() if r not in used), key=lambda it: it.time)
    return shots, unused, bool(data.get("edited"))


def cmd_plan(folder, breathers=None):
    """자동 구성만 해서 _구성.json으로 저장 (편집 화면에서 고치기 전 단계)."""
    folder = Path(folder)
    shots, unused = plan(folder)
    shots = insert_breathers(shots, breathers or [])
    if shots:
        save_plan(folder, shots, unused)
    return shots, unused


def cmd_plan_all(root, keep_edited=True):
    """모든 폴더 자동 구성. keep_edited면 편집 화면에서 고쳐 저장한 폴더는 그대로 둠."""
    out = []
    folders = subfolders(root)
    shares = breather_shares(root, folders)
    for f in folders:
        loaded = load_plan(f) if keep_edited else None
        if loaded and loaded[0] and loaded[2]:
            log(f"[3] {f.name}: 편집한 구성 유지")
            out.append(f)
            continue
        log(f"[3] 자동 구성: {f.name}" + (f" (환기용 {len(shares.get(f, []))}개)" if shares.get(f) else ""))
        shots, unused = cmd_plan(f, shares.get(f))
        if shots:
            out.append(f)
    return out


# ------------------------------- build -------------------------------
def cmd_build(folder, preview=False, final=False, use_saved=False, breathers=None, month=None):
    folder = Path(folder)
    loaded = load_plan(folder) if use_saved else None
    # use_saved=True: 저장된 구성 사용 / "edited": 편집 화면에서 고친 구성만 사용 / False: 항상 새로 자동 구성
    if loaded and loaded[0] and (use_saved is True or loaded[2]):
        shots, unused, _ = loaded
        log(f"  {folder.name}: 저장된(편집한) 구성 사용")
    else:
        shots, unused = plan(folder)
        shots = insert_breathers(shots, breathers or [])
        if shots:
            save_plan(folder, shots, unused)
    if not shots:
        log(f"  {folder.name}: 구성할 자료가 없습니다 (sort 먼저 실행했는지 확인)")
        return
    clips, total, rows = timeline(shots, caption=folder_title(folder.name), month=month)
    out = folder / "_편집"
    if out.exists():
        shutil.rmtree(out)
    out.mkdir()
    prepare_assets(clips, out)
    name = folder.name
    write_xml(clips, total, name, out / f"{name}_시퀀스.xml")
    with open(out / f"{name}_순서표.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["샷번호", "샷 종류", "타임코드", "자리", "파일", "메모"])
        w.writerows(rows)
        for it in unused:
            w.writerow(["-", "미사용", "", "", it.name, "자리 부족(직접 배치)"])
    write_storyboard(shots, clips, out / f"{name}_스토리보드.jpg")
    if preview:
        write_preview(clips, total, out / f"{name}_미리보기.mp4")
    final_path = None
    if final:
        final_path = out / f"{name}_완성.mp4"
        write_final(clips, total, final_path)
    kinds = " → ".join(("한" if s["kind"] != "grid" else ("가" if s["orient"] == "H" else "세") + str(s["k"])) for s in shots)
    log(f"  {name}: {len(shots)}개 샷, 길이 {tc(total)}, 미사용 {len(unused)}개")
    log(f"  흐름: {kinds}   (한=한장샷, 가3=가로 연속x3, 세3=세로 연속x3)")
    for c in clips:                       # 메모리 정리 (전체 합치기엔 위치·파일 정보만 필요)
        c.pop("preview_crop", None)
        c.pop("preview_img", None)
        c.pop("preview_overlay", None)
        c.pop("bg_img", None)
    return dict(name=name, clips=clips, total=total, final=final_path)


def write_combined(root, results, final=False):
    """일차별 결과를 하나로 이어서 _전체 폴더에 전체_시퀀스.xml (+ 전체_완성.mp4)."""
    out = Path(root) / "_전체"
    out.mkdir(exist_ok=True)
    allc, t = [], 0
    for r in results:
        for c in r["clips"]:
            c2 = dict(c)
            c2["start"], c2["end"] = c["start"] + t, c["end"] + t
            allc.append(c2)
        t += r["total"]
    write_xml(allc, t, "전체", out / "전체_시퀀스.xml")
    with open(out / "전체_구성.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["순서", "폴더", "시작 타임코드", "길이"])
        acc = 0
        for i, r in enumerate(results, 1):
            w.writerow([i, r["name"], tc(acc), tc(r["total"])])
            acc += r["total"]
    log(f"  전체 시퀀스: {len(results)}개 폴더, 길이 {tc(t)} → _전체/전체_시퀀스.xml")
    if final and all(r["final"] for r in results):
        concat_videos([r["final"] for r in results], out / "전체_완성.mp4")
        log("  전체 완성 영상: _전체/전체_완성.mp4")


def cmd_build_all(root, preview=False, final=False, use_saved=False):
    root = Path(root)
    folders = subfolders(root)
    shares = breather_shares(root, folders)
    results = []
    for f in folders:
        log(f"[3] 샷 구성: {f.name}")
        # 월 글자는 실제로 영상에 들어간 폴더 기준 (첫 행사에 쓸 사진이 없으면 다음 행사에서 월이 시작)
        month = month_starts([r["name"] for r in results] + [f.name]).get(f.name)
        r = cmd_build(f, preview, final, use_saved, shares.get(f), month)
        if r:
            results.append(r)
    if len(results) >= 2 or (results and folders[0] != root):
        write_combined(root, results, final)
    return results


ORDER_FILE = "_카테고리순서.json"


def load_order(root):
    """구성 편집에서 정한 카테고리 순서 (폴더 이름 목록). 없으면 []."""
    try:
        v = json.loads((Path(root) / ORDER_FILE).read_text(encoding="utf-8"))
        return [str(x) for x in v] if isinstance(v, list) else []
    except Exception:
        return []


def save_order(root, names):
    try:
        (Path(root) / ORDER_FILE).write_text(json.dumps(list(names), ensure_ascii=False), encoding="utf-8")
    except Exception as e:
        log(f"  ※ 카테고리 순서 저장 실패: {e.__class__.__name__}")


def subfolders(root):
    root = Path(root)
    if any((root / d).is_dir() for d in DIRS.values()) or any(is_media(p) for p in root.iterdir()):
        return [root]
    fs = sorted([p for p in root.iterdir() if p.is_dir() and not p.name.startswith(("_", "."))], key=natural_key)
    order = {n: i for i, n in enumerate(load_order(root))}
    # 정한 순서가 있으면 그 순서대로, 새로 생긴 폴더는 뒤에 (이름순). 월 폴더가 나뉜 경우 같은 달끼리 모으고 '기타'는 달의 맨 뒤
    rank, first = {}, {}
    for i, p in enumerate(fs):
        g, ev = split_cat(p.name)
        rank[p] = (0, order[p.name]) if p.name in order else (2 if g and ev == NO_EVENT else 1, i)
        key = g or p
        first[key] = min(first.get(key, (9, 0)), (0, rank[p][1]) if rank[p][0] == 0 else (1, i))
    return sorted(fs, key=lambda p: (first[split_cat(p.name)[0] or p], rank[p]))


def main():
    ap = argparse.ArgumentParser(description="교회 행사 영상 자동 정리·구성 (시범판)")
    sp = ap.add_subparsers(dest="cmd", required=True)
    a = sp.add_parser("organize", help="받은 자료를 카테고리 폴더로 정리")
    a.add_argument("src"); a.add_argument("out")
    a.add_argument("--by", choices=["date", "folder", "folder2"], default="date",
                   help="date=촬영 날짜별 N일차, folder=받은 하위폴더 이름(행사/주제) 그대로, folder2=월 폴더 › 행사 폴더 두 단계")
    b = sp.add_parser("sort", help="중복·흐림 제외 + 가로/세로/근접/전체 분류")
    b.add_argument("folder")
    c = sp.add_parser("build", help="샷 구성 → XML/순서표/스토리보드")
    c.add_argument("folder"); c.add_argument("--preview", action="store_true")
    c.add_argument("--final", action="store_true", help="1080p 완성 MP4도 만들기")
    c.add_argument("--use-saved", action="store_true", help="저장된(편집 화면에서 고친) _구성.json 사용")
    d = sp.add_parser("all", help="organize→sort→build 한 번에")
    d.add_argument("src"); d.add_argument("out")
    d.add_argument("--by", choices=["date", "folder", "folder2"], default="date")
    d.add_argument("--loose", choices=["breather", "date"], default="breather",
                   help="folder 방식에서 폴더 밖 파일: breather=모든 영상에 환기용, date=날짜 같은 폴더로")
    d.add_argument("--preview", action="store_true")
    d.add_argument("--final", action="store_true")
    for x in (c, d):
        x.add_argument("--no-pair", action="store_true", help="가로 연속샷에 영상 2개 배치 안 함")
    args = ap.parse_args()
    if getattr(args, "loose", None):
        apply_settings(loose_mode=args.loose)
    if getattr(args, "no_pair", False):
        apply_settings(video_pair=False)

    if getattr(args, "by", None) == "folder2":
        apply_settings(caption_pos="상단 왼쪽")

    if args.cmd == "organize":
        log("[1] 카테고리별 정리"); cmd_organize(args.src, args.out, args.by)
    elif args.cmd == "sort":
        for f in subfolders(args.folder):
            log(f"[2] 선별·분류: {f.name}"); cmd_sort(f)
    elif args.cmd == "build":
        cmd_build_all(args.folder, args.preview, args.final, args.use_saved)
    else:
        log("[1] 카테고리별 정리")
        for f in cmd_organize(args.src, args.out, args.by):
            log(f"[2] 선별·분류: {f.name}"); cmd_sort(f)
        cmd_build_all(args.out, args.preview, args.final)


if __name__ == "__main__":
    main()
