# -*- coding: utf-8 -*-
"""구성 편집 화면: 자동으로 짠 샷 구성을 보고, 사진·영상을 끌어다 놓아 자리와 순서를 바꿈.

- 사진을 끌어서 다른 사진 위에 놓으면 두 자리가 서로 바뀜 (클릭 → 클릭으로도 가능)
- 오른쪽 '안 쓴 자료'에서 끌어다 넣거나, 칸의 사진을 '안 쓴 자료'로 끌어내기
- 샷 순서는 ▲ ▼, 샷 빼기는 ✕
- 바꾼 구성은 각 일차 폴더의 _구성.json에 저장되고, [이 구성으로 영상 만들기]가 그대로 사용
"""
import copy, subprocess, threading
import tkinter as tk
from tkinter import messagebox
import customtkinter as ctk
from pathlib import Path
from PIL import Image, ImageOps, ImageDraw, ImageTk

import church_auto_edit as core
import theme as T

SEL = "#FF8A00"          # 선택 테두리 색
HOVER = T.BLUE
BG = T.CARD
H_CELL = (104, 58)       # 가로 연속샷 칸 썸네일
V_CELL = (40, 70)        # 세로 연속샷 칸 썸네일
SINGLE = (150, 84)       # 한장샷 썸네일
TRAY = (84, 64)          # 안 쓴 자료 썸네일


def is_h_photo(it):
    return not it.is_video and it.cat != "V"


def is_v_photo(it):
    return not it.is_video and it.cat == "V"


def is_h_video(it):
    return it.is_video and it.a["w"] >= it.a["h"]


