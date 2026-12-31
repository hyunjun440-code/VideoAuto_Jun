# -*- coding: utf-8 -*-
"""구성 편집 화면 — '미니 프리미어'처럼 타임라인에서 샷을 끌어 순서를 바꾸고,
샷 안의 사진·영상을 끌어다 놓아 바꾸고, 샷마다 시작·끝 전환 효과를 고르고, 바로 재생해 보는 창.

- 아래 타임라인: 샷 블록을 좌우로 끌어서 순서 바꾸기, 클릭하면 위에서 편집
- Shift(이어서)·Ctrl(하나씩)+클릭으로 여러 샷을 고르고 [연속샷으로 합치기]
- 샷 블록 오른쪽 끝을 끌면 샷 길이, 아래 노란 줄 끝을 끌면 자막 길이가 바뀜 (숫자로도 바꿀 수 있음)
- 위 왼쪽(샷 편집): 칸의 사진을 끌어서 다른 칸·자료함·타임라인에 놓기, 시작/끝/바뀔 때 효과, ▶ 미리보기
- 위 오른쪽(자료함): 안 쓴 사진·영상. 칸에 놓으면 바뀌고, 타임라인에 놓으면 새 한장샷
- 맨 위 [묶기]·[나누기]·[지우기]: 행사 여러 개를 하나로, 하나를 여러 개로, 필요 없는 행사는 빼기 (events.py)
- 바꾼 구성은 각 폴더의 _구성.json에 저장되고 [이 구성으로 영상 만들기]가 그대로 사용
"""
import io, subprocess, sys, threading, time
import tkinter as tk
from tkinter import messagebox
from pathlib import Path
import customtkinter as ctk
from PIL import Image, ImageOps, ImageDraw, ImageTk

import church_auto_edit as core
import events
import theme as T
from event_dialogs import MergeDialog, SplitDialog, TrashDialog
from fx_picker import fx_button

SEL = "#FF8A00"
PANEL = "#F7F8FA"
DEFAULT_FX = "기본 (전체 설정)"
FX_CHOICES = [DEFAULT_FX] + list(core.TRANSITIONS) + [core.RANDOM_FX]
MOTIONS = {"천천히 확대": "zoom_in", "천천히 축소": "zoom_out", "왼쪽 → 오른쪽": "pan_lr", "오른쪽 → 왼쪽": "pan_rl"}
H_CELL, V_CELL, SINGLE = (150, 84), (72, 128), (320, 180)
TRAY = (108, 72)
PV_W, PV_H = 448, 252
TL_H = 76                       # 타임라인 블록 높이
COLORS = {"grid": "#DCEBFF", "single": "#E6F4EA", "single_video": "#FDECEC", "breather": "#FFF1DB"}


def is_h_photo(it):
    return not it.is_video and it.cat != "V"


def is_v_photo(it):
    return not it.is_video and it.cat == "V"


def is_h_video(it):
    return it.is_video and it.a["w"] >= it.a["h"]


