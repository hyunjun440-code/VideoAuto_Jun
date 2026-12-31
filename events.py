# -*- coding: utf-8 -*-
"""행사(카테고리) 묶기·나누기·지우기 — 이미 만들어 둔 결과 폴더 위에서 바로.

- 묶기: 여러 행사 폴더를 새 폴더 하나로. 저장한 샷 구성은 순서대로 그대로 이어 붙임
- 나누기: 행사 폴더 하나를 받은 자료의 하위 폴더별 또는 촬영 날짜별로 여러 폴더로
- 지우기: 결과 폴더의 _지운행사 안으로 옮김 (사진은 지우지 않음, 되살리기 가능)
받은 자료(원본)는 전혀 건드리지 않고, 결과 폴더 안의 파일만 옮김. 중간에 실패하면 처음 상태로 돌아감.
"""
import csv, datetime as dt, json, os, re, time
from pathlib import Path

import church_auto_edit as core

TRASH = "_지운행사"             # 지운 행사가 가는 곳 (밑줄로 시작하는 폴더는 영상에 안 들어감)
OLD = "_행사조정기록"           # 묶기·나누기 전 폴더에 남은 것 (예전 _편집 결과 등)
PLACE = "_지운자리.json"        # 되살릴 때 돌아갈 자리
KEPT = [d for k, d in core.DIRS.items() if k not in ("X", "XQ")]


class EventError(Exception):
    """사용자에게 그대로 보여 줄 수 있는 오류."""


# ------------------------------- 되돌릴 수 있는 파일 작업 -------------------------------
class Txn:
    """파일 옮기기·쓰기를 기록해 두고, 실패하거나 [되돌리기]를 누르면 거꾸로 되돌림."""
    def __init__(self, root):
        self.root = Path(root)
        self.ops = []

    @staticmethod
    def _rename(a, b):
        for n in range(12):                      # 윈도우: 미리보기·백신이 잠깐 잡고 있을 수 있어 조금 기다렸다 다시
            try:
                return os.rename(a, b)
            except PermissionError:
                if n == 11:
                    raise
                time.sleep(0.2)

    def move(self, a, b):
        self._rename(a, b)
        self.ops.append(("move", Path(a), Path(b)))

    def mkdir(self, d):
        d = Path(d)
        if not d.exists():
            d.mkdir()
            self.ops.append(("mkdir", d, None))

    def touch(self, p):
        """이 파일을 곧 새로 쓸 거라고 알림 (지금 내용을 기억)."""
        p = Path(p)
        self.ops.append(("write", p, p.read_bytes() if p.exists() else None))

    def write(self, p, text, encoding="utf-8"):
        self.touch(p)
        Path(p).write_text(text, encoding=encoding)

    def undo(self):
        while self.ops:
            kind, a, b = self.ops[-1]
            if kind == "move":
                self._rename(b, a)
            elif kind == "write":
                if b is None:
                    a.unlink(missing_ok=True)
                else:
                    a.write_bytes(b)
            elif a.exists():
                try:
                    a.rmdir()
                except OSError:                  # 그 사이 생긴 파일이 있으면 지우지 않고 옆으로 치움
                    base = self.root / OLD
                    base.mkdir(exist_ok=True)
                    self._rename(a, core.unique_dest(base, f"{_stamp()}_{a.name}"))
            self.ops.pop()                       # 하나씩 끝난 다음에 지움 → 중간에 막혀도 이어서 다시 할 수 있음


def _stamp():
    return dt.datetime.now().strftime("%m%d_%H%M%S")


def _guard(txn, fn):
    """fn 실행. 실패하면 처음 상태로 되돌리고 EventError."""
    try:
        return fn()
    except Exception as ex:
        try:
            txn.undo()
        except Exception as ex2:
            raise EventError(f"도중에 막혔고 일부 파일을 제자리로 못 돌렸어요: {ex2}") from ex
        if isinstance(ex, EventError):
            raise
        if isinstance(ex, PermissionError):
            raise EventError("다른 프로그램에서 열려 있는 파일이 있어서 못 했어요. 탐색기나 프리미어를 닫고 다시 해 주세요.") from ex
        raise EventError(f"못 했어요. 처음 상태 그대로예요: {ex}") from ex


# ------------------------------- 이름 -------------------------------
def make_name(group, event):
    return f"{group}{core.GROUP_SEP}{event}" if group else event


