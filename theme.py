# -*- coding: utf-8 -*-
"""화면 디자인 공통: 색, 글꼴, 카드·목록 줄 같은 부품 (customtkinter)."""
import sys
from pathlib import Path
import customtkinter as ctk

BG = "#F3F5F7"         # 바탕 (옅은 회색)
CARD = "#FFFFFF"       # 카드
LINE = "#E9ECEF"       # 구분선
TEXT = "#1B1F24"       # 본문
SUB = "#6E7782"        # 보조 글자
HINT = "#9AA2AB"
BLUE = "#2F7BF6"       # 강조(주 버튼)
BLUE_H = "#1F68DE"
BLUE_SOFT = "#E8F1FF"  # 옅은 파랑(보조 버튼)
RED = "#E5484D"
GREEN = "#1E9E5A"
RADIUS = 16

FAMILY = "Malgun Gothic" if sys.platform == "win32" else "Apple SD Gothic Neo" if sys.platform == "darwin" else "NanumGothic"
_loaded = False


def resource_dir():
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))


def setup():
    """밝은 테마 + 함께 넣은 Pretendard 글꼴(있으면) 사용."""
    global FAMILY, _loaded
    ctk.set_appearance_mode("light")
    ctk.set_default_color_theme("blue")
    if _loaded:
        return
    _loaded = True
    fdir = resource_dir() / "fonts"
    ok = False
    for name in ("Pretendard-Regular.otf", "Pretendard-Bold.otf"):
        f = fdir / name
        if f.exists():
            try:
                ok = ctk.FontManager.load_font(str(f)) or ok
            except Exception:
                pass
    if ok:
        FAMILY = "Pretendard"


def font(size=14, bold=False):
    return ctk.CTkFont(family=FAMILY, size=size, weight="bold" if bold else "normal")


def card(parent, **kw):
    f = ctk.CTkFrame(parent, fg_color=CARD, corner_radius=RADIUS, border_width=0, **kw)
    return f


def section_title(parent, text, sub=None):
    ctk.CTkLabel(parent, text=text, font=font(17, True), text_color=TEXT, anchor="w").pack(
        fill="x", padx=22, pady=(18, 0 if sub else 8))
    if sub:
        ctk.CTkLabel(parent, text=sub, font=font(13), text_color=SUB, anchor="w", justify="left").pack(
            fill="x", padx=22, pady=(2, 8))


def row(parent, title, sub=None, divider=True):
    """목록 한 줄: 왼쪽 제목(+설명), 오른쪽에 넣을 자리(right)를 돌려줌."""
    if divider and parent.winfo_children() and getattr(parent, "_rows", 0):
        ctk.CTkFrame(parent, height=1, fg_color=LINE).pack(fill="x", padx=22)
    parent._rows = getattr(parent, "_rows", 0) + 1
    r = ctk.CTkFrame(parent, fg_color="transparent")
    r.pack(fill="x", padx=22, pady=10)
    left = ctk.CTkFrame(r, fg_color="transparent")
    left.pack(side="left", fill="x", expand=True)
    ctk.CTkLabel(left, text=title, font=font(14), text_color=TEXT, anchor="w").pack(fill="x")
    sub_lbl = None
    if sub is not None:
        sub_lbl = ctk.CTkLabel(left, text=sub, font=font(12), text_color=SUB, anchor="w", justify="left")
        sub_lbl.pack(fill="x")
    right = ctk.CTkFrame(r, fg_color="transparent")
    right.pack(side="right")
    r.sub = sub_lbl
    r.right = right
    return r


def primary(parent, text, command, **kw):
    kw.setdefault("height", 52)
    return ctk.CTkButton(parent, text=text, command=command, font=font(16, True), fg_color=BLUE, hover_color=BLUE_H,
                         text_color="#FFFFFF", corner_radius=14, **kw)


def secondary(parent, text, command, **kw):
    kw.setdefault("height", 52)
    return ctk.CTkButton(parent, text=text, command=command, font=font(15, True), fg_color=BLUE_SOFT,
                         hover_color="#D6E6FF", text_color=BLUE, corner_radius=14, **kw)


def ghost(parent, text, command, **kw):
    kw.setdefault("height", 32)
    return ctk.CTkButton(parent, text=text, command=command, font=font(13), fg_color="#F1F3F5",
                         hover_color="#E4E7EB", text_color=TEXT, corner_radius=10, **kw)


def option(parent, var, values, width=170, command=None):
    return ctk.CTkOptionMenu(parent, variable=var, values=values, width=width, height=34, font=font(13),
                             dropdown_font=font(13), fg_color="#F1F3F5", button_color="#F1F3F5",
                             button_hover_color="#E4E7EB", text_color=TEXT, dropdown_fg_color=CARD,
                             dropdown_text_color=TEXT, dropdown_hover_color=BLUE_SOFT, corner_radius=10,
                             command=command)


def switch(parent, var, command=None):
    return ctk.CTkSwitch(parent, text="", variable=var, onvalue=True, offvalue=False, width=52,
                         switch_width=46, switch_height=26, corner_radius=13, border_width=0, button_length=0,
                         progress_color=BLUE, button_color="#FFFFFF",
                         button_hover_color="#FFFFFF", fg_color="#D1D6DB", command=command)


# ---------------- 창 크기에 맞춰 화면 전체를 같은 비율로 키우기 ----------------
def dpi_scale(win):
    """윈도우 '배율'(125% 등) 값. customtkinter가 이미 곱하는 값이라 우리 계산에서는 나눠 줌."""
    try:
        from customtkinter.windows.widgets.scaling import ScalingTracker
        return ScalingTracker.get_window_scaling(win)
    except Exception:
        return 1.0


def fit_scale(win, base_w, base_h, lo=1.0, hi=2.0):
    """기본 크기(base) 대비 지금 창이 몇 배인지 (0.1 단위). 창을 키우면 글자·버튼도 같은 비율로 커지게."""
    d = dpi_scale(win)
    w, h = win.winfo_width() / d, win.winfo_height() / d
    if w < 50 or h < 50:
        return None
    k = min(w / base_w, h / base_h)
    return round(max(lo, min(hi, k)) * 10) / 10


_CUR_SCALE = [1.0]


def current_scale():
    """지금 화면 요소에 적용된 배율 (윈도우 배율 제외)."""
    return _CUR_SCALE[0]


def apply_scale(k):
    """화면 요소(버튼·글자·카드) 배율 바꾸기. 같은 값이면 아무것도 안 함. 바뀌었으면 True."""
    if not k or abs(_CUR_SCALE[0] - k) < 0.01:
        return False
    _CUR_SCALE[0] = k
    ctk.set_widget_scaling(k)
    return True
