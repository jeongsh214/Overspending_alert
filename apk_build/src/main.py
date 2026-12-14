"""덜씀(과소비 방지 앱) — Flet 모바일 UI.

조사 모델(collector.api) ↔ 분석 모델(analysis_module) ↔ UI 를 연결한다.
- 거래 등록·수정·삭제: collector.api 의 실제 함수 호출 → DB/CSV 저장
- 저장 후 collector 가 analysis_module.analyze 콜백 호출 → on_ui_update 로 화면 자동 갱신
- 화면 데이터: analysis_module.get_ui_data()
실행: py -m flet run main.py
"""

import asyncio
import calendar
import json
import math
import os
import sqlite3
import sys
import threading
import traceback
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import flet as ft
import flet.canvas as cv

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

# 안드로이드: 앱 내부 폴더는 읽기 전용이므로 Flet이 주는 쓰기 가능 저장소를 쓴다.
# 윈도우 PC: 환경 변수가 없으면 기존처럼 프로젝트 폴더를 쓴다.
STORAGE_ROOT = Path(os.getenv("FLET_APP_STORAGE_DATA") or BASE_DIR)
DATA_DIR = STORAGE_ROOT / "local_data"  # 조사 모델 원장(DB·CSV)
ANALYSIS_DIR = STORAGE_ROOT / "simple_analysis_data"  # 분석 모델 결과
ANALYSIS_SOURCE_DIR = STORAGE_ROOT / "analysis_source"  # 분석 모델이 읽는 변환 CSV
SETTINGS_PATH = STORAGE_ROOT / "app_settings.json"  # 앱 설정(목표 예산)
ALERTS_PATH = STORAGE_ROOT / "alerts.json"  # 알림함(지출·경고 알림, 30일 보관)
GUIDE_PATH = STORAGE_ROOT / "first_run_guide.json"  # 첫 설치 안내 {"done": 권한을 모두 허용했거나 업데이트 설치}
DUTCH_PATH = STORAGE_ROOT / "dutch_pay.json"  # 더치페이 정보 {거래번호: {"people": 인원, "share": 내 부담액 또는 null}}
DEFAULT_BUDGET = 1_000_000
MAX_MONEY = 1_000_000_000_000  # 예산·금액 칸에 적을 수 있는 가장 큰 값(1조원). 너무 큰 수는 화면 계산이 깨진다
KST = timezone(timedelta(hours=9))

IMPORT_ERROR = None
try:
    from collector import api
    import analysis_module
    import alarm_module  # 예산·반복 결제 경고(조원 모듈)
    import alarm_store_module  # 경고 기록(조원 모듈)
    import alert_log  # 알림함 기록
    from android_notifications import NotificationCollector  # 결제 알림 자동 수집
except Exception:  # 의존 패키지 미설치 등
    api = None
    analysis_module = None
    alarm_module = None
    alarm_store_module = None
    alert_log = None
    NotificationCollector = None
    IMPORT_ERROR = traceback.format_exc()

# ── 수집 CSV → 분석 모델용 CSV 변환 ──────────────────────────
# 수집 모델 CSV(collector/export_csv.py, 12열)에는 분석 모델(analysis_module.make_row)이
# 읽는 열 일부가 없다. 두 모듈은 고치지 않고, 열을 채운 CSV를 따로 만든다.
#  - 원결제액·가맹점: 수집 DB의 amount·merchant를 결제 번호(tx_id)로 붙인다.
#  - 할부 개월수: 수집 DB에 칸이 없어 빈칸으로 둔다.
_EXTRA_COLUMNS = ["원결제액", "가맹점", "할부 개월수"]


# ── 더치페이 ────────────────────────────────────────────────
# 수집 모듈의 원장(budget.db)에는 결제 원금을 그대로 두고, 앱 쪽 파일에 인원·내 부담액만 적는다.
# 분석용 CSV를 만들 때 "원금 - 내 부담액"을 '부분 취소 금액'에 더해, 분석·예산·경고가 내 부담액만 지출로 센다.
ANALYSIS_LOCK = threading.RLock()  # 결제 콜백과 화면(더치페이 저장)이 분석을 동시에 돌리지 않게