def event_name(name):
    """행사 이름만 (월 빼고)."""
    return core.split_cat(name)[1]


def title_of(name):
    """제목 자막: 앞의 정렬용 번호는 뺌."""
    g, ev = core.split_cat(name)
    return "" if g and ev == core.NO_EVENT else re.sub(r"^\d+\.\s+", "", ev)


def clean_name(s):
    """폴더 이름으로 쓸 수 있게."""
    s = re.sub(r'[\\/:*?"<>|\x00-\x1f]', " ", str(s))
    s = re.sub(r"\s+", " ", re.sub(r"_{2,}", "_", s)).strip().strip(".").strip()
    return s.lstrip("_").strip()[:80].strip(" .")


_NTH = r"(?:제?\s*\d+\s*(?:주차|주|회차|회|차|번째|일차|부|월|일|년|기)?|\(\s*\d+\s*\))"


def base_name(ev):
    """회차·날짜를 뗀 이름: '1. 그로잉 2주차' → '그로잉'."""
    s = re.sub(r"^\d+\.\s+", "", ev)
    s = re.sub(rf"^(?:{_NTH}[\s._\-]+)+", "", s) or s
    return re.sub(rf"(?:[\s._\-]*{_NTH})+$", "", s).strip(" ._-") or s.strip()


def suggest_name(names):
    """묶은 행사의 이름 제안: 회차를 뗀 이름이 모두 같으면 그 이름, 아니면 앞부분이 같은 단어까지, 그것도 없으면 첫 행사."""
    bases = [base_name(event_name(n)) for n in names]
    if not bases:
        return ""
    words = [b.split() for b in bases]
    same = []
    for ws in zip(*words):
        if len(set(ws)) > 1:
            break
        same.append(ws[0])
    return " ".join(same) or bases[0]


# ------------------------------- 파일이 어디서 왔는지 -------------------------------
def _media(folder):
    """행사 폴더 안 사진·영상의 상대경로 (제외된 것도). _편집 같은 결과물은 빼고."""
    folder, out = Path(folder), []
    for d in [folder] + [folder / x for x in core.DIRS.values()]:
        if d.is_dir():
            out += [p.relative_to(folder).as_posix() for p in sorted(d.iterdir()) if p.is_file() and core.is_media(p)]
    return out


def usable_count(folder):
    return sum(1 for r in _media(folder) if r.split("/")[0] in KEPT)


def _dir_parts(src):
    """원본 경로 글자 → 폴더 단계들 (윈도우·맥 모두)."""
    return [x for x in re.split(r"[\\/]+", src) if x][:-1]


def _part_name(sub, ev):
    """하위 폴더 이름이 날짜·회차뿐이면 행사 이름을 앞에 붙임: '0110' → '미사랑 봉사 0110'."""
    s = sub.strip()
    if re.fullmatch(rf"(?:[\s._\-~,]*{_NTH})+[\s._\-]*", s) or s in ("사진", "영상", "동영상", "원본", "보정", "보정본"):
        return f"{ev} {s}"
    return s


def split_options(root, folder):
    """나눌 수 있는 방법들: {"folder": [(이름, {상대경로…})…], "date": […]}. 두 묶음 이상 나올 때만."""
    folder = Path(folder)
    ev = re.sub(r"^\d+\.\s+", "", event_name(folder.name))
    files = _media(folder)
    cache = core.load_cache(folder)
    src = core.load_origins(root).get(folder.name, {})
    out = {}
    # 받은 자료의 하위 폴더별: 모두 함께 들어 있는 폴더 바로 아래 단계로
    dirs = {r: _dir_parts(src[Path(r).name]) for r in files if src.get(Path(r).name)}
    if dirs:
        common = os.path.commonprefix(list(dirs.values()))
        by = {}
        for r in files:
            rest = dirs.get(r, common)[len(common):]
            by.setdefault(rest[0] if rest else "", set()).add(r)
        out["folder"] = [(_part_name(k, ev) if k else ev, by[k]) for k in sorted(by, key=core.natural_key)]
    by = {}
    for r in files:
        t = (cache.get(Path(r).name) or {}).get("time")
        if t:
            d = (dt.datetime.fromisoformat(t) - dt.timedelta(hours=core.DAY_START_HOUR)).date()
            by.setdefault(d, set()).add(r)
    if by:
        years = len({d.year for d in by}) > 1
        out["date"] = [(f"{ev} " + (f"{d.year}년 " if years else "") + f"{d.month}월 {d.day}일", by[d]) for d in sorted(by)]
    res = {}
    for how, parts in out.items():
        # 쓸 사진이 하나도 없는 묶음(전부 제외된 것)은 따로 만들지 않고 첫 묶음에 함께 둠
        good = [(n, set(rs)) for n, rs in parts if any(r.split("/")[0] in KEPT for r in rs)]
        if len(good) < 2:
            continue
        good[0][1].update(set(files) - set().union(*(rs for _, rs in good)))
        seen, named = set(), []
        for n, rs in good:
            n = base = clean_name(n) or ev
            i = 2
            while n.casefold() in seen:
                n, i = f"{base} {i}", i + 1
            seen.add(n.casefold())
            named.append((n, rs))
        res[how] = named
    return res


