#!/bin/bash
# 더블클릭하면 맥용 앱(VideoAuto_Jun.app)을 만듭니다. python.org에서 받은 Python 3 필요.
set -e
cd "$(dirname "$0")"
echo "[1/2] 준비 중..."
PY=""
for v in 3.12 3.13 3.11 3.14; do
  if command -v python$v >/dev/null 2>&1; then PY=python$v; break; fi
done
if [ -z "$PY" ]; then
  echo "[!] Python 3.12가 필요해요 (AI 라이브러리가 3.11~3.14만 지원). python.org에서 3.12를 설치한 뒤 다시 실행하세요."
  read -n 1; exit 1
fi
echo "사용할 파이썬: $PY"
[ -x .venv/bin/python ] || $PY -m venv .venv
source .venv/bin/activate
pip install -q -r requirements.txt pyinstaller
echo "[2/2] 앱 만드는 중... (몇 분 걸려요)"
pyinstaller --noconfirm --windowed --name VideoAuto_Jun --add-data "haarcascade_frontalface_default.xml:." --add-data "haarcascade_eye.xml:." --add-data "clip_vision.onnx:." --add-data "clip_prompts.json:." --add-data "face_detect_yunet.onnx:." --add-data "face_recog_sface.onnx:." --collect-binaries onnxruntime --collect-binaries imageio_ffmpeg --collect-data customtkinter --add-data "fonts:fonts" gui.py
echo "완료! dist 폴더에 VideoAuto_Jun.app 이 생겼어요."
open dist
