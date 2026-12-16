# -*- coding: utf-8 -*-
"""전환 효과 고르기 창 — 프리미어 '비디오 전환' 폴더처럼 분류별로 보여 주고,
마우스를 올리면 작은 화면에서 그 효과가 바로 움직여 보임."""
import tkinter as tk
import customtkinter as ctk
import numpy as np
from PIL import Image, ImageDraw, ImageTk

import church_auto_edit as core
import theme as T

PW, PH = 320, 180
FRAMES = 26


def _sample():
    """미리보기용 기본 그림 (사진이 없을 때)."""
    img = Image.new("RGB", (PW, PH))
    d = ImageDraw.Draw(img)
    for y in range(PH):
        t = y / PH
        d.line([(0, y), (PW, y)], fill=(int(70 + 120 * t), int(130 + 60 * (1 - t)), int(220 - 80 * t)))
    d.ellipse([PW * 0.58, PH * 0.18, PW * 0.82, PH * 0.6], fill=(255, 214, 102))
    d.polygon([(0, PH), (PW * 0.35, PH * 0.45), (PW * 0.7, PH)], fill=(46, 125, 80))
    d.polygon([(PW * 0.4, PH), (PW * 0.75, PH * 0.55), (PW, PH * 0.8), (PW, PH)], fill=(30, 90, 60))
    return img