# ------------------------------- 묶기 · 나누기 -------------------------------
def _refs(shot):
    """저장된 샷(_구성.json) 하나가 쓰는 파일들."""
    if shot.get("kind") == "grid":
        return [r for r in shot.get("videos", []) if r] + [r for v in shot.get("cells", {}).values() for r in v if r]
    return [shot["item"]] if shot.get("item") else []


def _remap(shot, to):
    s = dict(shot)
    if s.get("kind") == "grid":
        s["videos"] = [to.get(r, r) for r in s.get("videos", [])]
        s["cells"] = {k: [to.get(r, r) if r else None for r in v] for k, v in s.get("cells", {}).items()}
    elif s.get("item"):
        s["item"] = to.get(s["item"], s["item"])
    return s


def _load_raw_plan(folder):
    try:
        data = json.loads((folder / core.PLAN_FILE).read_text(encoding="utf-8"))
        return data if isinstance(data.get("shots"), list) else None
    except Exception:
        return None


def _explicit_text(plan, title):
    """어느 샷에 어떤 글자가 나오는지 모두 적어 둠 (예전 저장 방식 포함)."""
    shots = [dict(s) for s in plan["shots"]]
    marked = any("caption" in s for s in shots)
    for n, s in enumerate(shots):
        if "text" not in s:
            s["text"] = title if (s.get("caption") if marked else n == 0) else ""
        s.pop("caption", None)
    return shots


