# -*- coding: utf-8 -*-
"""VideoAuto — 창 화면(GUI). 실행 파일의 시작점."""
import json, os, queue, shutil, subprocess, sys, threading, traceback
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox
import customtkinter as ctk

import church_auto_edit as core
import theme as T
import updater
from version import VERSION
from caption_dialog import CaptionDialog, DEFAULT_STYLE
from editor import EditorWindow
from fx_picker import fx_button

APP_NAME = "VideoAuto"
SETTINGS = Path.home() / ".videoauto_jun.json"
ERROR_FILE = Path.home() / "VideoAuto_오류.txt"
SINGLE_MIN = "최소"
OLD_SETTINGS = Path.home() / ".church_auto_edit.json"       # 예전 버전 설정 이어받기
LABEL_FORMATS = {
    "1일차, 2일차 …": "{n}일차",
    "1일차_11월20일 …": "{n}일차_{m}월{d}일",
    "2026-11-20 …": "{date}",
}
BY_OPTS = {"촬영 날짜별": "date", "폴더 이름 그대로": "folder", "월 › 행사별": "folder2"}
LOOSE_OPTS = {"모든 영상에 환기용으로": "breather", "날짜가 같은 폴더로": "date"}
AI_LEVELS = {"엄격 (확실한 것만)": 0.80, "보통": 0.65, "적극 (많이 걸러냄)": 0.50}
EXIT_OPTS = {"영상 마지막 퇴장": "last", "영상 먼저 퇴장": "first"}
CAPTION_POS = ["상단 왼쪽", "상단 중앙", "상단 오른쪽", "하단 왼쪽", "하단 중앙", "하단 오른쪽"]
DEFAULTS = dict(src="", out="", by="date", label="1일차, 2일차 …", mode="review", preview=True, final=False, pair=True,
                video_exit="영상 마지막 퇴장", letterbox=True, caption=True, caption_pos="하단 왼쪽", ai=True,
                ai_level="보통", fps="29.97", fade=13, still=3.0, shots=3, single_every=0, video_quadrant=1, v=3,
                caption_style=dict(DEFAULT_STYLE), caption_texts={}, trans_in="디졸브 (기본)",
                trans_change="디졸브 (기본)", open_editor=True, loose="모든 영상에 환기용으로")
FX_NAMES = list(core.TRANSITIONS) + [core.RANDOM_FX]


def open_path(p):
    p = str(p)
    if sys.platform == "win32":
        os.startfile(p)
    elif sys.platform == "darwin":
        subprocess.Popen(["open", p])
    else:
        subprocess.Popen(["xdg-open", p])


def short_path(p, n=46):
    p = str(p)
    return p if len(p) <= n else "…" + p[-(n - 1):]