def load_dutch() -> dict:
    try:
        data = json.loads(DUTCH_PATH.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {tx_id: info for tx_id, info in data.items() if dutch_ok(info)}


def dutch_ok(info) -> bool:
    """더치페이 정보 1건이 읽을 수 있는 모양인지. 깨진 것만 빼고 나머지는 그대로 쓴다."""
    try:
        int(info.get("people") or 1)
        if info.get("share") is not None:
            int(info["share"])
        return all(isinstance(f, dict) for f in info.get("friends") or [])
    except (AttributeError, TypeError, ValueError, OverflowError):
        return False


def save_dutch(data: dict) -> None:
    DUTCH_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = DUTCH_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    tmp.replace(DUTCH_PATH)


def dutch_share(base: int, info: dict) -> int:
    """base: 원금(취소 금액을 뺀 실제 결제액). 직접 적은 금액이 없으면 인원수로 나눠 올림한다."""
    if base <= 0:
        return 0
    if info.get("share") is not None:
        return max(0, min(int(info["share"]), base))
    people = max(1, int(info.get("people") or 1))
    return -(-base // people)


def friend_amounts(base: int, mine: int, count: int) -> list[int]:
    """내 몫을 뺀 나머지를 친구 count명에게 나눈다. 나누어떨어지지 않으면 앞사람부터 1원씩 더."""
    if count <= 0:
        return []
    rest = max(0, base - mine)
    each, extra = divmod(rest, count)
    return [each + (1 if i < extra else 0) for i in range(count)]


def dutch_money(base: int, info: dict) -> tuple[int, int, int]:
    """(받을 돈 합계, 받은 돈, 남은 돈)"""
    friends = info.get("friends") or []
    amounts = friend_amounts(base, dutch_share(base, info), max(0, int(info.get("people") or 1) - 1))
    total = sum(amounts)
    got = sum(a for a, f in zip(amounts, friends) if f.get("received"))
    return total, got, total - got


_FRIENDLY_RULES = [
    ("pay_date", "결제일은 2026-12-11처럼 적어 주세요."),
    ("pay_time", "시각은 12:30:00처럼 적어 주세요."),
    ("invalid literal", "금액·인원은 숫자로만 적어 주세요."),
    ("정수여야", "금액은 숫자로만 적어 주세요."),
]


def friendly_text(message) -> str:
    """화면에 보이는 안내에서 거래번호(TX007, M0001 등)·영문 항목 이름·프로그램 오류 문구를 뺀다."""
    import re

    text = str(message)
    for needle, nice in _FRIENDLY_RULES:
        if needle in text:
            return nice
    text = re.sub(r"\s*\([A-Za-z_][A-Za-z0-9_]*\)", "", text)       # 가맹점명(merchant) → 가맹점명
    text = text.replace("'none'", "'없음'")
    text = re.sub(r"\s*:?\s*\b[A-Z]{1,4}[-_]?\d{2,}\b", "", text)    # TX007, M0001
    if re.search(r"[A-Za-z_]{3,}", text):                           # 남은 영문 = 프로그램 오류 문구
        head = text.split(":")[0].strip()
        if head and not re.search(r"[A-Za-z]{2,}", head):
            return f"{head}: 문제가 생겼어요. 입력한 내용을 확인해 주세요."
        return "문제가 생겼어요. 잠시 후 다시 해 주세요."
    return text.strip()


def friendly_alarm_message(message: str) -> str:
    """경고 문구에서 위험도·기준 같은 숫자 용어를 빼고 쉬운 말로 바꾼다.
    조원 모듈(alarm_module.check_risk)의 문구:
    '쇼핑(오프라인)에서 과소비가 잦았던 때와 비슷해요 (과소비 5번, 5일). 위험도 0.90 / 기준 0.45'"""
    import re

    text = str(message or "")
    m = re.match(r"\s*(.+?)에서 과소비가 잦았던 때와 비슷해요\s*\(과소비 (\d+)번, (\d+)일\)", text)
    if m:
        where, count, days = m.groups()
        return (f"{where}에서 예전에 과소비했던 때와 비슷한 상황이에요. "
                f"이 분류에서 지금까지 {days}일 동안 {count}번 과소비했어요. 이번 결제가 꼭 필요한지 확인해 보세요.")
    text = re.sub(r"\s*\.?\s*위험도\s*[\d.]+\s*(/\s*기준\s*[\d.]+)?", "", text)  # 모르는 문구여도 숫자 용어만 뺀다
    return text.strip()


def tx_base_amount(tx: dict) -> int:
    """원장 거래의 실제 결제액(원금 - 취소 금액). 전액 취소면 0."""
    if tx.get("tx_status") == "canceled":
        return 0
    return max(0, int(tx.get("amount") or 0) - int(tx.get("canceled_amount") or 0))


def guide_should_show() -> bool:
    """첫 설치 안내(앱 사용 방법)를 보여 줄지 정한다. 앱 저장소를 만들기 전에 불러야 한다.
    - 안내 기록이 있으면: 권한을 아직 다 허용하지 않았을 때만 보여 준다.
    - 기록이 없는데 예전 앱의 데이터가 있으면: 업데이트 설치이므로 보여 주지 않는다.
    - 둘 다 없으면: 새로 설치한 것이므로 보여 준다."""
    try:
        if GUIDE_PATH.exists():
            return not json.loads(GUIDE_PATH.read_text(encoding="utf-8")).get("done", False)
    except (OSError, ValueError, AttributeError):  # AttributeError: 내용이 {"done": ...} 모양이 아님
        return False
    updated = any(p.exists() for p in (DATA_DIR, ANALYSIS_DIR, SETTINGS_PATH, ALERTS_PATH, DUTCH_PATH))
    save_guide_done(updated)
    return not updated


def save_guide_done(done: bool) -> None:
    try:
        GUIDE_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = GUIDE_PATH.with_suffix(".json.tmp")
        tmp.write_text(json.dumps({"done": bool(done)}), encoding="utf-8")
        tmp.replace(GUIDE_PATH)
    except OSError:
        traceback.print_exc()


def log_csv_delay(res: dict) -> None:
    """DB에는 저장됐지만 CSV 반영이 늦어진 경우, 실제 오류를 로그에 남긴다(화면에는 '저장 실패'로 보이지 않게). (2026-12-13 추가)"""
    if res and res.get("db_saved") and res.get("csv_error"):
        print("[CSV 반영 지연]", res.get("tx_id"), res.get("csv_error"))


def build_analysis_csv():
    import csv

    ANALYSIS_SOURCE_DIR.mkdir(parents=True, exist_ok=True)
    db_rows = {t["tx_id"]: t for t in api.get_transactions(DATA_DIR)}
    dutch = load_dutch()
    rows, header = [], []
    src_csv = DATA_DIR / "budget_transactions.csv"
    if src_csv.exists():
        with open(src_csv, "r", encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            header = list(reader.fieldnames or [])
            rows = list(reader)
    tmp = ANALYSIS_SOURCE_DIR / "budget_transactions.csv.tmp"
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(header + _EXTRA_COLUMNS)
        for row in rows:
            tx = db_rows.get(row.get("결제 번호"))
            if tx is None:  # DB에서 제외된 거래 → 금액을 알 수 없으므로 넘김
                continue
            info = dutch.get(row.get("결제 번호"))
            if info and "부분 취소 금액" in row and tx.get("tx_status") != "canceled":
                base = tx_base_amount(tx)
                row = dict(row)
                row["부분 취소 금액"] = str(int(tx["amount"]) - dutch_share(base, info))
            writer.writerow([row.get(h, "") for h in header]
                            + [tx["amount"], tx["merchant"] or "", ""])
    tmp.replace(ANALYSIS_SOURCE_DIR / "budget_transactions.csv")


def on_transaction_ready(tx_id, change_type, revision):
    """수집 모델이 거래 저장 후 부르는 콜백: 변환 CSV를 새로 만든 뒤 분석 모델 analyze() 호출,
    분석이 끝나면 예산·반복 결제 경고를 확인한다."""
    with ANALYSIS_LOCK:
        build_analysis_csv()
        result = analysis_module.analyze(tx_id, change_type, revision)
        check_alarms()
        return result


def refresh_analysis():
    """원장 변경 없이 앱 쪽 정보(더치페이)만 바뀌었을 때 분석을 다시 돌린다."""
    with ANALYSIS_LOCK:
        build_analysis_csv()
        analysis_module.rebuild_all()
        check_alarms()


# ── 경고 알림(예산 50·60·70·80·90·100%, 반복 결제) ──────────────────
# 판단은 조원 모듈 alarm_module이 하고, 결과는 alarm_store_module의 listener로 받는다.
BUDGET_ALARM_LEVELS = [50, 60, 70, 80, 90, 100]


def friendly_alarm_title(alarm: dict) -> str:
    """예산 경고 제목: 조원 모듈의 '예산 70% 사용'을 '예산 70% 이상 사용하셨습니다'로 바꾼다.
    (78%를 써도 70% 단계 경고가 뜨므로 '이상'을 붙인다)"""
    title = alarm.get("제목") or "경고"
    if alarm.get("종류") == "예산":
        try:
            return f"예산 {int(alarm.get('값'))}% 이상 사용하셨습니다"
        except (TypeError, ValueError):
            pass
    return title


def write_budget_setting(value: int) -> None:
    """분석 모듈은 목표 예산을 settings.csv의 '월목표예산'에서 읽는다(소액 기준 = 예산의 1%).
    앱 설정의 목표 예산을 같은 값으로 맞춰 둔다. 다른 설정 줄은 그대로 둔다."""
    import csv

    ANALYSIS_DIR.mkdir(parents=True, exist_ok=True)
    path = ANALYSIS_DIR / "settings.csv"
    rows = []
    if path.exists():
        try:
            with open(path, "r", encoding="utf-8-sig", newline="") as f:
                rows = [r for r in csv.reader(f) if r and r[0] != "월목표예산"]
        except (UnicodeDecodeError, csv.Error):  # 깨진 파일은 옮겨 두고 새로 만든다(앱이 안 켜지지 않게)
            rows = []
            path.replace(path.with_name("settings.broken.csv"))
    rows.append(["월목표예산", str(int(value))])
    tmp = path.with_suffix(".csv.tmp")
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        csv.writer(f).writerows(rows)
    tmp.replace(path)


def check_alarms():
    """예산·반복 결제 경고 확인. 실패해도 지출 저장·분석에는 영향을 주지 않는다."""
    try:
        now = datetime.now(KST)  # 월·날짜 경계를 한국 시간으로 맞춘다
        return alarm_module.check_payments(now.strftime("%Y-%m-%d"), now.strftime("%H:%M:%S"), budget=load_budget())
    except Exception:
        traceback.print_exc()
        return None


# ── 색상(시안 기준) ──────────────────────────────────────────
BG = "#F1F4FA"
CARD = "#FFFFFF"
CARD_BORDER = "#E4E9F2"
NAVY = "#14306B"
BLUE = "#1F5BD8"
BLUE_MID = "#6E95EA"
BLUE_LIGHT = "#C5D6F8"
CHIP_BG = "#E7EEFD"
TEXT = "#111827"
SUB = "#6B7280"
PEACH = "#FFF5E8"
PEACH_BORDER = "#F6DDB5"
ORANGE = "#B45309"
DASH = "#C98A3A"
RED = "#DC2626"

CATEGORIES = ["쇼핑", "외식", "생활/마트", "교통", "의료/건강", "고정지출", "구독/여가", "게임", "도서", "미상"]
ETC = "기타"
MANUAL_CATEGORIES = [c for c in CATEGORIES if c != "미상"] + [ETC]  # 수기 지출: '미상' 대신 '기타'(직접 입력 가능)
PAY_METHODS = ["현금", "체크카드", "신용카드 일시불", "카드 할부", "신용카드 후불 결제", "계좌이체"]
NOTES = ["none", "계획된 구매", "계획 밖 구매"]  # 수집 모듈에 저장되는 값
NOTE_TEXT = {"none": "없음"}  # 화면에 보이는 글자
MANUAL_NOTE_TEXT = {"none": "미상"}  # 수기 지출 칸에 보이는 글자(저장되는 값은 그대로 none)
WEEKDAYS = ["월", "화", "수", "목", "금", "토", "일"]
CAT_ICONS = {
    "쇼핑": ft.Icons.SHOPPING_BAG_OUTLINED,
    "외식": ft.Icons.RESTAURANT_OUTLINED,
    "생활/마트": ft.Icons.STOREFRONT_OUTLINED,
    "교통": ft.Icons.DIRECTIONS_BUS_OUTLINED,
    "의료/건강": ft.Icons.LOCAL_HOSPITAL_OUTLINED,
    "고정지출": ft.Icons.EVENT_REPEAT_OUTLINED,
    "구독/여가": ft.Icons.SUBSCRIPTIONS_OUTLINED,
    "게임": ft.Icons.SPORTS_ESPORTS_OUTLINED,
    "도서": ft.Icons.MENU_BOOK_OUTLINED,
}
# 도넛 조각 색 5가지(금액이 큰 순서). 색을 구분하기 어려운 사람도 서로 다르게 보이는 조합으로 골랐다.
SEG_COLORS = [BLUE, "#F2A600", "#008A17", "#A78BFA", "#E24D8B"]
REST = "그 외"  # 상위 분류에 들지 못한 나머지 묶음(분류 '기타'와는 다르다)
REST_COLOR = "#B8C2D3"


# ── 설정 ────────────────────────────────────────────────────
def load_budget() -> int:
    try:
        value = int(json.loads(SETTINGS_PATH.read_text(encoding="utf-8")).get("budget", DEFAULT_BUDGET))
        return value if 0 < value <= MAX_MONEY else DEFAULT_BUDGET
    except (FileNotFoundError, ValueError, TypeError, AttributeError, OverflowError):
        return DEFAULT_BUDGET


def save_budget(value: int) -> None:
    tmp = SETTINGS_PATH.with_suffix(".json.tmp")  # 다 쓴 뒤 바꿔치기: 쓰는 도중 꺼져도 예전 예산이 남는다
    tmp.write_text(json.dumps({"budget": int(value)}, ensure_ascii=False), encoding="utf-8")
    tmp.replace(SETTINGS_PATH)


def check_money(amount):
    """금액이 너무 크면 ValueError."""
    if amount is not None and amount > MAX_MONEY:
        raise ValueError("금액이 너무 커요. 1조원까지만 적을 수 있어요.")
    return amount


def manual_category(choice, typed) -> str:
    """수기 지출의 분류. '기타'를 고르고 직접 적었으면 그 이름, 안 적었으면 '기타'."""
    if choice != ETC:
        return choice or ETC
    # '|'는 알람 모듈이 '분류|온라인' 구분자로 쓰므로 분류 이름에 남기지 않는다
    return " ".join(str(typed or "").replace("|", "/").split()) or ETC


# ── 데이터 헬퍼(get_ui_data 기반) ─────────────────────────────
def won(value) -> str:
    return f"{int(round(value)):,}원"


def short_won(value) -> str:
    """달력 칸처럼 좁은 곳에 쓰는 짧은 금액: 8,000 / 2만 / 1.5억 / 3.2조."""
    value = int(round(value))
    units = [("만", 10**4, 0), ("억", 10**8, 1), ("조", 10**12, 1)]
    if value < units[0][1]:
        return f"{value:,}"
    i = max(k for k, (_, size, _) in enumerate(units) if value >= size)
    shown = round(value / units[i][1], units[i][2])
    if shown >= 10_000 and i + 1 < len(units):  # 반올림으로 다음 단위가 된 경우(예: 9,999.5만 → 1억)
        i += 1
        shown = round(value / units[i][1], units[i][2])
    unit, _, digits = units[i]
    text = f"{shown:,.{digits}f}"
    if digits and text.endswith(".0"):
        text = text[:-2]
    return text + unit


def row_date(row) -> date:
    # 분석 모델의 결제일시는 시간대 없는 한국 시각("2026-12-10 10:00:00")이다.
    dt = datetime.fromisoformat(row["결제일시"])
    return dt.date() if dt.tzinfo is None else dt.astimezone(KST).date()


def spent(row) -> float:
    """취소 건 제외 실제 지출액(분석 모델 UI CSV의 '실제지출액')."""
    return row["실제지출액"] if row["결제상태"] in ("완료", "부분취소") else 0.0


def rows_between(start: date, end: date) -> list[dict]:
    """get_ui_data(today)는 기준일 포함 30일을 주므로, 구간을 30일씩 나눠 읽는다."""
    merged: dict[str, dict] = {}
    cur = end
    while cur >= start:
        data = analysis_module.get_ui_data(today=cur.isoformat())
        for row in data["recent_30_days"]:
            merged[row["거래번호"]] = row
        cur -= timedelta(days=30)
    rows = [r for r in merged.values() if start <= row_date(r) <= end]
    return sorted(rows, key=lambda r: r["결제일시"], reverse=True)


def by_day(rows) -> dict[date, float]:
    result: dict[date, float] = {}
    for r in rows:
        result[row_date(r)] = result.get(row_date(r), 0.0) + spent(r)
    return result


def category_groups(rows, top=len(SEG_COLORS)):
    """금액이 큰 top개 분류와 '그 외' 묶음. (조각 [(이름, 금액, 비율)], 합계, '그 외'에 든 분류 [(이름, 금액, 비율)])"""
    totals: dict[str, float] = {}
    for r in rows:
        if spent(r) > 0:
            totals[r["분류"] or "미상"] = totals.get(r["분류"] or "미상", 0.0) + spent(r)
    total = sum(totals.values())
    if total <= 0:
        return [], 0.0, []
    ordered = sorted(totals.items(), key=lambda kv: kv[1], reverse=True)
    head = [kv for kv in ordered if kv[0] != REST][:top]  # 직접 적은 분류가 '그 외'여도 이름이 겹치지 않게
    names = {name for name, _ in head}
    rest = [kv for kv in ordered if kv[0] not in names]
    parts = head + ([(REST, sum(v for _, v in rest))] if rest else [])
    share = lambda items: [(name, v, v / total) for name, v in items]
    return share(parts), total, share(rest)


def category_split(rows, top=len(SEG_COLORS)):
    """상위 top개 분류 + '그 외' 비율."""
    parts, total, _ = category_groups(rows, top)
    return parts, total


def part_color(index, name) -> str:
    """조각·범례 색: 순서대로 5가지, '그 외'는 회색."""
    return REST_COLOR if name == REST else SEG_COLORS[index % len(SEG_COLORS)]


def pct_text(shown, final=None) -> str:
    """퍼센트 글자. 조금이라도 썼는데 반올림하면 0%가 되는 분류는 '1% 미만'."""
    final = shown if final is None else final
    return "1% 미만" if 0 < final < 0.005 else f"{shown * 100:.0f}%"


# ── 공통 UI 조각 ─────────────────────────────────────────────
def card(content, bgcolor=CARD, border_color=CARD_BORDER, padding=18):
    return ft.Container(
        content=content,
        bgcolor=bgcolor,
        border_radius=20,
        border=ft.Border.all(1, border_color),
        padding=padding,
    )


def chip(text, on_click=None, icon=None):
    items = [ft.Text(text, size=11, color=BLUE, weight=ft.FontWeight.W_600)]
    if icon:
        items.append(ft.Icon(icon, size=14, color=BLUE))
    return ft.Container(
        content=ft.Row(items, spacing=2, tight=True),
        bgcolor=CHIP_BG,
        border_radius=12,
        padding=ft.Padding.symmetric(horizontal=10, vertical=4),
        on_click=on_click,
    )


def header(small, title, trailing=None):
    left = ft.Column(
        [
            ft.Text(small, size=12, color=BLUE, weight=ft.FontWeight.W_600),
            ft.Text(title, size=28, color=TEXT, weight=ft.FontWeight.W_800),
        ],
        spacing=0,
    )
    return ft.Row([left, trailing] if trailing else [left], alignment=ft.MainAxisAlignment.SPACE_BETWEEN)


def icon_box(icon, color=BLUE, bg=CHIP_BG, size=40):
    return ft.Container(
        content=ft.Icon(icon, size=20, color=color),
        width=size,
        height=size,
        bgcolor=bg,
        border_radius=12,
        alignment=ft.Alignment.CENTER,
    )


def warning_card(projected, budget):
    over = projected > budget
    title = "월말 예산 초과가 예상돼요" if over else "예산 안에서 소비하고 있어요"
    return card(
        ft.Column(
            [
                ft.Row(
                    [
                        icon_box(
                            ft.Icons.WARNING_AMBER_ROUNDED if over else ft.Icons.CHECK_CIRCLE_OUTLINE,
                            color=ORANGE if over else BLUE,
                            bg="#FDE9C8" if over else CHIP_BG,
                        ),
                        ft.Column(
                            [
                                ft.Text("과소비 경고" if over else "예산 점검", size=11, color=ORANGE if over else BLUE,
                                        weight=ft.FontWeight.W_700),
                                ft.Text(title, size=16, color=TEXT, weight=ft.FontWeight.W_700),
                            ],
                            spacing=0,
                        ),
                    ],
                    spacing=12,
                ),
                ft.Divider(height=18, color=PEACH_BORDER if over else CARD_BORDER),
                ft.Row(
                    [
                        ft.Column([ft.Text("월말 예상", size=11, color=SUB),
                                   ft.Text(won(projected), size=17, weight=ft.FontWeight.W_800,
                                           color=ORANGE if over else BLUE)], spacing=2, expand=True),
                        ft.Column([ft.Text("목표 예산", size=11, color=SUB),
                                   ft.Text(won(budget), size=17, weight=ft.FontWeight.W_800, color=TEXT)],
                                  spacing=2, expand=True),
                    ]
                ),
            ],
            spacing=4,
        ),
        bgcolor=PEACH if over else CARD,
        border_color=PEACH_BORDER if over else CARD_BORDER,
    )


# ── 차트(flet.canvas, 추가 패키지 없음) ────────────────────────
# 도넛 움직임 곡선: 사용자가 보낸 영상(원형 그래프가 0%→85%로 차오름)에서 잰 값을 바탕으로 한다.
# (시간 비율, 차오른 비율). 천천히 시작 → 가운데에서 확 차오름 → 끝에서 아주 천천히 멈춤. 약 1.6초.
# 영상에서 잰 점들의 들쭉날쭉함은 걸러 내고, 가운데 확 차오르는 구간은 조금 넓혀 끊겨 보이지 않게 했다.
DONUT_DURATION = 1.6
DONUT_CURVE = [
    (0.0, 0.0), (0.15, 0.03), (0.28, 0.08), (0.36, 0.15), (0.41, 0.23), (0.45, 0.42),
    (0.49, 0.68), (0.54, 0.83), (0.62, 0.91), (0.72, 0.956), (0.83, 0.982), (0.92, 0.995), (1.0, 1.0),
]
DONUT_EARLY_BOOST = 0.35  # 시작 부분만 살짝 빠르게(0이면 영상 그대로)


def _monotone_slopes(pts):
    """점들을 매끈하게 잇되 되돌아가거나 넘치지 않는 기울기(Fritsch-Carlson)."""
    n = len(pts)
    d = [(pts[i + 1][1] - pts[i][1]) / (pts[i + 1][0] - pts[i][0]) for i in range(n - 1)]
    m = [d[0]] + [0.0 if d[i - 1] * d[i] <= 0 else (d[i - 1] + d[i]) / 2 for i in range(1, n - 1)] + [d[-1]]
    for i in range(n - 1):
        if d[i] == 0:
            m[i] = m[i + 1] = 0.0
            continue
        a, b = m[i] / d[i], m[i + 1] / d[i]
        h = a * a + b * b
        if h > 9:
            k = 3 / math.sqrt(h)
            m[i], m[i + 1] = k * a * d[i], k * b * d[i]
    return m


_DONUT_SLOPES = _monotone_slopes(DONUT_CURVE)


def donut_ease(t: float) -> float:
    """시간 비율 t(0~1) → 차오른 비율. 곡선 위를 끊김 없이(속도가 갑자기 꺾이지 않게) 따라간다."""
    t = max(0.0, min(1.0, t))
    t = t + DONUT_EARLY_BOOST * t * (1 - t) ** 3  # 앞부분만 조금 당긴다(끝은 그대로 1.0)
    pts, m = DONUT_CURVE, _DONUT_SLOPES
    for i in range(len(pts) - 1):
        (x0, y0), (x1, y1) = pts[i], pts[i + 1]
        if t <= x1:
            h = x1 - x0
            u = (t - x0) / h
            h00, h10 = 2 * u**3 - 3 * u**2 + 1, u**3 - 2 * u**2 + u
            h01, h11 = -2 * u**3 + 3 * u**2, u**3 - u**2
            return max(0.0, min(1.0, h00 * y0 + h10 * h * m[i] + h01 * y1 + h11 * h * m[i + 1]))
    return 1.0


def blend_parts(old, new, t):
    """도넛 조각 비율을 old → new로 t(0~1)만큼 옮긴 목록과 조각별 색. 같은 분류는 같은 조각으로 이어진다.
    새로 생긴 분류는 0에서 차오르고, 사라진 분류는 0으로 줄어든다. 색은 끝 모양(범례)의 색을 쓴다."""
    old_r = {n: r for n, _, r in old}
    new_r = {n: r for n, _, r in new}
    names = [n for n, _, _ in new] + [n for n, _, _ in old if n not in new_r]
    colors = []
    for n in names:
        idx = [x for x, _, _ in new].index(n) if n in new_r else [x for x, _, _ in old].index(n)
        colors.append(part_color(idx, n))
    parts = [(n, 0, old_r.get(n, 0.0) * (1 - t) + new_r.get(n, 0.0) * t) for n in names]
    return parts, colors


DONUT_MIN = 0.02  # 아주 작은 분류도 보이도록 조각에 주는 가장 작은 크기(한 바퀴의 2%). 퍼센트 글자는 실제 값 그대로


def donut_sizes(ratios):
    """그릴 조각 크기. 너무 작은 조각은 DONUT_MIN까지 키우고, 그만큼 큰 조각에서 나눠 뺀다.
    (0은 그대로 0이라 없는 분류는 그리지 않는다)"""
    floors = [min(DONUT_MIN, r * 1000) for r in ratios]
    sizes = [max(r, f) for r, f in zip(ratios, floors)]
    extra = sum(sizes) - sum(ratios)
    room = sum(z - f for z, f in zip(sizes, floors))
    if extra <= 0 or room <= 0:
        return sizes
    return [z - extra * (z - f) / room for z, f in zip(sizes, floors)]


DONUT_CORNER = 6.0  # 조각 모서리를 둥글리는 정도
DONUT_TIP = 13.0  # 차오르는 동안 맨 앞 끝을 둥글리는 정도(두께의 절반 = 반원)


def donut_slice(a0, a1, color, size, stroke, c0, c1):
    """도넛 조각 하나(각도 a0~a1). 시작 끝은 c0, 앞 끝은 c1만큼 둥글다.
    둥근 부분도 a0~a1 안에 들어가서 옆 조각을 덮지 않는다. 아주 작은 조각은 그 크기에 맞춰 덜 둥글린다."""
    mid, out = size / 2, size / 2
    inn = out - stroke
    sweep = a1 - a0
    if sweep >= 2 * math.pi - 0.001:  # 한 바퀴를 다 채움: 이음매 없는 고리
        return cv.Circle(mid, mid, out - stroke / 2,
                         paint=ft.Paint(color=color, stroke_width=stroke, style=ft.PaintingStyle.STROKE))
    half = math.sin(min(sweep / 2, math.pi / 2)) * 0.98
    most = inn * half / (1 - half) if half < 0.9 else stroke / 2  # 안쪽 모서리 둘이 만나는 크기
    c0, c1 = (max(0.05, min(c, most, stroke / 2)) for c in (c0, c1))
    # 모서리 원이 차지하는 각도와, 곧은 끝이 시작되는 거리
    o0, o1 = math.asin(c0 / (out - c0)), math.asin(c1 / (out - c1))
    i0, i1 = math.asin(c0 / (inn + c0)), math.asin(c1 / (inn + c1))

    def at(angle, dist):
        return {"x": mid + dist * math.cos(angle), "y": mid + dist * math.sin(angle)}

    path = cv.Path
    return cv.Path([
        path.MoveTo(**at(a0, (inn + c0) * math.cos(i0))),
        path.LineTo(**at(a0, (out - c0) * math.cos(o0))),
        path.ArcTo(**at(a0 + o0, out), radius=c0),
        path.ArcTo(**at(a1 - o1, out), radius=out, large_arc=sweep - o0 - o1 > math.pi),
        path.ArcTo(**at(a1, (out - c1) * math.cos(o1)), radius=c1),
        path.LineTo(**at(a1, (inn + c1) * math.cos(i1))),
        path.ArcTo(**at(a1 - i1, inn), radius=c1),
        path.ArcTo(**at(a0 + i0, inn), radius=inn, large_arc=sweep - i0 - i1 > math.pi, clockwise=False),
        path.ArcTo(**at(a0, (inn + c0) * math.cos(i0)), radius=c0),
        path.Close(),
    ], paint=ft.Paint(color=color, style=ft.PaintingStyle.FILL))


def donut_shapes(parts, size=210, stroke=26, progress=1.0, colors=None):
    """도넛 그래프 도형. progress(0~1)만큼만 12시 방향부터 시계 방향으로 그린다(움직임용)."""
    r = (size - stroke) / 2
    shapes = [cv.Circle(size / 2, size / 2, r, paint=ft.Paint(color="#E3EBFB", stroke_width=stroke,
                                                            style=ft.PaintingStyle.STROKE))]
    limit = -math.pi / 2 + 2 * math.pi * max(0.0, min(1.0, progress))  # 여기까지만 그린다
    start = -math.pi / 2
    for i, ((name, _, _), ratio) in enumerate(zip(parts, donut_sizes([r for _, _, r in parts]))):
        sweep = 2 * math.pi * ratio
        gap = 0.04 if len(parts) > 1 else 0
        a0 = start + gap / 2
        end = start + sweep - gap / 2
        a1 = min(end, limit)
        if a1 > a0:
            # 차오르는 중인 앞 끝은 반원으로, 제자리에 가까워지면 다른 모서리와 같은 정도로 부드럽게 돌아온다.
            corner = DONUT_CORNER
            tip = corner + (DONUT_TIP - corner) * min(1.0, (end - a1) / 0.3)
            if len(parts) == 1:  # 한 분류뿐: 앞 끝이 시작점에 닿을수록 둘 다 펴져서 고리로 이어진다
                left = (2 * math.pi - (a1 - a0)) * (size - stroke) / 4
                corner, tip = min(corner, left), min(tip, left)
            shapes.append(donut_slice(a0, a1, colors[i] if colors else part_color(i, name), size, stroke,
                                      corner, tip))
        start += sweep
    return shapes


def donut_chart(parts, total, size=210, stroke=26, progress=1.0, canvas_ref=None, colors=None,
                shown_total=None, amount_ref=None):
    shapes = donut_shapes(parts, size, stroke, progress, colors)
    amount = ft.Text(won(total if shown_total is None else shown_total), size=22,
                     weight=ft.FontWeight.W_800, color=TEXT)
    if amount_ref is not None:
        amount_ref.append(amount)
    center = ft.Column(
        [ft.Text("총 사용금액", size=12, color=SUB), amount],
        horizontal_alignment=ft.CrossAxisAlignment.CENTER,
        alignment=ft.MainAxisAlignment.CENTER,
        spacing=2,
    )
    canvas = cv.Canvas(shapes, width=size, height=size)
    if canvas_ref is not None:
        canvas_ref.append(canvas)
    return ft.Container(
        content=ft.Stack([canvas,
                          ft.Container(center, width=size, height=size, alignment=ft.Alignment.CENTER)]),
        width=size, height=size,
    )


def line_chart(days: list[date], values: list[float], guide: float, width=310, height=200):
    pad_l, pad_r, pad_t, pad_b = 8, 14, 34, 10
    top = max(max(values or [0]), guide) * 1.15 or 1
    step = (width - pad_l - pad_r) / max(len(days) - 1, 1)

    def xy(i, v):
        return pad_l + i * step, pad_t + (height - pad_t - pad_b) * (1 - v / top)

    pts = [xy(i, v) for i, v in enumerate(values)]
    shapes = []
    for k in range(4):  # 가로 보조선
        y = pad_t + (height - pad_t - pad_b) * k / 3
        shapes.append(cv.Line(pad_l, y, width - pad_r, y, paint=ft.Paint(color="#EEF1F6", stroke_width=1)))
    gy = xy(0, guide)[1]
    shapes.append(cv.Line(pad_l, gy, width - pad_r, gy,
                          paint=ft.Paint(color=DASH, stroke_width=1.5, stroke_dash_pattern=[5, 4])))
    fill = [cv.Path.MoveTo(pts[0][0], height - pad_b)] + [cv.Path.LineTo(x, y) for x, y in pts] + [
        cv.Path.LineTo(pts[-1][0], height - pad_b), cv.Path.Close()]
    shapes.append(cv.Path(fill, paint=ft.Paint(style=ft.PaintingStyle.FILL, gradient=ft.PaintLinearGradient(
        begin=(0, pad_t), end=(0, height), colors=[ft.Colors.with_opacity(0.22, BLUE),
                                                   ft.Colors.with_opacity(0.0, BLUE)]))))
    line = [cv.Path.MoveTo(*pts[0])] + [cv.Path.LineTo(x, y) for x, y in pts[1:]]
    shapes.append(cv.Path(line, paint=ft.Paint(color=BLUE, stroke_width=2.5, style=ft.PaintingStyle.STROKE,
                                               stroke_join=ft.StrokeJoin.ROUND)))
    lx, ly = pts[-1]
    shapes.append(cv.Line(lx, ly, lx, height - pad_b,
                          paint=ft.Paint(color=BLUE_LIGHT, stroke_width=1, stroke_dash_pattern=[3, 3])))
    shapes.append(cv.Circle(lx, ly, 5, paint=ft.Paint(color=BLUE)))
    shapes.append(cv.Circle(lx, ly, 2.5, paint=ft.Paint(color="#FFFFFF")))
    tip = ft.Container(
        content=ft.Text(won(values[-1]), size=11, color="#FFFFFF", weight=ft.FontWeight.W_700),
        bgcolor=NAVY, border_radius=8, padding=ft.Padding.symmetric(horizontal=8, vertical=4),
        right=0, top=max(ly - 34, 0),
    )
    labels = ft.Row(
        [ft.Text(f"{d.day}일", size=11, color=BLUE if i == len(days) - 1 else SUB,
                 weight=ft.FontWeight.W_700 if i == len(days) - 1 else None)
         for i, d in enumerate(days)],
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        width=width,
    )
    return ft.Column([ft.Stack([cv.Canvas(shapes, width=width, height=height), tip], width=width, height=height),
                      labels], spacing=6)


# ── 앱 ──────────────────────────────────────────────────────
class BudgetApp:
    def __init__(self, page: ft.Page):
        self.page = page
        self.lock = threading.RLock()
        self.ready = False
        self.tab = 0
        self.screen = None  # None: 하단 탭 화면, "alerts": 알림함, "edit": 거래 수정
        self.edit_tx_id = None
        self._edit_view = None
        self.alert_tab = "spend"  # 알림함 탭: spend(지출) | warning(경고)
        self.tab_history = []  # 뒤로가기용: 지나온 하단 탭(최근 것이 끝)
        # 홈 도넛 그래프 움직임: 홈이 새로 보일 때(앱 시작·다른 탭/화면에서 돌아옴) 한 번 돌며 차오른다.
        self._shown_view = None  # 마지막으로 그린 화면("home"·"tab1"·"alerts" …)
        self._donut_canvas = None
        self._donut_parts = []
        self._donut_total = 0.0
        self._donut_amount = None  # 도넛 가운데 '총 사용금액' 글자
        self._donut_pct_texts = []  # 범례의 (분류, 퍼센트 글자)
        self._donut_box = None
        self._rest_open = False  # 홈 '그 외'의 더보기를 펼쳤는지
        self._morph_amounts = (0.0, 0.0)  # 결제 추가 움직임: (이전 금액, 새 금액)
        self._donut_gen = 0  # 움직임 차례 번호(새로 시작하면 이전 움직임은 멈춘다)
        self._donut_shown = None  # 지금 화면에 그려진 조각(바뀜 움직임의 출발점)
        self._donut_morph = None  # (출발 조각, 도착 조각, 진행 0~1): 홈을 보는 중 결제가 추가돼 모양이 바뀔 때
        self._morph_pending = False
        self._donut_progress = 1.0
        self._donut_animating = False
        self.budget = load_budget()
        today = self.today()
        self.hist_mode = "today"  # today | month | week
        self.view_month = (today.year, today.month)
        self.selected = today
        self.ui_data = {"recent_30_days": [], "overspending_count_30_days": 0, "today_transactions": []}
        self.data_day = today  # ui_data를 만든 날짜. 자정이 지나면 다시 읽는다
        self._save_late = False  # 저장은 됐지만 화면 반영이 밀린 거래가 있는지
        self._budget_field = None  # 설정 탭 입력 칸: 적는 중에 화면이 다시 그려져도 내용을 지키려고 남겨 둔다
        self._manual_fields = None
        self._settings_list = None  # 지금 보이는 설정 탭 화면과, 그 화면을 만들 때의 상태
        self._settings_state = None
        self.notifications = None  # 결제 알림 자동 수집(Android에서만 동작)
        self.guide_pending = guide_should_show()  # 첫 설치 안내: 권한을 모두 허용할 때까지
        self._guide_dialog = None
        self.body = ft.Container(expand=True)
        # 탭 4개를 옆으로 이어 붙인 화면. 손가락을 따라 옆 탭이 끌려 나오고, 놓으면 가까운 탭에 붙는다.
        # 왼쪽으로 밀면 다음 탭(홈→분석), 오른쪽으로 밀면 이전 탭.
        self.pager = ft.PageView(controls=[], selected_index=0, keep_page=True, expand=True,
                                 on_change=self.on_page_change)
        self._swipe_gen = 0
        self.nav = ft.NavigationBar(
            selected_index=0,
            bgcolor=CARD,
            indicator_color=CHIP_BG,
            on_change=self.on_nav,
            destinations=[
                ft.NavigationBarDestination(icon=ft.Icons.HOME_OUTLINED, selected_icon=ft.Icons.HOME, label="홈"),
                ft.NavigationBarDestination(icon=ft.Icons.SHOW_CHART, selected_icon=ft.Icons.SHOW_CHART, label="분석"),
                ft.NavigationBarDestination(icon=ft.Icons.RECEIPT_LONG_OUTLINED, selected_icon=ft.Icons.RECEIPT_LONG,
                                            label="내역"),
                ft.NavigationBarDestination(icon=ft.Icons.SETTINGS_OUTLINED, selected_icon=ft.Icons.SETTINGS,
                                            label="설정"),
            ],
        )

    # 날짜는 분석 모델과 같은 KST 기준
    @staticmethod
    def today() -> date:
        return datetime.now(KST).date()

    # ── 자정·밀린 저장 ──
    def sync_day(self):
        """날짜가 바뀌었으면 화면을 새 날짜로 다시 그린다."""
        if self.ready and self.today() != self.data_day:
            self.render()

    def retry_late(self):
        """화면 반영이 밀린 거래를 다시 반영한다(성공하면 분석 콜백이 화면을 갱신한다)."""
        if not self._save_late:
            return
        try:
            res = api.recover_pending_saves_and_callbacks(DATA_DIR) or {}
            self._save_late = bool(res.get("remaining") or res.get("remaining_csv"))
        except Exception:
            traceback.print_exc()

    async def watch(self):
        while True:
            await asyncio.sleep(20)
            try:
                self.sync_day()
                if self._save_late:
                    await asyncio.to_thread(self.retry_late)
            except Exception:
                traceback.print_exc()

    def on_lifecycle(self, e):
        if e.state == ft.AppLifecycleState.RESUME:  # 밤새 뒤에 있던 앱으로 돌아옴
            self.sync_day()

    # ── 파이프라인 ──
    def start(self):
        self.page.add(ft.SafeArea(self.body, expand=True))
        # 안드로이드 뒤로가기: 앱을 바로 닫지 않고 on_back에서 이전 화면·탭으로 돌아간다.
        try:
            root = self.page.views[0]
            root.can_pop = False
            root.on_confirm_pop = self.on_back
        except Exception:
            traceback.print_exc()
        self.page.navigation_bar = self.nav
        api.init_app_storage(DATA_DIR)
        # 분류 규칙 보강(쿠팡 영문·네이버페이 등, 2026-12-13) 전에 '미상'으로 저장된 자동 기록을 다시 분류하고,
        # 가맹점이 발신번호(숫자)로 저장된 기록은 원문의 '네이버페이' 등으로 고친다.
        # 직접 고친 거래·수기 입력은 건드리지 않는다. 바뀐 거래는 아래 분석 콜백 연결 때 분석 모듈로 넘어간다.
        try:
            api.reclassify_unknown_categories(DATA_DIR)
        except Exception:
            traceback.print_exc()  # 실패해도 앱은 그대로 켜지게
        try:
            api.export_local_csv(DATA_DIR)  # 수집 CSV가 지워졌거나 잘렸어도 원장(DB)대로 다시 만든다
        except Exception:
            traceback.print_exc()
        alert_log.init(ALERTS_PATH)
        self.backfill_transfer_alerts()
        # 경고 알림: 조원 모듈의 저장 폴더를 쓰기 가능한 곳으로(문자열로) 정하고, 100% 단계를 더한다.
        ANALYSIS_DIR.mkdir(parents=True, exist_ok=True)
        write_budget_setting(self.budget)
        alarm_module.BUDGET_LEVELS = BUDGET_ALARM_LEVELS
        alarm_module.start(str(ANALYSIS_DIR))
        alarm_store_module.set_listener(self.on_alarm)
        # 밀린 거래(재분류 등)는 하나씩 분석하지 않고 전달된 것으로만 표시한다. 바로 아래에서 전체를 한 번 분석한다.
        waiting = api.register_analysis_callback(lambda *a: None, data_dir=str(DATA_DIR)) or {}
        build_analysis_csv()
        # 분석 모델은 경로를 문자열로 이어 붙이므로 str로 넘긴다.
        # 수집 모델 연결은 변환 후 analyze를 부르는 on_transaction_ready로 직접 한다.
        data = analysis_module.initialize(
            storage_dir=str(ANALYSIS_DIR),
            collector_api=None,
            source_data_dir=str(ANALYSIS_SOURCE_DIR),
            on_ui_update=self.on_ui_update,
        )
        api.register_analysis_callback(on_transaction_ready, data_dir=str(DATA_DIR))
        if waiting.get("sent"):
            check_alarms()
        self.ui_data = data
        self.data_day = self.today()
        self.ready = True
        self.render()
        self.page.on_app_lifecycle_state_change = self.on_lifecycle  # 아래 알림 수집기가 이어서 함께 부른다
        self.page.run_task(self.watch)
        # 결제 알림 → collector.api.on_android_notification → (콜백) 분석 → on_ui_update → 화면 갱신
        self.notifications = NotificationCollector(
            self.page, DATA_DIR,
            on_saved=self.on_notifications_saved,
            on_need_permission=self.ask_notification_permission,
            on_transfers=self.on_new_transfers,
            on_transfer_decided=self.on_transfer_decided,
        )
        # 권한 상태를 확인할 때마다(앱 시작·설정에서 돌아옴) 첫 설치 안내를 갱신한다.
        refresh = self.notifications.refresh

        async def refresh_then_guide():
            await refresh()
            self.update_guide()

        self.notifications.refresh = refresh_then_guide
        self.notifications.start()

    # ── 계좌이체·송금 확인 ──
    def pending_transfers(self) -> list[dict]:
        try:
            return api.get_pending_transfer_list(DATA_DIR)
        except Exception:
            return []

    def on_alarm(self, alarm):
        """조원 모듈이 경고를 만들었을 때: 알림함 경고 탭에 남기고, 휴대폰 알림·앱 안내를 띄운다."""
        title, message = friendly_alarm_title(alarm), friendly_alarm_message(alarm.get("문구") or "")
        try:
            alert_log.add("warning", title, message,
                          data={"kind": alarm.get("종류"), "value": alarm.get("값"),
                                "payments": alarm.get("결제 내역") or ""},
                          key=f"alarm:{alarm.get('알람 번호')}:{alarm.get('날짜')}:{alarm.get('시각')}")
        except Exception:
            traceback.print_exc()
        if self.notifications is not None and self.notifications.available:
            self.page.run_task(self.notifications.post_warning, alarm.get("알람 번호") or title, title, message)
        if self.ready:
            self.toast(f"{title} · {message}")
            self.render()

    # ── 알림함(종 아이콘) ──
    def all_transfers(self) -> dict:
        """이체 id → 이체(확인 대기·처리 완료 모두). 알림함에 현재 상태를 보여 줄 때 쓴다."""
        try:
            return {str(t["id"]): t for t in api.get_pending_transfer_list(DATA_DIR, state=None)}
        except Exception:
            return {}

    def log_transfer_alert(self, t):
        """계좌이체 '소비인가요?' 알림을 알림함 지출 탭에 남긴다(같은 이체는 한 번만).
        결제 알림과 같은 출금으로 자동 정리된 이체(사용자에게 묻지 않은 것)는 남기지 않는다."""
        if t.get("state") not in ("pending", "spent", "not_spent"):
            return
        try:
            created_at = datetime.strptime(str(t.get("created_at"))[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=KST)
        except ValueError:
            created_at = None
        try:
            who = t.get("counterparty") or t.get("bank") or "계좌이체"
            alert_log.add(
                "spend", f"{t.get('kind') or '계좌이체'} {won(t['amount'])}", f"{who} · 소비인가요?",
                data={"transfer_id": str(t["id"]), "amount": t["amount"], "counterparty": t.get("counterparty") or "",
                      "bank": t.get("bank") or "", "pay_date": t.get("pay_date") or "",
                      "pay_time": t.get("pay_time") or ""},
                key=f"transfer:{t['id']}", created_at=created_at,
            )
        except Exception:
            traceback.print_exc()

    def backfill_transfer_alerts(self):
        """이 기능이 생기기 전에 받은 최근 30일 이체도 알림함에 넣는다(이미 있으면 건너뜀)."""
        for t in self.all_transfers().values():
            self.log_transfer_alert(t)

    def go_back(self) -> bool:
        """뒤로가기 한 번: 거래 수정·알림함이면 닫고, 아니면 이전 탭으로. 더 갈 곳이 없으면 False."""
        if self.screen == "edit":
            self.close_edit()
            return True
        if self.screen == "alerts":
            self.close_alerts()
            return True
        while self.tab_history:
            prev = self.tab_history.pop()
            if prev != self.tab:
                self.tab = prev
                self._edit_view = None
                if self.tab == 2:
                    self.hist_mode = "today"
                self.render()
                return True
        if self.tab != 0:  # 기록이 없어도 홈이 아니면 홈으로
            self.tab = 0
            self.render()
            return True
        return False

    async def on_back(self, e):
        """안드로이드 뒤로가기 버튼. 돌아갈 곳이 없으면(홈 첫 화면) 앱을 닫는다."""
        moved = False
        try:
            moved = self.go_back()
        except Exception:
            traceback.print_exc()
        await e.control.confirm_pop(not moved)

    def open_alerts(self, e=None):
        self.screen = "alerts"
        self.render()

    def close_alerts(self, e=None):
        self.screen = None
        self.render()

    def set_alert_tab(self, tab):
        self.alert_tab = tab
        self.render()

    def alert_tile(self, it, transfers):
        when = datetime.fromisoformat(it["created_at"]).astimezone(KST)
        stamp = when.strftime("%m.%d %H:%M")
        on_click = None
        if it["category"] == "spend":
            d = it.get("data") or {}
            t = transfers.get(str(d.get("transfer_id")))
            state = (t or {}).get("state")
            status, color = {"pending": ("확인 대기", ORANGE), "spent": ("소비예요", BLUE),
                             "not_spent": ("소비 아니에요", SUB)}.get(state, ("처리됨", SUB))
            if t is None:
                status, color = "기록 없음", SUB
            if state == "pending":
                on_click = lambda e, t=t: self.open_transfer(t)
            if d.get("pay_date"):
                stamp = f"{d['pay_date'][5:].replace('-', '.')} {str(d.get('pay_time'))[:5]}"
            icon, icon_color, icon_bg = ft.Icons.SWAP_HORIZ, ORANGE, "#FDE9C8"
            right = ft.Text(status, size=12, weight=ft.FontWeight.W_700, color=color)
        else:
            icon, icon_color, icon_bg = ft.Icons.WARNING_AMBER_ROUNDED, RED, "#FDE2E2"
            right = ft.Container()
            payments = (it.get("data") or {}).get("payments")
            if payments:
                stamp += "\n관련 결제: " + payments
        dot = ft.Container(width=6, height=6, border_radius=3, bgcolor="#F97316", visible=not it.get("read"))
        return ft.Container(
            content=ft.Row([
                icon_box(icon, icon_color, icon_bg, 38),
                ft.Column([
                    ft.Row([ft.Text(it["title"], size=15, weight=ft.FontWeight.W_700, color=TEXT), dot], spacing=6),
                    ft.Text(friendly_alarm_message(it.get("message")) if it["category"] == "warning" else (it.get("message") or ""), size=12, color=SUB),
                    ft.Text(stamp, size=11, color=SUB),
                ], spacing=1, expand=True),
                right,
                ft.IconButton(icon=ft.Icons.CLOSE, icon_size=18, icon_color=SUB, tooltip="이 알림 지우기",
                              on_click=lambda e, i=it["id"]: self.delete_alert(i)),
            ], spacing=8),
            padding=ft.Padding.only(top=10, bottom=10),
            on_click=on_click,
        )

    def delete_alert(self, item_id):
        """알림함에서 1건 지우기(지출 장부·이체 기록은 그대로)."""
        try:
            alert_log.delete(item_id)
        except Exception as ex:
            self.toast(f"알림을 지우지 못했어요: {ex}", error=True)
        self.render()

    def confirm_delete_all_alerts(self, e=None):
        tab = self.alert_tab
        name = {"spend": "지출", "warning": "경고"}[tab]

        def do(e):
            self.page.pop_dialog()
            try:
                n = alert_log.delete_all(tab)
                self.toast(f"{name} 알림 {n}건을 지웠어요.")
            except Exception as ex:
                self.toast(f"알림을 지우지 못했어요: {ex}", error=True)
            self.render()

        self.page.show_dialog(ft.AlertDialog(
            title=ft.Text("알림 전체 삭제"),
            content=ft.Text(f"{name} 탭의 알림을 모두 지울까요?\n지운 알림은 되돌릴 수 없어요.\n(지출 내역에는 영향이 없어요.)"),
            actions=[ft.TextButton(content=ft.Text("취소"), on_click=lambda e: self.page.pop_dialog()),
                     ft.FilledButton(content=ft.Text("전체 삭제"), bgcolor=RED, on_click=do)],
        ))

    def build_alerts(self):
        tab = self.alert_tab
        items = alert_log.items(tab)
        transfers = self.all_transfers() if tab == "spend" else {}
        tiles = [self.alert_tile(it, transfers) for it in items]
        # 보여 준 뒤 읽음 처리(이번 화면에서는 새 알림 점이 보이고, 다음부터 사라짐)
        alert_log.mark_read(tab)

        def tab_button(key, label):
            n = alert_log.unread_count(key) if key != tab else 0
            sel = key == tab
            return ft.Container(
                ft.Text(label + (f" {n}" if n else ""), size=14, weight=ft.FontWeight.W_700,
                        color="#FFFFFF" if sel else SUB),
                bgcolor=BLUE if sel else None, border_radius=12, expand=True,
                padding=ft.Padding.symmetric(vertical=10), alignment=ft.Alignment.CENTER,
                on_click=lambda e, k=key: self.set_alert_tab(k),
            )

        empty = {"spend": "최근 30일 동안 받은 계좌이체 알림이 없어요.",
                 "warning": "최근 30일 동안 받은 경고 알림이 없어요."}[tab]
        back = ft.Container(ft.Icon(ft.Icons.ARROW_BACK, color=TEXT, size=22), width=44, height=44, bgcolor=CARD,
                            border_radius=14, alignment=ft.Alignment.CENTER, on_click=self.close_alerts)
        clear_all = ft.TextButton(content=ft.Text("전체 삭제", color=RED if tiles else SUB, size=13,
                                                  weight=ft.FontWeight.W_600),
                                  icon=ft.Icons.DELETE_SWEEP_OUTLINED, icon_color=RED if tiles else SUB,
                                  disabled=not tiles, on_click=self.confirm_delete_all_alerts)
        return ft.Column([
            ft.Row([back, ft.Column([ft.Text("최근 30일", size=12, color=BLUE, weight=ft.FontWeight.W_600),
                                     ft.Text("알림", size=28, color=TEXT, weight=ft.FontWeight.W_800)], spacing=0,
                                    expand=True), clear_all],
                   spacing=12),
            ft.Container(ft.Row([tab_button("spend", "지출"), tab_button("warning", "경고")], spacing=6),
                         bgcolor=CARD, border_radius=14, padding=4, border=ft.Border.all(1, CARD_BORDER)),
            card(ft.Column(tiles or [ft.Text(empty, size=12, color=SUB)], spacing=0)),
            ft.Text("알림은 30일 동안 보관한 뒤 자동으로 지워져요.", size=11, color=SUB),
        ], spacing=16)

    def on_new_transfers(self, transfers):
        """이체·송금 알림이 '확인 대기'로 보관됐을 때."""
        known = self.all_transfers()
        for r in transfers:
            t = known.get(str(r.get("transfer_id")))
            if t is not None:
                self.log_transfer_alert(t)
        self.toast(f"확인할 계좌이체 {len(transfers)}건이 있어요. 지출인지 골라 주세요.")
        if self.ready:
            self.render()

    def on_transfer_decided(self, applied):
        """휴대폰 위 팝업에서 '소비예요'/'소비 아니에요'를 누른 결과가 반영됐을 때."""
        spent_n = sum(1 for a in applied if a["decision"] == "spent")
        if len(applied) == 1:
            amt = won(applied[0]["transfer"]["amount"])
            self.toast(f"계좌이체 {amt}을 소비로 기록했어요." if spent_n else f"계좌이체 {amt}은 소비가 아닌 것으로 표시했어요.")
        else:
            self.toast(f"팝업에서 고른 계좌이체 {len(applied)}건을 반영했어요.")
        if self.ready:
            self.render()

    def transfer_card(self):
        """지출인지 아직 고르지 않은 이체가 있으면 보여 주는 카드(없으면 None)."""
        items = self.pending_transfers()
        if not items:
            return None
        rows = []
        for it in items[:5]:
            who = it["counterparty"] or it["bank"]
            rows.append(ft.Container(
                ft.Row([
                    ft.Column([
                        ft.Text(f"{who} · {won(it['amount'])}", size=14, weight=ft.FontWeight.W_700, color=TEXT),
                        ft.Text(f"{it['pay_date'][5:].replace('-', '.')} {it['pay_time'][:5]} · {it['bank']} {it['kind']}",
                                size=11, color=SUB),
                    ], spacing=2, expand=True),
                    ft.Icon(ft.Icons.CHEVRON_RIGHT, color=BLUE, size=18),
                ]),
                padding=ft.Padding.symmetric(vertical=8),
                on_click=lambda e, it=it: self.open_transfer(it),
            ))
        more = [ft.Text(f"외 {len(items) - 5}건", size=11, color=SUB)] if len(items) > 5 else []
        return card(ft.Column([
            ft.Row([icon_box(ft.Icons.SWAP_HORIZ, ORANGE, "#FDE9C8", 36),
                    ft.Column([ft.Text(f"확인할 계좌이체 {len(items)}건", size=16, weight=ft.FontWeight.W_700, color=TEXT),
                               ft.Text("지출이면 기록하고, 저축·카드값·빌려준 돈이면 '지출 아님'을 눌러 주세요.",
                                       size=12, color=SUB)], spacing=2, expand=True)],
                   spacing=12, vertical_alignment=ft.CrossAxisAlignment.START),
            *rows, *more,
        ], spacing=4))

    def open_transfer(self, it):
        f_merchant = ft.TextField(label="사용처(받는 사람)", value=it["counterparty"] or "")
        f_cat = ft.Dropdown(label="분류", value="미상", options=[ft.DropdownOption(c) for c in CATEGORIES])
        f_note = ft.Dropdown(label="비고", value="none", options=[ft.DropdownOption(n) for n in NOTES])

        def decide(is_spending):
            def handler(e):
                self.page.pop_dialog()
                try:
                    res = api.resolve_pending_transfer(
                        DATA_DIR, it["id"], is_spending,
                        merchant=f_merchant.value or "", category=f_cat.value or "미상", note=f_note.value or "none",
                    )
                except Exception as ex:
                    self.toast(f"처리 실패: {ex}", error=True)
                    return
                if res.get("ok") and self.notifications and it.get("notif_ref"):
                    self.page.run_task(self.notifications.cancel_prompt, it["notif_ref"])  # 휴대폰 위 팝업도 지움
                if not res.get("ok"):
                    self.toast(res.get("reason", "처리하지 못했어요."), error=True)
                elif is_spending:
                    self.report(res.get("save_result") or {}, f"지출로 기록했어요: {won(it['amount'])}")
                else:
                    self.toast("지출이 아닌 이체로 표시했어요.")
                self.render()
            return handler

        self.page.show_dialog(ft.AlertDialog(
            title=ft.Text(f"계좌이체 {won(it['amount'])}", size=16),
            content=ft.Column([
                ft.Text(f"{it['pay_date']} {it['pay_time'][:5]} · {it['bank']} {it['kind']}", size=12, color=SUB),
                ft.Text("이 돈이 물건·서비스를 산 지출인가요?", size=13, color=TEXT),
                f_merchant, f_cat, f_note,
            ], tight=True, spacing=10, width=320),
            actions=[ft.TextButton(content=ft.Text("나중에"), on_click=lambda e: self.page.pop_dialog()),
                     ft.TextButton(content=ft.Text("지출 아님"), on_click=decide(False)),
                     ft.FilledButton(content=ft.Text("지출로 기록"), on_click=decide(True))],
        ))

    def on_notifications_saved(self, saved):
        """결제 알림이 거래로 저장됐을 때(화면 갱신은 on_ui_update가 한다)."""
        last = saved[-1]
        if len(saved) == 1 and last.get("amount") is not None:
            self.toast(f"결제 알림 저장: {last.get('merchant') or '-'} {won(last['amount'])}")
        else:
            self.toast(f"결제 알림 {len(saved)}건을 저장했어요.")

    # ── 첫 설치 안내(앱 사용 방법) ──
    def update_guide(self):
        """권한이 모두 허용되면 안내를 끝내고, 아니면 안내 창을 띄우거나 상태를 갱신한다."""
        n = self.notifications
        if not self.guide_pending or n is None or not n.available or n.permission_granted is None:
            return
        if n.permission_granted and n.can_prompt:
            self.guide_pending = False
            save_guide_done(True)
            if self._guide_dialog is not None:
                self._guide_dialog = None
                self.page.pop_dialog()
            self.toast("설정이 모두 끝났어요. 이제 결제·출금 알림을 자동으로 기록해요.")
            return
        if self._guide_dialog is not None:
            try:
                self._guide_dialog.content = self.guide_content()
                self._guide_dialog.update()
                return
            except Exception:  # 창이 이미 닫혔으면 새로 띄운다
                self._guide_dialog = None
        self.show_guide()

    def show_guide(self):
        def later(e):
            self._guide_dialog = None
            self.page.pop_dialog()

        def dismissed(e):
            self._guide_dialog = None

        self._guide_dialog = ft.AlertDialog(
            title=ft.Text("앱 사용 방법", size=20, weight=ft.FontWeight.W_800, color=TEXT),
            content=self.guide_content(),
            actions=[ft.TextButton(content=ft.Text("나중에"), on_click=later)],
            on_dismiss=dismissed,
        )
        self.page.show_dialog(self._guide_dialog)

    def guide_content(self):
        n = self.notifications

        async def open_access(e):
            await n.open_permission_settings()

        async def open_post(e):
            await n.open_prompt_settings()

        def step(num, title, desc, done=None, button=None):
            head = [ft.Container(ft.Text(str(num), color="#FFFFFF", size=13, weight=ft.FontWeight.W_800),
                                 width=26, height=26, border_radius=13, bgcolor=BLUE, alignment=ft.Alignment(0, 0)),
                    ft.Text(title, size=15, weight=ft.FontWeight.W_700, color=TEXT, expand=True)]
            if done is not None:
                head.append(ft.Text("완료" if done else "필요", size=13, weight=ft.FontWeight.W_700,
                                    color=BLUE if done else RED))
            body = [ft.Row(head, spacing=10), ft.Text(desc, size=13, color=SUB)]
            if button is not None and not done:
                body.append(button)
            return ft.Container(ft.Column(body, spacing=8), padding=14, border_radius=14, bgcolor=CHIP_BG)

        access_ok = bool(n.permission_granted)
        post_ok = bool(n.can_prompt)
        return ft.Column([
            ft.Text("결제·출금을 자동으로 기록하려면 아래 설정을 해 주세요.", size=14, color=TEXT),
            step(1, "알림 접근 허용",
                 "'알림 접근 허용'에서 이 앱을 켜 주세요. 금융·결제 앱 알림만 읽고, 다른 앱 알림은 저장하지 않아요.\n"
                 "켤 수 없으면(회색) 앱 정보 > 오른쪽 위 메뉴 > '제한된 설정 허용'을 먼저 눌러 주세요.",
                 access_ok, ft.FilledButton(content=ft.Text("설정 열기"), on_click=open_access)),
            step(2, "이 앱의 알림 허용",
                 "계좌이체 때 '소비인가요?' 팝업과 예산 경고를 보내려면 알림을 허용해 주세요.",
                 post_ok, ft.FilledButton(content=ft.Text("알림 켜기"), on_click=open_post) if access_ok else
                 ft.Text("1번을 먼저 허용해 주세요.", size=12, color=SUB)),
            step(3, "은행·카드·페이 앱 알림 켜기",
                 "사용하는 은행·카드·페이 앱(예: KB Pay, 카카오페이, NH올원뱅크)의 설정에서 "
                 "결제 알림과 입출금(출금) 알림을 켜 주세요. 문자로 받는다면 은행의 입출금 문자 알림을 켜 주세요."),
            ft.Text("1·2번을 모두 허용하면 이 안내는 다시 나오지 않아요.", size=12, color=SUB),
        ], spacing=12, tight=True, scroll=ft.ScrollMode.AUTO, width=400)

    def ask_notification_permission(self):
        if self.guide_pending:
            return  # 첫 설치 안내 창이 같은 내용을 안내한다
        async def go(e):
            self.page.pop_dialog()
            await self.notifications.open_permission_settings()

        self.page.show_dialog(ft.AlertDialog(
            title=ft.Text("결제 알림 자동 기록", size=16),
            content=ft.Text("카드·페이 결제 알림을 읽어 지출을 자동으로 기록하려면 "
                            "'알림 접근 허용'에서 이 앱을 켜 주세요.\n"
                            "금융·결제 앱 알림만 읽고, 다른 앱 알림은 저장하지 않아요.\n\n"
                            "설정에서 켤 수 없으면(회색) 앱 정보 > 오른쪽 위 메뉴 > "
                            "'제한된 설정 허용'을 먼저 눌러 주세요."),
            actions=[ft.TextButton(content=ft.Text("나중에"), on_click=lambda e: self.page.pop_dialog()),
                     ft.FilledButton(content=ft.Text("설정 열기"), on_click=go)],
        ))

    def on_ui_update(self, data):
        """analysis_module 가 분석을 마칠 때마다 호출하는 콜백."""
        self.ui_data = data
        self.data_day = self.today()
        if self.ready:
            self.render()

    def tx_index(self) -> dict[str, dict]:
        """수정 대화상자 기본값·수기 입력 표시에 쓰는 원장 조회(읽기 전용)."""
        try:
            return {t["tx_id"]: t for t in api.get_transactions(DATA_DIR, include_excluded=True)}
        except Exception:
            return {}

    def toast(self, message, error=False):
        message = friendly_text(message)
        self.page.show_dialog(ft.SnackBar(ft.Text(message, color="#FFFFFF"), bgcolor=RED if error else NAVY))

    def report(self, res: dict, ok_message: str):
        cb = res.get("callback") or {}
        if cb.get("remaining") or res.get("csv_error"):  # 저장은 됐지만 분석·화면에 아직 반영되지 않은 건
            self._save_late = True  # watch가 다시 시도한다
            self.toast(f"{ok_message} 화면에는 잠시 후 반영돼요.")
        else:
            self.toast(ok_message)

    # ── 렌더링 ──
    def render(self):
        with self.lock:
            self.today_cache = self.today()
            if self.ready and self.data_day != self.today_cache:  # 자정이 지남: '오늘' 내역을 새 날짜로 다시 읽는다
                self.ui_data = analysis_module.get_ui_data(today=self.today_cache.isoformat())
                self.data_day = self.today_cache
            builders = [self.build_home, self.build_analysis, self.build_history]
            view = self.screen or ("home" if self.tab == 0 else f"tab{self.tab}")
            start_anim = view == "home" and self._shown_view != "home"
            stay_settings = view == "tab3" and self._shown_view == "tab3"  # 설정 탭을 보는 중에 다시 그림
            if start_anim:
                self._donut_gen += 1
                self._donut_progress = 0.0  # 홈이 새로 보임: 빈 그래프에서 시작
                self._donut_animating = True
            self._shown_view = view
            if view != "home":  # 홈이 옆에 숨어 있을 때: 빈 그래프로 두었다가 홈이 보이면 차오른다
                self._donut_morph = None
                self._donut_progress = 0.0
                self._donut_animating = True

            def build(fn):
                try:
                    return fn()
                except Exception:
                    traceback.print_exc()  # 자세한 내용은 로그에만
                    return ft.Text("화면을 불러오지 못했어요. 앱을 다시 열어 주세요.", color=RED, size=13)

            def scroller(content):
                return ft.ListView([content], padding=ft.Padding.only(left=18, right=18, top=12, bottom=24))

            if self.screen == "alerts":
                self.body.content = scroller(build(self.build_alerts))
            elif self.screen == "edit":
                content, old = build(self.build_edit), self.body.content
                # 같은 수정 화면이면 그대로 둔다(보던 위치와 키보드가 유지된다)
                if not (isinstance(old, ft.ListView) and old.controls and old.controls[0] is content):
                    self.body.content = scroller(content)
            else:
                keep = stay_settings and self._settings_list is not None and self._settings_state == self.settings_state()
                if keep:  # 결제 알림 등으로 다시 그릴 때: 보던 위치와 적던 칸이 그대로 있도록 설정 화면은 새로 만들지 않는다
                    self.refresh_manual_time()
                else:
                    self._settings_list = scroller(build(self.build_settings))
                    self._settings_state = self.settings_state()
                self.pager.controls = [scroller(build(fn)) for fn in builders] + [self._settings_list]
                self.pager.selected_index = self.tab
                self.body.content = self.pager
            self.nav.selected_index = self.tab
            self.page.update()
            if self._morph_pending:
                self._morph_pending = False
                if view == "home":
                    self._donut_gen += 1
                    try:
                        self.page.run_task(self.animate_morph, self._donut_gen)
                    except Exception:
                        self._donut_morph = None
            if start_anim:
                try:
                    self.page.run_task(self.animate_donut, self._donut_gen)
                except Exception:
                    self._donut_animating = False
                    self._donut_progress = 1.0

    async def donut_frames(self, gen, delay, duration):
        """움직임 진행도(0~1)를 시간 기준으로 내준다. 휴대폰이 느려 장면이 밀려도 시간에 맞춰 이어진다.
        delay: 새 화면이 실제로 보일 때까지 기다리는 시간(이 동안은 시작 모양 그대로)."""
        loop = asyncio.get_running_loop()
        start = loop.time() + delay
        while True:
            await asyncio.sleep(1 / 60)  # 1초에 60장면
            if gen != self._donut_gen:
                return  # 새 움직임이 시작됨
            if self._shown_view != "home":
                return  # 다른 탭으로 감
            t = (loop.time() - start) / duration
            if t <= 0:
                continue
            t = min(t, 1.0)
            yield donut_ease(t)  # 영상과 같은 곡선
            if t >= 1.0:
                return

    async def animate_donut(self, gen):
        """도넛 그래프가 12시 방향부터 시계 방향으로 돌며 차오른다(영상과 같은 속도, 약 1.6초).
        도중에 화면이 다시 그려져도(분석 갱신 등) 새 그래프를 이어서 움직인다."""
        delay = 0.6 if self._donut_gen == 1 else 0.2  # 앱을 처음 켤 때는 첫 화면이 뜨는 시간을 더 기다린다
        try:
            async for p in self.donut_frames(gen, delay, DONUT_DURATION):
                self._donut_progress = p
                self.paint_donut(donut_shapes(self._donut_parts, progress=p))
        except Exception:
            traceback.print_exc()
        if gen == self._donut_gen and self._shown_view == "home":
            self._donut_progress = 1.0
            self._donut_animating = False

    def on_nav(self, e):
        self.go_tab(int(e.control.selected_index))

    def on_page_change(self, e):
        """손가락으로 넘겨 탭이 바뀜. 넘기는 도중에도 불릴 수 있어 여기서는 가벼운 일만 하고,
        화면이 멈춘 뒤(after_swipe) 그래프 움직임 등을 시작한다."""
        try:
            idx = int(e.data)
        except (TypeError, ValueError):
            idx = int(self.pager.selected_index)
        if not 0 <= idx <= 3 or idx == self.tab or self.screen is not None:
            return
        self.tab_history = (self.tab_history + [self.tab])[-20:]
        self.tab = idx
        self.nav.selected_index = idx
        try:
            self.nav.update()
        except Exception:
            pass
        self._swipe_gen += 1
        try:
            self.page.run_task(self.after_swipe, self._swipe_gen)
        except Exception:
            traceback.print_exc()

    async def after_swipe(self, gen):
        await asyncio.sleep(0.3)  # 넘김 화면이 제자리에 붙을 때까지
        if gen != self._swipe_gen or self.screen is not None:
            return
        try:
            if self.tab == 2 and self.hist_mode != "today":
                self.hist_mode = "today"  # 내역 탭은 들어올 때마다 '오늘'부터
                self.render()
                return
            if self.tab == 0:
                if self._shown_view != "home":  # 홈이 보임: 빈 그래프에서 한 바퀴 차오른다
                    self._shown_view = "home"
                    self._donut_gen += 1
                    self._donut_progress = 0.0
                    self._donut_animating = True
                    self._donut_morph = None
                    self.page.run_task(self.animate_donut, self._donut_gen)
            else:
                was_home = self._shown_view == "home"
                self._shown_view = f"tab{self.tab}"
                if was_home:  # 홈을 떠남: 다음에 돌아올 때 다시 차오르도록 빈 그래프로 둔다
                    self._donut_gen += 1
                    self._donut_morph = None
                    self._donut_progress = 0.0
                    self._donut_animating = True
                    self.paint_donut(donut_shapes(self._donut_parts or [], progress=0.0))
        except Exception:
            traceback.print_exc()

    def go_tab(self, new_tab):
        if new_tab != self.tab:
            self.tab_history = (self.tab_history + [self.tab])[-20:]
        self.tab = new_tab
        self.screen = None
        self._edit_view = None
        if self.tab == 2:
            self.hist_mode = "today"
        self.render()

    def month_rows(self, y, m):
        return rows_between(date(y, m, 1), date(y, m, calendar.monthrange(y, m)[1]))

    def month_stats(self):
        t = self.today_cache
        rows = self.month_rows(t.year, t.month)
        month_spent = sum(spent(r) for r in rows if row_date(r) <= t)
        dim = calendar.monthrange(t.year, t.month)[1]
        projected = month_spent / t.day * dim
        return month_spent, projected, dim

    # ── 홈 ──
    def home_donut(self, parts, total):
        ref, amt = [], []
        if self._donut_animating:  # 홈에 들어올 때: 한 바퀴 돌며 차오름
            self._donut_morph = None
            self._donut_parts, self._donut_total = parts, total
            chart = donut_chart(parts, total, progress=self._donut_progress, canvas_ref=ref,
                                shown_total=self.donut_values()[0], amount_ref=amt)
            self._donut_shown = parts
        elif self._donut_shown is not None and parts != self._donut_shown:
            # 홈을 보는 중 결제가 추가·수정됨: 지금 보이는 모양·금액에서 새 값으로 차오르며 바뀐다.
            old_amount = self.donut_values()[0]
            start = self.morph_current() or self._donut_shown
            self._donut_morph = (start, parts, 0.0)
            self._morph_amounts = (old_amount, total)
            self._morph_pending = True
            self._donut_parts, self._donut_total = parts, total
            shown, colors = blend_parts(start, parts, 0.0)
            chart = donut_chart(shown, total, canvas_ref=ref, colors=colors,
                                shown_total=old_amount, amount_ref=amt)
            self._donut_shown = parts
        else:
            self._donut_parts, self._donut_total = parts, total
            if self._donut_morph is not None:  # 바뀌는 중에 다시 그려짐: 진행 중인 모양 그대로
                shown, colors = blend_parts(self._donut_morph[0], self._donut_morph[1], self._donut_morph[2])
                chart = donut_chart(shown, total, canvas_ref=ref, colors=colors,
                                    shown_total=self.donut_values()[0], amount_ref=amt)
            else:
                chart = donut_chart(parts, total, canvas_ref=ref, amount_ref=amt)
            self._donut_shown = parts
        self._donut_canvas, self._donut_amount = ref[0], amt[0]
        return chart

    def donut_values(self):
        """도넛과 함께 지금 보여 줄 (총 사용금액, {분류: 비율}). 그래프가 차오르는 만큼 같이 올라간다."""
        parts, total = self._donut_parts or [], self._donut_total
        if self._donut_animating:  # 한 바퀴: 0원·0%에서 그래프와 같은 속도로
            p = self._donut_progress
            return total * p, {n: r * p for n, _, r in parts}
        if self._donut_morph is not None:  # 결제 추가: 이전 값에서 새 값으로
            a, b, t = self._donut_morph
            old_amount, new_amount = self._morph_amounts
            return old_amount + (new_amount - old_amount) * t, {n: r for n, _, r in blend_parts(a, b, t)[0]}
        return total, {n: r for n, _, r in parts}

    def paint_donut(self, shapes):
        """움직임 한 장면: 도넛 모양과 가운데 금액·아래 퍼센트를 함께 바꿔 한 번에 화면에 보낸다."""
        canvas = self._donut_canvas
        if canvas is None:
            return
        canvas.shapes = shapes
        amount, ratios = self.donut_values()
        if self._donut_amount is not None:
            self._donut_amount.value = won(amount)
        final = {n: r for n, _, r in self._donut_parts or []}
        for name, text in self._donut_pct_texts:
            text.value = pct_text(ratios.get(name, 0.0), final.get(name))
        try:
            self._donut_box.update()  # 도넛·금액·퍼센트를 한 번에
        except Exception:
            canvas.update()  # 묶음이 아직 화면에 없으면 도넛만

    def morph_current(self):
        """바뀌는 움직임 도중이면 지금 보이는 비율(다음 움직임의 출발점)."""
        if self._donut_morph is None:
            return None
        a, b, t = self._donut_morph
        return [(n, 0, r) for n, _, r in blend_parts(a, b, t)[0] if r > 0]

    async def animate_morph(self, gen):
        """결제가 추가됐을 때: 도넛 조각이 이전 비율에서 새 비율로 차오르며 바뀐다(영상과 같은 속도)."""
        try:
            async for t in self.donut_frames(gen, 0.1, DONUT_DURATION):
                if self._donut_morph is None:
                    return
                a, b, _ = self._donut_morph
                self._donut_morph = (a, b, t)
                shown, colors = blend_parts(a, b, t)
                self.paint_donut(donut_shapes(shown, colors=colors))
        except Exception:
            traceback.print_exc()
        if gen == self._donut_gen:
            self._donut_morph = None

    def build_home(self):
        rows = self.ui_data["recent_30_days"]
        parts, total, rest = category_groups(rows)
        over_n = self.ui_data["overspending_count_30_days"]
        bell = ft.Container(
            content=ft.Stack([
                ft.Icon(ft.Icons.NOTIFICATIONS_OUTLINED, color=TEXT, size=24),
                ft.Container(width=8, height=8, bgcolor="#F97316", border_radius=4, right=0, top=0,
                             visible=alert_log.unread_count() > 0),
            ], width=24, height=24),
            width=44, height=44, bgcolor=CARD, border_radius=14, alignment=ft.Alignment.CENTER,
            on_click=self.open_alerts,
        )
        donut = self.home_donut(parts, total)
        _, shown_ratios = self.donut_values()
        self._donut_pct_texts = []
        cols = []
        for i, (name, _, ratio) in enumerate(parts):
            pct = ft.Text(pct_text(shown_ratios.get(name, 0.0), ratio), size=17, weight=ft.FontWeight.W_800,
                          color=TEXT)
            self._donut_pct_texts.append((name, pct))
            cols.append(ft.Column([
                ft.Row([ft.Container(width=8, height=8, border_radius=4, bgcolor=part_color(i, name)),
                        ft.Text(name, size=11, color=SUB, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS,
                                expand=True)], spacing=4),
                pct,
            ], spacing=4, expand=True))
        per_row = 2 if len(cols) == 4 else 3  # 4개면 2개씩, 나머지는 한 줄에 3개까지
        lines = [cols[i:i + per_row] for i in range(0, len(cols), per_row)]
        for line in lines[1:]:
            line += [ft.Container(expand=True) for _ in range(per_row - len(line))]  # 윗줄과 세로로 맞춘다
        legend = (ft.Column([ft.Row(line) for line in lines], spacing=12) if parts else
                  ft.Text("최근 30일 지출 기록이 없어요.", size=12, color=SUB))

        month_spent, _, dim = self.month_stats()
        remain_days = dim - self.today_cache.day + 1
        remain_budget = self.budget - month_spent
        if remain_budget > 0:
            guide = f"남은 {remain_days}일 동안 하루 {won(remain_budget / remain_days)} 이하로 써보세요."
        else:
            guide = f"이번 달 목표 예산을 {won(-remain_budget)} 초과했어요."
        top_name = parts[0][0] if parts else None

        def diag(icon, color, bg, title, desc):
            return ft.Row([icon_box(icon, color, bg, 36),
                           ft.Column([ft.Text(title, size=14, weight=ft.FontWeight.W_700, color=TEXT),
                                      ft.Text(desc, size=12, color=SUB)], spacing=2, expand=True)],
                          spacing=12, vertical_alignment=ft.CrossAxisAlignment.START)

        transfer = self.transfer_card()
        home = ft.Column([
            header("소비 요약", "홈", bell),
            *([transfer] if transfer else []),
            card(donut_box := ft.Column([
                ft.Row([ft.Text("카테고리별 지출", size=16, weight=ft.FontWeight.W_700, color=TEXT),
                        chip("최근 30일")], alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
                ft.Container(donut, alignment=ft.Alignment.CENTER,
                             padding=ft.Padding.symmetric(vertical=14)),
                legend,
                *([self.rest_more(rest)] if rest else []),
            ])),
            card(ft.Column([
                ft.Text("소비 분석 및 진단", size=16, weight=ft.FontWeight.W_700, color=TEXT),
                diag(ft.Icons.WARNING_AMBER_ROUNDED, ORANGE, "#FDE9C8",
                     f"과소비 확정 {over_n}회" + (f" · {top_name} 비중 최대" if top_name else ""),
                     f"최근 30일 동안 과소비로 확정된 결제가 {over_n}회 있었어요."),
                diag(ft.Icons.LIGHTBULB_OUTLINE, BLUE, CHIP_BG, "월말 예산 가이드", guide),
            ], spacing=14)),
        ], spacing=16)
        self._donut_box = donut_box  # 움직임 장면마다 도넛·금액·퍼센트를 한 번에 보내는 묶음
        return home

    def rest_more(self, rest):
        """'그 외'에 든 분류를 펼쳐 보는 더보기. 누르면 이 부분만 바꿔 화면 위치가 그대로 유지된다."""
        items = ft.Column([
            ft.Row([ft.Text(name, size=13, color=TEXT, expand=True),
                    ft.Text(won(amount), size=13, weight=ft.FontWeight.W_700, color=TEXT),
                    ft.Container(ft.Text(pct_text(ratio), size=12, color=SUB), width=56,
                                 alignment=ft.Alignment.CENTER_RIGHT)], spacing=6)
            for name, amount, ratio in rest], spacing=10, visible=self._rest_open)
        label = ft.Text(size=13, weight=ft.FontWeight.W_600, color=BLUE)
        arrow = ft.Icon(ft.Icons.EXPAND_MORE, color=BLUE, size=18)

        def show():
            items.visible = self._rest_open
            label.value = "접기" if self._rest_open else f"{REST} {len(rest)}개 더보기"
            arrow.icon = ft.Icons.EXPAND_LESS if self._rest_open else ft.Icons.EXPAND_MORE

        def toggle(e):
            self._rest_open = not self._rest_open
            show()
            box.update()

        show()
        box = ft.Column([
            ft.Container(ft.Row([label, arrow], alignment=ft.MainAxisAlignment.CENTER, spacing=2),
                         bgcolor=CHIP_BG, border_radius=12, padding=12, on_click=toggle),
            items,
        ], spacing=12)
        return ft.Container(box, padding=ft.Padding.only(top=6))

    # ── 분석 ──
    def build_analysis(self):
        t = self.today_cache
        days = [t - timedelta(days=i) for i in range(6, -1, -1)]
        daily = by_day(self.ui_data["recent_30_days"])
        values = [daily.get(d, 0.0) for d in days]
        month_spent, projected, dim = self.month_stats()
        guide = self.budget / dim
        return ft.Column([
            header("지출 분석", "지출 모니터"),
            card(ft.Column([
                ft.Row([ft.Text("일별 지출 추이", size=16, weight=ft.FontWeight.W_700, color=TEXT),
                        chip(f"{days[0]:%m.%d}–{days[-1]:%m.%d}")], alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
                ft.Text(f"{t.month}월 {t.day}일 지출", size=12, color=SUB),
                ft.Text(won(values[-1]), size=28, weight=ft.FontWeight.W_800, color=TEXT),
                ft.Container(line_chart(days, values, guide), alignment=ft.Alignment.CENTER),
                ft.Row([ft.Container(width=16, height=2, bgcolor=DASH),
                        ft.Text(f"하루 권장 사용량 {won(guide)}", size=11, color=SUB)], spacing=6),
            ], spacing=4)),
            warning_card(projected, self.budget),
            card(ft.Row([
                ft.Column([ft.Text("이번 달 누적", size=11, color=SUB),
                           ft.Text(won(month_spent), size=16, weight=ft.FontWeight.W_800, color=TEXT)],
                          expand=True, spacing=2),
                ft.Column([ft.Text("최근 30일 과소비", size=11, color=SUB),
                           ft.Text(f"{self.ui_data['overspending_count_30_days']}회", size=16,
                                   weight=ft.FontWeight.W_800, color=TEXT)], expand=True, spacing=2),
            ])),
        ], spacing=16)

    # ── 내역 ──
    def tx_tile(self, row, index):
        tx = index.get(row["거래번호"], {})
        manual = tx.get("source") == "manual"
        icon = ft.Icons.EDIT_OUTLINED if manual else CAT_ICONS.get(row["분류"], ft.Icons.RECEIPT_OUTLINED)
        sub = "수동 입력" if manual else (row["분류"] or "미상")
        over = row["과소비여부"] == "과소비"  # 분석 모듈이 넣는 값(예/아니오가 아님)
        paid_time = str(row.get("결제일시") or "")[11:16]  # "2026-12-11 12:38:00" → "12:38"
        if paid_time:
            sub = f"{paid_time} · {sub}"
        info = load_dutch().get(row["거래번호"]) if tx else None
        if info:
            sub += f" · 더치페이 {info.get('people') or '-'}명(원금 {won(tx_base_amount(tx))})"
            total, got, left = dutch_money(tx_base_amount(tx), info)
            if total:
                sub += " · 다 받음" if left == 0 else f" · 받을 돈 {won(left)} 남음"
        elif row["결제상태"] != "완료":
            sub += f" · {row['결제상태']}"
        if over:
            sub += " · 과소비"
        amount = ft.Text(won(spent(row)), size=15, weight=ft.FontWeight.W_700,
                         color=SUB if row["결제상태"] == "취소" else TEXT)
        return ft.Container(
            content=ft.Row([
                icon_box(icon, BLUE, "#EEF3FC"),
                ft.Column([ft.Text(row["가맹점"] or "-", size=15, weight=ft.FontWeight.W_700, color=TEXT),
                           ft.Text(sub, size=11, color=RED if over else SUB)],
                          spacing=1, expand=True),
                amount,
            ], spacing=14),
            padding=ft.Padding.symmetric(vertical=10),
            on_click=lambda e, r=row: self.open_edit(r),
        )

    def nav_box(self):
        y, m = self.view_month
        rows = self.month_rows(y, m)
        parts, total = category_split(rows, top=3)
        bar = ft.Row([ft.Container(height=5, bgcolor=part_color(i, name), border_radius=3,
                                   expand=max(int(ratio * 100), 1)) for i, (name, _, ratio) in enumerate(parts)]
                     or [ft.Container(height=5, bgcolor="#3A5590", border_radius=3, expand=1)], spacing=3)
        legend = ft.Row([ft.Row([ft.Container(width=6, height=6, border_radius=3, bgcolor=part_color(i, name)),
                                 ft.Text(name, size=11, color="#DCE5F7")], spacing=4)
                         for i, (name, _, _) in enumerate(parts)], alignment=ft.MainAxisAlignment.SPACE_BETWEEN)

        def nav_btn(icon, delta):
            return ft.Container(ft.Icon(icon, color="#FFFFFF", size=18), width=30, height=30, border_radius=8,
                                bgcolor="#2B4A8C", alignment=ft.Alignment.CENTER,
                                on_click=lambda e: self.shift_month(delta))

        return ft.Container(
            content=ft.Column([
                ft.Row([nav_btn(ft.Icons.CHEVRON_LEFT, -1),
                        ft.Text(f"{y}년 {m}월", size=15, weight=ft.FontWeight.W_700, color="#FFFFFF"),
                        nav_btn(ft.Icons.CHEVRON_RIGHT, 1)], alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
                ft.Text(f"{m}월 총지출", size=12, color="#C9D5F0"),
                ft.Text(won(total), size=26, weight=ft.FontWeight.W_800, color="#FFFFFF"),
                bar,
                legend,
            ], spacing=8),
            bgcolor=NAVY, border_radius=20, padding=18,
        )

    def shift_month(self, delta):
        y, m = self.view_month
        m += delta
        y, m = (y - 1, 12) if m == 0 else (y + 1, 1) if m == 13 else (y, m)
        self.view_month = (y, m)
        self.selected = date(y, m, 1)
        self.render()

    def pick_day(self, d: date):
        self.selected = d
        self.view_month = (d.year, d.month)
        self.hist_mode = "week"
        self.render()

    def set_mode(self, mode):
        self.hist_mode = mode
        self.render()

    def day_cell(self, d: date | None, daily):
        if d is None:
            return ft.Container(expand=True, height=56)
        sel = d == self.selected
        amt = daily.get(d, 0.0)
        num = ft.Container(
            ft.Text(str(d.day), size=13, color="#FFFFFF" if sel else TEXT,
                    weight=ft.FontWeight.W_700 if sel or d == self.today_cache else None),
            width=28, height=28, border_radius=8, bgcolor=BLUE if sel else None, alignment=ft.Alignment.CENTER,
            border=ft.Border.all(1, BLUE) if d == self.today_cache and not sel else None,
        )
        items = [num, ft.Container(width=5, height=5, border_radius=3, bgcolor=BLUE if amt > 0 else None)]
        if amt > 0:  # 선택한 날뿐 아니라 쓴 날마다 금액을 보여 준다(안 쓴 날은 비워 둔다)
            items.append(ft.Text(short_won(amt), size=9, color=BLUE if sel else SUB, no_wrap=True,
                                 weight=ft.FontWeight.W_700 if sel else None))
        return ft.Container(ft.Column(items, spacing=2, horizontal_alignment=ft.CrossAxisAlignment.CENTER),
                            expand=True, height=56, on_click=lambda e, dd=d: self.pick_day(dd))

    def weekday_row(self):
        names = ["일"] + WEEKDAYS[:6]
        return ft.Row([ft.Container(ft.Text(n, size=11, color=SUB), expand=True, alignment=ft.Alignment.CENTER)
                       for n in names])

    def build_history(self):
        index = self.tx_index()
        if self.hist_mode == "today":
            return self.build_today(index)
        y, m = self.view_month
        daily = by_day(self.month_rows(y, m))
        if self.hist_mode == "month":
            weeks = calendar.Calendar(firstweekday=6).monthdayscalendar(y, m)
            grid = [ft.Row([self.day_cell(date(y, m, d) if d else None, daily) for d in w]) for w in weeks]
            return ft.Column([
                header("월간 내역", "소비 내역"),
                self.nav_box(),
                card(ft.Column([
                    ft.Row([ft.Text("월간 달력", size=16, weight=ft.FontWeight.W_700, color=TEXT),
                            chip("주간 보기", lambda e: self.set_mode("week"), ft.Icons.EXPAND_LESS)],
                           alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
                    self.weekday_row(), *grid,
                    ft.Row([ft.Container(width=6, height=6, border_radius=3, bgcolor=BLUE),
                            ft.Text("지출 기록", size=11, color=SUB)], spacing=4),
                ], spacing=6)),
            ], spacing=16)
        # week: 선택일이 포함된 일~토
        sun = self.selected - timedelta(days=(self.selected.weekday() + 1) % 7)
        week = [sun + timedelta(days=i) for i in range(7)]
        week_rows = rows_between(week[0], week[-1])
        wdaily = by_day(week_rows)
        day_rows = [r for r in week_rows if row_date(r) == self.selected]
        s = self.selected
        detail = [self.tx_tile(r, index) for r in day_rows] or [
            ft.Text("이 날의 지출 기록이 없어요.", size=12, color=SUB)]
        return ft.Column([
            header("일별 내역", "소비 내역"),
            self.nav_box(),
            card(ft.Column([
                ft.Row([ft.Text("주간 달력", size=16, weight=ft.FontWeight.W_700, color=TEXT),
                        chip("월간 보기", lambda e: self.set_mode("month"), ft.Icons.EXPAND_MORE)],
                       alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
                self.weekday_row(),
                ft.Row([self.day_cell(d, wdaily) for d in week]),
            ], spacing=6)),
            card(ft.Column([
                ft.Row([ft.Text(f"{s.day}일 {WEEKDAYS[s.weekday()]}요일", size=17, weight=ft.FontWeight.W_700,
                                color=TEXT), chip(f"{s.month}월 {s.day}일")],
                       alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
                ft.Text(f"합계 {won(sum(spent(r) for r in day_rows))}", size=12, color=SUB),
                *detail,
            ], spacing=4)),
        ], spacing=16)

    def build_today(self, index):
        t = self.today_cache
        rows = self.ui_data["today_transactions"]
        _, projected, _ = self.month_stats()
        tiles = [self.tx_tile(r, index) for r in sorted(rows, key=lambda r: r["결제일시"], reverse=True)] or [
            ft.Text("오늘 지출 기록이 없어요. 설정 탭에서 수기 지출을 입력해 보세요.", size=12, color=SUB)]

        def more(e):
            self.view_month = (t.year, t.month)
            self.selected = t
            self.set_mode("month")

        transfer = self.transfer_card()
        return ft.Column([
            header("오늘의 지출", "소비 내역"),
            *([transfer] if transfer else []),
            warning_card(projected, self.budget),
            card(ft.Column([
                ft.Row([ft.Text("오늘 소비 내역", size=16, weight=ft.FontWeight.W_700, color=TEXT),
                        chip(f"{t.month}.{t.day}")], alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
                ft.Text("오늘 총지출", size=12, color=SUB),
                ft.Text(won(sum(spent(r) for r in rows)), size=28, weight=ft.FontWeight.W_800, color=TEXT),
                *tiles,
                ft.Container(
                    ft.Row([ft.Text("더 보기", color=BLUE, weight=ft.FontWeight.W_600, size=13),
                            ft.Icon(ft.Icons.CHEVRON_RIGHT, color=BLUE, size=18)],
                           alignment=ft.MainAxisAlignment.CENTER, spacing=2),
                    bgcolor=CHIP_BG, border_radius=12, padding=12, on_click=more,
                ),
            ], spacing=4)),
        ], spacing=16)

    # ── 거래 수정 화면(전체 화면) ──
    def open_edit(self, row):
        tx_id = row["거래번호"]
        if tx_id not in self.tx_index():
            self.toast("이 거래를 찾지 못했어요. 이미 삭제됐을 수 있어요.", error=True)
            return
        self.edit_tx_id = tx_id
        self._edit_view = None
        self.screen = "edit"
        self.render()

    def close_edit(self, e=None):
        self.screen = None
        self._edit_view = None
        self.render()

    def build_edit(self):
        # 결제 알림 등으로 화면이 다시 그려져도 입력 중인 내용이 지워지지 않게 한 번 만든 화면을 다시 쓴다.
        if self._edit_view is not None:
            return self._edit_view
        tx_id = self.edit_tx_id
        tx = self.tx_index().get(tx_id)
        back = ft.Container(ft.Icon(ft.Icons.ARROW_BACK, color=TEXT, size=22), width=44, height=44, bgcolor=CARD,
                            border_radius=14, alignment=ft.Alignment.CENTER, on_click=self.close_edit)
        heading = ft.Column([ft.Text("내역", size=12, color=BLUE, weight=ft.FontWeight.W_600),
                             ft.Text("거래 수정", size=28, color=TEXT, weight=ft.FontWeight.W_800)],
                            spacing=0, expand=True)
        if not tx:
            return ft.Column([ft.Row([back, heading], spacing=12),
                              card(ft.Text("이 거래를 찾지 못했어요. 이미 삭제됐을 수 있어요.", size=14, color=SUB))],
                             spacing=16)
        # 오른쪽 위: 이 거래 삭제
        delete_btn = ft.Container(
            ft.Row([ft.Icon(ft.Icons.DELETE_OUTLINE, color=RED, size=20),
                    ft.Text("삭제", size=14, color=RED, weight=ft.FontWeight.W_700)], spacing=4, tight=True),
            height=44, padding=ft.Padding.symmetric(horizontal=14), bgcolor=CARD, border_radius=14,
            border=ft.Border.all(1, "#F5C2C2"), alignment=ft.Alignment.CENTER,
            on_click=lambda e: self.confirm_delete(tx_id, tx.get("merchant") or "-"),
            tooltip="이 거래 삭제",
        )
        top = ft.Row([back, heading, delete_btn], spacing=12, vertical_alignment=ft.CrossAxisAlignment.CENTER)

        def label(text):
            return ft.Text(text, size=13, color=SUB, weight=ft.FontWeight.W_600)

        def field(value="", hint=None, number=False, size=17, bold=False, suffix=None, expand=None):
            return ft.TextField(
                value=value, hint_text=hint, expand=expand,
                keyboard_type=ft.KeyboardType.NUMBER if number else None,
                text_size=size, text_style=ft.TextStyle(weight=ft.FontWeight.W_700 if bold else ft.FontWeight.W_500,
                                                        color=TEXT),
                filled=True, fill_color="#F7F9FD", border_radius=14, border_color=CARD_BORDER,
                focused_border_color=BLUE, focused_border_width=2, cursor_color=BLUE,
                content_padding=ft.Padding.symmetric(horizontal=16, vertical=14),
                suffix=ft.Text(suffix, size=15, color=SUB) if suffix else None,
            )

        def pill(text, selected, on_click, icon=None):
            items = []
            if icon:
                items.append(ft.Icon(icon, size=16, color="#FFFFFF" if selected else BLUE))
            items.append(ft.Text(text, size=14, weight=ft.FontWeight.W_700 if selected else ft.FontWeight.W_500,
                                 color="#FFFFFF" if selected else TEXT))
            return ft.Container(ft.Row(items, spacing=6, tight=True), on_click=on_click,
                                bgcolor=BLUE if selected else "#F7F9FD", border_radius=22,
                                border=ft.Border.all(1, BLUE if selected else CARD_BORDER),
                                padding=ft.Padding.symmetric(horizontal=14, vertical=10))

        def refresh():
            try:
                self.page.update()
            except Exception:
                pass

        def num(text):
            text = str(text or "").replace(",", "").replace("원", "").strip()
            return int(text) if text else None

        # ── 거래 요약 ──
        paid = f"{tx.get('pay_date') or ''} {str(tx.get('pay_time') or '')[:5]}".strip()
        try:
            d = datetime.strptime(tx["pay_date"], "%Y-%m-%d")
            paid = f"{d.month}월 {d.day}일 {WEEKDAYS[d.weekday()]}요일 {str(tx.get('pay_time') or '')[:5]}"
        except (KeyError, TypeError, ValueError):
            pass
        source = "직접 입력한 지출" if tx.get("source") == "manual" else "결제 알림으로 기록"
        summary = card(ft.Row([
            icon_box(CAT_ICONS.get(tx.get("category"), ft.Icons.RECEIPT_OUTLINED), BLUE, CHIP_BG, 48),
            ft.Column([ft.Text(tx.get("merchant") or "-", size=18, weight=ft.FontWeight.W_800, color=TEXT),
                       ft.Text(f"{paid} · {source}", size=12, color=SUB)], spacing=2, expand=True),
        ], spacing=14))

        # ── 결제 정보 ──
        # 직접 적은 분류도 선택지에 넣어, 다른 항목만 고쳐도 '미상'으로 바뀌지 않게 한다
        categories = CATEGORIES + [c for c in [tx.get("category")] if c and c not in CATEGORIES]
        state = {"category": tx.get("category") or "미상",
                 "note": tx["note"] if tx.get("note") in NOTES else "none"}
        f_amount = field(str(tx["amount"]), number=True, size=24, bold=True, suffix="원")
        f_merchant = field(tx.get("merchant") or "", hint="어디에서 썼나요?")
        cat_wrap = ft.Row(wrap=True, spacing=8, run_spacing=8)
        note_wrap = ft.Row(wrap=True, spacing=8, run_spacing=8)

        def draw_choices():
            cat_wrap.controls = [pill(c, c == state["category"], lambda e, c=c: choose("category", c),
                                      CAT_ICONS.get(c, ft.Icons.HELP_OUTLINE)) for c in categories]
            note_wrap.controls = [pill(NOTE_TEXT.get(n, n), n == state["note"], lambda e, n=n: choose("note", n))
                                  for n in NOTES]

        def choose(key, value):
            state[key] = value
            draw_choices()
            refresh()

        draw_choices()
        info_card = card(ft.Column([
            label("결제 금액"), f_amount,
            ft.Container(height=4), label("사용처"), f_merchant,
            ft.Container(height=4), label("분류"), cat_wrap,
            ft.Container(height=4), label("비고"), note_wrap,
        ], spacing=8))

        # ── 더치페이 ──
        dutch_old = load_dutch().get(tx_id)
        dstate = {"on": dutch_old is not None, "people": int((dutch_old or {}).get("people") or 2)}
        friends = [{"name": f.get("name") or "", "received": bool(f.get("received"))}
                   for f in (dutch_old or {}).get("friends") or []]
        f_switch = ft.Switch(value=dstate["on"], active_color=BLUE)
        f_share = field("" if not dutch_old or dutch_old.get("share") is None else str(dutch_old["share"]),
                        hint="비워 두면 똑같이 나눠요", number=True, suffix="원")
        people_text = ft.Text(str(dstate["people"]), size=22, weight=ft.FontWeight.W_800, color=TEXT,
                              width=48, text_align=ft.TextAlign.CENTER)
        base_text = ft.Text("", size=13, color=SUB)
        mine_text = ft.Text("", size=24, weight=ft.FontWeight.W_800, color=BLUE)
        how_text = ft.Text("", size=12, color=SUB)
        friends_col = ft.Column(spacing=8)
        money_row = ft.Row(alignment=ft.MainAxisAlignment.SPACE_AROUND)
        error_text = ft.Text("", size=13, color=RED, visible=False)
        name_fields = []  # 친구 이름 칸(다시 그려도 입력값 유지)

        def step_button(icon, delta):
            return ft.Container(ft.Icon(icon, color=BLUE, size=22), width=44, height=44, bgcolor=CHIP_BG,
                                border_radius=14, alignment=ft.Alignment.CENTER,
                                on_click=lambda e: change_people(delta))

        def change_people(delta):
            dstate["people"] = max(2, min(30, dstate["people"] + delta))
            people_text.value = str(dstate["people"])
            update_dutch()

        def toggle_received(i):
            friends[i]["received"] = not friends[i]["received"]
            update_dutch()

        def sync_friends():
            """인원에 맞춰 친구 줄 수를 맞춘다(이미 적은 이름·받음은 유지)."""
            for i, fld in enumerate(name_fields):
                if i < len(friends):
                    friends[i]["name"] = fld.value or ""
            while len(friends) < dstate["people"] - 1:
                friends.append({"name": "", "received": False})
            while len(name_fields) < len(friends):
                i = len(name_fields)
                fld = field(friends[i]["name"], hint=f"친구 {i + 1} 이름", size=15, expand=True)
                name_fields.append(fld)
            return friends[:dstate["people"] - 1]

        def dutch_values():
            """(원금, {people, share, friends}, 내 부담액). 입력이 잘못되면 ValueError."""
            amount = num(f_amount.value)
            if amount is None or amount <= 0:
                raise ValueError("결제 금액을 1원 이상으로 적어 주세요.")
            canceled = int(tx.get("canceled_amount") or 0) if tx.get("tx_status") != "canceled" else amount
            base = max(0, amount - canceled)
            share = num(f_share.value)
            if share is not None and not 0 <= share <= base:
                raise ValueError(f"내 부담액은 0원 ~ {won(base)} 사이여야 해요.")
            info = {"people": dstate["people"], "share": share}
            mine = dutch_share(base, info)
            info["friends"] = [{"name": f["name"].strip(), "received": f["received"]} for f in sync_friends()]
            return base, info, mine

        def money_col(title, value, color):
            return ft.Column([ft.Text(title, size=12, color=SUB),
                              ft.Text(won(value), size=15, weight=ft.FontWeight.W_800, color=color)],
                             spacing=2, horizontal_alignment=ft.CrossAxisAlignment.CENTER)

        def update_dutch(e=None):
            dstate["on"] = bool(f_switch.value)
            dutch_body.visible = dstate["on"]
            if dstate["on"]:
                try:
                    base, info, mine = dutch_values()
                    error_text.visible = False
                    base_text.value = f"원금 {won(base)}"
                    mine_text.value = f"내가 내는 금액 {won(mine)}"
                    how_text.value = ("내 부담액을 직접 적었어요" if info["share"] is not None
                                      else f"{info['people']}명이 똑같이 나눴어요 (나누어떨어지지 않으면 내가 올림)")
                    amounts = friend_amounts(base, mine, len(info["friends"]))
                    rows = []
                    for i, (f, a) in enumerate(zip(info["friends"], amounts)):
                        got = f["received"]
                        rows.append(ft.Container(ft.Row([
                            name_fields[i],
                            ft.Column([ft.Text("받을 돈", size=11, color=SUB),
                                       ft.Text(won(a), size=14, weight=ft.FontWeight.W_700,
                                               color=SUB if got else TEXT)],
                                      spacing=0, horizontal_alignment=ft.CrossAxisAlignment.END),
                            ft.Container(
                                ft.Row([ft.Icon(ft.Icons.CHECK_CIRCLE if got else ft.Icons.RADIO_BUTTON_UNCHECKED,
                                                size=18, color="#FFFFFF" if got else SUB),
                                        ft.Text("받음" if got else "안 받음", size=13, weight=ft.FontWeight.W_700,
                                                color="#FFFFFF" if got else SUB)], spacing=4, tight=True),
                                bgcolor="#16A34A" if got else "#F3F4F6", border_radius=20,
                                padding=ft.Padding.symmetric(horizontal=12, vertical=9),
                                on_click=lambda e, i=i: toggle_received(i)),
                        ], spacing=10, vertical_alignment=ft.CrossAxisAlignment.CENTER),
                            border=ft.Border.all(1, CARD_BORDER), border_radius=16, padding=10))
                    friends_col.controls = rows
                    total, got_sum, left = dutch_money(base, info)
                    money_row.controls = [money_col("받을 돈", total, TEXT), money_col("받은 돈", got_sum, "#16A34A"),
                                          money_col("남은 돈", left, RED if left else SUB)]
                except (ValueError, TypeError) as ex:
                    msg = str(ex)
                    error_text.value = msg if isinstance(ex, ValueError) and "invalid literal" not in msg \
                        else "금액은 숫자로만 적어 주세요."
                    error_text.visible = True
            refresh()

        for fld in (f_amount, f_share):
            fld.on_change = update_dutch
        f_switch.on_change = update_dutch
        dutch_body = ft.Column([
            ft.Divider(height=8, color=CARD_BORDER),
            label("인원 (나 포함)"),
            ft.Row([step_button(ft.Icons.REMOVE, -1), people_text, step_button(ft.Icons.ADD, 1),
                    ft.Text("명", size=15, color=SUB)], spacing=8,
                   vertical_alignment=ft.CrossAxisAlignment.CENTER),
            ft.Container(height=4), label("내 부담액 (선택)"), f_share,
            ft.Container(ft.Column([base_text, mine_text, how_text], spacing=2),
                         bgcolor=CHIP_BG, border_radius=16, padding=16),
            error_text,
            ft.Container(height=4), label("더치페이 할 사람"), friends_col,
            ft.Container(money_row, bgcolor="#F7F9FD", border_radius=16, padding=12),
        ], spacing=8, visible=dstate["on"])
        dutch_card = card(ft.Column([
            ft.Row([icon_box(ft.Icons.GROUPS_OUTLINED, BLUE, CHIP_BG, 44),
                    ft.Column([ft.Text("더치페이", size=16, weight=ft.FontWeight.W_700, color=TEXT),
                               ft.Text("친구와 나눠 낸 결제라면 켜 주세요", size=12, color=SUB)],
                              spacing=1, expand=True),
                    f_switch], spacing=12, vertical_alignment=ft.CrossAxisAlignment.CENTER),
            dutch_body,
        ], spacing=8))
        if dstate["on"]:
            update_dutch()

        # ── 저장·삭제 ──
        def undo_dutch():
            """거래 수정이 실패하면 먼저 적어 둔 더치페이를 원래대로 돌린다(지출 금액이 몰래 바뀌지 않게)."""
            try:
                data = load_dutch()
                if dutch_old is None:
                    data.pop(tx_id, None)
                else:
                    data[tx_id] = dutch_old
                save_dutch(data)
            except Exception:
                traceback.print_exc()

        def save(e):
            dutch_written = False
            try:
                amount = check_money(num(f_amount.value))
                if amount is None or amount <= 0:
                    raise ValueError("결제 금액을 1원 이상으로 적어 주세요.")
                merchant = (f_merchant.value or "").strip()
                if not merchant:
                    raise ValueError("사용처를 적어 주세요.")
                updates = {}
                if amount != int(tx["amount"]):
                    updates["amount"] = amount
                for key, value in (("merchant", merchant), ("category", state["category"]), ("note", state["note"])):
                    if value != tx.get(key):
                        updates[key] = value
                new_dutch = mine = base = None
                if f_switch.value:
                    base, new_dutch, mine = dutch_values()
                dutch_changed = new_dutch != dutch_old
                money_part = (lambda d: None if d is None else (d.get("people"), d.get("share")))
                spend_changed = money_part(new_dutch) != money_part(dutch_old)
                if not updates and not dutch_changed:
                    self.close_edit()
                    self.toast("변경된 내용이 없어요.")
                    return
                if dutch_changed:  # 원장 수정보다 먼저 적어 둬야 수정 후 분석에 반영된다
                    data = load_dutch()
                    if new_dutch is None:
                        data.pop(tx_id, None)
                    else:
                        data[tx_id] = new_dutch
                    save_dutch(data)
                    dutch_written = True
                msg = "수정했어요."
                if dutch_changed and not new_dutch:
                    msg = "더치페이를 해제했어요."
                elif spend_changed:
                    msg = f"더치페이로 저장했어요. 원금 {won(base)} 중 내가 내는 금액은 {won(mine)}이에요."
                elif dutch_changed:
                    total, got_sum, left = dutch_money(base, new_dutch)
                    msg = "친구에게 모두 받았어요." if total and not left else f"저장했어요. 남은 받을 돈은 {won(left)}이에요."
                if updates:
                    res = api.update_transaction(DATA_DIR, tx_id, updates)
                    log_csv_delay(res)
                    # DB에 저장됐으면(db_saved) 성공으로 본다. CSV 반영만 늦은 경우는 다음 저장·실행 때 자동 복구된다.
                    if not (res.get("updated") or res.get("db_saved")):
                        if dutch_written:
                            undo_dutch()
                        self.toast(res.get("reason", "수정하지 못했어요."), error=True)
                        return
                    dutch_written = False  # 수정까지 끝났으므로 되돌리지 않는다
                    self.close_edit()
                    self.report(res, msg)
                else:
                    if spend_changed:
                        refresh_analysis()
                    dutch_written = False
                    self.close_edit()
                    self.toast(msg)
            except Exception as ex:
                if dutch_written:
                    undo_dutch()
                self.toast(f"수정 실패: {ex}", error=True)

        buttons = ft.Column([
            ft.FilledButton(content=ft.Text("저장", size=16, weight=ft.FontWeight.W_700), bgcolor=BLUE,
                            on_click=save, height=54, expand=True,
                            style=ft.ButtonStyle(shape=ft.RoundedRectangleBorder(radius=16))),
        ], spacing=6, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)

        self._edit_view = ft.Column([top, summary, info_card, dutch_card, buttons], spacing=16)
        return self._edit_view

    def confirm_delete(self, tx_id, merchant):
        def do(e):
            self.page.pop_dialog()
            try:
                ok = api.delete_transaction(DATA_DIR, tx_id)
                if not ok:
                    # False여도 DB에서는 지워졌고 CSV 반영만 늦은 경우가 있다 → 원장에 남았는지로 판단
                    ok = not api.transaction_exists(DATA_DIR, tx_id)
                    if ok:
                        print("[CSV 반영 지연] 삭제는 완료, CSV는 다음 저장·실행 때 복구:", tx_id)
                        self._save_late = True
                if ok and self.screen == "edit":
                    self.close_edit()
                self.toast("삭제했어요." if ok else "삭제하지 못했어요.", error=not ok)
            except Exception as ex:
                self.toast(f"삭제 실패: {ex}", error=True)

        self.page.show_dialog(ft.AlertDialog(
            title=ft.Text("거래 삭제"),
            content=ft.Text(f"'{merchant}' 거래를 삭제할까요?\n삭제하면 되돌릴 수 없어요."),
            actions=[ft.TextButton(content=ft.Text("취소"), on_click=lambda e: self.page.pop_dialog()),
                     ft.FilledButton(content=ft.Text("삭제"), bgcolor=RED, on_click=do)],
        ))

    # ── 설정 ──
    def new_manual_fields(self, now) -> dict:
        """수기 지출 입력 칸 한 벌. data에 처음 값을 적어 두어, 사용자가 고쳤는지 알 수 있게 한다."""
        def drop(label, value, options, **kw):
            return ft.Dropdown(label=label, value=value, options=options, expand=True, **kw)

        def on_category(e):
            f_custom.visible = f_cat.value == ETC
            f_custom.update()

        f_custom = ft.TextField(label="분류 직접 입력(선택)", hint_text="비워 두면 '기타'로 저장돼요", max_length=12,
                                width=400)
        f_cat = drop("분류", ETC, [ft.DropdownOption(c) for c in MANUAL_CATEGORIES], on_select=on_category)
        fields = {
            "date": ft.TextField(label="결제일(YYYY-MM-DD)", value=now.strftime("%Y-%m-%d"), expand=True),
            "time": ft.TextField(label="시각(HH:MM:SS)", value=now.strftime("%H:%M:%S"), expand=True),
            "amount": ft.TextField(label="금액(원)", keyboard_type=ft.KeyboardType.NUMBER),
            "merchant": ft.TextField(label="사용처"),
            "custom": f_custom,
            "category": f_cat,
            "method": drop("결제 수단", "현금", [ft.DropdownOption(c) for c in PAY_METHODS]),
            "online": drop("온라인", "아니오", [ft.DropdownOption(c) for c in ("예", "아니오", "모름")]),
            "note": drop("비고", "none", [ft.DropdownOption(key=c, text=MANUAL_NOTE_TEXT.get(c, c)) for c in NOTES]),
        }
        for f in fields.values():
            f.data = f.value
        return fields

    def refresh_manual_time(self):
        """수기 지출의 날짜·시각을 직접 고치지 않았으면 지금으로 맞춘다."""
        now = datetime.now(KST)
        for key, value in (("date", now.strftime("%Y-%m-%d")), ("time", now.strftime("%H:%M:%S"))):
            field = (self._manual_fields or {}).get(key)
            if field is not None and field.value == field.data:
                field.value = field.data = value

    def settings_state(self):
        """설정 화면에 보이는 값들. 이 값이 그대로면 화면을 새로 만들 필요가 없다."""
        n = self.notifications
        return (self.budget, id(self._budget_field), id(self._manual_fields),
                n and (n.available, n.permission_granted, n.can_prompt))

    def build_settings(self):
        # 적는 중에 결제 알림 등으로 화면이 다시 그려지면 쓰던 칸을 그대로 다시 쓴다.
        f_budget = self._budget_field
        if f_budget is None or f_budget.value == f_budget.data:  # data: 처음 값. 같으면 고치지 않은 것
            f_budget = ft.TextField(label="월 목표 예산(원)", value=str(self.budget), data=str(self.budget),
                                    keyboard_type=ft.KeyboardType.NUMBER, expand=True)
            self._budget_field = f_budget

        def save_b(e):
            try:
                value = int(str(f_budget.value).replace(",", "").strip())
                if value <= 0:
                    raise ValueError
            except ValueError:
                self.toast("1원 이상의 정수를 입력하세요.", error=True)
                return
            if value > MAX_MONEY:
                self.toast("예산이 너무 커요. 1조원까지만 적을 수 있어요.", error=True)
                return
            try:
                save_budget(value)
            except OSError:
                traceback.print_exc()
                self.toast("예산을 저장하지 못했어요. 저장 공간을 확인하고 다시 해 주세요.", error=True)
                return
            self.budget = value
            self._budget_field = None
            try:
                write_budget_setting(value)
            except OSError:  # 분석 모듈은 앱 설정 파일의 예산을 먼저 읽으므로 실패해도 계산은 맞다
                traceback.print_exc()
            check_alarms()  # 예산을 바꿔 이미 단계를 넘었으면 바로 알림
            self.toast(f"목표 예산을 {won(value)}으로 저장했어요.")
            self.render()

        now = datetime.now(KST)
        fields = self._manual_fields
        if fields is not None:
            self.refresh_manual_time()
        if fields is None or all(f.value == f.data for f in fields.values()):  # 적던 내용이 없음
            fields = self._manual_fields = self.new_manual_fields(now)
        f_date, f_time, f_amount = fields["date"], fields["time"], fields["amount"]
        f_merchant, f_custom, f_cat = fields["merchant"], fields["custom"], fields["category"]
        f_method, f_online, f_note = fields["method"], fields["online"], fields["note"]

        def add(e):
            try:
                res = api.add_manual_transaction(
                    data_dir=DATA_DIR,
                    pay_date=f_date.value,
                    pay_time=f_time.value,
                    amount=check_money(int(str(f_amount.value).replace(",", "").strip())),
                    merchant=f_merchant.value,
                    category=manual_category(f_cat.value, f_custom.value),
                    pay_method=f_method.value,
                    is_online=f_online.value,
                    note=f_note.value,
                )
            except Exception as ex:
                self.toast(f"입력 오류: {ex}", error=True)
                return
            log_csv_delay(res)
            if res.get("accepted") or res.get("db_saved"):  # DB에 저장됐으면 성공(CSV는 자동 복구)
                self._manual_fields = None  # 저장했으니 입력 칸을 비운다
                self.render()
                if res.get("csv_error") or (res.get("callback") or {}).get("remaining"):
                    self.report(res, "추가되었습니다.")
                else:
                    self.toast("추가되었습니다")
            else:
                self.toast(res.get("reason", "저장하지 못했어요."), error=True)

        n = self.notifications
        notif_ok = n is not None and n.available
        if not notif_ok:
            notif_status, notif_color = "Android 휴대폰에서만 동작해요.", SUB
        elif n.permission_granted is None:
            notif_status, notif_color = "권한 확인 중이에요.", SUB
        elif n.permission_granted:
            notif_status, notif_color = "켜짐 · 카드·페이 결제 알림을 자동으로 기록해요.", BLUE
        else:
            notif_status, notif_color = "꺼짐 · '알림 접근 허용'에서 이 앱을 켜 주세요.", RED
        if notif_ok and n.permission_granted:
            if n.can_prompt is False:
                prompt_status, prompt_color = "꺼짐 · 눌러서 알림을 켜 주세요", RED
            elif n.can_prompt:
                prompt_status, prompt_color = "켜짐", BLUE
            else:
                prompt_status, prompt_color = "확인 중", SUB
        else:
            prompt_status, prompt_color = "알림 접근을 먼저 허용해 주세요", SUB

        async def open_notif(e):
            await self.notifications.open_permission_settings()

        async def open_prompt(e):
            await self.notifications.open_prompt_settings()

        async def check_notif(e):
            await self.notifications.refresh()
            self.render()

        def section(title):
            return ft.Container(ft.Text(title, size=13, weight=ft.FontWeight.W_700, color=SUB),
                                padding=ft.Padding.only(left=4, top=4))

        def setting_row(icon, title, subtitle, sub_color, on_click, trailing_icon=ft.Icons.CHEVRON_RIGHT):
            return ft.Container(
                ft.Row([
                    icon_box(icon, BLUE, CHIP_BG, 36),
                    ft.Column([ft.Text(title, size=14, weight=ft.FontWeight.W_600, color=TEXT),
                               ft.Text(subtitle, size=12, color=sub_color)], spacing=1, expand=True),
                    ft.Icon(trailing_icon, color=SUB, size=20),
                ], spacing=12),
                padding=ft.Padding.symmetric(vertical=8), on_click=on_click,
            )

        budget_card = card(ft.Column([
            ft.Row([ft.Text("월 목표 예산", size=14, color=SUB),
                    ft.Text(won(self.budget), size=20, weight=ft.FontWeight.W_800, color=TEXT)],
                   alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
            ft.Row([f_budget, ft.FilledButton(content=ft.Text("저장"), on_click=save_b, height=48)],
                   vertical_alignment=ft.CrossAxisAlignment.CENTER),
            ft.Text(f"기본값 {won(DEFAULT_BUDGET)}", size=11, color=SUB),
        ], spacing=10))

        notif_items = [ft.Row([
            ft.Container(width=8, height=8, border_radius=4, bgcolor=notif_color),
            ft.Text(notif_status, size=13, color=notif_color, expand=True),
        ], spacing=8)]
        if notif_ok:
            notif_items += [
                ft.Divider(height=8, color=CARD_BORDER),
                setting_row(ft.Icons.NOTIFICATIONS_ACTIVE_OUTLINED, "알림 접근 허용", "결제 알림을 읽을 수 있게 허용",
                            SUB, open_notif),
                setting_row(ft.Icons.SWAP_HORIZ, "계좌이체 '소비인가요?' 팝업", prompt_status, prompt_color, open_prompt),
                setting_row(ft.Icons.REFRESH, "상태 다시 확인", "권한과 받은 알림을 지금 확인", SUB, check_notif,
                            trailing_icon=ft.Icons.REFRESH),
            ]
        notif_card = card(ft.Column(notif_items, spacing=4))

        manual_card = card(ft.Column([
            ft.Row([f_date, f_time]),
            f_amount,
            f_merchant,
            ft.Row([f_cat]),
            f_custom,
            ft.Row([f_method]),
            ft.Row([f_online, f_note]),
            ft.FilledButton(content=ft.Text("지출 추가"), icon=ft.Icons.ADD, on_click=add, width=400, height=48),
        ], spacing=12))

        return ft.Column([
            header("앱 설정", "설정"),
            section("예산"),
            budget_card,
            section("결제 알림"),
            notif_card,
            section("수기 지출"),
            manual_card,
        ], spacing=10)


def main(page: ft.Page):
    page.title = "덜씀"
    page.bgcolor = BG
    page.padding = 0
    page.theme_mode = ft.ThemeMode.LIGHT
    page.theme = ft.Theme(color_scheme_seed=BLUE)
    try:
        page.window.width = 400
        page.window.height = 860
    except Exception:
        pass

    if IMPORT_ERROR:
        page.add(ft.SafeArea(ft.Column([
            ft.Text("모듈을 불러오지 못했어요", size=20, weight=ft.FontWeight.W_800, color=RED),
            ft.Text(IMPORT_ERROR, size=11, selectable=True),
        ], scroll=ft.ScrollMode.AUTO), expand=True))
        return

    try:
        BudgetApp(page).start()
    except Exception as ex:
        traceback.print_exc()  # 자세한 내용은 로그에만
        show_start_error(page, ex)


def show_start_error(page, ex):
    """앱을 시작하지 못했을 때 영어 오류 문구 대신 보여 주는 안내."""
    if isinstance(ex, sqlite3.DatabaseError):
        title = "지출 기록을 열지 못했어요"
        text = ("지출 기록 파일이 손상됐거나 다른 곳에서 쓰이고 있어요. 앱을 완전히 닫았다가 다시 열어 주세요.\n"
                "계속 이 화면이 나오면 개발팀에 알려 주세요. 기록 파일은 지우지 않고 그대로 두었어요.")
    else:
        title = "앱을 시작하지 못했어요"
        text = "앱을 완전히 닫았다가 다시 열어 주세요.\n계속 이 화면이 나오면 개발팀에 알려 주세요."
    page.navigation_bar = None
    page.clean()
    page.add(ft.SafeArea(ft.Container(ft.Column([
        ft.Icon(ft.Icons.ERROR_OUTLINE, color=RED, size=40),
        ft.Text(title, size=20, weight=ft.FontWeight.W_800, color=TEXT),
        ft.Text(text, size=14, color=SUB),
    ], spacing=12), padding=24), expand=True))
    page.update()


if __name__ == "__main__":
    ft.run(main)
