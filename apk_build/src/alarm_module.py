"""가계부 앱 알람 모듈: 결제가 저장될 때마다 check_payments() → 예산·반복 결제·위험도 알람"""

import json

import alarm_store_module as store
import analysis_module as a

# 시험값
MAX_PAYMENTS_SHOWN = 5
MIN_OVER_DAYS = 2              # 위험도 경고에 필요한 과소비 날짜 수
BUDGET_LEVELS = [50, 70, 80, 90, 100]   # 월 목표 예산 사용률(%)

STATE = {"storage_dir": None}


# 1. 시작과 파일
def start(storage_dir=None):
    if storage_dir is None:
        storage_dir = a.CONFIG.get("storage_dir", "analysis_data")   # 분석 모듈과 같은 폴더
    storage_dir = str(storage_dir)
    STATE["storage_dir"] = storage_dir
    store.set_folder(storage_dir)


def read_json(name):
    if STATE["storage_dir"] is None:
        start()
    try:
        with open(STATE["storage_dir"] + "/" + name, "r", encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return None


def read_analysis():
    """이전 형식이거나 구조가 맞지 않으면 None"""
    data = read_json("analysis_data.json")
    if type(data) != dict:
        return None
    if type(data.get("records")) != list or type(data.get("settings")) != dict:
        return None
    if type(data.get("small_payments")) != dict or type(data.get("installments")) != list:
        return None
    return data


def payments_text(rows):
    """최근 5건 + '외 N건'"""
    pairs = []
    for i, row in enumerate(rows):
        pairs.append((row["date"] + " " + row["time"], i))
    pairs.sort()
    ordered = []
    for paid_at, i in pairs:
        ordered.append(rows[i])
    shown = ordered[-MAX_PAYMENTS_SHOWN:]
    parts = []
    for row in shown:
        parts.append(f"{row['date'][5:]} {row['time'][:5]} {row['net']:,}원 {row['merchant']}")
    text = " / ".join(parts)
    if len(ordered) > len(shown):
        text += f" 외 {len(ordered) - len(shown)}건"
    return text


# 2. 예산 경고
def latest_payment(rows):
    latest = []
    for row in rows:
        if not latest or row["date"] + row["time"] > latest[0]["date"] + latest[0]["time"]:
            latest = [row]
    return latest


def month_spending(analysis, month):
    total = 0
    for row in analysis["records"]:
        if row["date"][:7] == month:
            total += row["net"]
    return total


def check_budget(date_text=None, time_text=None, budget=None):
    """budget 없으면 앱 설정, 그다음 settings 월목표예산"""
    if date_text is None:
        date_text = a.now_text("%Y-%m-%d")
        time_text = a.now_text("%H:%M:%S")
    analysis = read_analysis()
    if analysis is None:
        return {"result": "판단 보류", "reason": "분석 결과 파일이 없거나 이전 형식입니다."}
    if budget is not None:
        budget = a.to_int(budget)
    else:
        budget = a.read_app_budget(STATE["storage_dir"])
        if budget is None:
            budget = analysis["settings"].get("월목표예산")
    if budget is None or budget <= 0:
        return {"result": "판단 보류", "reason": "월 목표 예산이 없습니다."}

    with store.LOCK:                   # 중복 방지
        month = date_text[:7]
        spent = month_spending(analysis, month)
        rate = spent * 100 / budget
        target = f"{month}|{budget}"          # 예산을 바꾸면 단계를 새로 셈
        highest_sent = store.highest_budget_level(target)
        level = None
        for step in BUDGET_LEVELS:
            if rate >= step and step > highest_sent:
                level = step               # 가장 높은 단계만
        result = {"result": "알림 없음", "spent": spent, "budget": budget, "rate": round(rate, 1)}
        if level is None:
            return result

        left = budget - spent
        message = f"이번 달 목표 예산 {budget:,}원 중 {spent:,}원({rate:.0f}%)을 썼어요. "
        if left >= 0:
            message += f"남은 예산은 {left:,}원이에요."
        else:
            message += f"예산을 {-left:,}원 넘었어요."
        result["result"] = "경고"
        result["level"] = level
        this_month = []
        for row in analysis["records"]:
            if row["date"][:7] == month and row["net"] > 0:
                this_month.append(row)
        last = payments_text(latest_payment(this_month))
        title = f"예산 {level}% 사용"
        if level == 100:
            title = "예산 초과"
        result["alarm"] = store.add_alarm(date_text, time_text, "예산", target, level, title,
                                          message, last)
        return result


# 3. 반복 결제
def scope_text(scope):
    category, online = scope.split("|")
    if online == "예":
        return category + "(온라인)"
    return category + "(오프라인)"


def sent_within_7_days(kinds, scope, today):
    last = store.last_alarm_date(kinds, scope)
    return last is not None and today - a.day_number(last) < a.REPEAT_DAYS


def total_net(rows):
    total = 0
    for row in rows:
        total += row["net"]
    return total


def check_repeat(date_text, time_text):
    """같은 범위는 7일에 한 번"""
    analysis = read_analysis()
    if analysis is None:
        return []
    records = analysis["records"]
    limit = analysis["small_payments"]["limit"]
    today = a.day_number(date_text)
    scopes = []
    for row in records:
        scope = a.scope_key(row)
        if row["kind"] == "일반" and scope not in scopes:
            scopes.append(scope)
    alarms = []
    with store.LOCK:
        for scope in scopes:
            small = a.repeat_rows(records, date_text, scope, limit)
            every = a.repeat_rows(records, date_text, scope)
            name = scope_text(scope)
            if len(small) >= a.REPEAT_COUNT and not sent_within_7_days(["반복", "소액 반복"], scope, today):
                message = (f"최근 7일 동안 {name}에서 {limit:,}원 이하 결제를 {len(small)}번, "
                           f"모두 {total_net(small):,}원 했어요.")
                alarms.append(store.add_alarm(date_text, time_text, "소액 반복", scope, len(small),
                                              name + " 소액 반복 결제", message, payments_text(small)))
            elif len(every) >= a.REPEAT_COUNT and not sent_within_7_days(["반복", "소액 반복"], scope, today):
                message = f"최근 7일 동안 {name}에서 {len(every)}번, 모두 {total_net(every):,}원을 결제했어요."
                alarms.append(store.add_alarm(date_text, time_text, "반복", scope, len(every),
                                              name + " 반복 결제", message, payments_text(every)))
    return alarms


# 4. 결제 위험도
def over_days(records, scope):
    days = []
    for row in records:
        if row["label"] == "과소비" and a.scope_key(row) == scope and row["date"] not in days:
            days.append(row["date"])
    return len(days)


def check_risk(date_text, time_text):
    """오늘 마지막 결제의 위험도 R이 경고 기준 이상이면 알린다 (결제마다 한 번)."""
    analysis = read_analysis()
    if analysis is None:
        return {"result": "판단 보류", "reason": "분석 결과 파일이 없거나 이전 형식입니다."}
    today = []
    for row in analysis["records"]:
        if row["date"] == date_text and row["kind"] == "일반" and row["label"] != "계획된 구매":
            today.append(row)
    if not today:
        return {"result": "알림 없음", "reason": "오늘 판단할 결제가 없습니다."}
    row = latest_payment(today)[0]
    scope = a.scope_key(row)
    coefficient = analysis.get("coefficients", {}).get(scope)
    value = None
    if coefficient is not None:
        value = a.risk(row["factors"], coefficient)
    if value is None:
        return {"result": "판단 보류", "reason": "학습된 계수가 아직 없습니다.", "tx_id": row["tx_id"]}
    threshold = round(a.alarm_threshold(analysis, date_text, scope), 6)
    days = over_days(analysis["records"], scope)
    result = {"result": "알림 없음", "tx_id": row["tx_id"], "scope": scope, "risk": value,
              "threshold": threshold, "over_days": days}
    if value < threshold:
        result["reason"] = "위험도가 경고 기준보다 낮습니다."
        return result
    if days < MIN_OVER_DAYS:
        result["reason"] = "과소비한 날이 아직 적습니다."
        return result
    with store.LOCK:
        if store.last_alarm_date(["위험"], row["tx_id"]) is not None:
            result["reason"] = "이 결제는 이미 알렸습니다."
            return result
        count = analysis["label_counts"][scope][0]
        message = (f"{scope_text(scope)}에서 과소비가 잦았던 때와 비슷해요 "
                   f"(과소비 {count}번, {days}일). 위험도 {value:.2f} / 기준 {threshold:.2f}")
        result["result"] = "경고"
        result.pop("reason", None)
        result["alarm"] = store.add_alarm(date_text, time_text, "위험", row["tx_id"], value, "과소비 주의",
                                          message, payments_text([row]))
    return result


def check_payments(date_text=None, time_text=None, budget=None):
    """결제 저장 때마다 부름"""
    if date_text is None:
        date_text = a.now_text("%Y-%m-%d")
        time_text = a.now_text("%H:%M:%S")
    return {"budget": check_budget(date_text, time_text, budget),
            "repeat": check_repeat(date_text, time_text),
            "risk": check_risk(date_text, time_text)}
