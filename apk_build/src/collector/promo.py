import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .db import get_conn

KST = timezone(timedelta(hours=9))

# 시범 조사처(올리브영 이벤트, 원신 공식 뉴스) 기본 행사 일정표
DEFAULT_EVENTS = [
    {
        "event_id": "GENSHIN_202611_BANNER",
        "brand_keywords": ["원신", "genshin", "hoyoverse"],
        "event_name": "원신 신규 캐릭터 기원 배너",
        "start_dt": "2026-11-25 11:00:00",  # 시작 시각 포함 (<=)
        "end_dt": "2026-12-16 18:59:59",    # 종료 시각 제외 (<)
        "channels": ["예"],
        "branches": [],
        "target_items": ["기원", "배너", "창세의 결정", "공월", "신규 캐릭터"],
        "excluded_items": ["굿즈", "피규어"],
        "option1_sources": [
            {"name": "naver_datalab", "X": 0.60, "M": 0.20, "B": 0.30},
            {"name": "independent_media", "X": 6.0, "M": 4.0, "B": 3.0},
        ],
        "collected_at": "2026-11-28 09:00:00",
    },
    {
        "event_id": "OLIVEYOUNG_202612_OLYOUNG",
        "brand_keywords": ["올리브영", "oliveyoung"],
        "event_name": "올영세일 정기 할인 행사",
        "start_dt": "2026-12-01 00:00:00",
        "end_dt": "2026-12-08 00:00:00",
        "channels": ["예", "아니오"],
        "branches": [],
        "target_items": [],
        "excluded_items": ["기프트카드", "상품권", "쇼핑백"],
        "option1_sources": [],
        "collected_at": "2026-12-01 09:00:00",
    },
]

SURVEYED_BRAND_KEYWORDS = (
    "올리브영", "oliveyoung",
    "원신", "genshin", "hoyoverse",
)

AMBIGUOUS_STORE_KEYWORDS = (
    "google play", "구글플레이", "구글 플레이", "app store", "애플", "원스토어", "갤럭시 스토어",
)


def _parse_kst(dt_str: str) -> datetime:
    return datetime.strptime(dt_str.strip(), "%Y-%m-%d %H:%M:%S").replace(tzinfo=KST)


def calc_source_k(x: float | None, m: float | None, b: float | None) -> float | None:
    if x is None or m is None or x < 0 or m <= 0:
        return None
    q = x / (x + m)
    if b is None or b <= 0:
        return q
    g = max(0.0, (x - b) / (x + b))
    return q + q * (1.0 - q) * g


def compute_promo_option1_f(sources: list[dict]) -> float | None:
    ks = []
    for src in sources:
        k = calc_source_k(src.get("X"), src.get("M"), src.get("B"))
        if k is not None:
            ks.append(k)
    if not ks:
        return None
    return 2.0 * (sum(ks) / len(ks)) - 1.0


def load_events(events_json_path: str | Path | None = None) -> list[dict]:
    if events_json_path and Path(events_json_path).is_file():
        return json.loads(Path(events_json_path).read_text(encoding="utf-8"))
    return DEFAULT_EVENTS


def evaluate_promo_level(
    pay_date: str,
    pay_time: str,
    merchant: str,
    item_name: str,
    is_online: str,
    mode: str = "option2",
    events: list[dict] | None = None,
    enforce_48h_freshness: bool = True,
) -> float | int | None:
    event_list = events if events is not None else DEFAULT_EVENTS
    probe = f"{merchant} {item_name}".lower()
    tx_dt = _parse_kst(f"{pay_date} {pay_time}")

    in_survey_scope = any(k in probe for k in SURVEYED_BRAND_KEYWORDS)
    if not in_survey_scope:
        if any(k in probe for k in AMBIGUOUS_STORE_KEYWORDS):
            return None
        return None

    matched_brand_events = [
        ev for ev in event_list
        if any(k.lower() in probe for k in ev.get("brand_keywords", []))
    ]

    for ev in matched_brand_events:
        start_dt = _parse_kst(ev["start_dt"])
        end_dt = _parse_kst(ev["end_dt"])

        if not (start_dt <= tx_dt < end_dt):
            continue

        channels = ev.get("channels", [])
        if channels and is_online not in channels:
            continue

        branches = ev.get("branches", [])
        if branches and not any(b in merchant for b in branches):
            continue

        excluded_items = ev.get("excluded_items", [])
        if any(ex.lower() in probe for ex in excluded_items):
            return 0

        target_items = ev.get("target_items", [])
        if target_items and not any(t.lower() in probe for t in target_items):
            continue

        if mode == "option2":
            return 1

        if enforce_48h_freshness and ev.get("collected_at"):
            collected_dt = _parse_kst(ev["collected_at"])
            if (tx_dt - collected_dt) > timedelta(hours=48) or collected_dt > tx_dt:
                return None
        return compute_promo_option1_f(ev.get("option1_sources", []))

    return 0


def enrich_promo_in_db(
    db_path: str | Path,
    mode: str = "option2",
    events_json_path: str | Path | None = None,
    overwrite: bool = False,
) -> dict:
    events = load_events(events_json_path)
    updated, unknown = 0, 0

    where_clause = "is_excluded = 0" if overwrite else "is_excluded = 0 AND promo_level IS NULL"
    with get_conn(db_path) as conn:
        rows = conn.execute(
            f"""
            SELECT tx_id, pay_date, pay_time, merchant, item_name, is_online
            FROM transactions
            WHERE {where_clause}
            """
        ).fetchall()

        for r in rows:
            val = evaluate_promo_level(
                pay_date=r["pay_date"],
                pay_time=r["pay_time"],
                merchant=r["merchant"],
                item_name=r["item_name"] or "",
                is_online=r["is_online"],
                mode=mode,
                events=events,
            )
            conn.execute(
                "UPDATE transactions SET promo_level = ? WHERE tx_id = ?",
                (val, r["tx_id"]),
            )
            if val is None:
                unknown += 1
            else:
                updated += 1

    return {
        "mode": mode,
        "target_rows": len(rows),
        "updated": updated,
        "unknown_blank": unknown,
    }