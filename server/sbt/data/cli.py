"""데이터 관리 명령.

  python -m sbt.data.cli demo                      # 가상 데이터 생성 + 빌드
  python -m sbt.data.cli kr-collect --start 2010-01-01   # KRX 원본 수집 (이어받기 지원)
  python -m sbt.data.cli kr-update                 # 최근 며칠 갱신 + 빌드 (매일 자동 실행용)
  python -m sbt.data.cli research --save 5          # 여러 전략 유형을 한꺼번에 돌려 순위 (약 10~30분)
  python -m sbt.data.cli research2                 # 2차: 급락 반등 정밀 점검 + 신고가 시장 필터
  python -m sbt.data.cli dart-collect               # DART 재무(매출·영업이익·순이익) 2015~ 받기 (키는 앱 설정에서)
  python -m sbt.data.cli growth-test                # 매출 꾸준히 느는 코스피 상위 100 회사: 주가와의 관계, 언제 사고 팔지
  python -m sbt.data.cli profit-test                # 영업이익 증익·가속·흑자전환 공시 뒤 주가 (상위 100 / 101~300위)
  python -m sbt.data.cli third-touch                # 전고점 세 번째 돌파: 얼마나 먹나 (시총대별)
  python -m sbt.data.cli top30-patterns             # 코스피 시총 30위권 단타: 차트 패턴별 성적
  python -m sbt.data.cli bb-box                     # 볼린저 밴드 박스권: 하단 매수 → 중심 반·상단 반 / 전저점+하단 → +5·10%
  python -m sbt.data.cli rsi2-video                 # 래리 코너스 RSI(2) 영상 그대로 (종가 매수 · 5일선 위 종가 매도)
  python -m sbt.data.cli close-bet                  # 종가 베팅: 그림 조건 + 조합 찾기 (과거에 고르고 2021~ 확인)
  python -m sbt.data.cli open30-fetch [--top 300]   # 개장 후 30분 검증용 키움 5분봉 받기 (저녁 8시 뒤·일요일)
  python -m sbt.data.cli open30-test                # 개장 후 30분 규칙 검증
  python -m sbt.data.cli bigcap-240                 # 대형주 240일선 첫 터치 계좌 (우연인지 · 지금 앱에 더하면)
  python -m sbt.data.cli dip-support                # 고점 −20/30/40% · 120/240일선 첫 터치 반등
  python -m sbt.data.cli rsi-bb                     # RSI 30 회복 매수 (볼린저 하단 · 240일선 아래 · 역배열 · 시총대)
  python -m sbt.data.cli bull-dip                   # 상승장 전용 단타 후보 (v2b 쉬는 동안)
  python -m sbt.data.cli v2b-freq                   # v2b 매수 기회 빈도 · 상승장/하락장
  python -m sbt.data.cli laoer-test                 # 라오어 무한매수 · VR 근사 (TQQQ·SOXL·KODEX)
  python -m sbt.data.cli split-test                 # v2b 분할 매수 · 분할 매도 비교
  python -m sbt.data.cli idle-test                  # v2b 노는 돈 지수 ETF · 주도주 계좌 다시 확인
  python -m sbt.data.cli top30-fear                 # 코스피 시총 30위권 급락 × 공포 구간
  python -m sbt.data.cli watchdog                   # 장중 자동 매매가 멈췄으면 휴대폰 알림 (타이머가 2분마다)
  python -m sbt.data.cli fill-test                  # v2b 체결 현실성: 슬리피지 · 주문 크기 · 최소 거래대금
  python -m sbt.data.cli v2b-target                 # v2b 목표가를 날이 지날수록 낮추면 (3일째 5%·4일째 3% 등)
  python -m sbt.data.cli dart-events               # DART 공시 사건(자사주 매입·임원·주요주주 매매·잠정 실적) 받기, 이어받기
  python -m sbt.data.cli disclosure-test            # 자사주 매입·임원 매수 공시 뒤에 사면 주가가 더 갈까
  python -m sbt.data.cli accel-fast                 # 실적 가속을 잠정 실적 공시 날에 사면 얼마나 나아질까
  python -m sbt.data.cli us-v2b                     # 미국판 v2b (미국 전 종목, 생존 편향 주의) + 국장 v2b 와의 관계
  python -m sbt.data.cli accel-plan                 # 실적 가속 중형주 계좌 다듬기 + v2b 와 같은 계좌 vs 따로
  python -m sbt.data.cli bull-plan                  # 대상승장 계좌: 코스피 200일선 · 주도주 + 종목 정리 규칙 · 섞기
  python -m sbt.data.cli leader-test                # v2b 대형주 빼기 · 대형주 신고가 더하기 · 주도주 계좌(코스피 상위 100 모멘텀)
  python -m sbt.data.cli box-test                   # 박스피 점검: 코스피 시총 상위 100 vs 나머지, 박스장에서 통하는 전략
  python -m sbt.data.cli auto-report                # 키움 모의투자 자동 매매 성적표 (기대치 vs 실제)
  python -m sbt.data.cli qld-test                   # 미국: QLD(나스닥100 2배) 매일 1만원 적립, 시작 해마다 vs QQQ
  python -m sbt.data.cli qld-rule                   # 미국: QLD 5천원 + 비중 25% 상한 규칙 (VOO 1.5만 + QQQ 1만과 함께)
  python -m sbt.data.cli qld-dip                    # 미국: QLD 가 평단보다 싸면 1만·2만으로 더 사기 vs 그 돈을 VOO 로
  python -m sbt.data.cli crypto-test                # 코인: 비트코인·이더리움·리플·솔라나 매일 적립 vs VOO
  python -m sbt.data.cli btc-dip                    # 코인: 비트코인 쌀 때 더 사기 규칙 · 미국 주식과 비트코인의 관계
  python -m sbt.data.cli ecos-update                # 한국은행 ECOS: 서울 아파트값·기준금리·코스피(월) 받기 (키는 앱 설정에서)
  python -m sbt.data.cli apt-test                   # 서울 아파트값 · 코스피 · 기준금리 관계
  python -m sbt.data.cli fred-update                # FRED 경제 지표 받기 (평소엔 us-update 때 자동, 키는 앱 설정에서)
  python -m sbt.data.cli macro-test                 # 경제 지표(금리차·신용 스프레드·실업률·금리 인상기)로 위험한 때 피하기
  python -m sbt.data.cli us-map                     # 미국 시총 지도 만들기 (평소엔 us-update 때 자동)
  python -m sbt.data.cli us-test                    # 미국: VOO 매일 적립 · SPY/QQQ 월적립 · 무한매수법(TQQQ) 검증
  python -m sbt.data.cli size-test                  # v2b 1회 금액: 고정 vs 계좌 비율 (연 수익·낙폭·연속 손실·노는 돈)
  python -m sbt.data.cli bunt-test                  # 중간값 번트: 목표 +2.5%, 손절 = 장대양봉 저가, 갭상승 3%↑ 제외
  python -m sbt.data.cli mid-test                   # 중간값 전략 살리기 (목표·손절·시장 조건·지정가 바꿔 비교)
  python -m sbt.data.cli trend-test                 # 신고가 추세 다듬기 + v2b·중간값과 5천만 계좌로 합쳐 굴리기
  python -m sbt.data.cli bear-test                  # 하락장 전략 후보 비교 (약세장 해 따로)
  python -m sbt.data.cli bull-test                  # 상승장 전략 후보 비교 (강세장 해 따로)
  python -m sbt.data.cli breadth-test               # v2b 시장 하락 조건: 지수 vs 상승비율·동일가중 비교
  python -m sbt.data.cli recommend --save          # 지수 조건을 붙인 추천 전략 검증 + 전략 탭에 저장
  python -m sbt.data.cli rank                      # 하루 신호가 많을 때 고르는 순서 비교 (급락 반등 v2b, 하루 5종목·1회 500만원)
  python -m sbt.data.cli kr-evening                # 오늘 국내 시세 임시 갱신: 15:31~16:00 키움, 그 뒤엔 야후 (다음 날 아침 공식 값으로 교체)
  python -m sbt.data.cli kr-build                  # 원본 → prices.parquet
  python -m sbt.data.cli us-collect                # 미국 전 종목 첫 수집 (야후)
  python -m sbt.data.cli us-update                 # 미국 최근 한 달 갱신 + 빌드 (매일 자동 실행용)
  python -m sbt.data.cli index-update             # 지수(코스피·코스닥·S&P 500·나스닥) 갱신
  python -m sbt.data.cli check --code 005930       # 특정 종목 최근 가격 출력 (증권사 차트와 대조용)
  python -m sbt.data.cli check --dataset us --code AAPL
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys

import pandas as pd

from .. import config, krx_status
from . import build, indices, kiwoom_kr, krx, krx_web, synthetic, us, yahoo_kr



def _ohlc(keys: list[str]) -> None:
    """시장 탭 지수 차트용 일봉(시가·고가·저가)을 야후에서 다시 받는다. 실패해도 넘어간다
    (예전엔 index-update 때만 받아, 최근 며칠이 종가만 있는 납작한 봉으로 보였음)."""
    try:
        indices.update_ohlc(keys=keys)
    except Exception as e:  # noqa: BLE001
        print(f"지수 일봉 갱신 실패: {e}")

def main(argv: list[str] | None = None) -> None:
    # tee·로그 파일로 보낼 때도 진행 상황이 바로 보이게
    sys.stdout.reconfigure(line_buffering=True)
    ap = argparse.ArgumentParser(prog="sbt.data.cli")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("demo")
    c = sub.add_parser("kr-collect")
    c.add_argument("--start", default="2010-01-01")
    c.add_argument("--end", default=None)
    c.add_argument("--max-calls", type=int, default=9000)
    u = sub.add_parser("kr-update")
    u.add_argument("--days", type=int, default=10, help="최근 n일은 다시 받아 덮어씀 (정정 반영)")
    sub.add_parser("kr-build")
    uc = sub.add_parser("us-collect")
    uc.add_argument("--start", default="2010-01-01")
    uc.add_argument("--refetch", action="store_true", help="이미 받은 종목도 다시 받기")
    sub.add_parser("us-update")
    sub.add_parser("us-build")
    sub.add_parser("index-update")
    sub.add_parser("kr-evening")
    rk = sub.add_parser("rank")
    rk.add_argument("--dataset", default="kr")
    rk.add_argument("--per", type=float, default=5_000_000, help="1회 매수금(원)")
    rk.add_argument("--daily", type=int, default=5, help="하루 최대 종목 수")
    rk.add_argument("--capital", default="50000000,100000000", help="자본(원), 쉼표로 여러 개")
    ar = sub.add_parser("auto-report")
    ar.add_argument("--dataset", default="kr")
    sub.add_parser("us-test")
    sub.add_parser("us-map")
    sub.add_parser("crypto-test")
    sub.add_parser("btc-dip")
    sub.add_parser("fred-update")
    sub.add_parser("ecos-update")
    sub.add_parser("apt-test")
    sub.add_parser("macro-test")
    sub.add_parser("qld-test")
    sub.add_parser("qld-rule")
    sub.add_parser("qld-dip")
    dc = sub.add_parser("dart-collect")
    dc.add_argument("--start", type=int, default=2015)
    gt = sub.add_parser("growth-test")
    gt.add_argument("--dataset", default="kr")
    pt = sub.add_parser("profit-test")
    pt.add_argument("--dataset", default="kr")
    sub.add_parser("dart-events")
    sub.add_parser("watchdog")
    tt3 = sub.add_parser("third-touch")
    tt3.add_argument("--dataset", default="kr")
    t30 = sub.add_parser("top30-patterns")
    t30.add_argument("--dataset", default="kr")
    ie = sub.add_parser("idle-exit")
    ie.add_argument("--dataset", default="kr")
    im = sub.add_parser("idle-ma")
    im.add_argument("--dataset", default="kr")
    bb = sub.add_parser("bb-box")
    bb.add_argument("--dataset", default="kr")
    rv = sub.add_parser("rsi2-video")
    rv.add_argument("--dataset", default="kr")
    cb = sub.add_parser("close-bet")
    cb.add_argument("--dataset", default="kr")
    of = sub.add_parser("open30-fetch")
    of.add_argument("--top", type=int, default=300)
    of.add_argument("--force", action="store_true")
    sub.add_parser("open30-test")
    bc = sub.add_parser("bigcap-240")
    bc.add_argument("--dataset", default="kr")
    ds_ = sub.add_parser("dip-support")
    ds_.add_argument("--dataset", default="kr")
    rb = sub.add_parser("rsi-bb")
    rb.add_argument("--dataset", default="kr")
    bd = sub.add_parser("bull-dip")
    bd.add_argument("--dataset", default="kr")
    vf = sub.add_parser("v2b-freq")
    vf.add_argument("--dataset", default="kr")
    lt = sub.add_parser("laoer-test")
    lt.add_argument("--dataset", default="kr")
    st = sub.add_parser("split-test")
    st.add_argument("--dataset", default="kr")
    it = sub.add_parser("idle-test")
    it.add_argument("--dataset", default="kr")
    t30f = sub.add_parser("top30-fear")
    t30f.add_argument("--dataset", default="kr")
    ft = sub.add_parser("fill-test")
    ft.add_argument("--dataset", default="kr")
    vt = sub.add_parser("v2b-target")
    vt.add_argument("--dataset", default="kr")
    sub.add_parser("us-v2b")
    dt_ = sub.add_parser("disclosure-test")
    dt_.add_argument("--dataset", default="kr")
    af = sub.add_parser("accel-fast")
    af.add_argument("--dataset", default="kr")
    acp = sub.add_parser("accel-plan")
    acp.add_argument("--dataset", default="kr")
    bp = sub.add_parser("bull-plan")
    bp.add_argument("--dataset", default="kr")
    ld = sub.add_parser("leader-test")
    ld.add_argument("--dataset", default="kr")
    bx = sub.add_parser("box-test")
    bx.add_argument("--dataset", default="kr")
    sz = sub.add_parser("size-test")
    sz.add_argument("--dataset", default="kr")
    bu = sub.add_parser("bunt-test")
    bu.add_argument("--dataset", default="kr")
    mt = sub.add_parser("mid-test")
    mt.add_argument("--dataset", default="kr")
    tc = sub.add_parser("trend-check")
    tc.add_argument("--dataset", default="kr")
    tt = sub.add_parser("trend-test")
    tt.add_argument("--dataset", default="kr")
    br = sub.add_parser("bear-test")
    br.add_argument("--dataset", default="kr")
    bl = sub.add_parser("bull-test")
    bl.add_argument("--dataset", default="kr")
    bt = sub.add_parser("breadth-test")
    bt.add_argument("--dataset", default="kr")
    rc = sub.add_parser("recommend")
    rc.add_argument("--dataset", default="kr")
    rc.add_argument("--save", action="store_true", help="앱 '전략' 탭에 저장")
    r2 = sub.add_parser("research2")
    r2.add_argument("--dataset", default="kr")
    rs = sub.add_parser("research")
    rs.add_argument("--dataset", default="kr")
    rs.add_argument("--markets", default="코스피,코스닥", help="예: 코스피 또는 코스피,코스닥")
    rs.add_argument("--save", type=int, default=0, help="상위 n개를 앱 '전략' 탭에 저장")
    yt = sub.add_parser("kr-yahoo-test")
    yt.add_argument("--date", default=None, help="YYYY-MM-DD (기본: 오늘)")
    yt.add_argument("--n", type=int, default=300, help="비교할 종목 수")
    wt = sub.add_parser("kr-web-test")
    wt.add_argument("--date", default=None, help="YYYY-MM-DD (기본: 오늘)")
    k = sub.add_parser("check")
    k.add_argument("--dataset", default="kr")
    k.add_argument("--code", required=True)
    k.add_argument("--n", type=int, default=15)
    a = ap.parse_args(argv)

    if a.cmd == "demo":
        root = config.dataset_dir("demo")
        synthetic.write(root)
        build.build(root)
    elif a.cmd == "kr-collect":
        root = config.dataset_dir("kr")
        end = dt.date.fromisoformat(a.end) if a.end else dt.date.today()
        krx.collect(root, dt.date.fromisoformat(a.start), end, config.KRX_API_KEY, a.max_calls)
    elif a.cmd == "kr-update":
        root = config.dataset_dir("kr")
        today = dt.date.today()
        m = krx.load_manifest(root)
        start = min(dt.date.fromisoformat(max(m)) if m else today, today - dt.timedelta(days=a.days))
        try:
            n = krx.collect(root, start, today, config.KRX_API_KEY, refetch_recent_days=a.days)
        except krx.KrxError as e:
            krx_status.record_error("stock", str(e), krx.is_auth_error(e))
            raise
        krx_status.record_ok("stock")
        print(f"새로 저장 {n}일")
        yahoo_kr.clear_if_official(root)
        build.build(root)
        try:
            indices.update_kr(config.KRX_API_KEY)
        except Exception as e:  # noqa: BLE001 — 지수는 실패해도 종목 갱신에는 영향 없음
            print(f"한국 지수: {e}")
        _ohlc(["KOSPI", "KOSDAQ"])
        from .. import pulse
        pulse.update_fear()  # VIX·VKOSPI (실패해도 넘어감)
        from . import ecos
        if ecos.view()["saved"] and not str(ecos.meta().get("updated", "")).startswith(dt.date.today().isoformat()):
            try:
                ecos.update()  # 서울 아파트·기준금리 (하루 한 번)
            except Exception as e:  # noqa: BLE001
                print(f"ECOS 갱신 실패: {e}")
    elif a.cmd == "kr-build":
        build.build(config.dataset_dir("kr"))
    elif a.cmd == "us-collect":
        root = config.dataset_dir("us")
        us.collect(root, a.start, a.refetch)
        us.build(root)
    elif a.cmd == "us-update":
        root = config.dataset_dir("us")
        us.update(root)
        us.build(root)
        try:
            indices.update_us()
        except Exception as e:  # noqa: BLE001
            print(f"미국 지수 갱신 실패: {e}")
        _ohlc(["SP500", "NASDAQ"])
        from .. import pulse
        pulse.update_fear()
        try:
            pulse.build_us_map(root)
        except Exception as e:  # noqa: BLE001
            print(f"미국 시총 지도 실패: {e}")
        from . import fred
        if fred.view()["saved"]:
            try:
                fred.update()
            except Exception as e:  # noqa: BLE001
                print(f"FRED 갱신 실패: {e}")
    elif a.cmd == "us-build":
        us.build(config.dataset_dir("us"))
    elif a.cmd == "rank":
        from .. import research4
        research4.run(a.dataset, a.per, a.daily, tuple(float(x) for x in a.capital.split(",") if x.strip()))
    elif a.cmd == "auto-report":
        from .. import autoreport
        autoreport.run(a.dataset)
    elif a.cmd == "ecos-update":
        from . import ecos
        ecos.run_update()
    elif a.cmd == "apt-test":
        from .. import research27
        research27.run()
    elif a.cmd == "fred-update":
        from . import fred
        fred.run_update()
    elif a.cmd == "macro-test":
        from .. import research22
        research22.run()
    elif a.cmd == "btc-dip":
        from .. import research21
        research21.run()
    elif a.cmd == "crypto-test":
        from .. import research20
        research20.run()
    elif a.cmd == "us-map":
        from .. import pulse
        pulse.build_us_map(config.dataset_dir("us"))
    elif a.cmd == "us-test":
        from .. import research11
        research11.run()
    elif a.cmd == "qld-test":
        from .. import research12
        research12.run()
    elif a.cmd == "qld-rule":
        from .. import research13
        research13.run()
    elif a.cmd == "dart-collect":
        from . import dart
        dart.run_collect(a.start)
    elif a.cmd == "growth-test":
        from .. import research17
        research17.run(a.dataset)
    elif a.cmd == "profit-test":
        from .. import research18
        research18.run(a.dataset)
    elif a.cmd == "third-touch":
        from .. import research28
        research28.run(a.dataset)
    elif a.cmd == "top30-patterns":
        from .. import research30
        research30.run(a.dataset)
    elif a.cmd == "idle-exit":
        from .. import research32
        research32.run_exit(a.dataset)
    elif a.cmd == "idle-ma":
        from .. import research32
        research32.run_ma(a.dataset)
    elif a.cmd == "bb-box":
        from .. import research42
        research42.run(a.dataset)
    elif a.cmd == "rsi2-video":
        from .. import research41
        research41.run(a.dataset)
    elif a.cmd == "close-bet":
        from .. import research40
        research40.run(a.dataset)
    elif a.cmd == "open30-fetch":
        from .. import research39
        research39.fetch(a.top, a.force)
    elif a.cmd == "open30-test":
        from .. import research39
        research39.analyze()
    elif a.cmd == "bigcap-240":
        from .. import research38
        research38.run(a.dataset)
    elif a.cmd == "dip-support":
        from .. import research37
        research37.run(a.dataset)
    elif a.cmd == "rsi-bb":
        from .. import research36
        research36.run(a.dataset)
    elif a.cmd == "bull-dip":
        from .. import research35
        research35.run(a.dataset)
    elif a.cmd == "v2b-freq":
        from .. import research33
        research33.run_freq(a.dataset)
    elif a.cmd == "laoer-test":
        from .. import research34
        research34.run(a.dataset)
    elif a.cmd == "split-test":
        from .. import research33
        research33.run(a.dataset)
    elif a.cmd == "idle-test":
        from .. import research32
        research32.run(a.dataset)
    elif a.cmd == "top30-fear":
        from .. import research31
        research31.run(a.dataset)
    elif a.cmd == "fill-test":
        from .. import research29
        research29.run(a.dataset)
    elif a.cmd == "v2b-target":
        from .. import research26
        research26.run(a.dataset)
    elif a.cmd == "watchdog":
        from .. import watchdog
        watchdog.run()
    elif a.cmd == "dart-events":
        from . import dart_events
        dart_events.run_collect()
    elif a.cmd == "us-v2b":
        from .. import research23
        research23.run()
    elif a.cmd == "disclosure-test":
        from .. import research24
        research24.run(a.dataset)
    elif a.cmd == "accel-fast":
        from .. import research25
        research25.run(a.dataset)
    elif a.cmd == "accel-plan":
        from .. import research19
        research19.run(a.dataset)
    elif a.cmd == "bull-plan":
        from .. import research16
        research16.run(a.dataset)
    elif a.cmd == "leader-test":
        from .. import research15
        research15.run(a.dataset)
    elif a.cmd == "box-test":
        from .. import research14
        research14.run(a.dataset)
    elif a.cmd == "qld-dip":
        from .. import research13
        research13.run_dip()
    elif a.cmd == "size-test":
        from .. import research10
        research10.run(a.dataset)
    elif a.cmd == "bunt-test":
        from .. import research9
        research9.run(a.dataset)
    elif a.cmd == "mid-test":
        from .. import research8
        research8.run(a.dataset)
    elif a.cmd == "trend-check":
        from .. import research7
        research7.run_check(a.dataset)
    elif a.cmd == "trend-test":
        from .. import research7
        research7.run(a.dataset)
    elif a.cmd in ("bear-test", "bull-test"):
        from .. import research6
        research6.run(a.dataset, "bear" if a.cmd == "bear-test" else "bull")
    elif a.cmd == "breadth-test":
        from .. import research5
        research5.run(a.dataset)
    elif a.cmd == "recommend":
        from .. import research3
        research3.run(a.dataset, a.save)
    elif a.cmd == "research2":
        from .. import research2
        research2.run(a.dataset)
    elif a.cmd == "research":
        from .. import research
        research.run(a.dataset, [m.strip() for m in a.markets.split(",") if m.strip()], a.save)
    elif a.cmd == "kr-evening":
        root = config.dataset_dir("kr")
        today = dt.date.today()
        _ohlc(["KOSPI", "KOSDAQ"])  # 시장 탭 지수 차트의 시가·고가·저가 (매번, 가볍다)
        if kiwoom_kr.today_src(root, today) in ("official", "kiwoom"):
            print(f"{today} 이미 {'공식' if kiwoom_kr.today_src(root, today) == 'official' else '키움'} 자료가 있어 건너뜁니다")
            return
        # 1) 키움 (15:31~16:00, 거래소 값 그대로) → 2) 안 되면 야후 (16:40·18:10·20:10)
        try:
            if kiwoom_kr.update_today(root):
                build.build(root)
                return
        except Exception as e:  # noqa: BLE001 — 키움이 안 되면 야후로
            print(f"키움 종가 실패: {e} → 야후로")
        try:
            indices.update_kr_evening()
            indices.update_ohlc(keys=["KOSPI", "KOSDAQ"])
        except Exception as e:  # noqa: BLE001 — 지수 실패해도 종목 갱신은 진행
            print(f"지수 저녁 갱신 실패: {e}")
        if yahoo_kr.update_today(root):
            build.build(root)
    elif a.cmd == "kr-yahoo-test":
        yahoo_kr.test(dt.date.fromisoformat(a.date) if a.date else dt.date.today(), a.n)
    elif a.cmd == "kr-web-test":
        krx_web.test(dt.date.fromisoformat(a.date) if a.date else dt.date.today())
    elif a.cmd == "index-update":
        indices.update()
    elif a.cmd == "check":
        p = config.dataset_dir(a.dataset) / "prices.parquet"
        df = pd.read_parquet(p, filters=[("code", "==", a.code)]).sort_values("date").tail(a.n)
        with pd.option_context("display.width", 200, "display.max_columns", 20):
            print(df.to_string(index=False))
        meta = config.dataset_dir(a.dataset) / "meta.json"
        if meta.exists():
            print(json.dumps(json.loads(meta.read_text()), ensure_ascii=False))


if __name__ == "__main__":
    main()
