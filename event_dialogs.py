# -*- coding: utf-8 -*-
"""구성 편집 화면의 행사 묶기 · 나누기 · 지운 행사 창."""
import tkinter as tk
import customtkinter as ctk
from PIL import ImageTk

import church_auto_edit as core
import events
import theme as T


class _Dialog(ctk.CTkToplevel):
    W, H = 560, 640

    def __init__(self, ed, title, sub):
        super().__init__(ed, fg_color=T.BG)
        self.ed = ed
        self.title(title)
        self.transient(ed)
        k, dpi = T.current_scale(), T.dpi_scale(self)       # 화면 배율만큼 크게, 화면 밖으로 안 나가게
        w = int(min(self.W * k, self.winfo_screenwidth() * 0.94 / dpi))
        h = int(min(self.H * k, self.winfo_screenheight() * 0.86 / dpi))
        x = max(0, ed.winfo_rootx() + (ed.winfo_width() - int(w * dpi)) // 2)
        y = max(0, ed.winfo_rooty() + (ed.winfo_height() - int(h * dpi)) // 3)
        self.geometry(f"{w}x{h}+{x}+{y}")
        self.minsize(min(w, 420), min(h, 380))
        ctk.CTkLabel(self, text=title, font=T.font(20, True), text_color=T.TEXT, anchor="w").pack(
            fill="x", padx=20, pady=(16, 0))
        ctk.CTkLabel(self, text=sub, font=T.font(13), text_color=T.SUB, anchor="w", justify="left").pack(
            fill="x", padx=20, pady=(2, 8))
        self.foot = ctk.CTkFrame(self, fg_color="transparent")       # 먼저 놓아서 창이 작아도 버튼이 보이게
        self.foot.pack(side="bottom", fill="x", padx=16, pady=(6, 16))
        self.err = ctk.CTkLabel(self, text="", font=T.font(12, True), text_color=T.RED, anchor="w", height=18,
                                justify="left", wraplength=self.W - 50)
        self.err.pack(side="bottom", fill="x", padx=20)
        self.bind("<Escape>", lambda e: self.destroy())
        self.after(60, self._front)

    def _front(self):
        try:
            self.lift()
            self.focus_force()
            self.grab_set()
        except tk.TclError:
            pass

    def _buttons(self, text, command):
        self.b_ok = T.primary(self.foot, text, command, height=44, width=200)
        self.b_ok.pack(side="right")
        ctk.CTkButton(self.foot, text="취소", command=self.destroy, font=T.font(14), width=90, height=44, corner_radius=14,
                      fg_color="#E9ECEF", hover_color="#DDE1E6", text_color=T.TEXT).pack(side="right", padx=8)

    def _finish(self, ok):
        """작업이 됐으면 닫고, 안 됐으면 이유를 이 창에 보여 줌."""
        if ok:
            self.destroy()
        else:
            self.err.configure(text=self.ed.msg.cget("text"))


def _check(parent, var, text, command=None, bold=False):
    return ctk.CTkCheckBox(parent, text=text, variable=var, command=command, font=T.font(14, bold), text_color=T.TEXT,
                           checkbox_width=22, checkbox_height=22, corner_radius=6, border_width=2, fg_color=T.BLUE,
                           hover_color=T.BLUE_H, border_color="#C3CAD2")


def _entry(parent, var, **kw):
    return ctk.CTkEntry(parent, textvariable=var, font=T.font(14), fg_color="#F1F3F5", border_width=0,
                        text_color=T.TEXT, corner_radius=10, **kw)


class MergeDialog(_Dialog):
    """여러 행사를 골라 하나로."""
    def __init__(self, ed, folders, current, on_ok):
        super().__init__(ed, "행사 묶기", "하나로 묶을 행사를 고르세요. 만들어 둔 샷은 순서대로 이어지고 제목은 하나만 나와요.")
        self.folders, self.on_ok = list(folders), on_ok
        self.typed = False
        g0 = core.split_cat(current.name)[0]
        base = events.base_name(events.event_name(current.name))
        self.vars = {}
        box = ctk.CTkFrame(self, fg_color=T.CARD, corner_radius=14)
        box.pack(side="bottom", fill="x", padx=16, pady=(8, 0))
        ctk.CTkLabel(box, text="묶은 행사 이름", font=T.font(13, True), text_color=T.SUB).pack(side="left", padx=(16, 10), pady=12)
        self.v_name = tk.StringVar()
        self.e_name = _entry(box, self.v_name, height=36)
        self.e_name.pack(side="left", fill="x", expand=True, padx=(0, 16))
        self.e_name.bind("<KeyRelease>", lambda e: setattr(self, "typed", True))
        self.e_name.bind("<Return>", lambda e: self.ok())
        body = ctk.CTkScrollableFrame(self, fg_color=T.CARD, corner_radius=14)
        body.pack(fill="both", expand=True, padx=16)
        # 지금 달을 맨 위에, 나머지 달은 그 아래
        groups = {}
        for f in self.folders:
            groups.setdefault(core.split_cat(f.name)[0], []).append(f)
        for g in sorted(groups, key=lambda x: x != g0):
            if g or len(groups) > 1:
                ctk.CTkLabel(body, text=core.group_title(g) if g else "월 없음", font=T.font(13, True), text_color=T.SUB,
                             anchor="w").pack(fill="x", padx=12, pady=(10, 2))
            for f in groups[g]:
                ev = events.event_name(f.name)
                # 처음에는 고른 행사와, 같은 달에서 회차만 다른 행사를 골라 둠
                v = tk.BooleanVar(self, f == current or (g == g0 and events.base_name(ev) == base))
                self.vars[f] = v
                row = ctk.CTkFrame(body, fg_color="transparent")
                row.pack(fill="x", padx=12, pady=4)
                _check(row, v, ev, self.changed, f == current).pack(side="left")
                ctk.CTkLabel(row, text=f"{events.usable_count(f)}개", font=T.font(12), text_color=T.HINT).pack(side="right", padx=6)
        self._buttons("묶기", self.ok)
        self.changed()

    def picked(self):
        return [f for f in self.folders if self.vars[f].get()]

    def changed(self):
        p = self.picked()
        if not self.typed:
            self.v_name.set(events.suggest_name([f.name for f in p]))
        self.b_ok.configure(text=f"{len(p)}개를 하나로 묶기" if len(p) > 1 else "두 개 이상 고르세요",
                            state="normal" if len(p) > 1 else "disabled")
        months = {core.split_cat(f.name)[0] for f in p} - {None}
        self.err.configure(text_color=T.SUB, text="" if len(months) < 2 else
                           f"다른 달 행사도 함께 골랐어요. 묶은 행사는 {core.group_title(core.split_cat(p[0].name)[0] or '')}에 들어가요."
                           if core.split_cat(p[0].name)[0] else "")

    def ok(self):
        p = self.picked()
        if len(p) > 1:
            self.err.configure(text_color=T.RED)
            self._finish(self.on_ok(p, self.v_name.get()))


class SplitDialog(_Dialog):
    """행사 하나를 받은 폴더별 또는 날짜별로. 체크를 뺀 것은 원래 행사에 남음."""
    W, H = 620, 660
    HOW = {"folder": "받은 폴더별", "date": "촬영 날짜별"}

    def __init__(self, ed, folder, opts, on_ok):
        self.ev = events.event_name(folder.name)
        super().__init__(ed, "행사 나누기", f"'{self.ev}'에서 따로 나눌 것을 고르세요. 이름은 제목 자막으로 나오고, 고쳐 써도 돼요.")
        self.folder, self.opts, self.on_ok = folder, opts, on_ok
        self.items = core.item_index(folder)
        self.photos = []
        self.how = next(h for h in ("folder", "date") if h in opts)
        if len(opts) > 1:
            seg = ctk.CTkSegmentedButton(self, values=[self.HOW[h] for h in ("folder", "date")], font=T.font(13, True),
                                         height=34, corner_radius=10, fg_color="#E9ECEF", selected_color="#BFD8FF",
                                         selected_hover_color="#BFD8FF", unselected_color="#E9ECEF",
                                         unselected_hover_color="#DDE1E6", text_color=T.TEXT, command=self._switch)
            seg.set(self.HOW[self.how])
            seg.pack(anchor="w", padx=16, pady=(0, 8))
            self.seg = seg
        else:
            ctk.CTkLabel(self, text=f"나누는 기준: {self.HOW[self.how]}", font=T.font(13, True), text_color=T.BLUE,
                         anchor="w").pack(fill="x", padx=20, pady=(0, 6))
        self.body = ctk.CTkScrollableFrame(self, fg_color=T.CARD, corner_radius=14)
        self.body.pack(fill="both", expand=True, padx=16)
        self._buttons("나누기", self.ok)
        self._draw()

    def _switch(self, label):
        self.how = next(h for h, t in self.HOW.items() if t == label)
        self._draw()

    def _draw(self):
        for w in self.body.winfo_children():
            w.destroy()
        self.rows, self.photos = [], []
        size = self.ed.sz((84, 56))
        for name, rels in self.opts[self.how]:
            use = [r for r in sorted(rels) if r in self.items]
            v, n = tk.BooleanVar(self, True), tk.StringVar(self, name)
            row = ctk.CTkFrame(self.body, fg_color="transparent")
            row.pack(fill="x", padx=8, pady=5)
            _check(row, v, "", self.changed).pack(side="left")
            row.winfo_children()[0].configure(width=30)
            pick = next((r for r in use if not self.items[r].is_video), use[0])
            ph = ImageTk.PhotoImage(self.ed.thumbs.pil(self.items[pick], size))
            self.photos.append(ph)
            tk.Label(row, image=ph, bd=0, bg=T.CARD).pack(side="left", padx=(0, 10))
            ctk.CTkLabel(row, text=f"{len(use)}개", font=T.font(12), text_color=T.HINT, width=46, anchor="e").pack(side="right", padx=6)
            _entry(row, n, height=36).pack(side="left", fill="x", expand=True)
            self.rows.append((v, n, rels))
        self.changed()

    def changed(self):
        k, n = sum(1 for v, *_ in self.rows if v.get()), len(self.rows)
        total = k if k == n else k + 1              # 체크를 뺀 것들은 원래 행사 하나로 남음
        self.b_ok.configure(text=f"{total}개로 나누기" if total > 1 and k else "나눌 것을 고르세요",
                            state="normal" if total > 1 and k else "disabled")
        self.err.configure(text_color=T.SUB, text=f"체크를 뺀 것은 '{self.ev}'에 함께 남아요." if 0 < k < n else "")

    def ok(self):
        self.err.configure(text_color=T.RED)
        self._finish(self.on_ok(self.folder, [(n.get(), rels) for v, n, rels in self.rows if v.get()]))


class TrashDialog(_Dialog):
    """지운 행사 목록 + 되살리기."""
    H = 480

    def __init__(self, ed, root, on_restore):
        super().__init__(ed, "지운 행사", "영상에서 뺀 행사예요. 사진은 그대로 있어서 언제든 되살릴 수 있어요.")
        body = ctk.CTkScrollableFrame(self, fg_color=T.CARD, corner_radius=14)
        body.pack(fill="both", expand=True, padx=16)
        for kept, name in events.deleted(root):
            g, ev = core.split_cat(name)
            row = ctk.CTkFrame(body, fg_color="transparent")
            row.pack(fill="x", padx=12, pady=5)
            ctk.CTkLabel(row, text=(f"{core.group_title(g)} · " if g else "") + ev, font=T.font(14), text_color=T.TEXT,
                         anchor="w").pack(side="left", fill="x", expand=True)
            T.ghost(row, "되살리기", lambda k=kept, n=name: self._finish(on_restore(k, n)), width=80).pack(side="right")
            ctk.CTkLabel(row, text=f"{events.usable_count(kept)}개", font=T.font(12), text_color=T.HINT).pack(side="right", padx=8)
        ctk.CTkButton(self.foot, text="닫기", command=self.destroy, font=T.font(14), width=90, height=44, corner_radius=14,
                      fg_color="#E9ECEF", hover_color="#DDE1E6", text_color=T.TEXT).pack(side="right")
