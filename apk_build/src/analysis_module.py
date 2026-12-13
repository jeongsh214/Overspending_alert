"""가계부 앱 분석 모듈. 입력: budget_transactions.csv, settings.csv"""

import csv
import json
import math
import os
import time

# 시험값
STEP = 0.05                 # 학습 폭
ALERT_THRESHOLD = 0.5
BASELINE_DAYS = 180
MIN_BASELINE_RECORDS = 10
IQR_FENCE = 1.5             # Q3 + 1.5 × IQR
UI_DAYS = 30
KST_SECONDS = 9 * 3600

SMALL_PAYMENT_RATE = 0.01      # 소액: 목표 예산의 1%
SMALL_PAYMENT_DEFAULT = 10000  # 예산 없을 때
REPEAT_DAYS = 7
REPEAT_COUNT = 3
THRESHOLD_DISCOUNT = 0.05      # 조건마다 기준 낮춤

FACTORS = ["promo", "time", "payday", "rest"]
WARNING_EXCLUDED = ["외식", "의료/건강", "고정지출"]  # 총지출만
UNKNOWN_CATEGORIES = ["", "미상"]
UI_COLUMNS = ["거래번호", "결제일시", "실제지출액", "가맹점", "분류", "온라인여부", "과소비여부", "결제상태"]
STATUS_TEXT = {"approved": "완료", "partially_refunded": "부분취소", "canceled": "취소"}

CONFIG = {}


# 1. 날짜
def day_number(date_text):
    """빼면 날짜 차이."""
    parts = date_text.split("-")
    year = int(parts[0])
    month = int(parts[1])
    day = int(parts[2])
    month_days = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
    if (year % 4 == 0 and year % 100 != 0) or year % 400 == 0:
        month_days[1] = 29
    before = year - 1
    days = before * 365 + before // 4 - before // 100 + before // 400
    return days + sum(month_days[:month - 1]) + day


def to_seconds(date_time_text):
    day_text, time_text = date_time_text.split(" ")
    parts = time_text.split(":")
    return day_number(day_text) * 86400 + int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2])


def month_number(date_text):
    parts = date_text.split("-")
    return int(parts[0]) * 12 + int(parts[1]) - 1


def now_text(pattern):
    """한국 시간 (휴대폰 시계 지역과 무관)"""
    return time.strftime(pattern, time.gmtime(time.time() + KST_SECONDS))


def today_text():
    if CONFIG.get("today"):
        return CONFIG["today"]
    return now_text("%Y-%m-%d")


def cycle_index(date_text, base_date, cycle_days):
    """기준일 +1 → 중간 0 → 직전 -1"""
    if not base_date or not cycle_days:
        return None
    passed = (day_number(date_text) - day_number(base_date)) % cycle_days
    return 1 - 2 * passed / cycle_days


# 2. 파일
def read_csv_rows(path):
    rows = []
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            lines = csv.reader(f)
            header = next(lines)
            for line in lines:
                row = {}
                for i in range(len(header)):
                    if i < len(line):
                        row[header[i]] = line[i]
                    else:
                        row[header[i]] = ""
                rows.append(row)
    except (FileNotFoundError, StopIteration):
        return []
    return rows


def read_settings(path):
    settings = {"최근급여일": None, "급여주기일수": None, "최근휴무일": None, "휴무주기일수": None,
                "월목표예산": None}
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            for line in csv.reader(f):
                if len(line) >= 2 and line[0] in settings and line[1].strip() != "":
                    settings[line[0]] = line[1].strip()
    except FileNotFoundError:
        return settings
    for key in ["급여주기일수", "휴무주기일수", "월목표예산"]:
        if settings[key] is not None:
            settings[key] = to_int(settings[key])
            if settings[key] is not None and settings[key] <= 0:
                settings[key] = None
    for key in ["최근급여일", "최근휴무일"]:
        if settings[key] is not None:
            settings[key] = to_date(settings[key])
    return settings


def read_app_budget(folder):
    """앱 설정 app_settings.json의 budget. 저장 폴더와 그 위 폴더에서 찾는다."""
    folder = str(folder)
    parent = os.path.dirname(os.path.abspath(folder))
    for path in [folder + "/app_settings.json", parent + "/app_settings.json"]:
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (FileNotFoundError, ValueError):
            continue
        if type(data) == dict and "budget" in data:
            budget = to_int(data["budget"])
            if budget is not None and budget > 0:
                return budget
    return None


def file_path(name):
    return CONFIG["storage_dir"] + "/" + name