class App(ctk.CTk):
    def __init__(self):
        T.setup()
        super().__init__(fg_color=T.BG)
        self.title(f"{APP_NAME}  v{VERSION}")
        self.geometry("720x900")
        self.minsize(640, 640)
        self.q = queue.Queue()
        self.worker = None
        self.cfg = dict(DEFAULTS)
        for f in (OLD_SETTINGS, SETTINGS):
            try:
                self.cfg.update(json.loads(f.read_text(encoding="utf-8")))
            except Exception:
                pass
        if self.cfg.get("v", 1) < 3:                         # 예전 설정이면 한장샷 새 기본값(최소)으로
            self.cfg["single_every"], self.cfg["v"] = 0, 3
        for k, opts in (("video_exit", EXIT_OPTS), ("trans_in", FX_NAMES), ("trans_change", FX_NAMES),
                        ("ai_level", AI_LEVELS), ("label", LABEL_FORMATS), ("caption_pos", CAPTION_POS),
                        ("loose", LOOSE_OPTS)):
            if self.cfg.get(k) not in opts:
                self.cfg[k] = DEFAULTS[k]
        self.cfg["caption_style"] = dict(DEFAULT_STYLE, **(self.cfg.get("caption_style") or {}))
        core.CAPTION_TEXTS = dict(self.cfg.get("caption_texts") or {})
        core.LOG_SINK = lambda m: self.q.put(("log", m))
        self.update_info = None
        self._vars()
        self._build()
        self.after(100, self._poll)
        self.after(1500, lambda: self.check_update(quiet=True))
        self.editor_open = False
        self._scale_job = None
        self.bind("<Configure>", self._on_resize)

    def _on_resize(self, e):
        if e.widget is not self or self.editor_open:
            return
        if self._scale_job:
            self.after_cancel(self._scale_job)
        self._scale_job = self.after(250, self.rescale)

    def rescale(self):
        """창을 키우면(전체화면 등) 화면 요소도 같은 비율로 커지게."""
        self._scale_job = None
        k = T.fit_scale(self, 720, 860, hi=1.8)
        if k:
            try:
                z = min(1.6, max(0.7, float(self.cfg.get("ui_zoom", 1.0))))
            except Exception:
                z = 1.0
            k = round(k * z * 20) / 20
        T.apply_scale(k)

    def report_callback_exception(self, exc, val, tb):
        """화면(버튼·편집 창 등)에서 난 오류를 그냥 묻히지 않게: 작업 기록 + 오류 파일 + 알림."""
        err = "".join(traceback.format_exception(exc, val, tb))
        self._save_error(err)
        try:
            self._log(err)
            messagebox.showerror(APP_NAME, f"오류가 났어요:\n{val}\n\n오류 내용을 내 폴더의 '{ERROR_FILE.name}'에 저장했어요.\n"
                                           "이 파일을 보내 주시면 고칠 수 있어요.")
        except Exception:
            pass

    # ---------------- 값 ----------------
    def _vars(self):
        c = self.cfg
        self.v_src = tk.StringVar(value=c["src"])
        self.v_out = tk.StringVar(value=c["out"])
        by = next((k for k, v in BY_OPTS.items() if v == c["by"]), "촬영 날짜별")
        self.v_by = tk.StringVar(value=by)
        self.v_label = tk.StringVar(value=c["label"])
        self.v_loose = tk.StringVar(value=c["loose"])
        self.v_review = tk.BooleanVar(value=c["mode"] == "review")
        self.v_preview = tk.BooleanVar(value=c["preview"])
        self.v_final = tk.BooleanVar(value=c["final"])
        self.v_editor = tk.BooleanVar(value=c["open_editor"])
        self.v_ai = tk.BooleanVar(value=c["ai"])
        self.v_ai_level = tk.StringVar(value=c["ai_level"])
        self.v_fps = tk.StringVar(value=c["fps"])
        self.v_fade = tk.StringVar(value=str(c["fade"]))
        self.v_still = tk.StringVar(value=str(c["still"]))
        self.v_shots = tk.StringVar(value=str(c["shots"]))
        self.v_single = tk.StringVar(value=SINGLE_MIN if not int(c["single_every"] or 0) else str(c["single_every"]))
        self.v_vq = tk.StringVar(value=str(c["video_quadrant"]))
        self.v_pair = tk.BooleanVar(value=c["pair"])
        self.v_exit = tk.StringVar(value=c["video_exit"])
        self.v_lb = tk.BooleanVar(value=c["letterbox"])
        self.v_cap = tk.BooleanVar(value=c["caption"])
        self.v_cpos = tk.StringVar(value=c["caption_pos"])
        self.v_tin = tk.StringVar(value=c["trans_in"])
        self.v_tch = tk.StringVar(value=c["trans_change"])

    # ---------------- 화면 구성 ----------------
    def _build(self):
        hd = ctk.CTkFrame(self, fg_color=T.BG)
        hd.pack(fill="x", padx=24, pady=(18, 4))
        self.header = hd
        ctk.CTkLabel(hd, text=APP_NAME, font=T.font(22, True), text_color=T.TEXT).pack(side="left")
        ctk.CTkLabel(hd, text=f"v{VERSION}", font=T.font(12, True), text_color=T.BLUE, fg_color=T.BLUE_SOFT,
                     corner_radius=8, width=56, height=24).pack(side="left", padx=10)
        T.ghost(hd, "업데이트 확인", lambda: self.check_update(quiet=False), width=104).pack(side="right")

        self.banner = T.card(self)
        self.banner.configure(fg_color=T.BLUE_SOFT)
        self.banner_lbl = ctk.CTkLabel(self.banner, text="", font=T.font(14, True), text_color=T.BLUE, anchor="w")
        self.banner_lbl.pack(side="left", padx=18, pady=12)
        ctk.CTkButton(self.banner, text="지금 업데이트", command=self.do_update, font=T.font(13, True), height=34,
                      width=110, corner_radius=10, fg_color=T.BLUE, hover_color=T.BLUE_H).pack(side="right", padx=14)

        self.bottom = ctk.CTkFrame(self, fg_color=T.CARD, corner_radius=0)
        self.bottom.pack(side="bottom", fill="x")
        self._bottom()

        self.body = ctk.CTkScrollableFrame(self, fg_color=T.BG, scrollbar_button_color="#D5D9DE",
                                           scrollbar_button_hover_color="#BFC5CC")
        self.body.pack(fill="both", expand=True, padx=8)
        b = self.body
        ctk.CTkLabel(b, text="사진과 영상을 넣으면\n영상 구성까지 만들어 드려요", font=T.font(26, True), text_color=T.TEXT,
                     justify="left", anchor="w").pack(fill="x", padx=16, pady=(14, 4))
        ctk.CTkLabel(b, text="정리 → 선별 → 구성 편집 → 프리미어 XML · 완성 영상", font=T.font(14), text_color=T.SUB,
                     anchor="w").pack(fill="x", padx=16, pady=(0, 14))

        c1 = self._card("어떤 자료로 만들까요?")
        r = T.row(c1, "받은 자료 폴더", short_path(self.v_src.get()) or "아직 고르지 않았어요")
        self.src_sub = r.sub
        T.ghost(r.right, "고르기", self._pick_src, width=72).pack()
        r = T.row(c1, "결과 저장 폴더", short_path(self.v_out.get()) or "받은 자료 옆에 자동으로 만들어요")
        self.out_sub = r.sub
        T.ghost(r.right, "고르기", self._pick_out, width=72).pack(side="left")
        ctk.CTkButton(r.right, text="비우기", command=self.clear_out_ask, width=64, height=32, font=T.font(13),
                      fg_color="#FDECEC", hover_color="#F9D6D6", text_color=T.RED, corner_radius=10).pack(
            side="left", padx=(6, 0))
        r = T.row(c1, "나누는 기준", "월 › 행사별: 월 폴더 안의 행사 폴더마다")
        ctk.CTkSegmentedButton(r.right, values=list(BY_OPTS), variable=self.v_by, font=T.font(13, True), height=36,
                               selected_color="#FFFFFF", selected_hover_color="#FFFFFF", unselected_color="#EEF0F3",
                               unselected_hover_color="#E4E7EB", text_color=T.TEXT, fg_color="#EEF0F3",
                               corner_radius=10, command=lambda v: self._by_changed()).pack()
        r = T.row(c1, "일차 폴더 이름 형식")
        self.cb_label = T.option(r.right, self.v_label, list(LABEL_FORMATS), width=170)
        self.cb_label.pack()
        r = T.row(c1, "하위 폴더에 안 넣은 파일", "폴더 방식일 때 · 환기용: 카테고리 상관없이 영상 중간중간 한 번씩")
        self.cb_loose = T.option(r.right, self.v_loose, list(LOOSE_OPTS), width=190)
        self.cb_loose.pack()
        self._pad(c1)

        c2 = self._card("영상 스타일")
        r = T.row(c2, "전환 효과 · 나타나고 사라질 때", "칸과 한장샷이 화면에 들어오고 나갈 때")
        fx_button(r.right, self.v_tin, extras=[core.RANDOM_FX], width=210).pack()
        r = T.row(c2, "전환 효과 · 사진이 바뀔 때", "연속샷 칸 안에서 다음 사진으로 넘어갈 때")
        fx_button(r.right, self.v_tch, extras=[core.RANDOM_FX], width=210).pack()
        r = T.row(c2, "세션 자막", "첫 샷에 '1일차'·행사 이름 제목 (월 › 행사별이면 반대쪽 위에 월도)")
        T.switch(r.right, self.v_cap).pack(side="right")
        r = T.row(c2, "자막 위치 · 모양", "글꼴, 크기, 자간, 색을 바꾸고 끌어서 옮겨요")
        T.ghost(r.right, "꾸미기", self.open_caption, width=72).pack(side="right", padx=(8, 0))
        T.option(r.right, self.v_cpos, CAPTION_POS, width=120).pack(side="right")
        r = T.row(c2, "한장샷 위아래 검은 여백", "영화 비율 2.35:1")
        T.switch(r.right, self.v_lb).pack(side="right")
        ctk.CTkLabel(c2, text="프리미어 XML에는 프리미어 기본 전환(교차 디졸브, 밀기, 와이프 …)으로 들어가요.",
                     font=T.font(12), text_color=T.HINT, anchor="w").pack(fill="x", padx=22, pady=(0, 4))
        self._pad(c2)

        c3 = self._card("진행 방식")
        for title, sub, var in (("분류 후 멈추고 확인하기", "추천 · 폴더를 확인한 뒤 [이어서 영상 구성]", self.v_review),
                                ("만들기 전에 구성 편집 화면 열기", "사진·영상 자리와 순서를 직접 바꿔요", self.v_editor),
                                ("미리보기 영상 (MP4)", "저해상도, 시간이 조금 더 걸려요", self.v_preview),
                                ("최종 완성 영상 (1080p MP4)", "일차별 + 전체 합본, 시간이 꽤 걸려요", self.v_final),
                                ("AI로 주제와 무관한 사진 골라내기", "지우지 않고 _제외_확인필요 폴더로 옮겨요", self.v_ai)):
            r = T.row(c3, title, sub)
            T.switch(r.right, var).pack(side="right")
        self._pad(c3)

        c4 = T.card(b)
        c4.pack(fill="x", padx=12, pady=6)
        head = ctk.CTkFrame(c4, fg_color="transparent", cursor="hand2")
        head.pack(fill="x", padx=22, pady=14)
        hl = ctk.CTkLabel(head, text="자세한 설정", font=T.font(15, True), text_color=T.TEXT)
        hl.pack(side="left")
        self.adv_arrow = ctk.CTkLabel(head, text="펼치기  ▾", font=T.font(13), text_color=T.SUB)
        self.adv_arrow.pack(side="right")
        for w in (head, hl, self.adv_arrow):
            w.bind("<Button-1>", lambda e: self._toggle_adv())
        self.adv = ctk.CTkFrame(c4, fg_color="transparent")
        self._advanced(self.adv)

        c5 = T.card(b)
        c5.pack(fill="x", padx=12, pady=(6, 16))
        self.status = ctk.CTkLabel(c5, text="폴더를 고르고 [시작하기]를 누르세요.", font=T.font(14, True),
                                   text_color=T.TEXT, anchor="w", justify="left", wraplength=560)
        self.status.pack(fill="x", padx=22, pady=(16, 8))
        self.pb = ctk.CTkProgressBar(c5, height=8, corner_radius=4, progress_color=T.BLUE, fg_color="#E9ECEF",
                                     mode="determinate")
        self.pb.pack(fill="x", padx=22)
        self.pb.set(0)
        lh = ctk.CTkFrame(c5, fg_color="transparent")
        lh.pack(fill="x", padx=22, pady=(8, 0))
        self.log_btn = ctk.CTkButton(lh, text="작업 기록 보기 ▾", command=self._toggle_log, font=T.font(12),
                                     fg_color="transparent", hover_color="#F1F3F5", text_color=T.SUB, width=120, height=26)
        self.log_btn.pack(side="left")
        mono = "Consolas" if sys.platform == "win32" else "Menlo"
        self.txt = ctk.CTkTextbox(c5, height=180, font=ctk.CTkFont(family=mono, size=12),
                                  fg_color="#F7F8FA", text_color="#333", corner_radius=10)
        self.txt.configure(state="disabled")
        self.log_end = ctk.CTkFrame(c5, height=12, fg_color="transparent")
        self.log_end.pack()
        self.log_shown = False
        self._sync()

    def _bottom(self):
        f = self.bottom
        ctk.CTkFrame(f, height=1, fg_color=T.LINE).pack(fill="x")
        row1 = ctk.CTkFrame(f, fg_color="transparent")
        row1.pack(fill="x", padx=20, pady=(12, 4))
        self.b_start = T.primary(row1, "시작하기", self.start)
        self.b_start.pack(side="left", fill="x", expand=True, padx=(0, 6))
        self.b_continue = T.secondary(row1, "이어서 영상 구성", self.continue_build)
        self.b_continue.pack(side="left", fill="x", expand=True, padx=(6, 0))
        row2 = ctk.CTkFrame(f, fg_color="transparent")
        row2.pack(fill="x", padx=20, pady=(2, 12))
        self.b_edit = ctk.CTkButton(row2, text="구성 편집 열기", command=self.open_editor_now, font=T.font(13),
                                    fg_color="transparent", hover_color="#F1F3F5", text_color=T.SUB, height=30, width=120)
        self.b_edit.pack(side="left")
        ctk.CTkButton(row2, text="결과 폴더 열기", command=self.open_out, font=T.font(13), fg_color="transparent",
                      hover_color="#F1F3F5", text_color=T.SUB, height=30, width=120).pack(side="right")

    def _card(self, title, sub=None):
        c = T.card(self.body)
        c.pack(fill="x", padx=12, pady=6)
        T.section_title(c, title, sub)
        return c

    def _pad(self, c):
        ctk.CTkFrame(c, height=8, fg_color="transparent").pack()

    def _advanced(self, p):
        def num_row(title, var, values, sub=None):
            r = T.row(p, title, sub)
            T.option(r.right, var, values, width=110).pack()
        num_row("프레임레이트", self.v_fps, ["23.976", "24", "25", "29.97", "30", "59.94", "60"])
        num_row("페이드·전환 길이 (프레임)", self.v_fade, [str(x) for x in (6, 8, 10, 13, 15, 20, 24, 30)])
        num_row("사진 지속 (초)", self.v_still, ["2.0", "2.5", "3.0", "3.5", "4.0", "5.0"])
        num_row("연속샷 길이 (샷 수)", self.v_shots, [str(x) for x in range(1, 7)])
        num_row("한장샷 간격 (연속샷 몇 개마다)", self.v_single, [SINGLE_MIN] + [str(x) for x in range(2, 7)],
                "최소 = 첫 샷과 연속샷에 못 넣은 영상만 한장샷")
        num_row("가로 영상 자리 (사분면)", self.v_vq, ["1", "2", "3", "4"], "1=오른쪽 위, 2=왼쪽 위, 3=왼쪽 아래, 4=오른쪽 아래")
        r = T.row(p, "가로 연속샷에 영상 2개 대칭 배치", "2·4사분면 / 1·3사분면을 번갈아")
        T.switch(r.right, self.v_pair).pack(side="right")
        r = T.row(p, "연속샷 영상 퇴장 순서", "등장은 항상 영상 → 사진, 세로 연속샷 영상은 가운데")
        T.option(r.right, self.v_exit, list(EXIT_OPTS), width=150).pack()
        r = T.row(p, "AI 골라내기 민감도")
        T.option(r.right, self.v_ai_level, list(AI_LEVELS), width=170).pack()
        ctk.CTkFrame(p, height=8, fg_color="transparent").pack()

    def _toggle_adv(self):
        if self.adv.winfo_ismapped():
            self.adv.pack_forget()
            self.adv_arrow.configure(text="펼치기  ▾")
        else:
            self.adv.pack(fill="x")
            self.adv_arrow.configure(text="접기  ▴")

    def _toggle_log(self):
        if self.log_shown:
            self.txt.pack_forget()
            self.log_btn.configure(text="작업 기록 보기 ▾")
        else:
            self.txt.pack(fill="x", padx=22, pady=(4, 0), before=self.log_end)
            self.log_btn.configure(text="작업 기록 접기 ▴")
        self.log_shown = not self.log_shown

    def _sync(self):
        st = "normal" if BY_OPTS.get(self.v_by.get()) == "date" else "disabled"
        self.cb_label.configure(state=st)
        self.cb_loose.configure(state="disabled" if st == "normal" else "normal")

    def _by_changed(self):
        """월 › 행사별이면 자막을 왼쪽 위(행사)·오른쪽 위(월)로, 다른 방식으로 돌아가면 원래 자리로."""
        st = self.cfg["caption_style"] = dict(DEFAULT_STYLE, **(self.cfg.get("caption_style") or {}))
        if BY_OPTS.get(self.v_by.get()) == "folder2":
            if not self.cfg.get("pos_before"):
                self.cfg["pos_before"] = [self.v_cpos.get(), st["dx"], st["dy"]]
                if self.v_cpos.get() != "상단 왼쪽":
                    self.v_cpos.set("상단 왼쪽")
                    st["dx"] = st["dy"] = 0
        elif self.cfg.get("pos_before"):
            pos, st["dx"], st["dy"] = self.cfg["pos_before"]
            self.v_cpos.set(pos)
            self.cfg["pos_before"] = None
        self._sync()

    def _pick_src(self):
        d = filedialog.askdirectory(title="받은 자료 폴더 선택")
        if d:
            self.v_src.set(d)
            self.src_sub.configure(text=short_path(d))
            if BY_OPTS.get(self.v_by.get()) != "folder2" and core.looks_monthly(d):
                self.v_by.set("월 › 행사별")
                self._by_changed()
                self.status.configure(text="월 폴더 안에 행사 폴더가 있어서 '월 › 행사별'로 골라 뒀어요.", text_color=T.SUB)
            if not self.v_out.get():
                self.v_out.set(str(Path(d).parent / f"{Path(d).name}_정리"))
                self.out_sub.configure(text=short_path(self.v_out.get()))

    def clear_out_ask(self):
        out = Path(self.v_out.get().strip()) if self.v_out.get().strip() else None
        if not out or not out.is_dir():
            return messagebox.showinfo(APP_NAME, "결과 저장 폴더가 아직 없어요.")
        files = [p for p in out.rglob("*") if p.is_file()]
        if not any(out.iterdir()):
            return messagebox.showinfo(APP_NAME, f"'{out.name}' 폴더는 이미 비어 있어요.")
        if messagebox.askyesno(APP_NAME, f"결과 폴더 '{out.name}' 안의 파일 {len(files)}개를 싹 지울까요?\n"
                                         f"({short_path(str(out))})\n\n지운 파일은 휴지통으로 가요. 폴더는 그대로 남아요.",
                               icon="warning"):
            src = Path(self.v_src.get().strip()) if self.v_src.get().strip() else None
            if self.clear_out(out, src):
                self.status.configure(text=f"'{out.name}' 폴더를 비웠어요.", text_color=T.SUB)

    def clear_out(self, out, src=None):
        """결과 폴더 안을 비움 (폴더 자체는 남김). 받은 자료·내 폴더 같은 위험한 곳이면 거절."""
        if self.worker and self.worker.is_alive():
            messagebox.showerror(APP_NAME, "작업 중에는 폴더를 비울 수 없어요. 끝난 뒤에 해 주세요.")
            return False
        out = Path(out).resolve()
        home = Path.home().resolve()
        risky = {home, Path(out.anchor)} | {(home / d).resolve() for d in
                                            ("Desktop", "Documents", "Downloads", "Pictures", "Videos", "Music",
                                             "바탕 화면", "문서", "다운로드", "사진", "동영상", "OneDrive")}
        why = None
        if out in risky or len(out.parts) <= 2:
            why = "내 폴더·바탕화면·드라이브 같은 큰 폴더는 통째로 비울 수 없어요."
        elif src:
            s = Path(src).resolve()
            if s == out or out in s.parents:
                why = "받은 자료(원본)가 이 폴더 안에 있어서 비울 수 없어요."
        if why:
            messagebox.showerror(APP_NAME, why + "\n결과 폴더를 따로 골라 주세요.")
            return False
        try:
            from send2trash import send2trash
        except Exception:
            send2trash = None
        failed = []
        for p in list(out.iterdir()):
            try:
                if send2trash:
                    send2trash(str(p))
                elif p.is_dir() and not p.is_symlink():
                    shutil.rmtree(p)
                else:
                    p.unlink()
            except Exception:
                failed.append(p.name)
        if failed:
            messagebox.showerror(APP_NAME, f"{len(failed)}개는 지우지 못했어요 (다른 프로그램에서 열려 있을 수 있어요):\n"
                                           + "\n".join(failed[:8]))
            return False
        self._log(f"결과 폴더 비움: {out}")
        return True

    def _pick_out(self):
        d = filedialog.askdirectory(title="결과 저장 폴더 선택")
        if d:
            self.v_out.set(d)
            self.out_sub.configure(text=short_path(d))

    # ---------------- 실행 ----------------
    def _collect(self):
        try:
            c = dict(src=self.v_src.get().strip(), out=self.v_out.get().strip(), by=BY_OPTS.get(self.v_by.get(), "date"),
                     label=self.v_label.get(), mode="review" if self.v_review.get() else "auto",
                     preview=self.v_preview.get(), final=self.v_final.get(), pair=self.v_pair.get(),
                     video_exit=self.v_exit.get(), letterbox=self.v_lb.get(),
                     caption=self.v_cap.get(), caption_pos=self.v_cpos.get(),
                     ai=self.v_ai.get(), ai_level=self.v_ai_level.get(), v=3,
                     fps=self.v_fps.get(), fade=int(self.v_fade.get()), still=float(self.v_still.get()),
                     shots=int(self.v_shots.get()), single_every=0 if self.v_single.get() == SINGLE_MIN else int(self.v_single.get()),
                     video_quadrant=int(self.v_vq.get()), open_editor=self.v_editor.get(),
                     trans_in=self.v_tin.get(), trans_change=self.v_tch.get(),
                     caption_style=self.cfg.get("caption_style", dict(DEFAULT_STYLE)),
                     caption_texts=dict(core.CAPTION_TEXTS), loose=self.v_loose.get(),
                     pos_before=self.cfg.get("pos_before"), ui_zoom=self.cfg.get("ui_zoom", 1.0))
        except (tk.TclError, ValueError):
            messagebox.showerror(APP_NAME, "자세한 설정에 숫자가 아닌 값이 있어요.")
            return None
        self.cfg = c
        self.save_cfg()
        core.apply_settings(fade=c["fade"], still_sec=c["still"], section_shots=c["shots"],
                            single_every=c["single_every"], fps=c["fps"], video_quadrant=c["video_quadrant"],
                            video_pair=c["pair"], video_exit=EXIT_OPTS.get(c["video_exit"], "last"),
                            letterbox=2.35 if c["letterbox"] else 0, caption=c["caption"],
                            caption_pos=c["caption_pos"], ai_filter=c["ai"],
                            ai_level=AI_LEVELS.get(c["ai_level"], 0.65),
                            caption_style=dict(c["caption_style"], texts=c["caption_texts"]),
                            trans_in=c["trans_in"], trans_change=c["trans_change"],
                            loose_mode=LOOSE_OPTS.get(c["loose"], "breather"))
        return c

    def save_cfg(self):
        self.cfg["caption_texts"] = dict(core.CAPTION_TEXTS)
        try:
            SETTINGS.write_text(json.dumps(self.cfg, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass

    def start(self):
        c = self._collect()
        if not c:
            return
        src, out = Path(c["src"]), Path(c["out"])
        if not c["src"] or not src.is_dir():
            return messagebox.showerror(APP_NAME, "받은 자료 폴더를 골라주세요.")
        if not c["out"]:
            return messagebox.showerror(APP_NAME, "결과 저장 폴더를 정해주세요.")
        try:
            out.resolve().relative_to(src.resolve())
            return messagebox.showerror(APP_NAME, "결과 폴더는 받은 자료 폴더 바깥에 있어야 해요.")
        except ValueError:
            pass
        if out.exists() and any(out.iterdir()):
            n = sum(1 for _ in out.rglob("*") if _.is_file())
            ans = messagebox.askyesnocancel(
                APP_NAME, f"결과 폴더 '{out.name}'에 이미 파일이 {n}개 있어요.\n\n"
                          "[예] 폴더 안을 싹 비우고 새로 정리 (지운 파일은 휴지통으로)\n"
                          "[아니요] 기존 내용에 이어서 추가로 정리\n[취소] 그만두기", icon="warning")
            if ans is None:
                return
            if ans and not self.clear_out(out, src):
                return
        self._clear_log()
        self._run(self._job_organize_sort, c)

    def continue_build(self):
        c = self._collect()
        if not c:
            return
        if not c["out"] or not Path(c["out"]).is_dir():
            return messagebox.showerror(APP_NAME, "결과 저장 폴더가 아직 없어요. 먼저 [시작하기]로 분류해 주세요.")
        if c["open_editor"]:
            self._run(self._job_plan, c)
        else:
            self._run(self._job_build, c)

    def open_editor_now(self):
        c = self._collect()
        if not c:
            return
        if not c["out"] or not Path(c["out"]).is_dir():
            return messagebox.showerror(APP_NAME, "결과 저장 폴더가 아직 없어요. 먼저 [시작하기]로 분류해 주세요.")
        self._run(self._job_plan, c)

    def _job_plan(self, c):
        self._status("자동으로 구성하는 중이에요… 끝나면 구성 편집 화면이 열려요")
        folders = core.cmd_plan_all(c["out"])
        return ("editor", folders)

    def open_editor(self, folders):
        if not folders:
            return messagebox.showinfo(APP_NAME, "구성할 자료가 없어요. 분류가 끝났는지 확인해 주세요.")
        self.status.configure(text="구성 편집 화면에서 자리·순서를 바꾼 뒤 [이 구성으로 영상 만들기]를 누르세요.")

        def build():
            self.save_cfg()
            c = self._collect()
            if c:
                self._run(self._job_build, c)
        try:
            self.editor_open = True
            ed = EditorWindow(self, self.cfg["out"], folders, on_build=build)
            ed.bind("<Destroy>", lambda e: e.widget is ed and self._editor_closed(), add="+")
        except Exception as e:
            self.editor_open = False
            err = traceback.format_exc()
            self._log(err)
            self._save_error(err)
            if not self.log_shown:
                self._toggle_log()
            self.status.configure(text="구성 편집 화면을 여는 중에 오류가 났어요.", text_color=T.RED)
            return messagebox.showerror(APP_NAME, f"구성 편집 화면을 열지 못했어요:\n{e}\n\n"
                                        f"오류 내용을 '{ERROR_FILE.name}' 파일로 저장했어요 (내 폴더).")
        # 윈도우에서 새 창이 메인 창 뒤에 숨는 문제 → 앞으로 꺼내기
        def front():
            try:
                ed.deiconify(); ed.lift(); ed.focus_force()
                ed.attributes("-topmost", True)
                ed.after(400, lambda: ed.attributes("-topmost", False))
            except tk.TclError:
                pass
        for ms in (50, 300, 800):
            self.after(ms, front)

    def _editor_closed(self):
        self.editor_open = False
        self.after(50, self.rescale)

    def _save_error(self, text):
        try:
            ERROR_FILE.write_text(text, encoding="utf-8")
        except Exception:
            pass

    def open_caption(self):
        sample, text = None, "1일차"
        out = Path(self.v_out.get().strip() or ".")
        try:
            for f in core.subfolders(out) if out.is_dir() else []:
                d = f / core.DIRS["H_wide"]
                imgs = sorted(p for p in d.iterdir() if core.is_media(p) and core.kind_of(p) == "image") if d.is_dir() else []
                if imgs:
                    sample, text = imgs[len(imgs) // 2], core.folder_title(f.name) or f.name
                    break
        except Exception:
            pass

        def ok(style, pos):
            self.cfg["caption_style"] = style
            self.v_cpos.set(pos)
            self.save_cfg()
        CaptionDialog(self, self.cfg.get("caption_style"), self.v_cpos.get(), self.v_lb.get(), text, sample, ok)

    # ---------------- 업데이트 ----------------
    def check_update(self, quiet=True):
        def work():
            try:
                info = updater.check()
                self.q.put(("update", (info, quiet, None)))
            except Exception as e:
                self.q.put(("update", (None, quiet, str(e))))
        threading.Thread(target=work, daemon=True).start()

    def _on_update(self, info, quiet, err):
        if err:
            if not quiet:
                messagebox.showwarning(APP_NAME, f"업데이트 확인을 못 했어요 (인터넷 연결 확인).\n{err}")
            return
        if not info:
            if not quiet:
                messagebox.showinfo(APP_NAME, f"지금 최신 버전이에요 (v{VERSION}).")
            return
        self.update_info = info
        self.banner_lbl.configure(text=f"새 버전 v{info['version']}이 나왔어요")
        self.banner.pack(fill="x", padx=20, pady=(6, 4), after=self.header)
        if not quiet:
            self.do_update()

    def do_update(self):
        info = self.update_info
        if not info:
            return
        notes = info["notes"][:800] or "(바뀐 내용 설명 없음)"
        if not messagebox.askyesno(APP_NAME, f"v{info['version']}으로 업데이트할까요?\n\n바뀐 내용:\n{notes}\n\n"
                                             "내려받은 뒤 프로그램이 저절로 다시 켜져요."):
            return
        if not updater.can_self_update():
            return messagebox.showinfo(APP_NAME, "지금은 개발용(파이썬)으로 실행 중이라 자동 교체가 안 돼요.\n"
                                                 f"https://github.com/{updater.REPO}/releases 에서 받아 주세요.")
        if self.worker and self.worker.is_alive():
            return messagebox.showwarning(APP_NAME, "작업이 끝난 뒤에 업데이트해 주세요.")
        self.status.configure(text="새 버전을 내려받는 중이에요…")
        self.pb.configure(mode="determinate")
        self.pb.set(0)

        def work():
            try:
                updater.install(info, progress=lambda f: self.q.put(("progress", f)))
                self.q.put(("quit", None))
            except Exception as e:
                self.q.put(("error", f"업데이트 실패: {e}"))
        threading.Thread(target=work, daemon=True).start()

    # ---------------- 작업 ----------------
    def _job_organize_sort(self, c):
        self._status("날짜·카테고리별로 정리하는 중이에요…")
        core.log("[1] 카테고리별 정리")
        folders = core.cmd_organize(c["src"], c["out"], c["by"], LABEL_FORMATS.get(c["label"], "{n}일차"))
        for i, f in enumerate(folders, 1):
            self._status(f"사진을 고르고 분류하는 중이에요… ({f.name}, {i}/{len(folders)})")
            core.log(f"[2] 선별·분류: {f.name}")
            core.cmd_sort(f)
        if c["mode"] == "review":
            return "review"
        if c["open_editor"]:
            return self._job_plan(c)
        self._job_build(c)
        return "done"

    def _job_build(self, c):
        self._status("영상 구성을 만드는 중이에요… (완성 영상을 만들면 시간이 꽤 걸려요)")
        core.cmd_build_all(c["out"], c["preview"], c["final"], use_saved="edited")
        return "done"

    def _buttons(self, state):
        for b in (self.b_start, self.b_continue, self.b_edit):
            b.configure(state=state)

    def _run(self, fn, c):
        if self.worker and self.worker.is_alive():
            return
        self._buttons("disabled")
        self.pb.configure(mode="indeterminate")
        self.pb.start()

        def target():
            try:
                self.q.put(("end", fn(c)))
            except Exception as e:
                self.q.put(("log", traceback.format_exc()))
                self.q.put(("error", str(e)))
        self.worker = threading.Thread(target=target, daemon=True)
        self.worker.start()

    def _stop_pb(self):
        self.pb.stop()
        self.pb.configure(mode="determinate")
        self.pb.set(0)

    def _poll(self):
        try:
            if self._poll_once() == "quit":
                return
        except Exception:
            err = traceback.format_exc()
            self._save_error(err)
            try:
                self._log(err)
                messagebox.showerror(APP_NAME, f"오류가 났어요. 오류 내용을 '{ERROR_FILE.name}'에 저장했어요.")
            except Exception:
                pass
        self.after(100, self._poll)

    def _poll_once(self):
        try:
            while True:
                kind, val = self.q.get_nowait()
                if kind == "log":
                    self._log(val)
                elif kind == "status":
                    self.status.configure(text=val, text_color=T.TEXT)
                elif kind == "update":
                    self._on_update(*val)
                elif kind == "progress":
                    self.pb.set(val)
                elif kind == "quit":
                    self.destroy()
                    return "quit"
                elif kind == "end":
                    self._stop_pb()
                    self._buttons("normal")
                    if isinstance(val, tuple) and val[0] == "editor":
                        self.status.configure(text="자동 구성이 끝났어요")
                        self.open_editor(val[1])
                    elif val == "review":
                        self.status.configure(text="분류가 끝났어요! 폴더를 확인하고 [이어서 영상 구성]을 누르세요.")
                        messagebox.showinfo(APP_NAME, "분류가 끝났어요.\n\n"
                                            "결과 폴더를 열어서\n"
                                            "• 잘못 분류된 사진은 맞는 폴더로 옮기고\n"
                                            "• 행사와 무관한 사진은 _제외 폴더로 옮기고\n"
                                            "• _제외_확인필요 폴더(AI가 무관하다고 본 사진)에서\n"
                                            "  살릴 사진은 맞는 폴더로 다시 옮긴 다음\n"
                                            "[이어서 영상 구성]을 누르세요.")
                        self.open_out()
                    else:
                        self.status.configure(text="완성! _전체 폴더의 전체_시퀀스.xml을 프리미어에서 파일 → 가져오기 하세요.",
                                              text_color=T.GREEN)
                        self.open_out()
                elif kind == "error":
                    self._stop_pb()
                    self._buttons("normal")
                    self.status.configure(text="오류가 났어요. 작업 기록을 확인해 주세요.", text_color=T.RED)
                    if not self.log_shown:
                        self._toggle_log()
                    messagebox.showerror(APP_NAME, f"오류가 났어요:\n{val}")
        except queue.Empty:
            pass

    def _status(self, msg):
        self.q.put(("status", msg))

    def _log(self, msg):
        self.txt.configure(state="normal")
        self.txt.insert("end", msg + "\n")
        self.txt.see("end")
        self.txt.configure(state="disabled")

    def _clear_log(self):
        self.txt.configure(state="normal")
        self.txt.delete("1.0", "end")
        self.txt.configure(state="disabled")

    def open_out(self):
        p = Path(self.v_out.get().strip() or ".")
        if p.exists():
            open_path(p)


if __name__ == "__main__":
    if len(sys.argv) > 1:          # 명령어로 실행하면 기존 CLI 그대로
        core.main()
    else:
        App().mainloop()
