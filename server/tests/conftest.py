import os

os.environ.setdefault("SBT_NO_DOTENV", "1")  # 시험은 서버의 실제 .env(비밀번호·키)를 읽지 않는다

os.environ.setdefault("SBT_PUSH_LOOP", "0")  # 시험 중에는 알림 확인 스레드를 띄우지 않는다
os.environ.setdefault("SBT_AUTO_LOOP", "0")