def load_json(name, default):
    try:
        with open(file_path(name), "r", encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return default


def save_json(name, data):
    with open(file_path(name), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def to_int(text):
    """'50,000원' → 50000. 숫자가 아니면 None"""
    text = str(text).replace(",", "").replace("원", "").strip()
    try:
        return int(float(text))
    except (ValueError, OverflowError):     # 글자, inf
        return None


def to_date(text):
    """'YYYY-MM-DD'가 아니면 None"""
    parts = str(text).strip().split("-")
    if len(parts) != 3:
        return None
    try:
        month = int(parts[1])
        day = int(parts[2])
        int(parts[0])
    except ValueError:
        return None
    if month < 1 or month > 12 or day < 1 or day > 31:
        return None
    return str(text).strip()


def to_number(text):
    """빈칸·문자는 None"""
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


# 3. 거래 정리
def make_row(line):
    amount = int(line["원결제액"])
    status = line["결제 상태"]
    canceled = to_number(line["부분 취소 금액"])
    if canceled is None:
        canceled = 0
    net = amount - int(canceled)
    if status == "canceled":
        net = 0

    row = {"tx_id": line["결제 번호"], "date": line["결제 날짜"], "time": line["결제 시각"],
           "online": line["온라인 구매 여부"], "category": line["구매한 물품 분류"],
           "merchant": line["가맹점"], "status": status, "amount": amount, "net": net,
           "promo": to_number(line["행사 수준"]), "note": line["비고"],
           "installment": to_number(line["할부 개월수"])}
    row["paid_at"] = row["date"] + " " + row["time"]

    if status == "canceled" or net <= 0:
        row["kind"] = "취소"
    elif row["category"] in WARNING_EXCLUDED:
        row["kind"] = "외식"
    elif row["category"] in UNKNOWN_CATEGORIES or row["online"] not in ["예", "아니오"]:
        row["kind"] = "모름"
    else:
        row["kind"] = "일반"
    return row


def scope_key(row):
    """예: '쇼핑|아니오'"""
    return row["category"] + "|" + row["online"]


def sort_rows(rows):
    pairs = []
    for i, row in enumerate(rows):
        pairs.append((row["paid_at"], row["tx_id"], i))
    pairs.sort()
    result = []
    for paid_at, tx_id, i in pairs:
        result.append(rows[i])
    return result


# 4. 금액 판정
def quantile(values, p):
    position = (len(values) - 1) * p
    low = int(position)
    if low + 1 >= len(values):
        return values[low]
    return values[low] + (values[low + 1] - values[low]) * (position - low)


def judge(row, history):
    """history: [(초, 금액), ...]"""
    row["limit"] = None
    row["base_count"] = None
    if row["kind"] == "취소":
        row["label"] = "취소"
        return
    if row["kind"] == "외식":
        row["label"] = "경고 제외"
        return
    if row["kind"] == "모름":
        row["label"] = "분류 미확정"
        return

    now = to_seconds(row["paid_at"])
    start = now - BASELINE_DAYS * 86400
    amounts = []
    for seconds, amount in history:
        if start <= seconds < now:
            amounts.append(amount)
    row["base_count"] = len(amounts)
    if len(amounts) >= MIN_BASELINE_RECORDS:
        amounts.sort()
        q1 = quantile(amounts, 0.25)
        q3 = quantile(amounts, 0.75)
        row["limit"] = round(q3 + IQR_FENCE * (q3 - q1), 2)

    if row["note"] == "계획된 구매":
        row["label"] = "계획된 구매"
    elif row["limit"] is None:
        row["label"] = "기준 준비 중"
    elif row["net"] > row["limit"]:
        row["label"] = "과소비"
    else:
        row["label"] = "일반"


# 5. 요인과 계수
def make_factors(pay_date, pay_time, promo, settings):
    parts = pay_time.split(":")
    hour = int(parts[0]) + int(parts[1]) / 60
    return {"promo": promo,
            "time": round(math.cos(2 * math.pi * hour / 24), 6),
            "payday": cycle_index(pay_date, settings["최근급여일"], settings["급여주기일수"]),
            "rest": cycle_index(pay_date, settings["최근휴무일"], settings["휴무주기일수"])}


def sign(value):
    if value > 0:
        return 1
    if value < 0:
        return -1
    return 0


def count_labels(rows):
    """{범위: [과소비, 일반]}"""
    counts = {}
    for row in rows:
        if row["label"] in ["과소비", "일반"]:
            scope = scope_key(row)
            if scope not in counts:
                counts[scope] = [0, 0]
            if row["label"] == "과소비":
                counts[scope][0] += 1
            else:
                counts[scope][1] += 1
    return counts


def learn(coefficient, factors, label, down):
    for name in FACTORS:
        value = factors[name]
        if value is None or value == 0:
            continue
        if label == "과소비":
            new_value = coefficient[name] + STEP * sign(value)
        else:
            new_value = coefficient[name] - down * sign(value)
        coefficient[name] = round(max(-1, min(1, new_value)), 6)


def risk(factors, coefficient):
    """R = Σ 요인 × 계수"""
    total = 0
    used = 0
    for name in FACTORS:
        if factors[name] is not None and coefficient.get(name, 0) != 0:
            total += factors[name] * coefficient[name]
            used += 1
    if used == 0:
        return None
    return round(total, 6)


# 6. 반복 결제·소액·할부
def small_payment_limit(settings):
    budget = settings["월목표예산"]
    if budget is None or budget <= 0:
        return SMALL_PAYMENT_DEFAULT
    return round(budget * SMALL_PAYMENT_RATE)


def repeat_rows(records, date_text, scope, limit=None):
    """최근 7일 결제. limit: 그 금액 이하만"""
    end = day_number(date_text)
    found = []
    for row in records:
        if row["kind"] != "일반" or row["label"] == "계획된 구매":
            continue
        if limit is not None and row["net"] > limit:
            continue
        if scope_key(row) == scope and end - REPEAT_DAYS < day_number(row["date"]) <= end:
            found.append(row)
    return found


def repeat_count(records, date_text, scope, limit=None):
    return len(repeat_rows(records, date_text, scope, limit))


def repeat_summary(rows, limit=None):
    recent = {}
    repeated = []
    for row in rows:
        scope = scope_key(row)
        if row["kind"] == "일반" and scope not in recent:
            recent[scope] = repeat_count(rows, today_text(), scope, limit)
            if recent[scope] >= REPEAT_COUNT:
                repeated.append(scope)
    return {"recent_7_days": recent, "repeated_scopes": repeated}


def small_payment_summary(rows, settings):
    limit = small_payment_limit(settings)
    basis = f"월 목표 예산의 {SMALL_PAYMENT_RATE * 100:g}%"
    if settings["월목표예산"] is None or settings["월목표예산"] <= 0:
        basis = "목표 예산 없음: 기본값"
    result = {"limit": limit, "basis": basis}
    result.update(repeat_summary(rows, limit))
    return result


def installment_periods(rows):
    periods = []
    for row in rows:
        if row["kind"] != "일반" or row["installment"] is None or row["installment"] < 2:
            continue
        start = month_number(row["date"])
        end = start + int(row["installment"]) - 1
        over = 0
        for other in rows:
            if other["label"] == "과소비" and start <= month_number(other["date"]) <= end:
                over += 1
        periods.append({"tx_id": row["tx_id"], "start_month": row["date"][:7],
                        "months": int(row["installment"]), "overspending_count": over})
    return periods


def alarm_threshold(data, date_text, scope):
    threshold = ALERT_THRESHOLD
    if THRESHOLD_DISCOUNT is None:
        return threshold
    if repeat_count(data["records"], date_text, scope) >= REPEAT_COUNT:
        threshold -= THRESHOLD_DISCOUNT
    limit = data["small_payments"]["limit"]
    if repeat_count(data["records"], date_text, scope, limit) >= REPEAT_COUNT:
        threshold -= THRESHOLD_DISCOUNT          # 소액이면 한 번 더
    for period in data["installments"]:
        start = month_number(period["start_month"] + "-01")
        if start <= month_number(date_text) < start + period["months"] and period["overspending_count"] > 0:
            threshold -= THRESHOLD_DISCOUNT
            break
    return threshold


# 7. 재무 요약
def finance_summary(rows):
    today = day_number(today_text())
    start = today - BASELINE_DAYS + 1
    first = today
    total_spend = 0
    for row in rows:
        day = day_number(row["date"])
        if start <= day <= today:
            total_spend += row["net"]
            first = min(first, day)
    covered_days = today - max(first, start) + 1
    return {"window_days": BASELINE_DAYS, "covered_days": covered_days, "total_spend": total_spend,
            "monthly_average_spend": round(total_spend * 30 / covered_days)}


# 8. UI
def ui_row(record):
    online = record["online"]
    if online not in ["예", "아니오"]:
        online = "모름"
    return {"거래번호": record["tx_id"], "결제일시": record["paid_at"], "실제지출액": record["net"],
            "가맹점": record["merchant"], "분류": record["category"], "온라인여부": online,
            "과소비여부": record["label"], "결제상태": STATUS_TEXT.get(record["status"], "미확정")}


def write_ui_csv(records, dates):
    for day in sorted(dates):
        with open(file_path("ui_" + day + ".csv"), "w", encoding="utf-8", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(UI_COLUMNS)
            for record in records:
                if record["date"] == day:
                    values = ui_row(record)
                    line = []
                    for column in UI_COLUMNS:
                        line.append(values[column])
                    writer.writerow(line)


def get_ui_data(today=None):
    if today is None:
        today = today_text()
    today_day = day_number(today)
    data = load_json("analysis_data.json", {"records": []})
    recent = []
    today_rows = []
    count = 0
    for record in data["records"]:
        day = day_number(record["date"])
        if today_day - UI_DAYS + 1 <= day <= today_day:
            item = ui_row(record)
            recent.append(item)
            if item["과소비여부"] == "과소비":
                count += 1
            if record["date"] == today:
                today_rows.append(item)
    return {"recent_30_days": recent, "overspending_count_30_days": count,
            "today_transactions": today_rows}


# 9. 전체 계산
def rebuild_all():
    source = CONFIG["source_data_dir"]
    rows = []
    for line in read_csv_rows(source + "/budget_transactions.csv"):
        rows.append(make_row(line))
    rows = sort_rows(rows)
    settings = read_settings(CONFIG["settings_path"])
    app_budget = read_app_budget(CONFIG["storage_dir"])
    if app_budget is not None:
        settings["월목표예산"] = app_budget          # 앱 설정 우선

    # 판정: 이전 일반 지출만 기준
    histories = {}
    for row in rows:
        row["factors"] = make_factors(row["date"], row["time"], row["promo"], settings)
        scope = scope_key(row)
        if scope not in histories:
            histories[scope] = []
        judge(row, histories[scope])
        if row["kind"] == "일반":
            histories[scope].append((to_seconds(row["paid_at"]), row["net"]))

    # 학습
    counts = count_labels(rows)
    coefficients = {}
    for row in rows:
        if row["label"] not in ["과소비", "일반"]:
            continue
        scope = scope_key(row)
        if scope not in coefficients:
            coefficients[scope] = {}
            for name in FACTORS:
                coefficients[scope][name] = 0.0
        over_count = counts[scope][0]
        normal_count = counts[scope][1]
        down = 0
        if normal_count > 0:
            down = STEP * over_count / normal_count
        learn(coefficients[scope], row["factors"], row["label"], down)

    old = load_json("analysis_data.json", {"records": []})
    finance = finance_summary(rows)
    data = {"updated_at": today_text(), "settings": settings, "coefficients": coefficients,
            "label_counts": counts, "finance": finance,
            "repeat_payments": repeat_summary(rows), "small_payments": small_payment_summary(rows, settings),
            "installments": installment_periods(rows),
            "records": rows}
    save_json("analysis_data.json", data)

    # 지워진 거래 날짜도
    dates = set()
    try:
        for record in old["records"]:
            dates.add(record["date"])
    except (TypeError, KeyError):
        pass
    for row in rows:
        dates.add(row["date"])
    write_ui_csv(rows, dates)

    if CONFIG["on_ui_update"] is not None:
        CONFIG["on_ui_update"](get_ui_data())
    return data


# 10. 조사 모듈 연결
def analyze(tx_id, change_type, revision):
    if not CONFIG:
        raise RuntimeError("먼저 initialize()를 호출하세요.")
    data = rebuild_all()
    for row in data["records"]:
        if row["tx_id"] == tx_id:
            return {"tx_id": tx_id, "revision": revision, "label": row["label"]}
    if change_type in ["deleted", "updated"]:
        return {"tx_id": tx_id, "revision": revision, "label": None}
    raise ValueError(f"조사 CSV에 없는 거래입니다: {tx_id}")


def initialize(storage_dir="analysis_data", source_data_dir="local_data", collector_api=None,
               settings_path=None, today=None, on_ui_update=None):
    storage_dir = str(storage_dir)                   # Path도 받음
    CONFIG.clear()
    CONFIG["storage_dir"] = storage_dir
    CONFIG["source_data_dir"] = str(source_data_dir)
    CONFIG["settings_path"] = str(settings_path or storage_dir + "/settings.csv")
    CONFIG["today"] = today
    CONFIG["on_ui_update"] = on_ui_update
    os.makedirs(storage_dir, exist_ok=True)
    rebuild_all()
    if collector_api is not None:
        collector_api.register_analysis_callback(analyze, data_dir=source_data_dir)
    return get_ui_data()


if __name__ == "__main__":
    from collector import api

    initialize(collector_api=api, source_data_dir="local_data")
