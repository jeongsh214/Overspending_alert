"""알람 기록(alarm_log.csv) 저장과 화면 전달"""

import csv
import os
import threading

LOG_COLUMNS = ["알람 번호", "날짜", "시각", "종류", "대상", "값", "제목", "문구", "결제 내역", "읽음"]
NEED_COLUMNS = ["날짜", "종류", "대상", "값", "읽음"]   # 없으면 깨진 파일 (옛 기록은 '결제 내역'이 없음)

STORE = {"folder": None, "listener": None}
LOCK = threading.RLock()


# 1. 파일
def set_folder(folder):
    STORE["folder"] = str(folder)


def log_path():
    return STORE["folder"] + "/alarm_log.csv"


def read_log():
    rows = []
    if STORE["folder"] is None:
        return rows
    with LOCK:                         # 교체 중에 열면 Windows에서 저장 실패
        broken = False
        try:
            with open(log_path(), "r", encoding="utf-8") as f:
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
        except (UnicodeDecodeError, csv.Error):
            broken = True              # 글자가 깨짐
        if not broken:
            for column in NEED_COLUMNS:
                if column not in header:
                    broken = True      # 열 이름이 깨짐
            text = ""
            for row in rows:
                text += "".join(row.values())
            if "\x00" in text:
                broken = True          # 저장 도중 꺼짐
        if broken:
            try:
                os.replace(log_path(), broken_path())     # 깨진 파일은 옮겨 두고 새로 시작
            except OSError:
                pass                   # 못 옮겨도 다음 저장 때 새 기록으로 바뀜
            return []
    return rows


def broken_path():
    return STORE["folder"] + "/alarm_log.broken.csv"


def to_level(text):
    """예산 단계 글자 → 숫자. 깨진 값은 0"""
    text = str(text).strip()
    if text.isdigit():
        return int(text)
    return 0


def save_log(rows):
    """임시 파일에 쓰고 교체"""
    if STORE["folder"] is None:
        raise RuntimeError("먼저 alarm_module.start()를 부르세요.")
    os.makedirs(STORE["folder"], exist_ok=True)
    temp = log_path() + ".tmp"
    with open(temp, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(LOG_COLUMNS)
        for row in rows:
            line = []
            for column in LOG_COLUMNS:
                line.append(row.get(column, ""))      # 옛 기록은 빈칸
            writer.writerow(line)
    os.replace(temp, log_path())


# 2. 저장과 화면 전달
def set_listener(func):
    """새 알람마다 func(알람)"""
    STORE["listener"] = func


def add_alarm(date_text, time_text, kind, target, value, title, message, payments=""):
    with LOCK:
        rows = read_log()
        alarm = {"알람 번호": "AL%03d" % (len(rows) + 1), "날짜": date_text, "시각": time_text,
                 "종류": kind, "대상": target, "값": str(value), "제목": title, "문구": message,
                 "결제 내역": payments, "읽음": "아니오"}
        rows.append(alarm)
        save_log(rows)
    if STORE["listener"] is not None:
        STORE["listener"](alarm)
    return alarm


def highest_budget_level(target):
    """target: '2026-12|500000'. 없으면 0"""
    highest = 0
    for row in read_log():
        if row["종류"] == "예산" and row["대상"] == target:
            highest = max(highest, to_level(row["값"]))
    return highest


def last_alarm_date(kinds, target):
    """없으면 None"""
    last = None
    for row in read_log():
        if row["종류"] in kinds and row["대상"] == target:
            last = row["날짜"]
    return last


# 3. 종 아이콘
def get_alarm_history():
    """최근 것부터"""
    rows = read_log()
    rows.reverse()
    return rows


def unread_count():
    count = 0
    for row in read_log():
        if row["읽음"] == "아니오":
            count += 1
    return count


def mark_all_read():
    with LOCK:
        rows = read_log()
        for row in rows:
            row["읽음"] = "예"
        save_log(rows)
