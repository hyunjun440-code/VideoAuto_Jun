# -*- coding: utf-8 -*-
"""자동 업데이트: GitHub 릴리스에서 새 버전을 확인하고, 내려받아 실행 파일을 바꾼 뒤 다시 켬."""
import json, os, ssl, subprocess, sys, tempfile, urllib.request
from pathlib import Path

from version import VERSION, REPO

API = f"https://api.github.com/repos/{REPO}/releases/latest"
UA = {"User-Agent": "VideoAuto_Jun-updater", "Accept": "application/vnd.github+json"}


def _ver(s):
    out = []
    for part in str(s).lstrip("vV").split("."):
        num = "".join(ch for ch in part if ch.isdigit())
        out.append(int(num) if num else 0)
    return tuple(out + [0] * (3 - len(out)))


def _open(url, timeout=10):
    req = urllib.request.Request(url, headers=UA)
    try:
        return urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.URLError as e:
        if isinstance(getattr(e, "reason", None), ssl.SSLError):   # 회사·교회망 인증서 문제 → 시스템 인증서로 재시도
            ctx = ssl.create_default_context()
            ctx.load_default_certs()
            return urllib.request.urlopen(req, timeout=timeout, context=ctx)
        raise


def asset_name():
    return "VideoAuto_Jun.exe" if sys.platform == "win32" else "VideoAuto_Jun-mac.zip"


def check():
    """새 버전이 있으면 dict(version, notes, url, size), 없으면 None. 인터넷이 안 되면 예외."""
    with _open(API) as r:
        rel = json.loads(r.read().decode("utf-8"))
    tag = rel.get("tag_name", "")
    if _ver(tag) <= _ver(VERSION):
        return None
    for a in rel.get("assets", []):
        if a.get("name") == asset_name():
            return dict(version=tag.lstrip("vV"), notes=(rel.get("body") or "").strip(),
                        url=a["browser_download_url"], size=a.get("size", 0))
    return None


def can_self_update():
    return getattr(sys, "frozen", False) and sys.platform in ("win32", "darwin")


def download(url, dest, progress=None):
    with _open(url, timeout=60) as r, open(dest, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        while True:
            chunk = r.read(1 << 16)
            if not chunk:
                break
            f.write(chunk)
            done += len(chunk)
            if progress and total:
                progress(done / total)


def install(info, progress=None):
    """내려받고, 이 프로그램이 꺼지면 파일을 바꿔 다시 켜는 작은 스크립트를 실행. 호출한 쪽은 바로 종료해야 함."""
    if not can_self_update():
        raise RuntimeError("개발용(파이썬) 실행이라 자동으로 바꿀 수 없어요. 저장소에서 새 버전을 받아 주세요.")
    exe = Path(sys.executable).resolve()
    if sys.platform == "win32":
        new = exe.with_name(exe.stem + ".new.exe")
        try:
            download(info["url"], new, progress)
        except PermissionError:
            raise RuntimeError(f"'{exe.parent}' 폴더에 쓸 권한이 없어요. 프로그램을 바탕화면이나 문서 폴더로 옮겨 주세요.")
        bat = Path(tempfile.gettempdir()) / "VideoAuto_Jun_update.bat"
        bat.write_text(
            "@echo off\r\n"
            "set n=0\r\n"
            ":retry\r\n"
            "timeout /t 1 /nobreak >nul\r\n"
            f'move /y "{new}" "{exe}" >nul 2>&1\r\n'
            "if errorlevel 1 (\r\n"
            "  set /a n+=1\r\n"
            "  if %n% lss 90 goto retry\r\n"
            "  exit /b 1\r\n"
            ")\r\n"
            f'start "" "{exe}"\r\n'
            'del "%~f0"\r\n', encoding="mbcs")     # cmd는 윈도우 기본 코드페이지(한글: CP949)로 읽음
        subprocess.Popen(["cmd", "/c", str(bat)], creationflags=0x08000000, close_fds=True)
    else:
        app = exe.parents[2]                    # …/VideoAuto_Jun.app/Contents/MacOS/VideoAuto_Jun
        tmp = Path(tempfile.mkdtemp())
        z = tmp / "new.zip"
        download(info["url"], z, progress)
        subprocess.run(["ditto", "-x", "-k", str(z), str(tmp / "x")], check=True)
        newapp = next((tmp / "x").glob("*.app"))
        sh = tmp / "update.sh"
        sh.write_text(
            "#!/bin/sh\n"
            f"while kill -0 {os.getpid()} 2>/dev/null; do sleep 1; done\n"
            f'rm -rf "{app}" && mv "{newapp}" "{app}"\n'
            f'xattr -dr com.apple.quarantine "{app}" 2>/dev/null\n'
            f'open "{app}"\n', encoding="utf-8")
        os.chmod(sh, 0o755)
        subprocess.Popen(["/bin/sh", str(sh)], start_new_session=True)