class FxPicker(ctk.CTkToplevel):
    def __init__(self, master, current, on_pick, extras=(), sample=None):
        super().__init__(master, fg_color=T.BG)
        self.title("전환 효과 고르기")
        self.geometry("760x560")
        self.minsize(640, 460)
        self.on_pick = on_pick
        self.transient(master.winfo_toplevel())
        img = (sample or _sample()).convert("RGB")
        img = img.resize((PW, PH))
        self.src = np.asarray(img, np.float32)
        self.job = None
        self.cats = ([("기본", list(extras))] if extras else []) + \
            [(c, [n for n, *_ in items]) for c, items in core.FX_CATEGORIES]
        cur_cat = next((c for c, names in self.cats if current in names), self.cats[0][0])

        ctk.CTkLabel(self, text="전환 효과", font=T.font(20, True), text_color=T.TEXT, anchor="w").pack(
            fill="x", padx=20, pady=(16, 0))
        ctk.CTkLabel(self, text="프리미어 '비디오 전환' 폴더 순서예요 · 마우스를 올리면 움직여 보이고, 누르면 골라져요",
                     font=T.font(12), text_color=T.SUB, anchor="w").pack(fill="x", padx=20, pady=(0, 8))
        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=16, pady=(0, 16))
        left = ctk.CTkScrollableFrame(body, width=170, fg_color=T.CARD, corner_radius=14)
        left.pack(side="left", fill="y")
        self.mid = ctk.CTkScrollableFrame(body, fg_color=T.CARD, corner_radius=14)
        self.mid.pack(side="left", fill="both", expand=True, padx=10)
        right = ctk.CTkFrame(body, fg_color=T.CARD, corner_radius=14, width=PW + 24)
        right.pack(side="right", fill="y")
        right.pack_propagate(False)
        self.pv = tk.Label(right, bg="#111", bd=0)
        self.pv.pack(padx=12, pady=(12, 6))
        self.pv_name = ctk.CTkLabel(right, text="", font=T.font(14, True), text_color=T.TEXT, wraplength=PW)
        self.pv_name.pack(padx=12)
        self.pv_sub = ctk.CTkLabel(right, text="", font=T.font(11), text_color=T.SUB, wraplength=PW, justify="left")
        self.pv_sub.pack(padx=12, pady=(2, 0))
        ctk.CTkLabel(right, text="※ 완성 영상(MP4)은 이 모양대로 만들어져요.\n프리미어 XML에는 프리미어 효과 이름으로 들어가요.",
                     font=T.font(11), text_color=T.HINT, justify="left").pack(side="bottom", padx=12, pady=12)

        self.cat_btns = {}
        for c, names in self.cats:
            b = ctk.CTkButton(left, text=f"{c}  ({len(names)})", anchor="w", font=T.font(13), height=34,
                              corner_radius=10, fg_color="transparent", hover_color=T.BLUE_SOFT, text_color=T.TEXT,
                              command=lambda c=c: self.show(c))
            b.pack(fill="x", padx=4, pady=1)
            self.cat_btns[c] = b
        self.current = current
        self.show(cur_cat)
        self.preview(current)
        self.after(50, self._front)
        self.bind("<Escape>", lambda e: self.close())
        self.protocol("WM_DELETE_WINDOW", self.close)

    def _front(self):
        try:
            self.lift()
            self.focus_force()
            self.grab_set()
        except tk.TclError:
            pass

    def show(self, cat):
        for c, b in self.cat_btns.items():
            b.configure(fg_color=T.BLUE_SOFT if c == cat else "transparent",
                        text_color=T.BLUE if c == cat else T.TEXT)
        for w in self.mid.winfo_children():
            w.destroy()
        names = dict(self.cats)[cat]
        for n in names:
            sel = n == self.current
            b = ctk.CTkButton(self.mid, text=("✓  " if sel else "    ") + n, anchor="w", font=T.font(13, sel), height=32,
                              corner_radius=8, fg_color=T.BLUE_SOFT if sel else "transparent",
                              hover_color="#F1F3F5", text_color=T.BLUE if sel else T.TEXT,
                              command=lambda n=n: self.pick(n))
            b.pack(fill="x", padx=4, pady=1)
            b.bind("<Enter>", lambda e, n=n: self.preview(n), add="+")

    def preview(self, name):
        code = core.TRANSITIONS.get(name)
        info = next(((pn, pc) for _, items in core.FX_CATEGORIES for n, c, pn, pc in items if n == name), None)
        self.pv_name.configure(text=name)
        self.pv_sub.configure(text=(f"프리미어: {info[0]}" if info and info[0] else
                                    "전체 설정을 따라요" if code is None and "기본" in name else
                                    "여러 효과를 골고루 섞어요" if code is None else ""))
        if self.job:
            self.after_cancel(self.job)
            self.job = None
        if code is None:
            self._ph = ImageTk.PhotoImage(Image.fromarray(self.src.astype(np.uint8)))
            self.pv.configure(image=self._ph)
            return
        frames = []
        for i in range(FRAMES):
            p = i / (FRAMES - 1)
            reg = np.zeros_like(self.src)
            try:
                core.apply_fx(reg, self.src, code, p, True)
            except Exception:
                reg[:] = self.src * p
            frames.append(Image.fromarray(np.clip(reg, 0, 255).astype(np.uint8)))
        frames += [frames[-1]] * 12
        self._frames = [ImageTk.PhotoImage(f) for f in frames]
        self._play(0)

    def _play(self, i):
        if not self.winfo_exists():
            return
        self.pv.configure(image=self._frames[i % len(self._frames)])
        self.job = self.after(40, lambda: self._play(i + 1))

    def pick(self, name):
        self.close()
        self.on_pick(name)

    def close(self):
        if self.job:
            self.after_cancel(self.job)
            self.job = None
        try:
            self.grab_release()
        except tk.TclError:
            pass
        self.destroy()


def fx_button(parent, var, command=None, extras=(), width=190, sample=None):
    """지금 고른 효과 이름이 보이는 버튼. 누르면 고르기 창이 열림."""
    def open_():
        def picked(n):
            var.set(n)
            if command:
                command(n)
        FxPicker(parent, var.get(), picked, extras=extras, sample=sample() if callable(sample) else sample)
    b = ctk.CTkButton(parent, textvariable=var, command=open_, width=width, height=34, font=T.font(13),
                      fg_color="#F1F3F5", hover_color="#E4E7EB", text_color=T.TEXT, corner_radius=10, anchor="w")
    return b
