@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

rem AI 라이브러리(onnxruntime)는 Python 3.11~3.14에서만 설치돼요. 설치된 것 중 맞는 버전을 찾아 씁니다.
set "PY="
for %%V in (3.12 3.13 3.11 3.14) do (
  if not defined PY (
    py -%%V -c "import sys" >nul 2>&1 && set "PY=py -%%V"
  )
)
if not defined PY python -c "import sys; sys.exit(0 if (3,11) <= sys.version_info[:2] <= (3,14) else 1)" >nul 2>&1 && set "PY=python"
if not defined PY (
  echo.
  echo [!] Python 3.12가 필요해요. 지금 컴퓨터에는 맞는 버전이 없어요.
  echo     1^) https://www.python.org/downloads/release/python-31210/ 에서
  echo        "Windows installer ^(64-bit^)"를 받아 설치하세요. "Add python.exe to PATH" 체크.
  echo     2^) 지금 깔려 있는 다른 버전 파이썬은 지우지 않아도 돼요.
  echo     3^) 설치 후 이 파일을 다시 더블클릭하세요.
  echo.
  pause
  exit /b 1
)
echo 사용할 파이썬: %PY%

echo [1/3] 빌드용 환경 만드는 중...
if not exist ".venv\Scripts\python.exe" (
  %PY% -m venv .venv || goto :err
)
set "VPY=.venv\Scripts\python.exe"
echo [2/3] 필요한 라이브러리 설치 중... (처음엔 몇 분 걸려요)
"%VPY%" -m pip install --upgrade pip >nul
"%VPY%" -m pip install -r requirements.txt pyinstaller || goto :err
echo [3/3] 실행 파일 만드는 중... (몇 분 걸려요)
"%VPY%" -m PyInstaller --onefile --noconfirm --windowed --name VideoAuto_Jun --add-data "haarcascade_frontalface_default.xml:." --add-data "haarcascade_eye.xml:." --add-data "clip_vision.onnx:." --add-data "clip_prompts.json:." --add-data "face_detect_yunet.onnx:." --add-data "face_recog_sface.onnx:." --collect-binaries onnxruntime --collect-binaries imageio_ffmpeg --collect-data customtkinter --add-data "fonts:fonts" gui.py || goto :err
echo.
echo 완료! dist 폴더의 VideoAuto_Jun.exe 를 나눠주면 됩니다.
start "" dist
pause
exit /b 0
:err
echo.
echo 빌드 실패 - 위 메시지를 캡처해서 보내 주세요.
pause
exit /b 1