class Thumbs:
    """썸네일 만들기 (원본은 작게 한 번만 읽어 기억)."""
    def __init__(self):
        self.base = {}

    def _load(self, it):
        key = str(it.path)
        if key in self.base:
            return self.base[key]
        img = None
        try:
            if it.is_video:
                r = subprocess.run([core.ffmpeg_exe(), "-v", "error", "-ss", "1", "-i", str(it.path), "-frames:v", "1",
                                    "-vf", "scale=320:-2", "-f", "image2pipe", "-vcodec", "png", "-"],
                                   capture_output=True, timeout=20, **core.NO_WINDOW)
                import io
                img = Image.open(io.BytesIO(r.stdout)).convert("RGB")
            else:
                with Image.open(it.path) as im:
                    im.draft("RGB", (480, 480))
                    img = ImageOps.exif_transpose(im).convert("RGB")
                    img.thumbnail((480, 480))
        except Exception:
            img = Image.new("RGB", (320, 180), (90, 90, 90))
        self.base[key] = img
        return img

    def get(self, it, size, badge=True):
        if it is None:
            img = Image.new("RGB", size, (215, 215, 220))
            d = ImageDraw.Draw(img)
            d.text((size[0] // 2 - 6, size[1] // 2 - 8), "＋", fill=(140, 140, 150), font=core.font(14))
            return ImageTk.PhotoImage(img)
        src = self._load(it)
        img = core.smart_crop(src, size[0], size[1], it.a.get("faces"))
        if badge and it.is_video:
            d = ImageDraw.Draw(img)
            d.rectangle([0, size[1] - 16, 40, size[1]], fill=(200, 30, 30))
            d.text((4, size[1] - 16), "영상", fill=(255, 255, 255), font=core.font(12, bold=True))
        return ImageTk.PhotoImage(img)


class EditorWindow(ctk.CTkToplevel):
    def __init__(self, master, root, folders, on_build=None):
        super().__init__(master, fg_color=T.BG)
        self.title("구성 편집")
        self.geometry("1240x820")
        self.minsize(900, 560)
        self.root_dir = Path(root)
        self.folders = [Path(f) for f in folders]
        self.on_build = on_build
        self.thumbs = Thumbs()
        self.data = {}           # 폴더 → dict(shots, unused, dirty)
        self.history = []
        self.sel = None          # 선택된 자리
        self.sel_shot = None     # 선택된 샷 번호(한장샷 추가 위치)
        self.drag = None
        self.widgets = []        # (자리, Label)
        self.photos = []         # PhotoImage 참조 유지

        top = ctk.CTkFrame(self, fg_color="transparent")
        top.pack(fill="x", padx=22, pady=(16, 0))
        ctk.CTkLabel(top, text="구성 편집", font=T.font(22, True), text_color=T.TEXT).pack(side="left")
        self.v_folder = tk.StringVar(value=self.folders[0].name if self.folders else "")
        T.option(top, self.v_folder, [f.name for f in self.folders], width=150,
                 command=lambda v: self.show()).pack(side="left", padx=14)
        self.v_cap = tk.StringVar()
        ctk.CTkLabel(top, text="(비우면 폴더 이름)", font=T.font(12), text_color=T.HINT).pack(side="right")
        ctk.CTkEntry(top, textvariable=self.v_cap, width=230, height=34, font=T.font(13), corner_radius=10,
                     border_color=T.LINE, fg_color=T.CARD, placeholder_text="자막 글자").pack(side="right", padx=8)
        ctk.CTkLabel(top, text="이 일차 자막", font=T.font(13), text_color=T.SUB).pack(side="right")
        self.v_cap.trace_add("write", lambda *a: self._cap_changed())

        help_ = ("사진을 끌어서 다른 사진 위에 놓으면 자리가 바뀌어요 · 클릭 → 클릭으로도 돼요 · "
                 "오른쪽 '안 쓴 자료'와 주고받기 · 샷 순서 ▲ ▼ · 빼기 ✕")
        ctk.CTkLabel(self, text=help_, font=T.font(13), text_color=T.SUB, anchor="w").pack(fill="x", padx=24, pady=(6, 0))
        self.msg = ctk.CTkLabel(self, text="", font=T.font(13, True), text_color=T.RED, anchor="w", height=22)
        self.msg.pack(fill="x", padx=24)

        mid = tk.PanedWindow(self, orient="horizontal", bg=T.BG, sashwidth=8, bd=0)
        mid.pack(fill="both", expand=True, padx=16, pady=4)
        left = ctk.CTkFrame(mid, fg_color=T.CARD, corner_radius=T.RADIUS)
        right = ctk.CTkFrame(mid, fg_color=T.CARD, corner_radius=T.RADIUS)
        mid.add(left, stretch="always", minsize=600)
        mid.add(right, stretch="never", minsize=230, width=250)
        ctk.CTkLabel(right, text="안 쓴 자료", font=T.font(15, True), text_color=T.TEXT, anchor="w").pack(
            fill="x", padx=14, pady=(12, 0))
        ctk.CTkLabel(right, text="여기로 끌어내면 영상에서 빠져요", font=T.font(12), text_color=T.SUB, anchor="w").pack(
            fill="x", padx=14, pady=(0, 6))
        self.cv = tk.Canvas(left, bg=BG, highlightthickness=0)
        sb = ctk.CTkScrollbar(left, command=self.cv.yview)
        self.cv.configure(yscrollcommand=sb.set)
        self.cv.pack(side="left", fill="both", expand=True, padx=(10, 0), pady=10)
        sb.pack(side="right", fill="y", pady=10)
        self.inner = tk.Frame(self.cv, bg=BG)
        win = self.cv.create_window(0, 0, window=self.inner, anchor="nw")
        self.cv.bind("<Configure>", lambda e: self.cv.itemconfigure(win, width=e.width))
        self.inner.bind("<Configure>", lambda e: self.cv.configure(scrollregion=self.cv.bbox("all")))
        self.tray_cv = tk.Canvas(right, bg=T.CARD, highlightthickness=0, width=200)
        sb2 = ctk.CTkScrollbar(right, command=self.tray_cv.yview)
        self.tray_cv.configure(yscrollcommand=sb2.set)
        self.tray_cv.pack(side="left", fill="both", expand=True, padx=(10, 0), pady=(0, 10))
        sb2.pack(side="right", fill="y", pady=(0, 10))
        self.tray = tk.Frame(self.tray_cv, bg=T.CARD)
        self.tray_cv.create_window(0, 0, window=self.tray, anchor="nw")
        self.tray.bind("<Configure>", lambda e: self.tray_cv.configure(scrollregion=self.tray_cv.bbox("all")))
        for w in (self.cv, self.tray_cv):
            w.bind("<Enter>", lambda e, w=w: self._wheel_target(w))
        self.bind_all("<MouseWheel>", self._wheel)
        self.bind_all("<Button-4>", lambda e: self._wheel(e, -1))
        self.bind_all("<Button-5>", lambda e: self._wheel(e, 1))
        self._wheel_w = self.cv
        self.bind("<Destroy>", self._on_destroy)
        self.bind("<Control-z>", lambda e: self.undo())

        bot = ctk.CTkFrame(self, fg_color=T.CARD, corner_radius=0)
        bot.pack(fill="x", side="bottom")
        bi = ctk.CTkFrame(bot, fg_color="transparent")
        bi.pack(fill="x", padx=20, pady=12)
        T.ghost(bi, "↶ 되돌리기", self.undo, width=100, height=40).pack(side="left")
        T.ghost(bi, "고른 자료를 한장샷으로 추가", self.add_single, width=200, height=40).pack(side="left", padx=8)
        T.ghost(bi, "자동 구성으로 다시", self.reset_auto, width=140, height=40).pack(side="left")
        self.b_build = T.primary(bi, "이 구성으로 영상 만들기", self.build, width=230, height=48)
        self.b_build.pack(side="right")
        T.secondary(bi, "저장", self.save_all, width=90, height=48).pack(side="right", padx=8)
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.show()

    # ---------------- 데이터 ----------------
    def cur(self):
        f = next((f for f in self.folders if f.name == self.v_folder.get()), None)
        if f is None:
            return None, None
        if f not in self.data:
            loaded = core.load_plan(f)
            if loaded is None:
                shots, unused = core.cmd_plan(f)
            else:
                shots, unused, _ = loaded
            for s in shots:
                if s["kind"] == "grid":
                    s["cells"] = core.grid_cells(s)
            self.data[f] = dict(shots=shots, unused=list(unused), dirty=False)
        return f, self.data[f]

    def snapshot(self):
        f, d = self.cur()
        self.history.append((f, [dict(s, cells={k: list(v) for k, v in s["cells"].items()}, videos=list(s["videos"]),
                                      vslots=list(s["vslots"])) if s["kind"] == "grid" else dict(s) for s in d["shots"]],
                             list(d["unused"])))
        self.history = self.history[-50:]
        d["dirty"] = True

    def undo(self):
        if not self.history:
            return
        f, shots, unused = self.history.pop()
        self.data[f].update(shots=shots, unused=unused, dirty=True)
        self.v_folder.set(f.name)
        self.sel = None
        self.show()

    # 자리(pos): ("cell", 샷, 칸, j) | ("video", 샷, i) | ("single", 샷) | ("tray", i) | ("tray_end",)
    def get(self, pos):
        _, d = self.cur()
        if pos[0] == "cell":
            return d["shots"][pos[1]]["cells"][pos[2]][pos[3]]
        if pos[0] == "video":
            return d["shots"][pos[1]]["videos"][pos[2]]
        if pos[0] == "single":
            return d["shots"][pos[1]]["item"]
        if pos[0] == "tray":
            return d["unused"][pos[1]] if pos[1] < len(d["unused"]) else None
        return None

    def accepts(self, pos, it):
        """이 자리에 이 자료가 들어갈 수 있는지. 안 되면 이유(문자열)."""
        if it is None:
            return "빈 칸이 될 수 없는 자리예요." if pos[0] in ("video", "single") else None
        _, d = self.cur()
        if pos[0] in ("tray", "tray_end"):
            return None
        s = d["shots"][pos[1]]
        if pos[0] == "cell":
            if it.is_video:
                return "영상은 연속샷의 영상 칸(빨간 표시)이나 한장샷에만 들어가요."
            if s["orient"] == "H" and not is_h_photo(it):
                return "세로 사진은 가로 연속샷에 넣을 수 없어요 (세로 연속샷 칸에 넣어 주세요)."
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
            need = core.video_need(s["k"], s["n"])
            if it.frames < need:
                return f"영상이 너무 짧아요 (이 연속샷엔 {need / core.FPS:.1f}초 이상 필요)."
            return None
        if pos[0] == "single":
            if not it.is_video and not is_h_photo(it):
                return "세로 사진은 한장샷에 넣을 수 없어요."
            return None
        return None

    def put(self, pos, it):
        _, d = self.cur()
        if pos[0] == "cell":
            d["shots"][pos[1]]["cells"][pos[2]][pos[3]] = it
        elif pos[0] == "video":
            d["shots"][pos[1]]["videos"][pos[2]] = it
        elif pos[0] == "single":
            s = d["shots"][pos[1]]
            s["item"] = it
            if it.is_video:
                s["kind"] = "single_video"
            elif s["kind"] != "single":
                s["kind"], s["motion"] = "single", s.get("motion") or "zoom_in"
        elif pos[0] == "tray":
            if it is None:
                d["unused"].pop(pos[1])
            else:
                d["unused"][pos[1]] = it
        elif pos[0] == "tray_end" and it is not None:
            d["unused"].append(it)

    def swap(self, a, b):
        if a == b:
            return
        ia, ib = self.get(a), self.get(b)
        if ia is None and ib is None:
            return
        if b[0] == "tray_end":            # 안 쓴 자료로 끌어내기
            why = self.accepts(a, None)
            if why:
                return self.warn(why)
            self.snapshot()
            self.put(a, None)
            self.put(b, ia)
            return self.after_change()
        for pos, it in ((a, ib), (b, ia)):
            why = self.accepts(pos, it)
            if why:
                return self.warn(why)
        self.snapshot()
        if a[0] == "tray" and b[0] == "tray":
            self.put(a, ib); self.put(b, ia)
        elif ib is None and a[0] == "tray":      # 안 쓴 자료 → 빈 칸
            self.put(b, ia); self.put(a, None)
        elif ia is None and b[0] == "tray":
            self.put(a, ib); self.put(b, None)
        else:
            self.put(a, ib); self.put(b, ia)
        self.after_change()

    def after_change(self):
        self.sel = None
        self.warn("")
        self.show()

    def warn(self, text):
        self.msg.configure(text=text, text_color=T.RED)
        if text:
            self.bell()

    def move_shot(self, i, delta):
        _, d = self.cur()
        j = i + delta
        if not (0 <= j < len(d["shots"])):
            return
        self.snapshot()
        d["shots"][i], d["shots"][j] = d["shots"][j], d["shots"][i]
        self.sel_shot = j
        self.after_change()

    def remove_shot(self, i):
        _, d = self.cur()
        self.snapshot()
        s = d["shots"].pop(i)
        if s["kind"] == "grid":
            items = list(s["videos"]) + [x for v in s["cells"].values() for x in v if x is not None]
        else:
            items = [s["item"]]
        d["unused"] = sorted(d["unused"] + items, key=lambda it: it.time)
        self.sel_shot = None
        self.after_change()

    def add_single(self):
        _, d = self.cur()
        if not self.sel:
            return self.warn("먼저 한장샷으로 쓸 사진이나 영상을 클릭해서 고르세요 (안 쓴 자료에서 고르면 편해요).")
        it = self.get(self.sel)
        if it is None:
            return
        if not it.is_video and not is_h_photo(it):
            return self.warn("세로 사진은 한장샷으로 쓸 수 없어요.")
        if self.sel[0] in ("video", "single"):
            return self.warn("이 자료는 지금 자리에서 뺄 수 없어요. 안 쓴 자료에 있는 것을 골라 주세요.")
        self.snapshot()
        src = self.sel
        self.put(src, None)
        at = self.sel_shot + 1 if self.sel_shot is not None else (src[1] + 1 if src[0] == "cell" else len(d["shots"]))
        d["shots"].insert(at, dict(kind="single_video" if it.is_video else "single", item=it, time=it.time,
                                   motion="zoom_in"))
        self.sel_shot = at
        self.after_change()

    def reset_auto(self):
        f, d = self.cur()
        if not messagebox.askyesno("구성 편집", f"{f.name}의 바꾼 내용을 버리고 자동 구성으로 다시 할까요?", parent=self):
            return
        self.snapshot()
        shots, unused = core.plan(f)
        for s in shots:
            if s["kind"] == "grid":
                s["cells"] = core.grid_cells(s)
        d.update(shots=shots, unused=list(unused))
        self.after_change()

    def _cap_changed(self):
        f, _ = self.cur()
        if f is None:
            return
        t = self.v_cap.get().strip()
        if t:
            core.CAPTION_TEXTS[f.name] = t
        else:
            core.CAPTION_TEXTS.pop(f.name, None)

    # ---------------- 화면 그리기 ----------------
    def show(self):
        f, d = self.cur()
        for w in self.inner.winfo_children() + self.tray.winfo_children():
            w.destroy()
        self.widgets, self.photos = [], []
        if f is None:
            return
        self.v_cap.set(core.CAPTION_TEXTS.get(f.name, ""))
        for i, s in enumerate(d["shots"]):
            self._shot_row(i, s)
        self._tray(d["unused"])
        self._highlight()

    def _cell(self, parent, pos, it, size):
        ph = self.thumbs.get(it, size)
        self.photos.append(ph)
        lb = tk.Label(parent, image=ph, bd=0, highlightthickness=3, highlightbackground="#F7F8FA", cursor="hand2")
        lb.pos = pos
        lb.bind("<ButtonPress-1>", self._press)
        lb.bind("<B1-Motion>", self._motion)
        lb.bind("<ButtonRelease-1>", self._release)
        self.widgets.append((pos, lb))
        return lb

    def _shot_row(self, i, s):
        row = tk.Frame(self.inner, bg="#F7F8FA", bd=0, padx=10, pady=10,
                       highlightthickness=2, highlightbackground="#F7F8FA")
        row.pack(fill="x", padx=6, pady=5)
        row.shot = i
        row.bind("<Button-1>", lambda e, i=i: self._pick_shot(i))
        head = tk.Frame(row, bg="#F7F8FA")
        head.pack(side="left", anchor="n", padx=(0, 10))
        if s["kind"] == "grid":
            title = f"#{i + 1}  {'가로 4칸' if s['orient'] == 'H' else '세로 3칸'} 연속 ×{s['k']}"
        else:
            title = f"#{i + 1}  한장샷" + (" (영상)" if s["kind"] == "single_video" else "")
        lt = tk.Label(head, text=title, bg="#F7F8FA", fg=T.TEXT, font=(T.FAMILY, 11, "bold"), width=17, anchor="w")
        lt.pack(anchor="w")
        lt.bind("<Button-1>", lambda e, i=i: self._pick_shot(i))
        bf = tk.Frame(head, bg="#F7F8FA")
        bf.pack(anchor="w", pady=4)
        for txt, cmd, col in (("▲", lambda: self.move_shot(i, -1), T.TEXT), ("▼", lambda: self.move_shot(i, 1), T.TEXT),
                              ("✕", lambda: self.remove_shot(i), T.RED)):
            ctk.CTkButton(bf, text=txt, command=cmd, width=34, height=30, corner_radius=8, font=T.font(13),
                          fg_color="#FFFFFF", hover_color="#E9ECEF", text_color=col, border_width=1,
                          border_color="#E3E7EB").pack(side="left", padx=(0, 4))
        body = tk.Frame(row, bg="#F7F8FA")
        body.pack(side="left", anchor="w")
        if s["kind"] != "grid":
            self._cell(body, ("single", i), s["item"], SINGLE).pack(side="left")
            return
        vpos = {sid: n for n, sid in enumerate(s["vslots"])}
        size = H_CELL if s["orient"] == "H" else V_CELL
        for j in range(s["k"]):
            fr = tk.Frame(body, bg="#F7F8FA")
            fr.pack(side="left", padx=(0, 12))
            tk.Label(fr, text=f"{j + 1}번째 화면", bg="#F7F8FA", fg=T.HINT, font=(T.FAMILY, 9)).pack(anchor="w")
            grid = tk.Frame(fr, bg="#F7F8FA")
            grid.pack()
            for sid, _ in core.slot_rects(s["orient"]):
                if s["orient"] == "H":
                    c, r = core.QUAD_POS[sid]
                else:
                    c, r = sid, 0
                if sid in vpos:
                    n = vpos[sid]
                    w = self._cell(grid, ("video", i, n), s["videos"][n], size)   # 같은 영상이 화면마다 계속 나옴
                else:
                    w = self._cell(grid, ("cell", i, sid, j), s["cells"][sid][j], size)
                w.grid(row=r, column=c, padx=1, pady=1)

    def _tray(self, unused):
        cols = 2
        for n, it in enumerate(unused):
            w = self._cell(self.tray, ("tray", n), it, TRAY)
            w.configure(highlightbackground=T.CARD)
            w.grid(row=n // cols, column=n % cols, padx=2, pady=2)
        drop = tk.Label(self.tray, text="여기에 놓으면\n안 쓴 자료로", bg=T.BLUE_SOFT, fg=T.BLUE, width=22, height=3,
                        font=(T.FAMILY, 10))
        drop.grid(row=len(unused) // cols + 1, column=0, columnspan=cols, pady=6)
        drop.pos = ("tray_end",)
        self.widgets.append((("tray_end",), drop))
        self.tray_cv.pos = ("tray_end",)

    def _highlight(self):
        for pos, w in self.widgets:
            base = T.CARD if pos[0] in ("tray", "tray_end") else "#F7F8FA"
            on = self.sel is not None and pos[:3] == self.sel[:3] and (pos[0] != "cell" or pos == self.sel)
            try:
                w.configure(highlightbackground=SEL if on else base)
            except tk.TclError:
                pass
        for row in self.inner.winfo_children():
            if hasattr(row, "shot"):
                row.configure(highlightbackground=HOVER if row.shot == self.sel_shot else "#F7F8FA")

    def _pick_shot(self, i):
        self.sel_shot = i
        self._highlight()

    # ---------------- 끌어다 놓기 ----------------
    def _target(self, e):
        w = self.winfo_containing(e.x_root, e.y_root)
        while w is not None and not hasattr(w, "pos"):
            w = w.master
        return getattr(w, "pos", None)

    def _press(self, e):
        self.drag = dict(src=e.widget.pos, x=e.x_root, y=e.y_root, moved=False)

    def _motion(self, e):
        if self.drag and abs(e.x_root - self.drag["x"]) + abs(e.y_root - self.drag["y"]) > 8:
            self.drag["moved"] = True
            self.configure(cursor="exchange")

    def _release(self, e):
        self.configure(cursor="")
        dr, self.drag = self.drag, None
        if not dr:
            return
        if dr["moved"]:
            dst = self._target(e)
            if dst is not None and dst != dr["src"]:
                self.swap(dr["src"], dst)
            return
        pos = dr["src"]                        # 클릭: 고르기 → 다른 곳 클릭하면 바꾸기
        if pos[0] in ("cell", "video", "single"):
            self.sel_shot = pos[1]
        if self.sel is None:
            if self.get(pos) is None and pos[0] != "cell":
                return
            self.sel = pos
            self.warn("")
            self._highlight()
        elif self.sel == pos:
            self.sel = None
            self._highlight()
        else:
            a, self.sel = self.sel, None
            self.swap(a, pos)

    def _wheel_target(self, w):
        self._wheel_w = w

    def _wheel(self, e, direction=None):
        try:
            if direction is None:
                direction = -1 if e.delta > 0 else 1
            self._wheel_w.yview_scroll(direction * 2, "units")
        except tk.TclError:
            pass

    def _on_destroy(self, e):
        if e.widget is self:
            try:
                self.unbind_all("<MouseWheel>")
                self.unbind_all("<Button-4>")
                self.unbind_all("<Button-5>")
            except tk.TclError:
                pass

    # ---------------- 저장·만들기 ----------------
    def save_all(self, quiet=False):
        for f, d in self.data.items():
            shots = []
            for s in d["shots"]:
                if s["kind"] == "grid":
                    has = s["videos"] or any(x for v in s["cells"].values() for x in v)
                    if not has:
                        continue
                    s["photos"] = [x for v in s["cells"].values() for x in v if x is not None]
                shots.append(s)
            d["shots"] = shots
            core.save_plan(f, shots, d["unused"], edited=True)
            d["dirty"] = False
        if not quiet:
            self.warn("")
            self.msg.configure(text="저장했어요.", text_color=T.GREEN)
            self.after(2500, lambda: self.msg.configure(text=""))

    def build(self):
        self.save_all(quiet=True)
        if self.on_build:
            self.on_build()
        self.destroy()

    def close(self):
        if any(d["dirty"] for d in self.data.values()):
            ans = messagebox.askyesnocancel("구성 편집", "바꾼 내용을 저장할까요?", parent=self)
            if ans is None:
                return
            if ans:
                self.save_all(quiet=True)
        self.destroy()
