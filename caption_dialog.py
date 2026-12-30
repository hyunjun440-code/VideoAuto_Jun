# -*- coding: utf-8 -*-
"""자막 모양 꾸미기 창: 글꼴·크기·자간·위치·색·그림자를 바꾸며 바로 미리보기."""
import tkinter as tk
from tkinter import colorchooser
import customtkinter as ctk
from PIL import Image, ImageTk, ImageOps, ImageDraw

import church_auto_edit as core
import theme as T

POSITIONS = ["상단 왼쪽", "상단 중앙", "상단 오른쪽", "하단 왼쪽", "하단 중앙", "하단 오른쪽"]
DEFAULT_STYLE = dict(font="", size=58, spacing=0, dx=0, dy=0, color="#ffffff", shadow=False, sec=3.0)
PW, PH = 640, 360           # 미리보기 크기 (1080p의 1/3배)
SCALE = PW / core.W


class CaptionDialog(ctk.CTkToplevel):
    def __init__(self, master, style, pos, letterbox, sample_text="1일차", sample_image=None, on_ok=None):
        super().__init__(master, fg_color=T.BG)
        self.title("자막 꾸미기")
        self.resizable(False, False)
        self.transient(master)
        self.on_ok = on_ok
        self.letterbox = letterbox
        self.st = dict(DEFAULT_STYLE, **(style or {}))
        self.fonts = [("기본 (맑은 고딕 굵게)", "")] + core.list_fonts()
        self.bg = self._background(sample_image)
        self._drag = None

        ctk.CTkLabel(self, text="자막 꾸미기", font=T.font(20, True), text_color=T.TEXT, anchor="w").pack(
            fill="x", padx=24, pady=(18, 2))
        ctk.CTkLabel(self, text="미리보기의 글자를 마우스로 끌어서 위치를 옮길 수 있어요", font=T.font(13),
                     text_color=T.SUB, anchor="w").pack(fill="x", padx=24, pady=(0, 10))
        pv = T.card(self)
        pv.pack(padx=20)
        self.cv = tk.Canvas(pv, width=PW, height=PH, highlightthickness=0, cursor="fleur", bg="#000")
        self.cv.pack(padx=10, pady=10)
        self.cv.bind("<ButtonPress-1>", self._press)
        self.cv.bind("<B1-Motion>", self._move)

        box = T.card(self)
        box.pack(fill="x", padx=20, pady=10)
        r = T.row(box, "미리보기 글자", "실제 글자는 폴더 이름 또는 구성 편집 화면에서 정한 글자")
        self.v_text = tk.StringVar(value=sample_text)
        ctk.CTkEntry(r.right, textvariable=self.v_text, width=200, height=34, font=T.font(13), corner_radius=10,
                     border_color=T.LINE, fg_color="#F7F8FA").pack()
        r = T.row(box, "글꼴")
        names = [n for n, _ in self.fonts]
        cur = next((n for n, f in self.fonts if f == self.st["font"]), names[0])
        self.v_font = tk.StringVar(value=cur)
        T.option(r.right, self.v_font, names, width=240, command=lambda v: self._redraw()).pack()
        self.v_size = tk.IntVar(value=self.st["size"])
        self.v_sp = tk.IntVar(value=self.st["spacing"])
        self.v_dx = tk.IntVar(value=self.st["dx"])
        self.v_dy = tk.IntVar(value=self.st["dy"])
        self.val_lbls = []
        for lab, var, lo, hi in (("글자 크기", self.v_size, 20, 200), ("자간 (글자 사이)", self.v_sp, -20, 80),
                                 ("가로 위치", self.v_dx, -900, 900), ("세로 위치", self.v_dy, -500, 500)):
            r = T.row(box, lab)
            vl = ctk.CTkLabel(r.right, text=str(var.get()), font=T.font(13, True), text_color=T.BLUE, width=44)
            vl.pack(side="right", padx=(8, 0))
            ctk.CTkSlider(r.right, from_=lo, to=hi, variable=var, width=280, progress_color=T.BLUE,
                          button_color=T.BLUE, button_hover_color=T.BLUE_H, fg_color="#E3E7EB",
                          command=lambda v, var=var: (var.set(int(round(float(v)))), self._redraw())).pack(side="right")
            self.val_lbls.append((var, vl))
        r = T.row(box, "기준 위치", "바꾸면 가로·세로 위치는 0으로 돌아가요")
        self.v_pos = tk.StringVar(value=pos if pos in POSITIONS else "하단 왼쪽")
        T.option(r.right, self.v_pos, POSITIONS, width=140,
                 command=lambda v: (self.v_dx.set(0), self.v_dy.set(0), self._redraw())).pack()
        r = T.row(box, "색 · 그림자")
        self.v_color = tk.StringVar(value=self.st["color"])
        self.v_shadow = tk.BooleanVar(value=self.st["shadow"])
        ctk.CTkLabel(r.right, text="그림자", font=T.font(13), text_color=T.TEXT).pack(side="right", padx=(6, 0))
        T.switch(r.right, self.v_shadow, command=self._redraw).pack(side="right", padx=(14, 0))
        T.ghost(r.right, "색 고르기", self._pick_color, width=84).pack(side="right", padx=(8, 0))
        self.sw = ctk.CTkFrame(r.right, width=30, height=30, corner_radius=8, fg_color=self.v_color.get(),
                               border_width=1, border_color="#CCD1D6")
        self.sw.pack(side="right")
        r = T.row(box, "자막 길이", "모든 카테고리에 똑같이 · 하나만 바꾸려면 구성 편집에서")
        self.v_sec = tk.DoubleVar(value=float(self.st["sec"]))
        self.sec_lbl = ctk.CTkLabel(r.right, text=f"{self.v_sec.get():.1f}초", font=T.font(13, True), text_color=T.BLUE, width=44)
        self.sec_lbl.pack(side="right", padx=(8, 0))
        ctk.CTkSlider(r.right, from_=1, to=10, number_of_steps=90, variable=self.v_sec, width=280, progress_color=T.BLUE,
                      button_color=T.BLUE, button_hover_color=T.BLUE_H, fg_color="#E3E7EB",
                      command=lambda v: self.sec_lbl.configure(text=f"{float(v):.1f}초")).pack(side="right")
        for w in box.winfo_children():          # 줄이 많아서 간격을 좁힘 (작은 화면에서도 [확인]이 보이게)
            if hasattr(w, "right"):
                w.pack_configure(pady=4)
        ctk.CTkFrame(box, height=6, fg_color="transparent").pack()

        bf = ctk.CTkFrame(self, fg_color="transparent")
        bf.pack(fill="x", padx=20, pady=(0, 18))
        T.ghost(bf, "처음 값으로", self._reset, width=100, height=44).pack(side="left")
        T.primary(bf, "확인", self._ok, width=140, height=44).pack(side="right")
        T.secondary(bf, "취소", self.destroy, width=100, height=44).pack(side="right", padx=8)
        self.v_text.trace_add("write", lambda *a: self._redraw())
        self._redraw()
        self.after(150, self._grab)

    def _grab(self):
        try:
            self.grab_set()
            self.focus_force()
        except tk.TclError:
            pass

    def _background(self, path):
        img = None
        if path:
            try:
                img = ImageOps.fit(core.open_rgb(path), (PW, PH), Image.LANCZOS)
            except Exception:
                img = None
        if img is None:              # 사진이 없으면 회색 그라데이션
            img = Image.linear_gradient("L").resize((PW, PH)).convert("RGB")
        if self.letterbox:
            bh = int(round((core.H - core.W / 2.35) / 2 * SCALE))
            d = ImageDraw.Draw(img)
            d.rectangle([0, 0, PW, bh - 1], fill=(0, 0, 0))
            d.rectangle([0, PH - bh, PW, PH], fill=(0, 0, 0))
        return img

    def style(self):
        f = next((p for n, p in self.fonts if n == self.v_font.get()), "")

        def num(v, d):
            try:
                return int(v.get())
            except (tk.TclError, ValueError):
                return d
        return dict(font=f, size=num(self.v_size, 58), spacing=num(self.v_sp, 0), dx=num(self.v_dx, 0),
                    dy=num(self.v_dy, 0), color=self.v_color.get(), shadow=self.v_shadow.get(), sec=round(self.v_sec.get(), 1))

    def _redraw(self):
        names = ("CAPTION_FONT", "CAPTION_SIZE", "CAPTION_SPACING", "CAPTION_DX", "CAPTION_DY", "CAPTION_COLOR",
                 "CAPTION_SHADOW", "CAPTION_SEC", "CAPTION_POS", "LETTERBOX", "CAPTION_TEXTS")
        saved = {n: getattr(core, n) for n in names}
        core.apply_settings(caption_style=dict(self.style(), texts=core.CAPTION_TEXTS), caption_pos=self.v_pos.get(),
                            letterbox=2.35 if self.letterbox else 0)
        img = self.bg.copy()
        text = self.v_text.get() or " "
        core.draw_caption(img, text, scale=SCALE)
        x, y, tw, th, *_ = core.caption_box(text, scale=SCALE)
        for n, v in saved.items():
            setattr(core, n, v)
        self.photo = ImageTk.PhotoImage(img)
        self.cv.delete("all")
        self.cv.create_image(0, 0, image=self.photo, anchor="nw")
        self.cv.create_rectangle(x - 5, y - 5, x + tw + 5, y + th + 5, outline="#5B9BFF", dash=(4, 3))
        for var, vl in self.val_lbls:
            try:
                vl.configure(text=str(var.get()))
            except tk.TclError:
                pass

    def _press(self, e):
        self._drag = (e.x, e.y, self.v_dx.get(), self.v_dy.get())

    def _move(self, e):
        if not self._drag:
            return
        x0, y0, dx, dy = self._drag
        self.v_dx.set(max(-900, min(900, int(dx + (e.x - x0) / SCALE))))
        self.v_dy.set(max(-500, min(500, int(dy + (e.y - y0) / SCALE))))
        self._redraw()

    def _pick_color(self):
        c = colorchooser.askcolor(color=self.v_color.get(), parent=self, title="자막 색")
        if c and c[1]:
            self.v_color.set(c[1])
            self.sw.configure(fg_color=c[1])
            self._redraw()

    def _reset(self):
        self.v_font.set(self.fonts[0][0])
        for var, key in ((self.v_size, "size"), (self.v_sp, "spacing"), (self.v_dx, "dx"), (self.v_dy, "dy")):
            var.set(DEFAULT_STYLE[key])
        self.v_color.set("#ffffff")
        self.sw.configure(fg_color="#ffffff")
        self.v_shadow.set(False)
        self.v_sec.set(DEFAULT_STYLE["sec"])
        self.sec_lbl.configure(text=f"{DEFAULT_STYLE['sec']:.1f}초")
        self._redraw()

    def _ok(self):
        if self.on_ok:
            self.on_ok(self.style(), self.v_pos.get())
        self.destroy()
