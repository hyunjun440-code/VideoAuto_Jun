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
OPEN_W, OPEN_H = 900, 620       # 처음 여는 크기 (배율 1 기준, 실제로는 화면 배율만큼 커짐)
MIN_W, MIN_H = 550, 440
WIDE = 740                      # 안쪽 폭이 이보다 좁으면 미리보기를 위로 올림
_last_size = [None]             # 직접 바꾼 창 크기 (배율 1 기준). 프로그램을 끌 때까지 기억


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
        self.on_pick = on_pick
        self.transient(master.winfo_toplevel())
        self._place(master.winfo_toplevel())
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
        body = self.body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=16, pady=(0, 16))
        self.left = left = ctk.CTkScrollableFrame(body, width=180, fg_color=T.CARD, corner_radius=14)
        self.mid = ctk.CTkScrollableFrame(body, width=200, fg_color=T.CARD, corner_radius=14)
        # 미리보기 카드: 넓으면 오른쪽 세로 칸, 좁으면 위쪽 가로 칸 (_layout)
        self.right = right = ctk.CTkFrame(body, fg_color=T.CARD, corner_radius=14)
        right.grid_propagate(False)
        self.pv = tk.Label(right, bg="#111", bd=0)
        self.info = ctk.CTkFrame(right, fg_color="transparent")
        self.pv_name = ctk.CTkLabel(self.info, text="", font=T.font(14, True), text_color=T.TEXT, justify="left",
                                    anchor="w")
        self.pv_name.pack(fill="x")
        self.pv_sub = ctk.CTkLabel(self.info, text="", font=T.font(11), text_color=T.SUB, justify="left", anchor="w")
        self.pv_sub.pack(fill="x", pady=(2, 0))
        self.pv_note = ctk.CTkLabel(self.info, font=T.font(11), text_color=T.HINT, justify="left", anchor="w",
                                    text="※ 완성 영상(MP4)은 이 모양대로 만들어져요. 프리미어 XML에는 프리미어 효과 이름으로 들어가요.")
        self.pv_note.pack(side="bottom", fill="x")
        self.frames, self._photos, self.pv_size = [], {}, (PW, PH)
        self._layout_key = None
        self.wide = None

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
        # 안쪽 칸들의 크기 변화도 창으로 전달되므로 창에 한 번만 걸어 둠 (크기가 그대로면 _layout이 바로 끝남)
        self.bind("<Configure>", lambda e: self._layout(), add="+")
        self.after(20, self._layout)
        self.after(50, self._front)
        self.bind("<Escape>", lambda e: self.close())
        self.protocol("WM_DELETE_WINDOW", self.close)

    # ---------------- 창 크기 ----------------
    def _place(self, top):
        """화면 배율만큼 키운 크기로, 화면을 넘지 않게, 부른 창 가운데에 열기."""
        self.k = T.current_scale()
        dpi = T.dpi_scale(self)
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        max_w, max_h = sw * 0.94 / dpi, sh * 0.86 / dpi
        w, h = _last_size[0] or (OPEN_W, OPEN_H)
        w, h = int(min(w * self.k, max_w)), int(min(h * self.k, max_h))
        x = top.winfo_rootx() + (top.winfo_width() - int(w * dpi)) // 2
        y = max(top.winfo_rooty(), top.winfo_rooty() + (top.winfo_height() - int(h * dpi)) // 2)
        if 0 <= top.winfo_rootx() + top.winfo_width() // 2 < sw:       # 주 모니터면 화면 밖으로 안 나가게
            x = max(0, min(x, sw - int(w * dpi)))
            y = max(0, min(y, int(sh * 0.94) - int(h * dpi)))
        self.geometry(f"{w}x{h}+{x}+{y}")
        self.minsize(min(w, int(MIN_W * self.k)), min(h, int(MIN_H * self.k)))
        self.opened = (w, h)

    def _layout(self):
        """창 크기에 맞춰 세 칸의 자리와 미리보기 그림 크기를 다시 잡음."""
        f = self.k * T.dpi_scale(self)
        bw, bh = self.body.winfo_width(), self.body.winfo_height()
        if bw < 50 or bh < 50 or (bw, bh) == self._layout_key:
            return
        self._layout_key = (bw, bh)
        w, h = bw / f, bh / f
        wide = w >= WIDE
        if wide:                        # 분류 | 효과 | 미리보기
            pw = max(200, min(640, w * 0.36, w - 540, (h - 170) * PW / PH))   # 효과 이름이 다 보일 폭은 남김
            card_w, card_h = pw + 24, 0
            text_w = pw
        else:                           # 미리보기를 위에, 그 아래 분류 | 효과
            pw = max(120, min(360, w * 0.45, h * 0.36 * PW / PH))
            card_w, card_h = 0, max(pw * PH / PW, 100) + 24
            text_w = w - pw - 36
        b, c = self.body, self.right
        for i in range(3):
            b.grid_columnconfigure(i, weight=0)
            b.grid_rowconfigure(i, weight=0)
            c.grid_columnconfigure(i, weight=0)
            c.grid_rowconfigure(i, weight=0)
        b.grid_columnconfigure(1, weight=1)
        row = 0 if wide else 1
        b.grid_rowconfigure(row, weight=1)
        self.left.grid(row=row, column=0, sticky="ns")
        self.mid.grid(row=row, column=1, sticky="nsew", padx=(10, 0))
        if wide:
            c.configure(width=card_w)
            c.grid(row=0, column=2, columnspan=1, sticky="ns", padx=(10, 0), pady=0)
            c.grid_rowconfigure(1, weight=1)
            c.grid_columnconfigure(0, weight=1)
            self.pv.grid(row=0, column=0, padx=int(12 * f), pady=(int(12 * f), int(8 * f)))
            self.info.grid(row=1, column=0, sticky="nsew", padx=12, pady=(0, 12))
        else:
            c.configure(height=card_h)
            c.grid(row=0, column=0, columnspan=2, sticky="ew", padx=0, pady=(0, 10))
            c.grid_rowconfigure(0, weight=1)
            c.grid_columnconfigure(1, weight=1)
            self.pv.grid(row=0, column=0, padx=(int(12 * f), 0), pady=int(12 * f))
            self.info.grid(row=0, column=1, sticky="nsew", padx=12, pady=12)
        for lb in (self.pv_name, self.pv_sub, self.pv_note):
            lb.configure(wraplength=int(text_w))
        size = (int(pw * f), int(pw * f * PH / PW))
        if size != self.pv_size or not self._photos:
            self.pv_size = size
            self._photos = {}
            self._show_frame()
        if wide != self.wide:           # 처음 열 때·배치가 바뀔 때 고른 항목이 보이게
            self.wide = wide
            self.after(60, self._see_current)

    def _see_current(self):
        self._see(self.left, self.cat_btns[self.cat])
        self._see(self.mid, self.cur_btn or self.mid)

    @staticmethod
    def _see(frame, widget):
        """목록에서 고른 항목이 보이도록 스크롤."""
        try:
            frame.update_idletasks()
            cv = frame._parent_canvas
            total, view = frame.winfo_height(), cv.winfo_height()
            y, h = widget.winfo_y(), widget.winfo_height()
            if y + h > view and total > view:
                cv.yview_moveto((y + h / 2 - view / 2) / total)
            else:
                cv.yview_moveto(0)
        except (tk.TclError, AttributeError):
            pass

    def _front(self):
        try:
            self.lift()
            self.focus_force()
            self.grab_set()
        except tk.TclError:
            pass

    def show(self, cat):
        self.cat = cat
        for c, b in self.cat_btns.items():
            b.configure(fg_color=T.BLUE_SOFT if c == cat else "transparent",
                        text_color=T.BLUE if c == cat else T.TEXT)
        for w in self.mid.winfo_children():
            w.destroy()
        names = dict(self.cats)[cat]
        self.cur_btn = None
        for n in names:
            sel = n == self.current
            b = ctk.CTkButton(self.mid, text=("✓  " if sel else "    ") + n, anchor="w", font=T.font(13, sel), height=32,
                              corner_radius=8, fg_color=T.BLUE_SOFT if sel else "transparent",
                              hover_color="#F1F3F5", text_color=T.BLUE if sel else T.TEXT,
                              command=lambda n=n: self.pick(n))
            b.pack(fill="x", padx=4, pady=1)
            b.bind("<Enter>", lambda e, n=n: self.preview(n), add="+")
            if sel:
                self.cur_btn = b
        self._see(self.mid, self.cur_btn or self.mid)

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
        self._photos, self._i = {}, 0
        if code is None:
            self.frames = [Image.fromarray(self.src.astype(np.uint8))]
            self._show_frame()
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
        self.frames = frames
        self._play(0)

    def _show_frame(self):
        """지금 장면을 미리보기 크기에 맞춰 보여 줌 (한 번 만든 크기는 다시 씀)."""
        if not self.frames:
            return
        i = min(self._i, len(self.frames) - 1)
        if i not in self._photos:
            im = self.frames[i]
            if im.size != self.pv_size:
                im = im.resize(self.pv_size, Image.BILINEAR)
            self._photos[i] = ImageTk.PhotoImage(im)
        self.pv.configure(image=self._photos[i])

    def _play(self, i):
        if not self.winfo_exists():
            return
        self._i = i % (len(self.frames) + 12)       # 끝 장면에서 잠깐 멈춤
        self._show_frame()
        self.job = self.after(40, lambda: self._play(self._i + 1))

    def pick(self, name):
        self.close()
        self.on_pick(name)

    def close(self):
        d = T.dpi_scale(self)
        w, h = self.winfo_width() / d, self.winfo_height() / d
        if self.state() == "normal" and (abs(w - self.opened[0]) > 8 or abs(h - self.opened[1]) > 8):
            _last_size[0] = (w / self.k, h / self.k)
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