def _regroup(root, sources, parts, pick, merging):
    """sources 폴더들의 파일을 parts(새 폴더 이름) 폴더들로 다시 나눔. pick(폴더 번호, 상대경로) → parts 번호.
    돌려주는 값: (Txn, 저절로 다시 구성한 폴더 이름들)"""
    root, sources = Path(root), [Path(s) for s in sources]
    src_names = {s.name.casefold() for s in sources}
    if len({n.casefold() for n in parts}) < len(parts):
        raise EventError("이름이 같은 행사가 있어요. 서로 다른 이름을 써 주세요.")
    for n in parts:
        if n.casefold() not in src_names and (root / n).exists():
            raise EventError(f"'{event_name(n)}' 행사가 이미 있어요. 다른 이름을 써 주세요.")
    txn, replanned = Txn(root), []

    def work():
        origins = core.load_origins(root)
        plans = [_load_raw_plan(s) for s in sources]
        titles = [core.folder_title(s.name) for s in sources]
        caches = [core.load_cache(s) for s in sources]
        media = [_media(s) for s in sources]
        tables = [_read_csv(s / "_분류결과.csv") for s in sources]
        # 1) 예전 폴더를 옆으로 치우고 새 폴더 만들기 (새 이름이 예전 이름과 같을 수도 있어서)
        txn.mkdir(root / OLD)
        aside = []
        for s in sources:
            a = core.unique_dest(root / OLD, f"{_stamp()}_{s.name}")
            txn.move(s, a)
            aside.append(a)
        for n in parts:
            txn.mkdir(root / n)
        # 2) 사진·영상 옮기기 (이름이 겹치면 _2, _3…)
        names = [set() for _ in parts]
        new_cache, new_origin = [{} for _ in parts], [{} for _ in parts]
        table = [[] for _ in parts]
        to, where, gshift = [], [], 0
        for si, files in enumerate(media):
            m, w, top = {}, {}, gshift
            rename = {}
            for rel in files:
                pi, p = pick(si, rel), Path(rel)
                name, i = p.name, 2
                while name.casefold() in names[pi]:
                    name, i = f"{p.stem}_{i}{p.suffix}", i + 1
                names[pi].add(name.casefold())
                dest = root / parts[pi] / p.parent
                if p.parent != Path("."):
                    txn.mkdir(dest)
                txn.move(aside[si] / rel, dest / name)
                m[rel], w[rel] = (p.parent / name).as_posix(), pi
                rename[p.name] = (pi, name)
                a = caches[si].get(p.name)
                if a is not None:
                    a = dict(a)
                    if a.get("group") is not None and merging:    # 묶음 번호가 행사끼리 겹치지 않게
                        a["group"] += gshift
                        top = max(top, a["group"])
                    new_cache[pi][name] = a
                o = origins.get(sources[si].name, {}).get(p.name)
                if o:
                    new_origin[pi][name] = o
            for row in tables[si][1:]:
                if row and row[0] in rename:
                    pi, name = rename[row[0]]
                    table[pi].append([name] + row[1:])
            to.append(m)
            where.append(w)
            if plans[si] and merging:
                for s in plans[si]["shots"]:
                    if isinstance(s.get("group"), int):
                        s["group"] += gshift
            gshift = top
        for pi, n in enumerate(parts):
            txn.write(root / n / core.CACHE, json.dumps(new_cache[pi], ensure_ascii=False, indent=1))
            head = next((t[0] for t in tables if t), None)
            if head and table[pi]:
                txn.touch(root / n / "_분류결과.csv")
                with open(root / n / "_분류결과.csv", "w", newline="", encoding="utf-8-sig") as f:
                    csv.writer(f).writerows([head] + table[pi])
        for s in sources:
            origins.pop(s.name, None)
        for pi, n in enumerate(parts):
            origins[n] = new_origin[pi]
        txn.write(root / core.ORIGIN_FILE, json.dumps(origins, ensure_ascii=False))
        # 3) 저장된 샷 구성 옮기기
        shots, unused = [[] for _ in parts], [[] for _ in parts]
        mixed, breath, edited = set(), [[] for _ in parts], [False] * len(parts)
        for si, plan in enumerate(plans):
            if plan is None:                     # 구성이 없던 폴더 → 그 폴더가 들어간 곳은 새로 구성
                mixed |= set(where[si].values())
                continue
            last = min(where[si].values(), default=0)
            for s in _explicit_text(plan, titles[si]):
                if (s["text"] or "").strip() == titles[si].strip():       # 예전 행사 제목은 빼고, 아래에서 새 제목을 넣음
                    s["old_title"], s["text"] = not (merging and si), ""
                    if merging and si:
                        s.pop("text_sec", None)
                touched = {where[si][r] for r in _refs(s) if r in where[si]}
                if len(touched) > 1:             # 한 샷에 양쪽 사진이 섞여 있으면 그대로 나눌 수 없음
                    mixed |= touched
                    continue
                last = next(iter(touched), last)
                shots[last].append(_remap(s, to[si]))
                if s.get("breather") and s.get("item"):
                    breath[last].append(s["item"])
            for r in plan.get("unused", []):
                if r in to[si]:
                    unused[where[si][r]].append(to[si][r])
            for pi in set(where[si].values()):
                edited[pi] |= bool(plan.get("edited"))
        for pi, n in enumerate(parts):
            d = root / n
            txn.touch(d / core.PLAN_FILE)
            title = title_of(n)
            if pi in mixed or not shots[pi]:
                idx = core.item_index(d)
                core.cmd_plan(d, [idx[r] for r in breath[pi] if r in idx])
                if edited[pi]:
                    replanned.append(n)
                continue
            keep = shots[pi]
            at = next((i for i, s in enumerate(keep) if s.get("old_title")), 0) if merging else 0
            keep[at]["text"] = title
            for s in keep:
                s.pop("old_title", None)
            # 묶은 구성은 직접 고친 것으로 표시 (다음에 열어도 저절로 다시 짜이지 않게)
            data = dict(version=1, edited=merging or edited[pi], shots=keep, unused=unused[pi])
            (d / core.PLAN_FILE).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    _guard(txn, work)
    return txn, replanned


def _read_csv(p):
    try:
        with open(p, newline="", encoding="utf-8-sig") as f:
            return list(csv.reader(f))
    except Exception:
        return []


