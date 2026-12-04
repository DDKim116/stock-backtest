"""환경 변수 기반 설정."""
from __future__ import annotations

import os
from pathlib import Path


def _load_dotenv() -> None:
    """저장소의 .env 를 읽어 아직 없는 환경 변수만 채운다 (systemd 는 EnvironmentFile 로 이미 넣어 줌).
    Termius 에서 손으로 python -m sbt... 를 돌릴 때도 KRX 키 등이 비지 않게 한다. 값은 출력하지 않는다."""
    if os.environ.get("SBT_NO_DOTENV"):
        return
    p = Path(__file__).resolve().parents[2] / ".env"
    try:
        lines = p.read_text().splitlines()
    except OSError:
        return
    for ln in lines:
        ln = ln.strip()
        if not ln or ln.startswith("#") or "=" not in ln:
            continue
        k, v = ln.split("=", 1)
        k = k.strip().removeprefix("export ").strip()
        v = v.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"":
            v = v[1:-1]
        if k and k not in os.environ:
            os.environ[k] = v


_load_dotenv()

# 가격 데이터 루트. 시장별 하위 폴더(kr, us, demo)를 가진다.
DATA_DIR = Path(os.environ.get("SBT_DATA_DIR", Path(__file__).resolve().parents[2] / "data"))

# KRX 정보데이터시스템 OpenAPI 인증키 (openapi.krx.co.kr 에서 발급)
KRX_API_KEY = os.environ.get("KRX_API_KEY", "")

# 웹앱 로그인 비밀번호 (단일 사용자). 비어 있으면 인증 없이 동작(로컬 개발용).
APP_PASSWORD = os.environ.get("SBT_PASSWORD", "")

# 기본으로 사용할 데이터셋 이름 (kr | demo)
DEFAULT_DATASET = os.environ.get("SBT_DATASET", "kr")


def dataset_dir(name: str) -> Path:
    return DATA_DIR / name