class Thumbs:
    def __init__(self):
        self.base, self.comp = {}, {}

    def _load(self, it):
        key = str(it.path)
        if key not in self.base:
            img = None
            try:
                if it.is_video:
                    r = subprocess.run([core.ffmpeg_exe(), "-v", "error", "-ss", "1", "-i", str(it.path), "-frames:v", "1",
                                        "-vf", "scale=480:-2", "-f", "image2pipe", "-vcodec", "png", "-"],
                                       capture_output=True, timeout=20, **core.NO_WINDOW)
                    img = Image.open(io.BytesIO(r.stdout)).convert("RGB")
                else:
                    with Image.open(it.path) as im:
                        im.draft("RGB", (640, 640))
                        img = ImageOps.exif_transpose(im).convert("RGB")
                        img.thumbnail((640, 640))
            except Exception:
                img = Image.new("RGB", (320, 180), (90, 90, 90))
            self.base[key] = img
        return self.base[key]

    def pil(self, it, size, badge=True, fit_portrait=False):
        if it is None:
            img = Image.new("RGB", size, (226, 229, 234))
            d = ImageDraw.Draw(img)
            d.text((size[0] // 2 - 7, size[1] // 2 - 10), "+", fill=(150, 156, 165), font=core.font(18, bold=True))
            return img
        src = self._load(it)
        if fit_portrait and src.width < src.height:
            img = core.fit_blur(src, size[0], size[1])
        else:
            img = core.smart_crop(src, size[0], size[1], None if it.is_video else it.a.get("faces"))
        if badge and it.is_video:
            d = ImageDraw.Draw(img)
            d.rounded_rectangle([4, size[1] - 20, 44, size[1] - 4], radius=4, fill=(229, 72, 77))
            d.text((9, size[1] - 20), "영상", fill=(255, 255, 255), font=core.font(11, bold=True))
        return img

    def get(self, it, size, **kw):
        return ImageTk.PhotoImage(self.pil(it, size, **kw))

    def shot(self, s, size):
        """타임라인 블록용 작은 그림 (첫 화면 모습)."""
        if s["kind"] != "grid":
            key = ("s", str(s["item"].path), size)
            if key not in self.comp:
                self.comp[key] = self.pil(s["item"], size, badge=False, fit_portrait=True)
            return self.comp[key]
        cells = s["cells"]
        vpos = dict(zip(s["vslots"], s["videos"]))
        items = []
        for sid, _ in core.slot_rects(s["orient"]):
            items.append(vpos.get(sid) or (cells.get(sid) or [None])[0])
        key = ("g", s["orient"], tuple(str(x.path) if x else "" for x in items), size)
        if key not in self.comp:
            w, h = size
            img = Image.new("RGB", size, (30, 30, 30))
            for (sid, (x, y, rw, rh)), it in zip(core.slot_rects(s["orient"]), items):
                cw, ch = max(2, int(rw * w / core.W)), max(2, int(rh * h / core.H))
                img.paste(self.pil(it, (cw, ch), badge=False), (int(x * w / core.W), int(y * h / core.H)))
            self.comp[key] = img
        return self.comp[key]


ZOOM_MIN, ZOOM_MAX = 0.7, 1.6         # '화면 크기' 조절 범위


class EditorWindow(ctk.CTkToplevel):
    def __init__(self, master, root, folders, on_build=None):
        super().__init__(master, fg_color=T.BG)
        self.title("구성 편집")
        self.geometry("1360x900")
        self.minsize(1100, 720)
        self.root_dir = Path(root)
        self.folders = [Path(f) for f in folders]
        self.on_build = on_build
        self.thumbs = Thumbs()
        self.data, self.history = {}, []
        self.cur_shot = 0
        self.multi = set()                  # 합치려고 함께 고른 샷 번호
        self.sel = None
        self.drag = None
        self.ghost = None
        self.photos = []
        self.tl_photos = []
        self.pps = 36                       # 타임라인: 1초당 픽셀
        self.play_token = 0
        self.playing = False
        self.frame_cache = {}               # 샷 미리보기 프레임 (최근 몇 개만)
        self.rendering = set()
        self.ui = 1.0                       # 창 크기에 따른 화면 배율 (전체화면이면 커짐)
        self.dpi = T.dpi_scale(self)
        self.hover = None                   # 끌고 있을 때 가리키는 칸
        self.spring = None                  # 타임라인 샷 위에 머무르면 그 샷 열기
        self._scale_job = None
        self.pending = None                 # 길이 칸에 입력하고 아직 적용하지 않은 값

        # ---- 위 막대
        top = ctk.CTkFrame(self, fg_color="transparent")
        top.pack(fill="x", padx=20, pady=(14, 6))
        ctk.CTkLabel(top, text="구성 편집", font=T.font(22, True), text_color=T.TEXT).pack(side="left")
        self.v_folder = tk.StringVar(value=self.folders[0].name if self.folders else "")
        self.b_build = T.primary(top, "이 구성으로 영상 만들기", self.build, width=210, height=42)
        self.b_build.pack(side="right")
        T.secondary(top, "저장", self.save_all, width=80, height=42).pack(side="right", padx=8)
        T.ghost(top, "↶ 되돌리기", self.undo, width=96, height=42).pack(side="right")
        # 화면 크기 (창 크기에 맞춘 배율 × 내가 정한 배율, 앱 설정에 저장)
        zf = ctk.CTkFrame(top, fg_color="#F1F3F5", corner_radius=10)
        zf.pack(side="right", padx=(0, 14))
        ctk.CTkLabel(zf, text="화면 크기", font=T.font(12), text_color=T.SUB).pack(side="left", padx=(10, 4))
        T.ghost(zf, "－", lambda: self.set_zoom(-0.1), width=30, height=30).pack(side="left", pady=4)
        self.zoom_lbl = ctk.CTkLabel(zf, text="", width=46, font=T.font(13, True), text_color=T.TEXT, cursor="hand2")
        self.zoom_lbl.pack(side="left")
        self.zoom_lbl.bind("<Button-1>", lambda e: self.set_zoom(None))
        T.ghost(zf, "＋", lambda: self.set_zoom(0.1), width=30, height=30).pack(side="left", padx=(0, 4), pady=4)
        try:
            self.user_zoom = float(master.cfg.get("ui_zoom", 1.0))
        except Exception:
            self.user_zoom = 1.0
        self.user_zoom = min(ZOOM_MAX, max(ZOOM_MIN, self.user_zoom))
        self.zoom_lbl.configure(text=f"{round(self.user_zoom * 100)}%")

        # ---- 카테고리 (클릭해서 고르기 · 좌우로 끌거나 ◀ ▶로 순서 바꾸기 → 전체 영상 순서)
        cb = ctk.CTkFrame(self, fg_color="transparent")
        cb.pack(fill="x", padx=20, pady=(0, 4))
        ctk.CTkLabel(cb, text="카테고리", font=T.font(13, True), text_color=T.SUB).pack(side="left", padx=(0, 8))
        tools = ctk.CTkFrame(cb, fg_color="transparent")
        tools.pack(side="right")
        ctk.CTkLabel(tools, text="고른 행사", font=T.font(12), text_color=T.SUB).pack(side="left", padx=6)
        self.cat_move = ctk.CTkFrame(tools, fg_color="transparent")
        self.cat_move.pack(side="left")
        T.ghost(self.cat_move, "◀", lambda: self.move_folder(-1), width=34, height=30).pack(side="left", padx=2)
        T.ghost(self.cat_move, "▶", lambda: self.move_folder(1), width=34, height=30).pack(side="left", padx=2)
        self.b_ev_merge = T.ghost(tools, "묶기", self.merge_events, width=52, height=30)
        self.b_ev_merge.pack(side="left", padx=(8, 2))
        T.ghost(tools, "나누기", self.split_event, width=60, height=30).pack(side="left", padx=2)
        self.b_ev_del = ctk.CTkButton(tools, text="지우기", command=self.delete_event, font=T.font(13), width=60, height=30,
                                      corner_radius=10, fg_color="#FDECEC", hover_color="#F9D7D7", text_color=T.RED)
        self.b_ev_del.pack(side="left", padx=2)
        self.b_trash = T.ghost(tools, "", self.open_trash, width=90, height=30)     # 지운 행사가 있을 때만 보임
        self.catbar = ctk.CTkFrame(cb, fg_color="transparent")
        self.catbar.pack(side="left", fill="x", expand=True)
        self.catrow = cb
        self.evrow = ctk.CTkFrame(self, fg_color="transparent")     # 월 › 행사 구조일 때 고른 월의 행사들
        ctk.CTkLabel(self.evrow, text="행사", font=T.font(13, True), text_color=T.SUB, width=54, anchor="w").pack(
            side="left", padx=(0, 8))
        self.evbar = ctk.CTkFrame(self.evrow, fg_color="transparent")
        self.evbar.pack(side="left", fill="x", expand=True)
        self.cat_btns = {}
        self.cat_drag = None
        self._draw_cats()
        self.msg = ctk.CTkLabel(self, text="", font=T.font(13, True), text_color=T.RED, anchor="w", height=20)
        self.msg.pack(fill="x", padx=24)

        # ---- 아래 타임라인 (먼저 pack 해서 항상 보이게)
        tlc = T.card(self)
        tlc.pack(side="bottom", fill="x", padx=16, pady=(6, 14))
        th = ctk.CTkFrame(tlc, fg_color="transparent")
        th.pack(fill="x", padx=16, pady=(10, 0))
        ctk.CTkLabel(th, text="타임라인", font=T.font(15, True), text_color=T.TEXT).pack(side="left")
        ctk.CTkLabel(th, text="끌어서 순서 바꾸기 · 오른쪽 끝을 끌면 샷 길이 · 노란 줄 끝을 끌면 자막 길이 · Delete로 빼기 · Shift+클릭으로 여러 개",
                     font=T.font(12), text_color=T.SUB).pack(side="left", padx=12)
        T.ghost(th, "＋", lambda: self._zoom(1.25), width=34, height=28).pack(side="right")
        T.ghost(th, "－", lambda: self._zoom(0.8), width=34, height=28).pack(side="right", padx=4)
        self.b_merge = T.secondary(th, "연속샷으로 합치기", self.merge, width=150, height=30)
        self.b_merge.configure(font=T.font(13, True), corner_radius=10)
        self.b_merge.pack(side="right", padx=(0, 8))
        self.tl_total = ctk.CTkLabel(th, text="", font=T.font(12, True), text_color=T.SUB)
        self.tl_total.pack(side="right", padx=10)
        self.tl = tk.Canvas(tlc, height=self.tlh + 60, bg=T.CARD, highlightthickness=0, cursor="hand2")
        self.tl.pack(fill="x", padx=16, pady=(4, 0))
        self.tl.is_timeline = True
        tsb = ctk.CTkScrollbar(tlc, orientation="horizontal", command=self.tl.xview, height=14)
        tsb.pack(fill="x", padx=16, pady=(0, 10))
        self.tl.configure(xscrollcommand=tsb.set)
        self.tl.bind("<ButtonPress-1>", self._tl_press)
        self.tl.bind("<B1-Motion>", self._tl_motion)
        self.tl.bind("<ButtonRelease-1>", self._tl_release)
        self.tl.bind("<Motion>", self._tl_cursor)
        self.tl.bind("<Shift-MouseWheel>", lambda e: self.tl.xview_scroll(-1 if e.delta > 0 else 1, "units"))

        # ---- 가운데: 샷 편집 + 자료함
        mid = ctk.CTkFrame(self, fg_color="transparent")
        mid.pack(fill="both", expand=True, padx=16)
        self.bin_card = T.card(mid, width=290)
        self.bin_card.pack(side="right", fill="y", padx=(10, 0))
        self.bin_card.pack_propagate(False)
        ctk.CTkLabel(self.bin_card, text="자료함 · 안 쓴 자료", font=T.font(15, True), text_color=T.TEXT, anchor="w").pack(
            fill="x", padx=16, pady=(12, 0))
        ctk.CTkLabel(self.bin_card, text="칸이나 타임라인으로 끌어다 놓기 · 여기로 끌어오면 빠져요", font=T.font(12),
                     text_color=T.SUB, anchor="w", wraplength=260, justify="left").pack(fill="x", padx=16, pady=(0, 6))
        self.bin = ctk.CTkScrollableFrame(self.bin_card, fg_color=T.CARD)
        self.bin.pack(fill="both", expand=True, padx=6, pady=(0, 8))
        self.bin.pos = ("tray_end",)
        self.insp = T.card(mid)
        self.insp.pack(side="left", fill="both", expand=True)

        self.bind("<ButtonPress-1>", self._click_away, add="+")
        self.bind("<Control-z>", lambda e: self.undo())
        for key, d in (("<Control-plus>", 0.1), ("<Control-equal>", 0.1), ("<Control-minus>", -0.1),
                       ("<Control-KP_Add>", 0.1), ("<Control-KP_Subtract>", -0.1), ("<Control-0>", None)):
            self.bind(key, lambda e, d=d: self.set_zoom(d))
        self.bind("<space>", self._space)
        self.bind("<Escape>", lambda e: self._clear_multi())
        self.bind("<Configure>", self._on_resize, add="+")
        self.bind("<Delete>", lambda e: self._delete_key(e))
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.after(50, self.refresh)

    # ================= 화면 배율 =================
    @property
    def k(self):                            # 그림·칸 크기(픽셀) 배율
        return self.ui * self.dpi

    def sz(self, wh):
        return (max(8, int(wh[0] * self.k)), max(8, int(wh[1] * self.k)))

    def fs(self, n):                        # tk 글자 크기 (포인트라 윈도우 배율은 이미 반영됨)
        return max(6, int(round(n * self.ui)))

    @property
    def pvw(self):
        return int(PV_W * self.k) // 2 * 2

    @property
    def pvh(self):
        return int(PV_H * self.k) // 2 * 2

    @property
    def tlh(self):
        return int(TL_H * self.k)

    def _on_resize(self, e):
        if e.widget is not self:
            return
        if self._scale_job:
            self.after_cancel(self._scale_job)
        self._scale_job = self.after(300, self._rescale)

    def set_zoom(self, delta):
        """화면 크기: delta=±0.1, None이면 100%로."""
        z = 1.0 if delta is None else round((self.user_zoom + delta) * 10) / 10
        z = min(ZOOM_MAX, max(ZOOM_MIN, z))
        self.user_zoom = z
        self.zoom_lbl.configure(text=f"{round(z * 100)}%")
        try:
            self.master.cfg["ui_zoom"] = z
            self.master.save_cfg()
        except Exception:
            pass
        self._rescale()

    def _rescale(self):
        self._scale_job = None
        if self.evrow.winfo_ismapped() and abs(self.winfo_width() - self._cat_w) > 20:
            self._draw_cats()                      # 창 폭이 바뀌면 행사 버튼 줄도 다시 나눔
        k = T.fit_scale(self, 1360, 900, hi=2.0)
        if k:
            k = round(k * self.user_zoom * 20) / 20
        if not k or abs(k - self.ui) < 0.01:
            return
        old = self.ui
        self.ui = k
        T.apply_scale(k)
        self.pps = self.pps * k / old
        self.tl.configure(height=self.tlh + int(60 * self.k))
        if self.playing:
            self.pause()
        self.refresh()

    # ================= 데이터 =================
    def cur(self):
        f = next((f for f in self.folders if f.name == self.v_folder.get()), None)
        return (None, None) if f is None else (f, self.load(f))

    def load(self, f):
        if f not in self.data:
            loaded = core.load_plan(f)
            shots, unused = (core.cmd_plan(f) if loaded is None else loaded[:2])
            for s in shots:
                s.setdefault("fx", {})
                if s["kind"] == "grid":
                    s["cells"] = core.grid_cells(s)
            # 샷 글자: 처음엔 첫 샷에 폴더 제목 (예전 구성의 '제목 위치'도 그대로 옮겨 옴)
            title = core.folder_title(f.name)
            explicit = any("caption" in s for s in shots)
            for n, s in enumerate(shots):
                if "text" not in s:
                    s["text"] = title if (s.get("caption") if explicit else n == 0) else ""
                s.pop("caption", None)
            self.data[f] = dict(shots=shots, unused=list(unused), dirty=False)
        return self.data[f]

    def shots(self):
        return self.cur()[1]["shots"]

    def snapshot(self):
        self._flush()
        f, d = self.cur()
        copy = []
        for s in d["shots"]:
            c = dict(s, fx=dict(s.get("fx") or {}))
            if s["kind"] == "grid":
                c.update(cells={k: list(v) for k, v in s["cells"].items()}, videos=list(s["videos"]), vslots=list(s["vslots"]))
            copy.append(c)
        self.history.append((f, copy, list(d["unused"]), self.cur_shot))
        self.history = self.history[-60:]
        self.multi = set()                  # 구성이 바뀌면 샷 번호가 달라지므로 함께 고른 것은 풀기
        d["dirty"] = True
        if self.playing:
            self.pause()

    def undo(self):
        self._flush()
        if not self.history:
            return
        if isinstance(self.history[-1], dict):      # '모든 자막에 적용' 되돌리기
            h = self.history.pop()
            if "txn" in h:                          # 행사 묶기·나누기·지우기·되살리기 되돌리기
                return self._undo_event(h)
            self._set_caption_default(h["sec"])
            for f, secs in h["secs"].items():
                for s, x in zip(self.load(f)["shots"], secs):
                    s["text_sec"] = x
            return self.refresh()
        f, shots, unused, cs = self.history.pop()
        self.load(f).update(shots=shots, unused=unused, dirty=True)
        self.v_folder.set(f.name)
        self.cur_shot, self.sel, self.multi = cs, None, set()
        self._draw_cats()
        self.refresh()

    def _switch_folder(self):
        if self.playing:
            self.stop()
        self.cur_shot, self.sel, self.multi = 0, None, set()
        self._draw_cats()
        self.refresh()

    # ================= 카테고리 순서 =================
    def month(self, f):
        """이 폴더에서 월이 새로 시작되면 그 월 글자 (카테고리 순서를 바꾸면 따라 바뀜)."""
        return core.month_starts([x.name for x in self.folders]).get(f.name)

    def corner(self, i):
        """i번째 샷 오른쪽 위에 나올 월 글자."""
        f, d = self.cur()
        return core.corner_texts(d["shots"], self.month(f))[i]

    def _chip(self, parent, text, on, press):
        b = ctk.CTkButton(parent, text=text, height=32, corner_radius=16,
                          width=max(60, 13 * len(text) + 30), font=T.font(13, on),
                          fg_color=T.BLUE if on else "#F1F3F5", hover_color=T.BLUE_H if on else "#E4E7EB",
                          text_color="#FFFFFF" if on else T.TEXT, border_width=2, border_color=T.BG)
        for w in (b, b._canvas, b._text_label):
            if w is None:
                continue
            w.bind("<ButtonPress-1>", press)
            w.bind("<B1-Motion>", self._cat_motion)
            w.bind("<ButtonRelease-1>", self._cat_release)
        b.pack(side="left", padx=3, pady=2)
        return b

    def _draw_cats(self):
        for w in self.catbar.winfo_children() + self.evbar.winfo_children():
            w.destroy()
        self.cat_btns, self._cat_w = {}, self.winfo_width()
        cur = self.v_folder.get()
        cur_g = core.split_cat(cur)[0]
        groups = []
        for f in self.folders:
            g = core.split_cat(f.name)[0]
            if g and g not in groups:
                groups.append(g)
        # 월 › 행사 구조면 윗줄 = 월(그리고 월 없는 폴더), 아랫줄 = 고른 월의 행사
        line, used, seen = None, 0, set()
        room = max(700, self.winfo_width() / self.k if self.winfo_width() > 50 else 1360) - 150
        evs = [core.split_cat(f.name)[1] for f in self.folders if cur_g and core.split_cat(f.name)[0] == cur_g]

        def cut(t, n):
            return t if len(t) <= n else t[:n - 1] + "…"
        # 한 줄에 다 들어가게 이름을 줄임 (7글자까지, 그래도 넘치면 다음 줄로)
        most = next((n for n in range(24, 7, -1) if sum(max(60, 13 * len(cut(t, n)) + 30) + 6 for t in evs) <= room), 7)
        for i, f in enumerate(self.folders):
            g, ev = core.split_cat(f.name)
            if g and g not in seen:
                seen.add(g)
                b = self._chip(self.catbar, core.group_title(g), g == cur_g, lambda e, g=g: self._cat_press(e, ("g", g)))
                b.cat_key = ("g", g)
                self.cat_btns[b.cat_key] = b
            if g and g != cur_g:
                continue
            text = f.name if not g else cut(ev, most)
            parent = self.catbar
            if g:                                  # 행사 이름이 길거나 많으면 다음 줄로
                need = max(60, 13 * len(text) + 30) + 6
                if line is None or used + need > room:
                    line, used = ctk.CTkFrame(self.evbar, fg_color="transparent"), 0
                    line.pack(fill="x")
                parent, used = line, used + need
            b = self._chip(parent, text, f.name == cur, lambda e, i=i: self._cat_press(e, ("f", i)))
            b.cat_key = ("f", i)
            self.cat_btns[b.cat_key] = b
        if groups:
            self.evrow.pack(fill="x", padx=20, pady=(0, 4), after=self.catrow)
        else:
            self.evrow.pack_forget()
        n = len(events.deleted(self.root_dir))
        if n:
            self.b_trash.configure(text=f"지운 행사 {n}")
            self.b_trash.pack(side="left", padx=(8, 0))
        else:
            self.b_trash.pack_forget()
        many = len(self.folders) > 1
        for b in (self.b_ev_merge, self.b_ev_del):
            b.configure(state="normal" if many else "disabled")
        if many:
            self.cat_move.pack(side="left", before=self.b_ev_merge)
        else:
            self.cat_move.pack_forget()

    def _cat_at(self, x_root, y_root):
        w = self.winfo_containing(x_root, y_root)
        while w is not None:
            if hasattr(w, "cat_key"):
                return w.cat_key
            w = getattr(w, "master", None)
        return None

    def _cat_press(self, e, key):
        self.cat_drag = dict(i=key, x=e.x_root, moved=False, over=None)

    def _cat_motion(self, e):
        d = self.cat_drag
        if not d:
            return
        if abs(e.x_root - d["x"]) > 8:
            d["moved"] = True
            self.configure(cursor="sb_h_double_arrow")
        if d["moved"]:
            j = self._cat_at(e.x_root, e.y_root)
            if j != d["over"]:
                if d["over"] in self.cat_btns:
                    self.cat_btns[d["over"]].configure(border_color=T.BG)
                d["over"] = j
                if j in self.cat_btns and self._can_reorder(d["i"], j):
                    self.cat_btns[j].configure(border_color=T.GREEN)

    def _cat_release(self, e):
        d, self.cat_drag = self.cat_drag, None
        self.configure(cursor="")
        if not d:
            return
        if not d["moved"]:
            kind, v = d["i"]
            if kind == "g":                        # 월을 누르면 그 달의 첫 행사
                if v == core.split_cat(self.v_folder.get())[0]:
                    return
                name = next(f.name for f in self.folders if core.split_cat(f.name)[0] == v)
            else:
                name = self.folders[v].name
            if name != self.v_folder.get():
                self.v_folder.set(name)
                self._switch_folder()
            return
        j = self._cat_at(e.x_root, e.y_root)
        if not self._can_reorder(d["i"], j):
            self._draw_cats()
            return
        self._reorder(d["i"], j)

    def _blocks(self):
        """윗줄 순서 단위: 같은 월끼리 한 덩어리, 월 없는 폴더는 하나씩 [(열쇠, [폴더…])]."""
        out = []
        for f in self.folders:
            g = core.split_cat(f.name)[0]
            key = g or f
            hit = next((b for b in out if b[0] == key), None)
            if hit:
                hit[1].append(f)
            else:
                out.append((key, [f]))
        return out

    def _block_of(self, key):
        """카테고리 버튼 → (덩어리 번호, 덩어리 안 번호 또는 None=월 전체)."""
        kind, v = key
        f = None if kind == "g" else self.folders[v]
        for n, (k, fs) in enumerate(self._blocks()):
            if kind == "g" and k == v:
                return n, None
            if f is not None and f in fs:
                return n, (fs.index(f) if core.split_cat(f.name)[0] else None)

    def _can_reorder(self, a, b):
        if a is None or b is None or a == b:
            return False
        (na, ia), (nb, ib) = self._block_of(a), self._block_of(b)
        if ia is not None or ib is not None:       # 행사는 같은 달 안에서만
            return na == nb and ia is not None and ib is not None
        return True

    def move_folder(self, step):
        """고른 행사(또는 카테고리)를 한 칸 앞/뒤로. 행사는 같은 달 안에서."""
        i = next((n for n, f in enumerate(self.folders) if f.name == self.v_folder.get()), None)
        if i is None:
            return
        bl = self._blocks()
        n, k = self._block_of(("f", i))
        if k is not None:
            if 0 <= k + step < len(bl[n][1]):
                self._reorder(("f", i), ("f", self.folders.index(bl[n][1][k + step])))
        elif 0 <= n + step < len(bl):
            key, fs = bl[n + step]
            self._reorder(("f", i), ("g", key) if isinstance(key, str) else ("f", self.folders.index(fs[0])))

    def _reorder(self, a, b):
        bl = self._blocks()
        (na, ia), (nb, ib) = self._block_of(a), self._block_of(b)
        if ia is not None:
            fs = bl[na][1]
            f = fs.pop(ia)
            fs.insert(ib, f)
            name, pos = core.split_cat(f.name)[1], ib
        else:
            x = bl.pop(na)
            bl.insert(nb, x)
            name, pos = core.group_title(x[0]) if isinstance(x[0], str) else x[0].name, nb
        self.folders = [f for _, fs in bl for f in fs]
        core.save_order(self.root_dir, [x.name for x in self.folders])
        self.refresh()                             # 월 글자 자리도 새 순서에 맞게
        self._draw_cats()
        self.warn(f"'{name}'을(를) {pos + 1}번째로 옮겼어요. 전체 영상도 이 순서로 이어져요.", ok=True)
        self.after(3000, lambda: self.warn(""))

    # ================= 행사 묶기 · 나누기 · 지우기 =================
    def _event_op(self, touched, fn, select, done):
        """행사 폴더를 바꾸는 작업 하나. touched = 파일이 옮겨질 폴더들, fn() → (Txn, 새 폴더 순서, 덧붙일 말).
        먼저 그 폴더들의 고친 구성을 저장하고, 실패하면 아무것도 안 바뀜."""
        self._flush()
        if self.playing:
            self.stop()
        self.play_token += 1
        old, cur = list(self.folders), self.v_folder.get()
        try:
            for f in touched:
                if f in self.data and self.data[f]["dirty"]:
                    self._save_folder(f, self.data[f])
            txn, folders, note = fn()
        except (events.EventError, OSError) as ex:
            self.warn(str(ex))
            return False
        for f in touched:
            self.data.pop(f, None)
        self.history.append(dict(txn=txn, folders=old, cur=cur, paths=set(touched) | set(folders) - set(old)))
        self.history = self.history[-60:]
        self._show_folders(folders, select(folders))
        self.warn(" ".join(x for x in (done, note, "[되돌리기]로 취소할 수 있어요.") if x), ok=True)
        return True

    def _show_folders(self, folders, name):
        """행사 목록이 바뀐 뒤 화면 새로 그리기."""
        self.folders = list(folders)
        core.save_order(self.root_dir, [f.name for f in self.folders])
        self.thumbs, self.frame_cache = Thumbs(), {}      # 같은 경로에 다른 사진이 올 수 있음
        self.v_folder.set(name)
        self.cur_shot, self.sel, self.multi = 0, None, set()
        self._draw_cats()
        self.refresh()

    def _undo_event(self, h):
        if self.playing:
            self.stop()
        self.play_token += 1
        try:
            h["txn"].undo()
        except OSError as ex:
            self.history.append(h)                  # 막힌 데서부터 다시 할 수 있게
            return self.warn(f"파일이 열려 있어 되돌리지 못했어요. 잠시 뒤 다시 눌러 주세요. ({ex.__class__.__name__})")
        for f in h["paths"]:                        # 파일이 옮겨진 폴더는 저장된 구성을 다시 읽음
            self.data.pop(f, None)
        self._show_folders(h["folders"], h["cur"])
        self.warn("되돌렸어요.", ok=True)

    def _replanned(self, names):
        if not names:
            return ""
        t = ", ".join(f"'{events.event_name(n)}'" for n in names[:3]) + (" 등" if len(names) > 3 else "")
        return f"{t}은(는) 한 샷에 사진이 섞여 있어서 샷을 새로 구성했어요."

    def merge_events(self):
        f, _ = self.cur()
        if f is not None and len(self.folders) > 1:
            MergeDialog(self, self.folders, f, self._merge_events)

    def _merge_events(self, picked, name):
        """picked(화면 순서대로)를 첫 행사 자리에 하나로."""
        def fn():
            txn, new, re_ = events.merge(self.root_dir, picked, name)
            rest = [f for f in self.folders if f not in picked]
            at = self.folders.index(picked[0])       # 앞에 있는 행사는 모두 남는 행사
            fn.new = new.name
            return txn, rest[:at] + [new] + rest[at:], self._replanned(re_)
        return self._event_op(picked, fn, lambda fs: fn.new,
                              f"행사 {len(picked)}개를 '{events.clean_name(name)}' 하나로 묶었어요.")

    def split_event(self):
        f, d = self.cur()
        if f is None:
            return
        opts = events.split_options(self.root_dir, f)
        if not opts:
            return self.warn("이 행사는 사진이 모두 같은 폴더, 같은 날짜에서 와서 나눌 기준이 없어요.")
        SplitDialog(self, f, opts, self._split_event)

    def _split_event(self, f, parts):
        def fn():
            txn, new, re_ = events.split(self.root_dir, f, parts)
            at = self.folders.index(f)
            fn.first = new[0].name
            return txn, self.folders[:at] + new + self.folders[at + 1:], self._replanned(re_)
        return self._event_op([f], fn, lambda fs: fn.first, f"'{events.event_name(f.name)}'을(를) 나눴어요.")

    def delete_event(self):
        """고른 행사를 영상에서 뺌 (사진은 _지운행사에 남음)."""
        f, _ = self.cur()
        if f is None or len(self.folders) < 2:
            return
        i = self.folders.index(f)
        rest = self.folders[:i] + self.folders[i + 1:]
        g = core.split_cat(f.name)[0]               # 다음에 보일 행사: 같은 달의 다음 → 앞 → 아무거나
        near = [x for x in rest[i:] + rest[:i][::-1] if g and core.split_cat(x.name)[0] == g]
        nxt = (near or [rest[min(i, len(rest) - 1)]])[0].name
        self._event_op([f], lambda: (events.delete(self.root_dir, f, [x.name for x in self.folders]), rest, ""),
                       lambda fs: nxt, f"'{events.event_name(f.name)}' 행사를 영상에서 뺐어요. [지운 행사]에서 되살릴 수 있어요.")

    def open_trash(self):
        TrashDialog(self, self.root_dir, self._restore_event)

    def _restore_event(self, kept, name):
        def fn():
            txn, new, order = events.restore(self.root_dir, kept, [f.name for f in self.folders])
            return txn, [self.root_dir / n for n in order], ""
        return self._event_op([], fn, lambda fs: name, f"'{events.event_name(name)}' 행사를 되살렸어요.")

    # 자리(pos): ("cell", 샷, 칸, j) | ("video", 샷, i) | ("single", 샷) | ("tray", i) | ("tray_end",)
    def get(self, pos):
        d = self.cur()[1]
        k = pos[0]
        if k == "cell":
            return d["shots"][pos[1]]["cells"][pos[2]][pos[3]]
        if k == "video":
            return d["shots"][pos[1]]["videos"][pos[2]]
        if k == "single":
            return d["shots"][pos[1]]["item"]
        if k == "tray":
            return d["unused"][pos[1]] if pos[1] < len(d["unused"]) else None
        return None

    def accepts(self, pos, it):
        if it is None:
            return "이 자리는 비워 둘 수 없어요 (샷을 빼려면 타임라인에서 Delete)." if pos[0] in ("video", "single") else None
        if pos[0] in ("tray", "tray_end"):
            return None
        s = self.shots()[pos[1]]
        if pos[0] == "cell":
            if it.is_video:
                return "영상은 연속샷의 영상 칸(빨간 표시)이나 한장샷에만 들어가요."
            if s["orient"] == "H" and not is_h_photo(it):
                return "세로 사진은 가로 연속샷에 넣을 수 없어요 (세로 연속샷 칸이나 한장샷에 넣어 주세요)."
            if s["orient"] == "V" and not is_v_photo(it):
                return "가로 사진은 세로 연속샷에 넣을 수 없어요."
            return None
        if pos[0] == "video":
            if not it.is_video:
                return "영상 칸에는 영상만 들어가요."
            if s["orient"] == "H" and not is_h_video(it):
                return "세로 영상은 세로 연속샷의 가운데 칸이나 한장샷에만 들어가요."
            if s["orient"] == "V" and is_h_video(it):
                return "가로 영상은 가로 연속샷이나 한장샷에만 들어가요."
            need = core.shot_video_need(s)
            if it.frames < need:
                return f"영상이 너무 짧아요 (이 연속샷엔 {need / core.FPS:.1f}초 이상 필요)."
        return None

    def put(self, pos, it):
        d = self.cur()[1]
        k = pos[0]
        if k == "cell":
            d["shots"][pos[1]]["cells"][pos[2]][pos[3]] = it
        elif k == "video":
            d["shots"][pos[1]]["videos"][pos[2]] = it
        elif k == "single":
            s = d["shots"][pos[1]]
            s["item"] = it
            if it.is_video:
                s["kind"] = "single_video"
            else:
                s["kind"], s["motion"] = "single", s.get("motion") or "zoom_in"
        elif k == "tray":
            if it is None:
                d["unused"].pop(pos[1])
            else:
                d["unused"][pos[1]] = it
        elif k == "tray_end" and it is not None:
            d["unused"].append(it)

    def swap(self, a, b):
        if a == b:
            return
        ia, ib = self.get(a), self.get(b)
        if ia is None and ib is None:
            return
        if b[0] == "tray_end" or (b[0] == "tray" and a[0] != "tray" and ib is None):
            why = self.accepts(a, None)
            if why:
                return self.warn(why)
            self.snapshot()
            self.put(a, None)
            self.put(("tray_end",), ia)
            return self.refresh()
        for pos, it in ((a, ib), (b, ia)):
            why = self.accepts(pos, it)
            if why:
                return self.warn(why)
        self.snapshot()
        if a[0] == "tray" and ib is None:
            self.put(b, ia); self.put(a, None)
        elif b[0] == "tray" and ia is None:
            self.put(a, ib); self.put(b, None)
        else:
            self.put(a, ib); self.put(b, ia)
        self.refresh()

    def insert_single(self, src, at):
        """자료(src 자리)를 타임라인 at 위치에 새 한장샷으로."""
        it = self.get(src)
        if it is None:
            return
        if src[0] in ("video", "single"):
            return self.warn("이 자리는 비워 둘 수 없어요. 자료함이나 연속샷 칸의 사진을 끌어 주세요.")
        self.snapshot()
        self.put(src, None)
        self.shots().insert(at, dict(kind="single_video" if it.is_video else "single", item=it, time=it.time,
                                     motion="zoom_in", fx={}))
        self.cur_shot = at
        self.refresh()

    def move_shot(self, i, j):
        sh = self.shots()
        if i == j or not (0 <= i < len(sh)):
            return
        self.snapshot()
        s = sh.pop(i)
        j = max(0, min(len(sh), j))
        sh.insert(j, s)
        self.cur_shot = j
        self.refresh()

    # ---- 여러 샷 골라 연속샷으로 합치기
    def _clear_multi(self):
        if self.multi:
            self.multi = set()
            self.warn("")
            self._draw_timeline()

    def _merge_run(self):
        """지금 샷과 같은 방향으로 바로 이어진 샷들 (하나로 합칠 수 있는 만큼만, 이미 꽉 찬 연속샷은 빼고)."""
        sh, i = self.shots(), self.cur_shot

        def ok(a, b):
            if any(s["kind"] == "grid" and s["k"] >= core.SECTION_SHOTS for s in (sh[a], sh[b])):
                return False
            try:
                core.merge_shots(sh[a:b + 1])
                return True
            except ValueError:
                return False
        a = b = i
        while b + 1 < len(sh) and ok(a, b + 1):
            b += 1
        # 제목이 든 한장샷(시작을 알리는 샷)은 저절로 고르지 않음. 필요하면 Ctrl+클릭으로 넣기
        while a > 0 and not (sh[a - 1]["kind"] != "grid" and (sh[a - 1].get("text") or "").strip()) and ok(a - 1, b):
            a -= 1
        return list(range(a, b + 1))

    def merge(self):
        """고른 샷들을 맨 앞 샷 자리에 연속샷 하나로. 하나만 골랐으면 이어진 샷들을 먼저 골라서 보여 줌."""
        d = self.cur()[1]
        sh = d["shots"]
        if not sh:
            return
        picked = sorted(i for i in self.multi if i < len(sh))
        if len(picked) < 2:
            run = self._merge_run()
            if len(run) < 2:
                return self.warn("앞뒤에 이어진 같은 방향 샷이 없어요. Shift나 Ctrl을 누르고 합칠 샷들을 클릭해 주세요.")
            self.multi = set(run)
            self._draw_timeline()
            return self.warn(f"이어진 샷 {len(run)}개(#{run[0] + 1}~#{run[-1] + 1})를 골랐어요. 맞으면 한 번 더 누르세요. "
                             "Ctrl+클릭으로 넣고 뺄 수 있어요.", ok=True)
        try:
            new, left, empty = core.merge_shots([sh[i] for i in picked])
        except ValueError as ex:
            return self.warn(str(ex))
        texts = {(sh[i].get("text") or "").strip() for i in picked} - {""}
        self.snapshot()
        at = picked[0]
        rest = [dict(kind="single_video", item=v, time=v.time, motion="zoom_in", fx={}, text="") for v in left]
        d["shots"] = [s for i, s in enumerate(sh) if i < at] + [new] + rest + [
            s for i, s in enumerate(sh) if i > at and i not in picked]
        self.cur_shot, self.sel, self.multi = at, None, set()
        self.refresh()
        note = [f"샷 {len(picked)}개를 '{self._title(at, new)}' 샷 하나로 합쳤어요."]
        if empty:
            note.append(f"사진이 모자라 검게 나오는 칸이 {empty}개 있어요. 자료함에서 끌어다 채워 주세요.")
        if left:
            note.append(f"칸에 못 들어간 영상 {len(left)}개는 바로 뒤에 한장샷으로 뒀어요.")
        if len(texts) > 1:
            note.append("글자는 첫 번째 것만 남겼어요.")
        self.warn(" ".join(note), ok=True)

    def remove_shot(self, i):
        d = self.cur()[1]
        if not (0 <= i < len(d["shots"])):
            return
        self.snapshot()
        s = d["shots"].pop(i)
        items = (list(s["videos"]) + [x for v in s["cells"].values() for x in v if x is not None]) if s["kind"] == "grid" else [s["item"]]
        d["unused"] = sorted(d["unused"] + items, key=lambda it: it.time)
        self.cur_shot = min(i, len(d["shots"]) - 1)
        self.refresh()

    def set_fx(self, key, val):
        s = self.shots()[self.cur_shot]
        new = None if val == DEFAULT_FX else val
        if (s.get("fx") or {}).get(key) == new:
            return
        self.snapshot()
        s.setdefault("fx", {})[key] = new
        self.refresh(inspector=False)

    def set_text(self, i, text, record=True):
        """i번째 샷 글자 바꾸기 (빈 글자 = 글자 없음)."""
        sh = self.shots()
        if not (0 <= i < len(sh)) or (sh[i].get("text") or "") == (text or ""):
            return
        if record:
            self.snapshot()
        sh[i]["text"] = text or ""
        self.cur()[1]["dirty"] = True
        self._draw_timeline()

    def set_corner(self, i, text, record=True):
        """i번째 샷 오른쪽 위 글자(월) 직접 바꾸기 (빈 글자 = 없음)."""
        sh = self.shots()
        if not (0 <= i < len(sh)) or self.corner(i) == text.strip():
            return
        if record:
            self.snapshot()
        sh[i]["text2"] = text.strip()
        self.cur()[1]["dirty"] = True
        self._draw_timeline()

    def move_text(self, i, j):
        """타임라인에서 글자 표시를 끌어 다른 샷으로 옮김 (그 샷에 글자가 있으면 서로 바꿈)."""
        sh = self.shots()
        if i == j or not (0 <= i < len(sh) and 0 <= j < len(sh)):
            return self._draw_timeline()
        self.snapshot()
        sh[i]["text"], sh[j]["text"] = sh[j].get("text") or "", sh[i].get("text") or ""
        sh[i]["text2"], sh[j]["text2"] = sh[j].get("text2"), sh[i].get("text2")     # 월 글자도 같이
        sh[i]["text_sec"], sh[j]["text_sec"] = sh[j].get("text_sec"), sh[i].get("text_sec")
        self.cur_shot, self.sel = j, None
        self.warn(f"글자를 #{j + 1} 샷으로 옮겼어요.", ok=True)
        self.refresh()

    # ================= 길이 =================
    def _flush(self):
        """길이 칸에 입력만 해 두고 다른 곳을 눌렀을 때 그 값을 적용."""
        fn, self.pending = self.pending, None
        if fn:
            fn()

    def _click_away(self, e):
        if self.pending and "entry" not in str(e.widget).lower():
            self._flush()

    def set_len(self, i, what, sec):
        """i번째 샷의 길이(초) 바꾸기. what: ("shot",) | ("screen", 화면) | ("photo", 칸, 화면) | ("text",)"""
        sh = self.shots()
        if not (0 <= i < len(sh)):
            return
        s = sh[i]
        if abs(self.get_len(s, what) - sec) < 0.05:
            return
        self.snapshot()
        why = None
        if what[0] == "shot":
            why = core.set_shot_len(s, sec)
        elif what[0] == "screen":
            why = core.set_screen_len(s, what[1], sec)
        elif what[0] == "photo":
            why = core.set_photo_len(s, what[1], what[2], sec)
        else:
            low = core.min_frames() / core.TIMEBASE
            if sec < low:
                why = f"자막은 가장 짧게 {low:.1f}초예요."
            sec = round(max(low, min(core.MAX_SEC, sec)), 2)
            s["text_sec"] = None if abs(sec - core.CAPTION_SEC) < 0.05 else sec
        self.msg.configure(text="")
        self.refresh()
        if why:
            self.warn(why)

    def get_len(self, s, what):
        if what[0] == "shot":
            n = core.shot_frames(s)
        elif what[0] == "screen":
            n = core.screen_frames(s)[what[1]]
        elif what[0] == "photo":
            n = core.photo_frames(s, what[1], what[2])
        else:
            n = core.caption_frames(s)
        return n / core.TIMEBASE

    def _set_caption_default(self, sec):
        core.CAPTION_SEC = sec
        try:
            self.master.cfg.setdefault("caption_style", {})["sec"] = sec
            self.master.save_cfg()
        except Exception:
            pass

    def caption_all(self, sec):
        """모든 카테고리의 자막을 이 길이로 (따로 정했던 자막도)."""
        self._flush()
        for f in self.folders:
            self.load(f)
        self.history.append(dict(sec=core.CAPTION_SEC, secs={
            f: [s.get("text_sec") for s in d["shots"]] for f, d in self.data.items()}))
        if self.playing:
            self.pause()
        self._set_caption_default(round(sec, 2))
        for d in self.data.values():
            for s in d["shots"]:
                if s.get("text_sec"):
                    s["text_sec"] = None
                    d["dirty"] = True
        self.refresh()
        self.warn(f"모든 카테고리의 자막을 {sec:.1f}초로 맞췄어요.", ok=True)

    def _stepper(self, parent, i, what, small=False, bg="#F1F3F5"):
        """길이 조절 칸: － [3.0] ＋ 초. 숫자를 직접 쓰고 Enter를 누르거나 다른 곳을 눌러도 적용됨."""
        s = self.shots()[i]
        cur = self.get_len(s, what)
        fr = ctk.CTkFrame(parent, fg_color=bg, corner_radius=8)
        h = 22 if small else 28
        v = tk.StringVar(value=f"{cur:.1f}")

        def value():
            try:
                return float(v.get().replace("초", "").replace(",", ".").strip())
            except ValueError:
                return None

        def commit(add=0.0):
            self.pending = None
            x = value()
            sh = self.shots()
            if not (i < len(sh) and sh[i] is s):       # 그새 다른 샷이 된 경우
                return
            if x is None or not (0 < x < 100000):
                v.set(f"{self.get_len(s, what):.1f}")
                return
            if v.get() != f"{cur:.1f}" or add:
                self.set_len(i, what, max(0.1, x + add))

        def step(d):
            commit(d)
            return "break"
        ent = ctk.CTkEntry(fr, textvariable=v, width=36 if small else 48, height=h, justify="center", border_width=0,
                           corner_radius=6, fg_color=T.CARD, font=T.font(11 if small else 13, True), text_color=T.BLUE)
        btn = [ctk.CTkButton(fr, text=t, width=20 if small else 28, height=h, corner_radius=6, fg_color="transparent",
                             hover_color="#E0E4E8", text_color=T.TEXT, font=T.font(12 if small else 14, True),
                             command=lambda d=d: step(d)) for t, d in (("－", -0.5), ("＋", 0.5))]
        btn[0].pack(side="left", padx=(2, 0), pady=2)
        ent.pack(side="left", pady=2)
        ctk.CTkLabel(fr, text="초", font=T.font(11 if small else 12), text_color=T.SUB, width=14, height=h).pack(side="left", padx=1)
        btn[1].pack(side="left", padx=(0, 2), pady=2)
        ent.bind("<Return>", lambda e: step(0.0))
        ent.bind("<Up>", lambda e: step(0.5))
        ent.bind("<Down>", lambda e: step(-0.5))
        ent.bind("<FocusOut>", lambda e: self._flush())
        v.trace_add("write", lambda *_: setattr(self, "pending", commit))
        fr.var, fr.entry, fr.btn = v, ent, btn
        return fr

    def set_motion(self, val):
        s = self.shots()[self.cur_shot]
        self.snapshot()
        s["motion"] = MOTIONS.get(val, "zoom_in")

    def warn(self, text, ok=False):
        self.msg.configure(text=text, text_color=T.GREEN if ok else T.RED)
        if text and not ok:
            self.bell()

    def _delete_key(self, e):
        if isinstance(e.widget, (tk.Entry,)) or "entry" in str(e.widget).lower():
            return
        self.remove_shot(self.cur_shot)

    # ================= 그리기 =================
    def refresh(self, inspector=True):
        f, d = self.cur()
        if f is None:
            return
        self.cur_shot = max(0, min(self.cur_shot, len(d["shots"]) - 1))
        self.warn("") if not self.msg.cget("text") or self.msg.cget("text_color") == T.GREEN else None
        if inspector:
            self.photos = []
            self._draw_inspector()
            self._draw_bin()
        self._draw_timeline()

    def _title(self, i, s):
        if s["kind"] == "grid":
            t = f"{'가로 4칸' if s['orient'] == 'H' else '세로 3칸'} 연속 ×{s['k']}"
        else:
            t = "한장샷" + (" (영상)" if s["kind"] == "single_video" else "")
        return t + (" · 환기" if s.get("breather") else "")

    def _cell(self, parent, pos, it, size, bg=PANEL):
        ph = self.thumbs.get(it, size, fit_portrait=pos[0] == "single")
        self.photos.append(ph)
        lb = tk.Label(parent, image=ph, bd=0, highlightthickness=max(3, int(3 * self.k)), cursor="hand2",
                      highlightbackground=SEL if self.sel == pos else bg, bg=bg, highlightcolor=SEL)
        lb.pos = pos
        lb.base_hl = SEL if self.sel == pos else bg
        lb.bind("<ButtonPress-1>", self._press)
        return lb

    def _draw_inspector(self):
        for w in self.insp.winfo_children():
            w.destroy()
        sh = self.shots()
        if not sh:
            ctk.CTkLabel(self.insp, text="샷이 없어요. 자료함의 사진을 타임라인에 끌어다 놓으세요.", font=T.font(14),
                         text_color=T.SUB).pack(pady=40)
            return
        i = self.cur_shot
        s = sh[i]
        hd = ctk.CTkFrame(self.insp, fg_color="transparent")
        hd.pack(fill="x", padx=18, pady=(14, 4))
        ctk.CTkLabel(hd, text=f"#{i + 1}  {self._title(i, s)}", font=T.font(18, True), text_color=T.TEXT).pack(side="left")
        ctk.CTkLabel(hd, text="샷 길이", font=T.font(12), text_color=T.SUB).pack(side="left", padx=(14, 6))
        self.len_shot = self._stepper(hd, i, ("shot",), bg=T.BLUE_SOFT)
        self.len_shot.pack(side="left")
        ctk.CTkButton(hd, text="샷 빼기", command=lambda: self.remove_shot(i), font=T.font(13), width=80, height=32,
                      corner_radius=10, fg_color="#FDECEC", hover_color="#F9D7D7", text_color=T.RED).pack(side="right")
        T.ghost(hd, "뒤로 ▶", lambda: self.move_shot(i, i + 1), width=76).pack(side="right", padx=6)
        T.ghost(hd, "◀ 앞으로", lambda: self.move_shot(i, i - 1), width=84).pack(side="right")

        row = ctk.CTkFrame(self.insp, fg_color="transparent")
        row.pack(fill="x", padx=18, pady=6)
        # 미리보기
        pvf = ctk.CTkFrame(row, fg_color="transparent")
        pvf.pack(side="left", anchor="n")
        self.pv = tk.Canvas(pvf, width=self.pvw, height=self.pvh, bg="#111", highlightthickness=0, cursor="hand2")
        self.pv.pack()
        still = self.thumbs.shot(s, (self.pvw, self.pvh))
        self._pv_still = ImageTk.PhotoImage(still)
        if not self.playing:
            self.pv.create_image(0, 0, image=self._pv_still, anchor="nw")
        self.pv.bind("<Button-1>", lambda e: self.toggle_play())
        bar = ctk.CTkFrame(pvf, fg_color="transparent")
        bar.pack(fill="x", pady=(8, 0))
        self.b_play = ctk.CTkButton(bar, text="", width=44, height=44, corner_radius=22, fg_color=T.BLUE,
                                    hover_color=T.BLUE_H, command=self.toggle_play)
        self.b_play.pack(side="left")
        self.b_stop = ctk.CTkButton(bar, text="", width=44, height=44, corner_radius=22, fg_color="#F1F3F5",
                                    hover_color="#E5E8EB", command=self.stop)
        self.b_stop.pack(side="left", padx=8)
        self.play_lbl = ctk.CTkLabel(bar, text="", font=T.font(13, True), text_color=T.TEXT, anchor="w")
        self.play_lbl.pack(side="left", padx=4)
        ctk.CTkLabel(bar, text="스페이스바: 재생/정지", font=T.font(11), text_color=T.HINT).pack(side="right")
        self._icons()
        self._update_transport()
        # 효과
        fx = T.card(row)
        fx.configure(fg_color=PANEL)
        fx.pack(side="left", fill="both", expand=True, padx=(14, 0))
        r = ctk.CTkFrame(fx, fg_color="transparent")
        r.pack(fill="x", padx=16, pady=(12, 4))
        ctk.CTkLabel(r, text="전환 효과", font=T.font(15, True), text_color=T.TEXT).pack(side="left")
        ctk.CTkLabel(r, text="이 샷에만 적용 · '기본'은 메인 화면 설정을 따라요", font=T.font(12), text_color=T.SUB).pack(
            side="left", padx=10)
        cur = s.get("fx") or {}
        rows = [("in", "시작 (나타날 때)"), ("out", "끝 (사라질 때)")]
        if s["kind"] == "grid" and s["k"] > 1:
            rows.append(("change", "사진이 바뀔 때"))
        for key, lab in rows:
            r = ctk.CTkFrame(fx, fg_color="transparent")
            r.pack(fill="x", padx=16, pady=4)
            ctk.CTkLabel(r, text=lab, font=T.font(13), text_color=T.TEXT).pack(side="left")
            v = tk.StringVar(value=cur.get(key) or DEFAULT_FX)
            fx_button(r, v, command=lambda val, key=key: self.set_fx(key, val), extras=[DEFAULT_FX, core.RANDOM_FX],
                      width=210, sample=lambda s=s: self.thumbs.shot(s, (320, 180))).pack(side="right")
        if s["kind"] == "single":
            r = ctk.CTkFrame(fx, fg_color="transparent")
            r.pack(fill="x", padx=16, pady=4)
            ctk.CTkLabel(r, text="사진 움직임", font=T.font(13), text_color=T.TEXT).pack(side="left")
            name = next((k for k, v in MOTIONS.items() if v == s.get("motion")), "천천히 확대")
            v = tk.StringVar(value=name)
            T.option(r, v, list(MOTIONS), width=170, command=self.set_motion).pack(side="right")
        # 글자 (제목·자막) — 샷마다 원하는 글자
        ctk.CTkFrame(fx, height=1, fg_color=T.LINE).pack(fill="x", padx=16, pady=(10, 6))
        r = ctk.CTkFrame(fx, fg_color="transparent")
        r.pack(fill="x", padx=16, pady=2)
        ctk.CTkLabel(r, text="이 샷에 글자 넣기", font=T.font(13), text_color=T.TEXT).pack(side="left")
        f, _ = self.cur()
        has = bool((s.get("text") or "").strip())
        v_on = tk.BooleanVar(value=has)
        v_txt = tk.StringVar(value=s.get("text") or "")
        tr = ctk.CTkFrame(fx, fg_color="transparent")
        ent = ctk.CTkEntry(tr, textvariable=v_txt, height=36, font=T.font(14), corner_radius=10, border_color=T.LINE,
                           fg_color=T.CARD, placeholder_text="제목이나 넣고 싶은 글자 (예: 1일차, 입단식, 감사합니다)")

        def toggle():
            if v_on.get():
                v_txt.set(v_txt.get() or core.folder_title(f.name) or f.name)
                ent.focus_set()
            else:
                v_txt.set("")
            self.set_text(i, v_txt.get())

        def typed(*_):
            if getattr(self, "_txt_job", None):
                self.after_cancel(self._txt_job)
            first = not getattr(self, "_txt_editing", False)
            self._txt_editing = True

            def commit():
                self._txt_job = None
                self._txt_editing = False
                v_on.set(bool(v_txt.get().strip()))
            self._txt_job = self.after(500, commit)
            self.set_text(i, v_txt.get(), record=first)   # 한 번 고치는 동안은 되돌리기 1번으로
        T.switch(r, v_on, command=toggle).pack(side="right")
        self.len_text = None
        if has or self.corner(i):                  # 자막 길이 (제목과 월 글자에 같이 적용)
            self.len_text = self._stepper(r, i, ("text",), bg="#FFF3BF")
            self.len_text.pack(side="right", padx=(6, 10))
            ctk.CTkLabel(r, text="자막 길이", font=T.font(12), text_color=T.SUB).pack(side="right")
            if s.get("text_sec"):                  # 이 자막만 다르게 정했으면: 전체에 똑같이 적용하기
                sec = core.caption_frames(s) / core.TIMEBASE
                a = ctk.CTkFrame(fx, fg_color="transparent")
                a.pack(fill="x", padx=16)
                b = T.ghost(a, f"모든 카테고리 자막을 {sec:.1f}초로", lambda: self.caption_all(sec), height=26)
                b.pack(side="right")
                ctk.CTkLabel(a, text=f"이 자막만 {sec:.1f}초예요 (다른 자막은 {core.CAPTION_SEC:.1f}초)", font=T.font(11),
                             text_color=T.SUB).pack(side="left")
        tr.pack(fill="x", padx=16, pady=(6, 2))
        monthly = bool(core.split_cat(f.name)[0])
        if monthly:                                # 월 › 행사 구조: 제목 반대쪽 위에 나올 월 글자
            v_mon = tk.StringVar(value=self.corner(i))
            ctk.CTkEntry(tr, textvariable=v_mon, width=80, height=36, font=T.font(14), corner_radius=10,
                         border_color=T.LINE, fg_color=T.CARD, justify="center").pack(side="right", padx=(6, 0))
            ctk.CTkLabel(tr, text="월", font=T.font(13), text_color=T.SUB).pack(side="right", padx=(10, 0))
            once = []                              # 이 칸을 고치는 동안은 되돌리기 1번으로

            def typed2(*_):
                self.set_corner(i, v_mon.get(), record=not once)
                once.append(1)
            v_mon.trace_add("write", typed2)
        ent.pack(side="left", fill="x", expand=True)
        v_txt.trace_add("write", typed)
        ctk.CTkLabel(fx, text="왼쪽은 행사 이름, 오른쪽은 월 · 노란 T 표시를 끌면 둘 다 다른 샷으로 옮겨져요" if monthly else
                              "여러 샷에 넣을 수 있어요 · 타임라인의 노란 T 표시를 끌면 다른 샷으로 옮겨져요\n"
                              "글꼴·크기·위치는 메인 화면의 [자막 꾸미기]에서 정해요",
                     font=T.font(11), text_color=T.SUB, anchor="w", justify="left").pack(fill="x", padx=16)
        ctk.CTkFrame(fx, height=8, fg_color="transparent").pack()

        # 칸들
        cf = ctk.CTkFrame(self.insp, fg_color="transparent")
        cf.pack(fill="both", expand=True, padx=18, pady=(4, 12))
        lr = ctk.CTkFrame(cf, fg_color="transparent")
        lr.pack(fill="x", pady=(0, 4))
        self.len_photo = None
        picked = self.sel if self.sel and s["kind"] == "grid" and self.sel[0] in ("cell", "video") and \
            self.sel[1] == i and self.get(self.sel) is not None else None
        if picked:                          # 연속샷에서 고른 사진·영상 하나의 길이
            cell = picked[0] == "cell"
            alone = cell and len(core.slot_runs(s["cells"][picked[2]], s["k"])) < 2
            ctk.CTkLabel(lr, text="고른 사진 길이" if cell else "고른 영상 길이", font=T.font(13, True), text_color=SEL).pack(side="left")
            self.len_photo = self._stepper(lr, i, ("photo", picked[2], picked[3]) if cell else ("shot",))
            self.len_photo.pack(side="left", padx=8)
            ctk.CTkLabel(lr, text="영상은 연속샷 내내 나와서 샷 길이와 같이 바뀌어요" if not cell else
                         "칸에 한 장뿐이라 샷 길이가 같이 바뀌어요" if alone else
                         "샷 길이는 그대로, 같은 칸의 옆 사진이 그만큼 짧아지거나 길어져요",
                         font=T.font(12), text_color=T.SUB).pack(side="left")
        else:
            ctk.CTkLabel(lr, text="사진·영상: 끌어서 다른 칸·자료함·타임라인에 놓기 (클릭 → 클릭도 돼요)" +
                         (" · 클릭하면 그 사진 길이만 조절" if s["kind"] == "grid" else ""), font=T.font(12),
                         text_color=T.SUB, anchor="w").pack(side="left")
        box = tk.Frame(cf, bg=T.CARD)
        box.pack(fill="x", anchor="w")
        if s["kind"] != "grid":
            self._cell(box, ("single", i), s["item"], self.sz(SINGLE), bg=T.CARD).pack(side="left")
            return
        vpos = {sid: n for n, sid in enumerate(s["vslots"])}
        size = self.sz(H_CELL if s["orient"] == "H" else V_CELL)
        if s["orient"] == "H" and s["k"] >= 3:
            size = self.sz((128, 72))
        if s["k"] > 3:                      # 화면이 많은 연속샷은 창 폭에 다 들어오게 칸을 줄임
            cols = 2 if s["orient"] == "H" else 3
            room = max(400 * self.k, self.insp.winfo_width() - 40 * self.k)
            w = min(size[0], int((room / s["k"] - 14) / cols) - 2 * (max(3, int(3 * self.k)) + 1))
            size = (max(24, w), max(16, int(size[1] * w / size[0])))
        for j in range(s["k"]):
            fr = tk.Frame(box, bg=T.CARD)
            fr.pack(side="left", padx=(0, 14), anchor="n")
            top = tk.Frame(fr, bg=T.CARD)
            top.pack(fill="x")
            tk.Label(top, text=f"{j + 1}번째" if s["k"] < 5 else f"{j + 1}", bg=T.CARD, fg=T.HINT,
                     font=(T.FAMILY, self.fs(10))).pack(side="left")
            if s["k"] > 1:                   # 화면이 하나면 위의 '샷 길이'로 조절
                self._stepper(top, i, ("screen", j), small=True).pack(side="right")
            g = tk.Frame(fr, bg=T.CARD)
            g.pack()
            for sid, _ in core.slot_rects(s["orient"]):
                c, r_ = core.QUAD_POS[sid] if s["orient"] == "H" else (sid, 0)
                if sid in vpos:
                    w = self._cell(g, ("video", i, vpos[sid]), s["videos"][vpos[sid]], size, bg=T.CARD)
                else:
                    w = self._cell(g, ("cell", i, sid, j), s["cells"][sid][j], size, bg=T.CARD)
                w.grid(row=r_, column=c, padx=1, pady=1)

    def _draw_bin(self):
        for w in self.bin.winfo_children():
            w.destroy()
        unused = self.cur()[1]["unused"]
        g = tk.Frame(self.bin, bg=T.CARD)
        g.pack(fill="x")
        g.pos = ("tray_end",)
        for n, it in enumerate(unused):
            self._cell(g, ("tray", n), it, self.sz(TRAY), bg=T.CARD).grid(row=n // 2, column=n % 2, padx=2, pady=2)
        if not unused:
            lb = tk.Label(g, text="안 쓴 자료가 없어요", bg=T.CARD, fg=T.HINT, font=(T.FAMILY, self.fs(11)))
            lb.grid(row=0, column=0, pady=20)
            lb.pos = ("tray_end",)

    def _layout(self):
        """타임라인 블록 위치 [(x0, x1)]"""
        out, x = [], 10
        for s in self.shots():
            w = max(54, core.shot_frames(s) / core.FPS * self.pps)
            out.append((x, x + w))
            x += w + 6
        return out

    def _draw_timeline(self):
        c = self.tl
        c.delete("all")
        self.tl_photos = []
        sh = self.shots()
        n = len(self.multi)
        self.b_merge.configure(text=f"{n}개를 연속샷으로 합치기" if n > 1 else "연속샷으로 합치기",
                               fg_color=SEL if n > 1 else T.BLUE_SOFT, hover_color="#E67C00" if n > 1 else "#D6E6FF",
                               text_color="#FFFFFF" if n > 1 else T.BLUE)
        lay = self._layout()
        total = sum(core.shot_frames(s) for s in sh) / core.FPS
        self.tl_total.configure(text=f"전체 {int(total // 60)}분 {total % 60:04.1f}초 · 샷 {len(sh)}개")
        end = lay[-1][1] + 60 if lay else 400
        # 눈금
        sec, x, acc = 0, 10, 0
        for (x0, x1), s in zip(lay, sh):
            pass
        step = 5 if self.pps >= 20 else 10
        t, xs = 0.0, 10.0
        # 블록별로 실제 시간 눈금 (블록 사이 간격 6px 무시하고 근사)
        tt = 0.0
        for (x0, x1), s in zip(lay, sh):
            d = core.shot_frames(s) / core.FPS
            k = int(tt // step) + 1
            while k * step < tt + d:
                xx = x0 + (k * step - tt) / d * (x1 - x0)
                c.create_line(xx, 14, xx, 22, fill="#C9CED4")
                c.create_text(xx, 8, text=f"{int(k * step // 60)}:{int(k * step % 60):02d}", fill=T.HINT, font=(T.FAMILY, self.fs(8)))
                k += 1
            tt += d
        y0, y1 = 26, 26 + self.tlh
        spans = self._cap_spans()
        for i, ((x0, x1), s) in enumerate(zip(lay, sh)):
            tag = f"shot{i}"
            col = COLORS["breather"] if s.get("breather") else COLORS.get(s["kind"], "#EEE")
            sel, many = i == self.cur_shot, i in self.multi
            c.create_rectangle(x0, y0, x1, y1, fill=col, outline=SEL if many else T.BLUE if sel else "#C9D3DF",
                               width=4 if many else 3 if sel else 1,
                               tags=(tag, "block"))
            tw = int(min(x1 - x0 - 8, (self.tlh - 26) * 16 / 9))
            if tw > 16:
                ph = ImageTk.PhotoImage(self.thumbs.shot(s, (tw, int(tw * 9 / 16))))
                self.tl_photos.append(ph)
                c.create_image(x0 + 4, y0 + 4, image=ph, anchor="nw", tags=(tag, "block"))
            label = f"#{i + 1} " + ("한장" if s["kind"] != "grid" else ("가로" if s["orient"] == "H" else "세로") + f"×{s['k']}")
            c.create_text(x0 + 6, y1 - 11, text=label, anchor="w", fill=T.TEXT, font=(T.FAMILY, self.fs(9), "bold"), tags=(tag, "block"))
            words = [x for x in ((s.get("text") or "").strip()[:10], self.corner(i)) if x]
            if words:                               # 글자 표시 (끌어서 다른 샷으로 옮기기)
                title = " · ".join(words)
                fnt = (T.FAMILY, self.fs(9), "bold")
                tw_ = len(title) * self.fs(9) * 1.1 + 26
                c.create_rectangle(x0 + 4, y0 + 4, x0 + 4 + tw_, y0 + 4 + 20 * self.k, fill="#FFD43B", outline="#E0A800",
                                   tags=("capbadge", f"cap{i}"))
                c.create_text(x0 + 10, y0 + 4 + 10 * self.k, text="T  " + title, anchor="w", fill="#3D2E00", font=fnt,
                              tags=("capbadge", f"cap{i}"))
            fx = s.get("fx") or {}
            if fx.get("in"):
                c.create_polygon(x0, y0, x0 + 12, y0, x0, y0 + 12, fill=T.BLUE, outline="", tags=(tag, "block"))
            if fx.get("out"):
                c.create_polygon(x1, y0, x1 - 12, y0, x1, y0 + 12, fill=T.BLUE, outline="", tags=(tag, "block"))
            names = [f"시작 {fx['in']}" if fx.get("in") else "", f"끝 {fx['out']}" if fx.get("out") else ""]
            note = " · ".join(n for n in names if n)
            if note and x1 - x0 > 90:
                c.create_text(x0 + 4, y1 + 21, text=note, anchor="w", fill=T.BLUE, font=(T.FAMILY, self.fs(8)))
        for i, (a, b) in spans.items():             # 자막이 떠 있는 시간 (노란 줄, 오른쪽 끝을 끌면 길이 조절)
            xa, xb = self._x_at(a), self._x_at(b)
            c.create_rectangle(xa, y1 + 4, xb, y1 + 11, fill="#FFD43B", outline="#E0A800")
            c.create_rectangle(xb - 5, y1 + 2, xb, y1 + 13, fill="#E0A800", outline="")
        c.configure(scrollregion=(0, 0, end, self.tlh + 60))

    def _cap_spans(self):
        """자막이 나오는 시간 {샷 번호: (시작, 끝) 프레임}."""
        sh = [dict(s) for s in self.shots()]
        out = {}
        for cl in core.timeline(sh, month=self.month(self.cur()[0]))[0] if sh else []:
            if cl["track"] in (6, 7):
                out[cl["shot"] - 1] = (cl["start"], cl["end"])
        return out

    def _x_at(self, t):
        """프레임 → 타임라인 x 좌표."""
        x = 10
        for (x0, x1), s in zip(self._layout(), self.shots()):
            n = core.shot_frames(s)
            if t <= n:
                return x0 + (x1 - x0) * t / n
            t, x = t - n, x1
        return x

    def _tl_grip(self, x, y):
        """길이 조절 손잡이: ("shot", i) 블록 오른쪽 끝 / ("text", i) 노란 줄 끝 / None."""
        y1, near = 26 + self.tlh, 7 * self.k
        if y1 < y <= y1 + 16:
            for i, (_, b) in self._cap_spans().items():
                if abs(x - self._x_at(b)) <= near:
                    return ("text", i)
        elif 26 <= y <= y1:
            for i, (x0, x1) in enumerate(self._layout()):
                if x1 - min(near, (x1 - x0) / 4) <= x <= x1 + 3:
                    return ("shot", i)
        return None

    def _tl_cursor(self, e):
        g = self._tl_grip(self.tl.canvasx(e.x), self.tl.canvasy(e.y))
        self.tl.configure(cursor="sb_h_double_arrow" if g else "hand2")

    def _zoom(self, f):
        self.pps = max(8, min(120, self.pps * f))
        self._draw_timeline()

    # ================= 타임라인 끌기 =================
    def _tl_index(self, x):
        for i, (x0, x1) in enumerate(self._layout()):
            if x0 <= x <= x1:
                return i
        return None

    def _tl_gap(self, x):
        lay = self._layout()
        for i, (x0, x1) in enumerate(lay):
            if x < (x0 + x1) / 2:
                return i
        return len(lay)

    def _tl_press(self, e):
        x, y = self.tl.canvasx(e.x), self.tl.canvasy(e.y)
        g = None if e.state & 0x0005 else self._tl_grip(x, y)
        if g:                               # 끝을 끌어서 길이 조절
            i = g[1]
            self.tl_drag = dict(grip=g, x=x, moved=False, sec=self.get_len(self.shots()[i], (g[0],)))
            return
        hit = self.tl.find_overlapping(x - 1, y - 1, x + 1, y + 1)
        for h in hit:                       # 글자 표시를 끌어 다른 샷으로
            tags = self.tl.gettags(h)
            if "capbadge" in tags:
                src = next(int(t[3:]) for t in tags if t.startswith("cap") and t[3:].isdigit())
                self.tl_drag = dict(cap=True, src=src, x=x, last=x, moved=False)
                return
        i = self._tl_index(x)
        shift, ctrl = e.state & 0x0001, e.state & (0x0004 | (0x0008 if sys.platform == "darwin" else 0))
        if i is not None and (shift or ctrl):      # 여러 샷 고르기: Shift=이어서, Ctrl(맥은 Cmd)=하나씩
            self.tl_drag = None
            if shift:
                self.multi = set(range(min(i, self.cur_shot), max(i, self.cur_shot) + 1))
            else:
                self.multi = (self.multi or {self.cur_shot}) ^ {i}
            return self._draw_timeline()
        self.tl_drag = dict(i=i, x=x, moved=False) if i is not None else None

    def _tl_motion(self, e):
        d = getattr(self, "tl_drag", None)
        if not d:
            return
        x = self.tl.canvasx(e.x)
        if abs(x - d["x"]) <= 6 and not d["moved"]:
            return
        d["moved"] = True
        if d.get("grip"):
            kind, i = d["grip"]
            d["new"] = max(core.min_frames() / core.TIMEBASE, d["sec"] + (x - d["x"]) / self.pps)
            x0 = self._layout()[i][0]
            y0, y1 = (26, 26 + self.tlh) if kind == "shot" else (28 + self.tlh, 39 + self.tlh)
            self.tl.delete("hover")
            self.tl.create_rectangle(x0, y0, max(x0 + 4, x), y1, outline=SEL, width=3, tags="hover")
            self.tl.create_rectangle(x - 26 * self.k, 0, x + 26 * self.k, 18 * self.k, fill=SEL, outline="", tags="hover")
            self.tl.create_text(x, 9 * self.k, text=f"{d['new']:.1f}초", fill="#FFFFFF",
                                font=(T.FAMILY, self.fs(10), "bold"), tags="hover")
            return
        if d.get("cap"):
            self.tl.move(f"cap{d['src']}", x - d["last"], 0)
            d["last"] = x
            self.tl.tag_raise(f"cap{d['src']}")
            self._tl_hover_block(self._tl_index(x))
            return
        self.tl.move(f"shot{d['i']}", x - d.get("last", d["x"]), 0)
        d["last"] = x
        self._tl_insert_line(self._tl_gap(x))
        self.tl.tag_raise(f"shot{d['i']}")

    def _tl_release(self, e):
        d, self.tl_drag = getattr(self, "tl_drag", None), None
        self.tl.delete("ins")
        self.tl.delete("hover")
        if not d:
            return
        x = self.tl.canvasx(e.x)
        if d.get("grip"):
            kind, i = d["grip"]
            if i != self.cur_shot:
                self.cur_shot, self.sel = i, None
                self._clear_multi()
                self.refresh()
            if d.get("new"):
                self.set_len(i, (kind,), round(d["new"], 1))
            return
        if d.get("cap"):
            j = self._tl_index(x)
            if d["moved"] and j is not None:
                return self.move_text(d["src"], j)
            if not d["moved"] and d["src"] != self.cur_shot:
                self.cur_shot, self.sel = d["src"], None
                return self.refresh()
            return self._draw_timeline()
        if not d["moved"]:
            self._clear_multi()
            if d["i"] != self.cur_shot:
                self.cur_shot, self.sel = d["i"], None
                if self.playing:          # 재생 중에 다른 샷을 누르면 그 샷 미리보기로 바로 넘어감
                    return self.start_play(d["i"])
                self.refresh()
            return
        g = self._tl_gap(x)
        j = g - 1 if g > d["i"] else g
        if j == d["i"]:
            return self._draw_timeline()
        self.move_shot(d["i"], j)

    def _tl_insert_line(self, g):
        self.tl.delete("ins")
        lay = self._layout()
        gx = lay[g][0] - 3 if g < len(lay) else (lay[-1][1] + 3 if lay else 10)
        self.tl.create_line(gx, 20, gx, 26 + self.tlh + 4, fill=SEL, width=3, tags="ins")

    def _tl_hover_block(self, i, ok=True):
        self.tl.delete("hover")
        lay = self._layout()
        if i is not None and i < len(lay):
            x0, x1 = lay[i]
            self.tl.create_rectangle(x0 - 2, 24, x1 + 2, 28 + self.tlh, outline=T.GREEN if ok else T.RED, width=4,
                                     tags="hover")

    # ================= 사진 끌어다 놓기 =================
    # 누르면 그때부터 창 전체에서 마우스를 따라감 (화면이 다시 그려져도 끌기가 끊기지 않게)
    def _target(self, x_root, y_root):
        w = self.winfo_containing(x_root, y_root)
        while w is not None:
            if getattr(w, "is_timeline", False):
                return ("timeline", w)
            if hasattr(w, "pos"):
                return (w.pos, w)
            w = w.master
        return (None, None)

    def _press(self, e):
        self.drag = dict(src=e.widget.pos, x=e.x_root, y=e.y_root, moved=False)
        self.bind_all("<B1-Motion>", self._motion)
        self.bind_all("<ButtonRelease-1>", self._release)

    def _end_drag(self):
        self.unbind_all("<B1-Motion>")
        self.unbind_all("<ButtonRelease-1>")
        if self.ghost is not None:
            self.ghost.destroy()
            self.ghost = None
        self._set_hover(None)
        if self.spring:
            self.after_cancel(self.spring[1])
            self.spring = None
        self.tl.delete("ins")
        self.tl.delete("hover")

    def _set_hover(self, w, ok=True):
        if self.hover is not None and self.hover is not w:
            try:
                self.hover.configure(highlightbackground=self.hover.base_hl)
            except tk.TclError:
                pass
        self.hover = w
        if w is not None:
            try:
                w.configure(highlightbackground=T.GREEN if ok else T.RED)
            except tk.TclError:
                pass

    def _tl_zone(self, x):
        """타임라인 x 위치: ('block', i) 샷 위 / ('gap', g) 샷 사이(새 한장샷 자리)."""
        lay = self._layout()
        for i, (x0, x1) in enumerate(lay):
            edge = min(16 * self.k, (x1 - x0) * 0.2)
            if x0 + edge <= x <= x1 - edge:
                return ("block", i)
        return ("gap", self._tl_gap(x))

    def _motion(self, e):
        dr = self.drag
        if not dr:
            return
        if not dr["moved"]:
            if abs(e.x_root - dr["x"]) + abs(e.y_root - dr["y"]) <= 8:
                return
            dr["moved"] = True
            it = self.get(dr["src"])
            if it is None:
                self.drag = None
                return self._end_drag()
            self.ghost = tk.Toplevel(self)
            self.ghost.overrideredirect(True)
            try:
                self.ghost.attributes("-alpha", 0.85)
                self.ghost.attributes("-topmost", True)
            except tk.TclError:
                pass
            self._ghost_img = self.thumbs.get(it, self.sz((120, 68)))
            tk.Label(self.ghost, image=self._ghost_img, bd=2, bg=SEL).pack()
        self.ghost.geometry(f"+{e.x_root + 14}+{e.y_root + 14}")
        tgt, w = self._target(e.x_root, e.y_root)
        it = self.get(dr["src"])
        if tgt == "timeline":
            self._set_hover(None)
            x = self.tl.canvasx(e.x_root - self.tl.winfo_rootx())
            kind, i = self._tl_zone(x)
            if kind == "gap":
                self.tl.delete("hover")
                self._tl_insert_line(i)
                self._spring(None)
            else:
                self.tl.delete("ins")
                s = self.shots()[i]
                ok = s["kind"] != "grid" and self.accepts(("single", i), it) is None
                self._tl_hover_block(i, ok or s["kind"] == "grid")
                self._spring(i)
            return
        self.tl.delete("ins")
        self.tl.delete("hover")
        self._spring(None)
        if tgt is not None and tgt not in (("tray_end",),) and tgt != dr["src"] and hasattr(w, "base_hl"):
            why = self.accepts(tgt, it)
            if why is None and tgt[0] in ("cell", "video", "single"):
                why = self.accepts(dr["src"], self.get(tgt)) if self.get(tgt) is not None or dr["src"][0] in ("video", "single") else None
            self._set_hover(w, why is None)
        else:
            self._set_hover(None)

    def _spring(self, i):
        """끌면서 타임라인의 샷 위에 잠깐 머무르면 그 샷을 위에 열어 줌 → 그 샷 칸에 바로 놓을 수 있음."""
        if self.spring and self.spring[0] == i:
            return
        if self.spring:
            self.after_cancel(self.spring[1])
            self.spring = None
        if i is None or i == self.cur_shot:
            return

        def open_it():
            self.spring = None
            if self.drag and self.drag.get("moved"):
                self.cur_shot, self.sel = i, None
                self.refresh()
                self.warn(f"#{i + 1} 샷을 열었어요. 원하는 칸에 놓으세요.", ok=True)
        self.spring = (i, self.after(550, open_it))

    def _release(self, e):
        dr, self.drag = self.drag, None
        self._end_drag()
        if not dr:
            return
        if dr["moved"]:
            tgt, w = self._target(e.x_root, e.y_root)
            if tgt == "timeline":
                x = self.tl.canvasx(e.x_root - self.tl.winfo_rootx())
                kind, i = self._tl_zone(x)
                if kind == "gap":
                    return self.insert_single(dr["src"], i)
                s = self.shots()[i]
                if s["kind"] != "grid":            # 한장샷 위에 놓으면 그 사진과 바꾸기
                    return self.swap(dr["src"], ("single", i))
                self.cur_shot, self.sel = i, None
                self.refresh()
                return self.warn(f"#{i + 1} 연속샷을 열었어요. 원하는 칸에 다시 끌어다 놓으세요.", ok=True)
            if tgt is not None and tgt != dr["src"]:
                return self.swap(dr["src"], tgt)
            return
        pos = dr["src"]
        if self.sel is None:
            if self.get(pos) is None and pos[0] != "cell":
                return
            self.sel = pos
            self.warn("바꿀 자리를 클릭하세요 (같은 곳을 다시 누르면 취소)", ok=True)
            self.refresh(inspector=True)
        elif self.sel == pos:
            self.sel = None
            self.warn("")
            self.refresh()
        else:
            a, self.sel = self.sel, None
            self.warn("")
            self.swap(a, pos)

    # ================= 미리보기 재생 =================
    def _icons(self):
        """재생 ▶ / 일시정지 ❚❚ / 정지 ■ 아이콘 (글꼴에 상관없이 똑같이 보이게 그림으로)."""
        if getattr(self, "_ic", None):
            return
        def make(kind, color):
            z = 4
            im = Image.new("RGBA", (20 * z, 20 * z), (0, 0, 0, 0))
            d = ImageDraw.Draw(im)
            if kind == "play":
                d.polygon([(6 * z, 3 * z), (6 * z, 17 * z), (17 * z, 10 * z)], fill=color)
            elif kind == "pause":
                d.rectangle([5 * z, 4 * z, 8 * z, 16 * z], fill=color)
                d.rectangle([12 * z, 4 * z, 15 * z, 16 * z], fill=color)
            else:
                d.rectangle([4 * z, 4 * z, 16 * z, 16 * z], fill=color)
            im = im.resize((20, 20), Image.LANCZOS)
            return ctk.CTkImage(light_image=im, dark_image=im, size=(20, 20))
        self._ic = dict(play=make("play", "#FFFFFF"), pause=make("pause", "#FFFFFF"), stop=make("stop", T.TEXT))

    def _update_transport(self, t=None, total=None):
        try:
            self.b_play.configure(image=self._ic["pause" if self.playing else "play"])
            self.b_stop.configure(image=self._ic["stop"])
            sh = self.shots()
            txt = f"#{self.cur_shot + 1} / {len(sh)}"
            if t is not None and total:
                txt += f"   {t / core.FPS:4.1f} / {total / core.FPS:.1f}초"
            elif self.playing:
                txt += "   준비 중…"
            self.play_lbl.configure(text=txt)
        except (tk.TclError, AttributeError):
            pass

    def _space(self, e):
        if "entry" in str(e.widget).lower():
            return
        self.toggle_play()
        return "break"

    def toggle_play(self):
        if self.playing:
            self.pause()
        else:
            self.start_play()

    def start_play(self, i=None):
        if not self.shots():
            return
        self.playing = True
        self.play_token += 1
        self._play_shot(self.cur_shot if i is None else i, self.play_token)

    def pause(self):
        """일시정지: 지금 샷에 멈춤 (다시 ▶ 누르면 이 샷 처음부터)."""
        self.playing = False
        self.play_token += 1
        self._update_transport()

    def stop(self):
        """정지: 재생을 멈추고 화면을 샷 첫 모습으로."""
        self.playing = False
        self.play_token += 1
        try:
            self.tl.delete("playhead")
            self.pv.delete("all")
            self.pv.create_image(0, 0, image=self._pv_still, anchor="nw")
        except (tk.TclError, AttributeError):
            pass
        self._update_transport()

    def _sig(self, i):
        """샷 모습이 바뀌었는지 알아보는 열쇠 (바뀌면 미리보기를 다시 만듦)."""
        s = self.shots()[i]
        f, _ = self.cur()
        if s["kind"] == "grid":
            body = (s["orient"], s["k"], tuple(str(x.path) for x in s["videos"]), tuple(s["vslots"]),
                    tuple((k, tuple(str(x.path) if x else "" for x in v)) for k, v in sorted(s["cells"].items())))
        else:
            body = (str(s["item"].path), s.get("motion"))
        clips, total = core.shot_clips(self.shots(), i, self.month(f))
        caps = tuple((c["track"], c["caption"], c["start"], c["end"], c.get("edge")) for c in clips if c["track"] in (6, 7))
        cuts = tuple((c["track"], c["start"], c["end"]) for c in clips)
        return (str(f), s["kind"], body, tuple(sorted((s.get("fx") or {}).items(), key=str)), self.pvw, total, caps, cuts)

    def _render(self, i, then=None):
        """i번째 샷 미리보기 프레임을 뒤에서 만들어 두기."""
        sh = self.shots()
        if not (0 <= i < len(sh)):
            return
        key = self._sig(i)
        if key in self.frame_cache:
            if then:
                then()
            return
        if key in self.rendering:
            if then:
                self.after(150, lambda: self._render(i, then))
            return
        self.rendering.add(key)
        clips, total = core.shot_clips(sh, i, self.month(self.cur()[0]))

        def work():
            frames, err = None, None
            try:
                core.prepare_preview(clips, scale=self.pvw / core.W * 1.4)
                pv = core.Previewer(clips, self.pvw)
                frames = []
                for t in range(total):            # 긴 샷도 메모리를 많이 쓰지 않게 압축해서 보관
                    buf = io.BytesIO()
                    Image.fromarray(pv.frame(t)).save(buf, "JPEG", quality=88)
                    frames.append(buf.getvalue())
                pv.close()
            except Exception as ex:
                err = ex

            def done():
                self.rendering.discard(key)
                if err is not None:
                    self.warn(f"미리보기를 못 만들었어요: {err}")
                    if self.playing:
                        self.stop()
                    return
                self.frame_cache[key] = frames
                while len(self.frame_cache) > 4:
                    self.frame_cache.pop(next(iter(self.frame_cache)))
                if then:
                    then()
            try:
                self.after(0, done)
            except (tk.TclError, RuntimeError):
                pass
        threading.Thread(target=work, daemon=True).start()

    def _play_shot(self, i, token):
        if token != self.play_token or not self.winfo_exists():
            return
        sh = self.shots()
        if i >= len(sh):                  # 끝까지 재생함
            self.cur_shot = len(sh) - 1
            return self.stop()
        if i != self.cur_shot:            # 다음 샷으로 넘어가면 편집 칸·타임라인 선택도 그 샷으로
            self.cur_shot, self.sel = i, None
            self.refresh()
        key = self._sig(i)
        frames = self.frame_cache.get(key)
        if frames is None:
            self._update_transport()
            try:
                self.pv.delete("all")
                self.pv.create_image(0, 0, image=self._pv_still, anchor="nw")
                self.pv.create_text(self.pvw // 2, self.pvh // 2, text="준비 중…", fill="#fff", font=(T.FAMILY, self.fs(14), "bold"))
            except tk.TclError:
                pass
            return self._render(i, lambda: self._play_shot(i, token))
        self._render(i + 1)               # 다음 샷은 미리 만들어 둠 (끊김 없이 이어지게)
        self._animate(frames, time.monotonic(), token, i)

    def _animate(self, frames, t0, token, i):
        if token != self.play_token or not self.winfo_exists():
            return
        n = int((time.monotonic() - t0) * core.FPS)      # 실제 시간에 맞춰 재생 (느린 컴퓨터에선 프레임을 건너뜀)
        if n >= len(frames):
            return self._play_shot(i + 1, token)
        self._pv_frame = ImageTk.PhotoImage(Image.open(io.BytesIO(frames[n])))
        self.pv.delete("all")
        self.pv.create_image(0, 0, image=self._pv_frame, anchor="nw")
        lay = self._layout()
        if i < len(lay):
            x0, x1 = lay[i]
            x = x0 + (x1 - x0) * n / max(1, len(frames))
            self.tl.delete("playhead")
            self.tl.create_line(x, 14, x, 26 + self.tlh + 6, fill="#E5484D", width=2, tags="playhead")
            self.tl.create_polygon(x - 6, 12, x + 6, 12, x, 20, fill="#E5484D", outline="", tags="playhead")
        self._update_transport(n, len(frames))
        self.after(max(5, int(1000 / core.FPS) - 12), lambda: self._animate(frames, t0, token, i))

    # ================= 저장·만들기 =================
    def _save_folder(self, f, d):
        shots = []
        for s in d["shots"]:
            if s["kind"] == "grid":
                if not (s["videos"] or any(x for v in s["cells"].values() for x in v)):
                    continue
                s["photos"] = [x for v in s["cells"].values() for x in v if x is not None]
            shots.append(s)
        d["shots"] = shots
        core.save_plan(f, shots, d["unused"], edited=True)
        d["dirty"] = False

    def save_all(self, quiet=False):
        self._flush()
        for f, d in self.data.items():
            self._save_folder(f, d)
        try:                                # 제목 글자는 앱 설정에도 저장
            self.master.save_cfg()
        except Exception:
            pass
        if not quiet:
            self.warn("저장했어요.", ok=True)
            self.after(2500, lambda: self.warn(""))

    def build(self):
        self.save_all(quiet=True)
        self.playing = False
        self.play_token += 1
        if self.on_build:
            self.on_build()
        self.destroy()

    def close(self):
        self._flush()
        if any(d["dirty"] for d in self.data.values()):
            ans = messagebox.askyesnocancel("구성 편집", "바꾼 내용을 저장할까요?", parent=self)
            if ans is None:
                return
            if ans:
                self.save_all(quiet=True)
        self.play_token += 1
        self.destroy()