def merge(root, folders, event):
    """folders(영상 순서대로)를 행사 하나로. 첫 행사의 달에 들어감. → (Txn, 새 폴더, 다시 구성한 이름들)"""
    event = clean_name(event)
    if not event:
        raise EventError("행사 이름을 적어 주세요.")
    if len(folders) < 2:
        raise EventError("묶을 행사를 두 개 이상 골라 주세요.")
    name = make_name(core.split_cat(Path(folders[0]).name)[0], event)
    txn, re_ = _regroup(root, folders, [name], lambda si, rel: 0, True)
    return txn, Path(root) / name, re_


def split(root, folder, parts):
    """parts = [(행사 이름, {상대경로…})…]. 어디에도 없는 파일은 원래 이름의 행사로 남음.
    → (Txn, 새 폴더들, 다시 구성한 이름들)"""
    folder = Path(folder)
    g, ev = core.split_cat(folder.name)
    parts = [(clean_name(n), set(rs)) for n, rs in parts]
    if any(not n for n, _ in parts):
        raise EventError("비어 있는 행사 이름이 있어요. 이름을 적어 주세요.")
    rest = set(_media(folder)) - set().union(*(rs for _, rs in parts)) if parts else set()
    if any(r.split("/")[0] in KEPT for r in rest):
        parts = [(ev, rest)] + parts
    elif rest and parts:
        parts[0][1].update(rest)
    if len(parts) < 2:
        raise EventError("따로 나눌 것을 골라 주세요.")
    where = {r: i for i, (_, rs) in enumerate(parts) for r in rs}
    names = [make_name(g, n) for n, _ in parts]
    txn, re_ = _regroup(root, [folder], names, lambda si, rel: where[rel], False)
    return txn, [Path(root) / n for n in names], re_


# ------------------------------- 지우기 · 되살리기 -------------------------------
def delete(root, folder, order):
    """행사를 영상에서 뺌: _지운행사로 옮김. order = 지금 행사 순서(폴더 이름들)."""
    root, folder = Path(root), Path(folder)
    txn = Txn(root)

    def work():
        txn.mkdir(root / TRASH)
        i = order.index(folder.name) if folder.name in order else len(order)
        txn.write(folder / PLACE, json.dumps(dict(name=folder.name, before=order[:i]), ensure_ascii=False))
        txn.move(folder, core.unique_dest(root / TRASH, folder.name))
    _guard(txn, work)
    return txn


def deleted(root):
    """지운 행사들 [(보관 폴더, 원래 이름)]."""
    d, out = Path(root) / TRASH, []
    if d.is_dir():
        for p in sorted((p for p in d.iterdir() if p.is_dir()), key=core.natural_key):
            out.append((p, _place(p).get("name") or p.name))
    return out


def _place(p):
    try:
        return json.loads((p / PLACE).read_text(encoding="utf-8"))
    except Exception:
        return {}


def restore(root, kept, order):
    """지운 행사를 원래 자리로. → (Txn, 되살린 폴더, 새 순서)"""
    root, kept = Path(root), Path(kept)
    info = _place(kept)
    name = info.get("name") or kept.name
    dest = root / name
    if dest.exists():
        raise EventError(f"'{event_name(name)}' 행사가 이미 있어서 되살릴 수 없어요. 그 행사를 먼저 지우거나 다른 행사와 묶어 주세요.")
    txn = Txn(root)

    def work():
        txn.move(kept, dest)
        if (dest / PLACE).exists():
            txn.touch(dest / PLACE)
            (dest / PLACE).unlink()
    _guard(txn, work)
    return txn, dest, insert_name(order, name, info.get("before") or [])


def insert_name(order, name, before):
    """원래 바로 앞에 있던 행사 뒤에 넣음. 같은 달이 남아 있으면 그 달 안에서."""
    order, g = list(order), core.split_cat(name)[0]
    same = [n for n in order if g and core.split_cat(n)[0] == g]
    pool = same or order
    prev = next((n for n in reversed(before) if n in pool), None)
    if prev is None:
        at = order.index(same[0]) if same else 0
    else:
        at = order.index(prev) + 1
        pg = core.split_cat(prev)[0]
        while not same and pg and at < len(order) and core.split_cat(order[at])[0] == pg:
            at += 1                              # 다른 달 중간에 끼지 않게 그 달 뒤로
    return order[:at] + [name] + order[at:]
