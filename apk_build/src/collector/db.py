from contextlib import contextmanager
import hashlib
import re
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

KST = timezone(timedelta(hours=9))
CALLBACK_ID = "CB_TX_READY_01"

ANALYSIS_STATUS_HOLD = "분석 보류"
ANALYSIS_STATUS_PENDING = "분석 대기"
ANALYSIS_STATUS_DONE = "전달 완료"

REFUND_STATE_WAITING_ORIGINAL = "원거래 대기"
REFUND_STATE_REVIEW = "확인 대기"
REFUND_STATE_APPLIED = "반영 완료"
REFUND_STATE_DISCARDED = "무시됨"

_DB_LOCK = threading.RLock()

CORP_STRIP_RE = re.compile(
    r"(?:\(주\)|㈜|주식회사|\(유\)|유한회사|코리아|korea|co\.?,?\s*ltd\.?|inc\.?)",
    re.IGNORECASE,
)
NON_BRANCH_WORDS = ("상점", "서점", "백화점", "편의점", "가맹점", "면세점", "음식점", "전문점", "주점")

KNOWN_BRAND_ALIASES = (
    ("쿠팡이츠", ("쿠팡이츠", "coupangeats")),
    ("쿠팡플레이", ("쿠팡플레이", "coupangplay")),
    ("쿠팡", ("쿠팡", "coupang")),
    ("이마트24", ("이마트24", "emart24")),
    ("이마트", ("이마트", "emart")),
    ("cu", ("cu", "씨유", "bgf리테일")),
    ("gs25", ("gs25", "지에스25")),
    ("세븐일레븐", ("세븐일레븐", "7eleven", "코리아세븐")),
    ("미니스톱", ("미니스톱", "ministop")),
    ("스타벅스", ("스타벅스", "starbucks")),
    ("올리브영", ("올리브영", "oliveyoung")),
    ("배달의민족", ("배달의민족", "배민")),
    ("요기요", ("요기요",)),
    ("교보문고", ("교보문고",)),
    ("알라딘", ("알라딘",)),
    ("예스24", ("예스24", "yes24")),
    ("무신사", ("무신사", "musinsa")),
    ("지마켓", ("지마켓", "gmarket")),
    ("11번가", ("11번가",)),
    ("ssg", ("ssg닷컴", "ssg")),
    ("홈플러스", ("홈플러스", "homeplus")),
    ("롯데마트", ("롯데마트",)),
    ("다이소", ("다이소", "daiso")),
    ("메가커피", ("메가커피", "메가mgc")),
    ("컴포즈", ("컴포즈",)),
    ("투썸", ("투썸",)),
    ("이디야", ("이디야",)),
    ("빽다방", ("빽다방",)),
    ("맥도날드", ("맥도날드",)),
    ("롯데리아", ("롯데리아",)),
    ("버거킹", ("버거킹",)),
    ("서브웨이", ("서브웨이",)),
    ("파리바게뜨", ("파리바게뜨",)),
    ("뚜레쥬르", ("뚜레쥬르",)),
    ("카카오t", ("카카오t", "카카오택시")),
    ("네이버쇼핑", ("네이버쇼핑", "스마트스토어")),
    ("구글플레이", ("구글플레이", "googleplay")),
    ("넷플릭스", ("넷플릭스", "netflix")),
    ("나이키", ("나이키", "nike")),
    ("아고다", ("아고다", "agoda")),
)

PAY_GATEWAY_PACKAGES = {
    "notification:com.kakaopay.app": ("카카오페이", "kakaopay"),
    "notification:com.kakao.talk": ("카카오페이", "kakaopay"),
    "notification:viva.republica.toss": ("토스페이", "토스뱅크", "토스카드", "토스", "toss"),
    "notification:com.naverfin.payapp": ("네이버페이", "naverpay"),
    "notification:com.nhn.android.search": ("네이버페이", "naverpay"),
    "notification:com.samsung.android.spay": ("삼성페이", "삼성월렛", "삼성 월렛", "samsungpay", "samsung wallet", "samsungwallet"),
    "notification:com.samsung.android.spaymini": ("삼성페이", "삼성월렛", "삼성 월렛", "samsungpay", "samsung wallet", "samsungwallet"),
    "notification:com.samsung.android.samsungwallet": ("삼성페이", "삼성월렛", "삼성 월렛", "samsungpay", "samsung wallet", "samsungwallet"),
}

DELAYED_CHANNEL_SOURCES = {
    "notification:com.google.android.gm",
    "notification:com.google.android.apps.messaging",
    "notification:com.samsung.android.messaging",
}

GENERIC_MERCHANTS = {
    "카카오페이", "카카오톡", "카카오뱅크", "토스", "토스페이", "토스뱅크", "토스뱅크카드", "토스카드",
    "네이버페이", "삼성페이", "삼성월렛", "samsungwallet", "알림결제", "알림톡", "문자", "gmail",
    "결제완료", "결제", "승인", "승인완료",
    "신한sol페이", "신한카드", "신한은행", "kbpay", "kb국민카드", "kb국민은행", "국민카드",
    "현대카드", "삼성카드", "롯데카드", "하나페이", "하나카드", "우리카드", "우리won뱅킹", "우리은행",
    "nh농협카드", "농협카드", "ibk기업은행", "기업은행", "페이북",
}

CARD_ISSUER_PATTERNS = (
    ("shinhan", ("com.shcard.smartpay", "com.shinhan.", "신한카드", "신한은행", "신한체크", "신한sol")),
    ("kb", ("com.kbcard.", "com.kbstar.", "kb국민", "국민카드", "kbpay", "kb pay")),
    ("samsung", ("kr.co.samsungcard.", "삼성카드", "삼성체크")),
    ("hyundai", ("com.hyundaicard.", "현대카드")),
    ("lotte", ("com.lcacapp", "롯데카드")),
    ("hana", ("com.hanaskcard.", "com.hanabank.", "com.kebhana.", "com.hana.", "com.hanafn.", "하나카드", "하나은행", "하나원큐", "하나페이")),
    ("woori", ("com.wooricard.", "com.wooribank.", "우리카드", "우리은행", "우리won")),
    ("nh", ("nh.smart.", "com.nh.", "농협카드", "nh농협", "nh카드")),
    ("ibk", ("com.ibk.", "기업은행", "ibk기업")),
    ("bc", ("com.bccard.", "비씨카드", "bc카드", "페이북")),
    ("citi", ("citibank", "씨티카드")),
    ("jb", ("jbbank", "jbcard", "전북은행", "jb카드")),
    ("kakaobank", ("com.kakaobank.", "카카오뱅크")),
    ("kbank", ("com.kbankwith.", "케이뱅크")),
)


@contextmanager
def get_conn(db_path: str | Path):
    with _DB_LOCK:
        conn = sqlite3.connect(str(db_path), timeout=15.0)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA busy_timeout = 15000")
            try:
                conn.execute("PRAGMA journal_mode = WAL")
            except sqlite3.OperationalError:
                pass
            with conn:
                yield conn
        finally:
            conn.close()


def init_db(db_path: str | Path) -> None:
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    with get_conn(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS transactions (
                tx_id TEXT PRIMARY KEY,
                pay_date TEXT NOT NULL,
                pay_time TEXT NOT NULL,
                is_online TEXT NOT NULL DEFAULT '모름',
                category TEXT NOT NULL DEFAULT '미상',
                pay_method TEXT NOT NULL DEFAULT '모름',
                promo_level REAL,
                note TEXT NOT NULL DEFAULT 'none',
                amount INTEGER NOT NULL,
                merchant TEXT NOT NULL,
                item_name TEXT DEFAULT '',
                source TEXT NOT NULL DEFAULT 'notification',
                gmail_msg_id TEXT UNIQUE,
                is_excluded INTEGER NOT NULL DEFAULT 0,
                raw_snippet TEXT DEFAULT '',
                tx_status TEXT NOT NULL DEFAULT 'approved',
                canceled_amount INTEGER NOT NULL DEFAULT 0,
                approval_no TEXT DEFAULT '',
                order_no TEXT DEFAULT '',
                revision INTEGER NOT NULL DEFAULT 1,
                analysis_status TEXT NOT NULL DEFAULT '분석 보류',
                time_source TEXT NOT NULL DEFAULT 'message'
            )
            """
        )

        cols = {r["name"] for r in conn.execute("PRAGMA table_info(transactions)").fetchall()}
        if "tx_status" not in cols:
            conn.execute("ALTER TABLE transactions ADD COLUMN tx_status TEXT NOT NULL DEFAULT 'approved'")
        if "canceled_amount" not in cols:
            conn.execute("ALTER TABLE transactions ADD COLUMN canceled_amount INTEGER NOT NULL DEFAULT 0")
        if "approval_no" not in cols:
            conn.execute("ALTER TABLE transactions ADD COLUMN approval_no TEXT DEFAULT ''")
        if "order_no" not in cols:
            conn.execute("ALTER TABLE transactions ADD COLUMN order_no TEXT DEFAULT ''")
        if "revision" not in cols:
            conn.execute("ALTER TABLE transactions ADD COLUMN revision INTEGER NOT NULL DEFAULT 1")
        if "analysis_status" not in cols:
            conn.execute("ALTER TABLE transactions ADD COLUMN analysis_status TEXT NOT NULL DEFAULT '분석 대기'")
        if "time_source" not in cols:
            conn.execute("ALTER TABLE transactions ADD COLUMN time_source TEXT NOT NULL DEFAULT 'message'")

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS tx_id_sequence (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                last_num INTEGER NOT NULL
            )
            """
        )
        seq_row = conn.execute("SELECT last_num FROM tx_id_sequence WHERE id = 1").fetchone()
        if seq_row is None:
            existing_rows = conn.execute("SELECT tx_id FROM transactions").fetchall()
            max_num = 0
            for r in existing_rows:
                m = re.match(r"^TX(\d+)$", r["tx_id"])
                if m:
                    max_num = max(max_num, int(m.group(1)))
            conn.execute("INSERT INTO tx_id_sequence (id, last_num) VALUES (1, ?)", (max_num,))

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS cancel_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                target_tx_id TEXT NOT NULL,
                event_date TEXT NOT NULL,
                event_time TEXT NOT NULL,
                cancel_amount INTEGER NOT NULL,
                source TEXT NOT NULL,
                approval_no TEXT DEFAULT '',
                cancel_no TEXT DEFAULT '',
                order_no TEXT DEFAULT '',
                raw_snippet TEXT DEFAULT ''
            )
            """
        )
        ce_cols = {r["name"] for r in conn.execute("PRAGMA table_info(cancel_events)").fetchall()}
        if "order_no" not in ce_cols:
            conn.execute("ALTER TABLE cancel_events ADD COLUMN order_no TEXT DEFAULT ''")
        if "cancel_no" not in ce_cols:
            conn.execute("ALTER TABLE cancel_events ADD COLUMN cancel_no TEXT DEFAULT ''")

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS pending_refunds (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                state TEXT NOT NULL,
                target_tx_id TEXT DEFAULT '',
                event_date TEXT NOT NULL,
                event_time TEXT NOT NULL,
                cancel_amount INTEGER NOT NULL,
                merchant TEXT DEFAULT '',
                source TEXT NOT NULL,
                approval_no TEXT DEFAULT '',
                cancel_no TEXT DEFAULT '',
                order_no TEXT DEFAULT '',
                is_partial_refund INTEGER NOT NULL DEFAULT 0,
                raw_snippet TEXT DEFAULT '',
                reason TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                resolved_at TEXT DEFAULT ''
            )
            """
        )

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS processed_notifications (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                slot_key TEXT UNIQUE NOT NULL,
                package_name TEXT NOT NULL,
                notification_key TEXT DEFAULT '',
                posted_at_ms INTEGER,
                title TEXT DEFAULT '',
                body TEXT DEFAULT '',
                content_hash TEXT NOT NULL,
                tx_id TEXT DEFAULT '',
                event_kind TEXT NOT NULL DEFAULT 'payment',
                processed_at TEXT NOT NULL
            )
            """
        )

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS callback_outbox (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                callback_id TEXT NOT NULL DEFAULT 'CB_TX_READY_01',
                tx_id TEXT NOT NULL,
                change_type TEXT NOT NULL,
                revision INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT '분석 대기',
                needs_csv_sync INTEGER NOT NULL DEFAULT 0,
                attempts INTEGER NOT NULL DEFAULT 0,
                last_error TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                sent_at TEXT DEFAULT ''
            )
            """
        )
        cb_cols = {r["name"] for r in conn.execute("PRAGMA table_info(callback_outbox)").fetchall()}
        if "needs_csv_sync" not in cb_cols:
            conn.execute("ALTER TABLE callback_outbox ADD COLUMN needs_csv_sync INTEGER NOT NULL DEFAULT 0")
        conn.execute("UPDATE callback_outbox SET status = ? WHERE status = 'pending'", (ANALYSIS_STATUS_PENDING,))
        conn.execute("UPDATE callback_outbox SET status = ? WHERE status = 'sent'", (ANALYSIS_STATUS_DONE,))

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS pending_transfers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                pay_date TEXT NOT NULL,
                pay_time TEXT NOT NULL,
                time_source TEXT NOT NULL DEFAULT 'message',
                amount INTEGER NOT NULL,
                counterparty TEXT NOT NULL DEFAULT '',
                bank TEXT NOT NULL DEFAULT '',
                kind TEXT NOT NULL DEFAULT '계좌이체',
                source TEXT NOT NULL,
                raw_snippet TEXT DEFAULT '',
                state TEXT NOT NULL DEFAULT 'pending',
                tx_id TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                decided_at TEXT NOT NULL DEFAULT '',
                notif_ref TEXT NOT NULL DEFAULT ''
            )
            """
        )
        pt_cols = {r["name"] for r in conn.execute("PRAGMA table_info(pending_transfers)").fetchall()}
        if "notif_ref" not in pt_cols:  # 이 열이 생기기 전에 만든 DB
            conn.execute("ALTER TABLE pending_transfers ADD COLUMN notif_ref TEXT NOT NULL DEFAULT ''")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS foreign_transactions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                pay_date TEXT NOT NULL,
                pay_time TEXT NOT NULL,
                time_source TEXT NOT NULL DEFAULT 'message',
                currency TEXT NOT NULL,
                foreign_amount REAL NOT NULL,
                merchant TEXT NOT NULL,
                source TEXT NOT NULL,
                raw_snippet TEXT DEFAULT '',
                status TEXT NOT NULL DEFAULT '원화 미확정',
                created_at TEXT NOT NULL
            )
            """
        )


def get_existing_gmail_ids(db_path: str | Path) -> set[str]:
    with get_conn(db_path) as conn:
        rows = conn.execute(
            "SELECT gmail_msg_id FROM transactions WHERE gmail_msg_id IS NOT NULL"
        ).fetchall()
        return {r["gmail_msg_id"] for r in rows}


def _next_tx_id(conn: sqlite3.Connection) -> str:
    row = conn.execute("SELECT last_num FROM tx_id_sequence WHERE id = 1").fetchone()
    next_num = (row["last_num"] if row else 0) + 1
    conn.execute("UPDATE tx_id_sequence SET last_num = ? WHERE id = 1", (next_num,))
    return f"TX{next_num:03d}"


def _norm_text(s: str) -> str:
    return re.sub(r"\s+", "", str(s or "").strip().lower())


def _safe_ms(val) -> int | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        v = int(float(str(val).strip()))
    except (ValueError, TypeError, OverflowError):
        return None
    if v <= 0:
        return None
    if 1_000_000_000 <= v < 10_000_000_000:
        v *= 1000
    return v


def compute_notif_content_hash(title: str, body: str) -> str:
    norm = f"{str(title or '').strip()}\n{str(body or '').strip()}"
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:32]


def build_notif_slot_key(
    package_name: str,
    notification_key: str,
    posted_at_ms: int | None,
    title: str,
    body: str,
) -> tuple[str, str]:
    pkg = str(package_name or "").strip()
    nkey = str(notification_key or "").strip()
    chash = compute_notif_content_hash(title, body)
    if not pkg:
        return "", chash
    safe_ms = _safe_ms(posted_at_ms)
    if nkey and safe_ms is not None:
        return f"slot:{pkg}|{nkey}|{safe_ms}", chash
    if nkey:
        return f"key:{pkg}|{nkey}", chash
    if safe_ms is not None:
        return f"ts:{pkg}|{safe_ms}|{chash}", chash
    return "", chash


def find_processed_notification(
    db_path: str | Path,
    package_name: str,
    notification_key: str,
    posted_at_ms: int | None,
    title: str,
    body: str,
) -> tuple[dict | None, str, str]:
    slot_key, chash = build_notif_slot_key(package_name, notification_key, posted_at_ms, title, body)
    if not slot_key:
        return None, "", chash
    with get_conn(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM processed_notifications WHERE slot_key = ?",
            (slot_key,),
        ).fetchone()
        return (dict(row) if row else None), slot_key, chash


def _upsert_processed_notification_conn(
    conn: sqlite3.Connection,
    package_name: str,
    notification_key: str,
    posted_at_ms: int | None,
    title: str,
    body: str,
    tx_id: str,
    event_kind: str,
) -> None:
    slot_key, chash = build_notif_slot_key(package_name, notification_key, posted_at_ms, title, body)
    if not slot_key:
        return
    now_kst = datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S")
    conn.execute(
        """
        INSERT INTO processed_notifications (
            slot_key, package_name, notification_key, posted_at_ms,
            title, body, content_hash, tx_id, event_kind, processed_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(slot_key) DO UPDATE SET
            title = excluded.title,
            body = excluded.body,
            content_hash = excluded.content_hash,
            tx_id = CASE WHEN excluded.tx_id != '' THEN excluded.tx_id ELSE processed_notifications.tx_id END,
            event_kind = excluded.event_kind,
            processed_at = excluded.processed_at
        """,
        (
            slot_key,
            str(package_name or "").strip(),
            str(notification_key or "").strip(),
            _safe_ms(posted_at_ms),
            str(title or "").strip(),
            str(body or "").strip(),
            chash,
            tx_id or "",
            event_kind,
            now_kst,
        ),
    )


def record_processed_notification(
    db_path: str | Path,
    package_name: str,
    notification_key: str,
    posted_at_ms: int | None,
    title: str,
    body: str,
    tx_id: str = "",
    event_kind: str = "ignored",
) -> None:
    with get_conn(db_path) as conn:
        _upsert_processed_notification_conn(
            conn, package_name, notification_key, posted_at_ms, title, body, tx_id, event_kind
        )


def _record_outbox_pending_csv_conn(
    conn: sqlite3.Connection,
    tx_id: str,
    change_type: str,
    revision: int,
    callback_id: str = CALLBACK_ID,
) -> int:
    now_kst = datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S")
    if change_type == "deleted":
        conn.execute(
            "DELETE FROM callback_outbox WHERE callback_id = ? AND tx_id = ? AND status != ?",
            (callback_id, tx_id, ANALYSIS_STATUS_DONE),
        )
    cur = conn.execute(
        """
        INSERT INTO callback_outbox (
            callback_id, tx_id, change_type, revision, status, needs_csv_sync, created_at
        ) VALUES (?, ?, ?, ?, ?, 1, ?)
        """,
        (callback_id, tx_id, change_type, int(revision), ANALYSIS_STATUS_HOLD, now_kst),
    )
    return cur.lastrowid


def promote_csv_synced_callbacks(db_path: str | Path, callback_id: str = CALLBACK_ID) -> int:
    with get_conn(db_path) as conn:
        rows = conn.execute(
            "SELECT id, tx_id FROM callback_outbox WHERE callback_id = ? AND needs_csv_sync = 1",
            (callback_id,),
        ).fetchall()
        if not rows:
            return 0
        conn.execute(
            """
            UPDATE callback_outbox
            SET needs_csv_sync = 0, status = ?
            WHERE callback_id = ? AND needs_csv_sync = 1
            """,
            (ANALYSIS_STATUS_PENDING, callback_id),
        )
        for r in rows:
            conn.execute(
                "UPDATE transactions SET analysis_status = ? WHERE tx_id = ?",
                (ANALYSIS_STATUS_PENDING, r["tx_id"]),
            )
        return len(rows)


def get_pending_csv_recoveries(db_path: str | Path, callback_id: str = CALLBACK_ID) -> list[dict]:
    with get_conn(db_path) as conn:
        rows = conn.execute(
            """
            SELECT * FROM callback_outbox
            WHERE callback_id = ? AND needs_csv_sync = 1
            ORDER BY id ASC
            """,
            (callback_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def get_pending_callbacks(db_path: str | Path, callback_id: str = CALLBACK_ID) -> list[dict]:
    with get_conn(db_path) as conn:
        rows = conn.execute(
            """
            SELECT * FROM callback_outbox
            WHERE callback_id = ? AND needs_csv_sync = 0 AND status = ?
            ORDER BY id ASC
            """,
            (callback_id, ANALYSIS_STATUS_PENDING),
        ).fetchall()
        return [dict(r) for r in rows]


def mark_callback_sent(db_path: str | Path, outbox_id: int, tx_id: str) -> None:
    now_kst = datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S")
    with get_conn(db_path) as conn:
        conn.execute(
            """
            UPDATE callback_outbox
            SET status = ?, needs_csv_sync = 0, attempts = attempts + 1, last_error = '', sent_at = ?
            WHERE id = ?
            """,
            (ANALYSIS_STATUS_DONE, now_kst, outbox_id),
        )
        rem = conn.execute(
            "SELECT COUNT(*) FROM callback_outbox WHERE tx_id = ? AND (needs_csv_sync = 1 OR status = ?)",
            (tx_id, ANALYSIS_STATUS_PENDING),
        ).fetchone()[0]
        if rem == 0:
            conn.execute(
                "UPDATE transactions SET analysis_status = ? WHERE tx_id = ?",
                (ANALYSIS_STATUS_DONE, tx_id),
            )


def mark_callback_failed(db_path: str | Path, outbox_id: int, tx_id: str, error_msg: str) -> None:
    with get_conn(db_path) as conn:
        conn.execute(
            """
            UPDATE callback_outbox
            SET status = ?, attempts = attempts + 1, last_error = ?
            WHERE id = ?
            """,
            (ANALYSIS_STATUS_PENDING, str(error_msg)[:300], outbox_id),
        )
        conn.execute(
            "UPDATE transactions SET analysis_status = ? WHERE tx_id = ?",
            (ANALYSIS_STATUS_PENDING, tx_id),
        )


def _clean_merchant_core(name: str) -> str:
    s = str(name or "").strip().lower()
    s = CORP_STRIP_RE.sub(" ", s)
    s = re.sub(r"\[[^\]]*가림[^\]]*\]|[○●□■△▲◇◆ㅇㅁ\*]+", " ", s)
    s = re.sub(r"(?<![a-z])(?:oo|xx|ooo|xxx)(?![a-z])", " ", s)
    s = re.sub(r"(?:지점명\s*가림|지점\s*가림|가림)", " ", s)
    s = re.sub(r"(?<=cu)[ox]+(?=점|\s|$)", " ", s)
    tokens = [t for t in re.split(r"[\s\-_/·|()]+", s) if t]
    if len(tokens) >= 2 and tokens[-1].endswith("점") and not any(tokens[-1].endswith(w) for w in NON_BRANCH_WORDS):
        tokens = tokens[:-1]
    core = re.sub(r"[^0-9a-zA-Z가-힣]", "", "".join(tokens))
    if len(core) >= 3 and core.endswith("점") and not any(core.endswith(w) for w in NON_BRANCH_WORDS):
        core = core[:-1]
    return core


def _extract_canonical_brand(core: str) -> str | None:
    if not core:
        return None
    for canonical, aliases in KNOWN_BRAND_ALIASES:
        for alias in aliases:
            if alias.isascii() and len(alias) <= 3:
                if re.search(rf"(?<![a-z]){re.escape(alias)}(?![a-z])", core):
                    return canonical
            elif alias in core:
                return canonical
    return None


def _is_generic_merchant(name: str) -> bool:
    n = re.sub(r"[^0-9a-zA-Z가-힣]", "", str(name or "").lower())
    return (not n) or (n in GENERIC_MERCHANTS) or n.isdigit()


def _extract_card_issuer(source: str, raw_snippet: str = "") -> str:
    probe = f"{str(source or '').lower()} {str(raw_snippet or '').lower()}"
    for issuer, kws in CARD_ISSUER_PATTERNS:
        if any(k in probe for k in kws):
            return issuer
    m = re.search(r"(삼성|신한|국민|kb|현대|롯데|하나|우리|농협|nh|비씨|bc|씨티|전북|jb)\s*\d{2,4}", probe)
    if m:
        return {
            "삼성": "samsung", "신한": "shinhan", "국민": "kb", "kb": "kb",
            "현대": "hyundai", "롯데": "lotte", "하나": "hana", "우리": "woori",
            "농협": "nh", "nh": "nh", "비씨": "bc", "bc": "bc",
            "씨티": "citi", "전북": "jb", "jb": "jb",
        }.get(m.group(1), "")
    return ""


def _issuers_conflict(src1: str, snip1: str, src2: str, snip2: str) -> bool:
    i1 = _extract_card_issuer(src1, snip1)
    i2 = _extract_card_issuer(src2, snip2)
    return bool(i1 and i2 and i1 != i2)


def _merchants_strictly_match(m1: str, m2: str) -> bool:
    c1, c2 = _clean_merchant_core(m1), _clean_merchant_core(m2)
    if not c1 or not c2:
        return False
    b1 = _extract_canonical_brand(c1)
    b2 = _extract_canonical_brand(c2)
    if b1 and b2:
        return b1 == b2
    if c1 == c2:
        return True
    return min(len(c1), len(c2)) >= 2 and (c1 in c2 or c2 in c1)


KAKAO_GIFT_SOURCES = {"notification:com.kakao.talk", "notification:com.kakaopay.app"}


def _is_kakao_gift_link(src1: str, merch1: str, snip1: str, src2: str, merch2: str, snip2: str) -> bool:
    """카카오톡 선물하기 결제: 카카오 쪽 '카카오톡 선물하기' ↔ 카드·은행 쪽 '(주)카카오'·'카카오 선물하기'.

    가맹점 이름이 서로 달라 일반 규칙으로는 묶이지 않으므로 따로 연결한다.
    (같은 금액·교차 시간창 조건은 호출하는 쪽에서 이미 확인한다.)
    """
    for s_a, m_a, n_a, s_b, m_b in ((src1, merch1, snip1, src2, merch2), (src2, merch2, snip2, src1, merch1)):
        if s_a not in KAKAO_GIFT_SOURCES or s_b in KAKAO_GIFT_SOURCES:
            continue
        gift_side = _norm_text(f"{m_a} {n_a}").replace(" ", "")
        other = _clean_merchant_core(m_b)
        if "선물하기" in gift_side and (other.endswith("카카오") or "선물하기" in other):
            return True
    return False


CHECKCARD_WITHDRAWAL_RE = re.compile(r"체크\s*카드\s*출금|체크\s*출금|체크\s*카드\s*결제\s*출금")
CHECKCARD_APPROVAL_RE = re.compile(r"체크[^\n]{0,30}?(?:승인|결제|사용|일시불)|(?:승인|결제|사용)[^\n]{0,30}?체크")


def _is_checkcard_withdrawal_link(src1: str, snip1: str, src2: str, snip2: str) -> bool:
    """은행 '체크카드 출금' 알림 ↔ 같은 은행 체크카드 '승인·결제' 알림(카드사·토스·페이 앱).

    은행 출금 알림은 가맹점 이름을 잘라 보내므로(예: '선물하기(') 이름 대신 역할로 묶는다.
    같은 금액·교차 시간창(3분)은 호출하는 쪽에서 이미 확인한다.
    발급 은행을 양쪽 모두 알 수 있고 같을 때만 묶는다.
    """
    if src1 == src2:
        return False
    s1, s2 = str(snip1 or ""), str(snip2 or "")
    w1, w2 = bool(CHECKCARD_WITHDRAWAL_RE.search(s1)), bool(CHECKCARD_WITHDRAWAL_RE.search(s2))
    if w1 == w2:  # 한쪽은 출금, 다른 쪽은 승인이어야 한다
        return False
    approval_snip = s2 if w1 else s1
    if not CHECKCARD_APPROVAL_RE.search(approval_snip):
        return False
    i1, i2 = _extract_card_issuer(src1, s1), _extract_card_issuer(src2, s2)
    return bool(i1 and i1 == i2)


def _is_pay_gateway_link(src1: str, merch1: str, snip1: str, src2: str, merch2: str, snip2: str) -> bool:
    if src1 == src2:
        return False
    if _is_kakao_gift_link(src1, merch1, snip1, src2, merch2, snip2):
        return True
    if _is_checkcard_withdrawal_link(src1, snip1, src2, snip2):
        return True
    if not _is_generic_merchant(merch1) and not _is_generic_merchant(merch2) and not _merchants_strictly_match(merch1, merch2):
        return False
    s1, s2 = str(snip1 or "").lower(), str(snip2 or "").lower()
    if src1 in PAY_GATEWAY_PACKAGES:
        if src1 != "notification:com.kakao.talk" or any(gw in s1 for gw in PAY_GATEWAY_PACKAGES[src1]):
            if any(gw in s2 for gw in PAY_GATEWAY_PACKAGES[src1]):
                return True
    if src2 in PAY_GATEWAY_PACKAGES:
        if src2 != "notification:com.kakao.talk" or any(gw in s2 for gw in PAY_GATEWAY_PACKAGES[src2]):
            if any(gw in s1 for gw in PAY_GATEWAY_PACKAGES[src2]):
                return True
    if src1 in PAY_GATEWAY_PACKAGES and src2 in PAY_GATEWAY_PACKAGES:
        if _is_generic_merchant(merch1) or _is_generic_merchant(merch2):
            return True
    va_pg_kws = ("토스페이먼츠", "가상계좌", "kg이니시스", "nhn kcp", "나이스페이")
    if (any(k in s1 for k in va_pg_kws) and ("출금" in s2 or any(k in s2 for k in va_pg_kws))) or (
        any(k in s2 for k in va_pg_kws) and ("출금" in s1 or any(k in s1 for k in va_pg_kws))
    ):
        return True
    return False


def _cross_channel_window_sec(src1: str, src2: str) -> int:
    if src1 in DELAYED_CHANNEL_SOURCES or src2 in DELAYED_CHANNEL_SOURCES:
        return 300
    return 180


def _dt_diff_seconds(d1: str, t1: str, d2: str, t2: str) -> int:
    try:
        dt1 = datetime.strptime(f"{d1} {t1}", "%Y-%m-%d %H:%M:%S")
        dt2 = datetime.strptime(f"{d2} {t2}", "%Y-%m-%d %H:%M:%S")
        return abs(int((dt1 - dt2).total_seconds()))
    except ValueError:
        return 999999


def _adjacent_dates(pay_date: str) -> tuple[str, str, str]:
    try:
        d = datetime.strptime(pay_date, "%Y-%m-%d")
        return (
            (d - timedelta(days=1)).strftime("%Y-%m-%d"),
            pay_date,
            (d + timedelta(days=1)).strftime("%Y-%m-%d"),
        )
    except ValueError:
        return (pay_date, pay_date, pay_date)


def _is_valid_refund_time_order(
    pay_date: str,
    pay_time: str,
    refund_date: str,
    refund_time: str,
    max_clock_skew_sec: int = 120,
) -> bool:
    try:
        tx_dt = datetime.strptime(f"{pay_date} {pay_time}", "%Y-%m-%d %H:%M:%S")
        rf_dt = datetime.strptime(f"{refund_date} {refund_time}", "%Y-%m-%d %H:%M:%S")
        return (tx_dt - rf_dt).total_seconds() <= max_clock_skew_sec
    except ValueError:
        return False


def _reconcile_waiting_refunds_conn(conn: sqlite3.Connection, tx_id: str, tx: dict) -> tuple[str, int, int]:
    approval_no = (tx.get("approval_no") or "").strip()
    order_no = (tx.get("order_no") or "").strip()
    orig_amount = int(tx["amount"])
    cur_status = tx.get("tx_status", "approved")
    cur_canceled = int(tx.get("canceled_amount", 0))
    now_kst = datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S")

    waiting = conn.execute(
        "SELECT * FROM pending_refunds WHERE state = ? ORDER BY id ASC",
        (REFUND_STATE_WAITING_ORIGINAL,),
    ).fetchall()

    applied_count = 0
    applied_cancel_nos: set[str] = set()
    for pr in waiting:
        pr_ap = (pr["approval_no"] or "").strip()
        pr_or = (pr["order_no"] or "").strip()
        pr_can_no = (pr["cancel_no"] or "").strip()
        pr_amt = int(pr["cancel_amount"])

        if _issuers_conflict(tx["source"], tx.get("raw_snippet", ""), pr["source"], pr["raw_snippet"]):
            continue

        matched = False
        if approval_no and pr_ap:
            matched = (approval_no == pr_ap)
        elif order_no and pr_or:
            matched = (order_no == pr_or)
        elif not pr_ap and not pr_or:
            if (
                _merchants_strictly_match(tx["merchant"], pr["merchant"])
                and pr_amt <= orig_amount
                and _is_valid_refund_time_order(tx["pay_date"], tx["pay_time"], pr["event_date"], pr["event_time"])
            ):
                matched = True

        if not matched:
            continue

        if pr_can_no and pr_can_no in applied_cancel_nos:
            conn.execute(
                "UPDATE pending_refunds SET state = ?, target_tx_id = ?, resolved_at = ? WHERE id = ?",
                (REFUND_STATE_DISCARDED, tx_id, now_kst, pr["id"]),
            )
            continue

        remaining = orig_amount - cur_canceled
        if remaining <= 0:
            conn.execute(
                "UPDATE pending_refunds SET state = ?, target_tx_id = ?, resolved_at = ? WHERE id = ?",
                (REFUND_STATE_DISCARDED, tx_id, now_kst, pr["id"]),
            )
            continue
        if pr_amt > remaining:
            conn.execute(
                "UPDATE pending_refunds SET state = ?, target_tx_id = ?, reason = ? WHERE id = ?",
                (REFUND_STATE_REVIEW, tx_id, "취소 금액이 원거래 잔액 초과(확인 대기)", pr["id"]),
            )
            continue

        cur_canceled = cur_canceled + pr_amt
        cur_status = "canceled" if cur_canceled >= orig_amount else "partially_refunded"
        if pr_can_no:
            applied_cancel_nos.add(pr_can_no)
        applied_count += 1

        conn.execute(
            """
            INSERT INTO cancel_events (
                target_tx_id, event_date, event_time, cancel_amount,
                source, approval_no, cancel_no, order_no, raw_snippet
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                tx_id,
                pr["event_date"],
                pr["event_time"],
                pr_amt,
                pr["source"],
                pr_ap or approval_no,
                pr_can_no,
                pr_or or order_no,
                pr["raw_snippet"],
            ),
        )
        conn.execute(
            "UPDATE pending_refunds SET state = ?, target_tx_id = ?, resolved_at = ? WHERE id = ?",
            (REFUND_STATE_APPLIED, tx_id, now_kst, pr["id"]),
        )

    if applied_count > 0:
        conn.execute(
            "UPDATE transactions SET tx_status = ?, canceled_amount = ? WHERE tx_id = ?",
            (cur_status, cur_canceled, tx_id),
        )
    return cur_status, cur_canceled, applied_count


def insert_transaction(db_path: str | Path, tx: dict) -> tuple[str | None, int | None, str, dict]:
    approval_no = (tx.get("approval_no") or "").strip()
    order_no = (tx.get("order_no") or "").strip()
    tx_status = tx.get("tx_status", "approved")
    canceled_amount = int(tx.get("canceled_amount", 0))
    d_prev, d_curr, d_next = _adjacent_dates(tx["pay_date"])
    norm_snip = _norm_text(tx.get("raw_snippet", ""))

    pkg = tx.get("package_name", "")
    nkey = tx.get("notification_key", "")
    posted_ms = tx.get("posted_at_ms")
    ntitle = tx.get("notif_title", "")
    nbody = tx.get("notif_body", "")

    with get_conn(db_path) as conn:
        if tx.get("gmail_msg_id"):
            dup = conn.execute(
                "SELECT tx_id FROM transactions WHERE gmail_msg_id = ?",
                (tx["gmail_msg_id"],),
            ).fetchone()
            if dup:
                _upsert_processed_notification_conn(conn, pkg, nkey, posted_ms, ntitle, nbody, dup["tx_id"], "duplicate")
                return dup["tx_id"], None, "duplicate", {}

        if approval_no:
            ap_rows = conn.execute(
                "SELECT tx_id, order_no, merchant, source, raw_snippet FROM transactions WHERE pay_date IN (?, ?, ?) AND amount = ? AND approval_no = ?",
                (d_prev, d_curr, d_next, int(tx["amount"]), approval_no),
            ).fetchall()
            for dup in ap_rows:
                if _issuers_conflict(dup["source"], dup["raw_snippet"], tx["source"], tx.get("raw_snippet", "")):
                    continue
                if "*" in approval_no and not (
                    _merchants_strictly_match(dup["merchant"], tx["merchant"])
                    or _is_pay_gateway_link(
                        dup["source"], dup["merchant"], dup["raw_snippet"],
                        tx["source"], tx["merchant"], tx.get("raw_snippet", ""),
                    )
                ):
                    continue
                if order_no and not dup["order_no"]:
                    conn.execute("UPDATE transactions SET order_no = ? WHERE tx_id = ?", (order_no, dup["tx_id"]))
                _upsert_processed_notification_conn(conn, pkg, nkey, posted_ms, ntitle, nbody, dup["tx_id"], "duplicate")
                return dup["tx_id"], None, "duplicate", {}

        if order_no:
            dup = conn.execute(
                "SELECT tx_id, approval_no FROM transactions WHERE pay_date IN (?, ?, ?) AND amount = ? AND order_no = ?",
                (d_prev, d_curr, d_next, int(tx["amount"]), order_no),
            ).fetchone()
            if dup:
                if approval_no and not dup["approval_no"]:
                    conn.execute("UPDATE transactions SET approval_no = ? WHERE tx_id = ?", (approval_no, dup["tx_id"]))
                _upsert_processed_notification_conn(conn, pkg, nkey, posted_ms, ntitle, nbody, dup["tx_id"], "duplicate")
                return dup["tx_id"], None, "duplicate", {}

        same_day_rows = conn.execute(
            """
            SELECT tx_id, pay_date, pay_time, merchant, source, approval_no, order_no, raw_snippet
            FROM transactions
            WHERE pay_date IN (?, ?, ?) AND amount = ?
            """,
            (d_prev, d_curr, d_next, int(tx["amount"])),
        ).fetchall()

        for row in same_day_rows:
            if approval_no and row["approval_no"] and approval_no != row["approval_no"]:
                continue
            if order_no and row["order_no"] and order_no != row["order_no"]:
                continue
            if _issuers_conflict(row["source"], row["raw_snippet"], tx["source"], tx.get("raw_snippet", "")):
                continue

            diff = _dt_diff_seconds(row["pay_date"], row["pay_time"], tx["pay_date"], tx["pay_time"])
            is_same_source = (row["source"] == tx["source"])
            row_norm_snip = _norm_text(row["raw_snippet"])

            if tx["source"] == "manual" or row["source"] == "manual":
                if diff == 0 and _merchants_strictly_match(row["merchant"], tx["merchant"]):
                    return row["tx_id"], None, "duplicate", {}
            elif is_same_source:
                if (diff <= 60 and norm_snip and row_norm_snip == norm_snip) or (
                    diff <= 15 and _merchants_strictly_match(row["merchant"], tx["merchant"])
                ):
                    _upsert_processed_notification_conn(conn, pkg, nkey, posted_ms, ntitle, nbody, row["tx_id"], "duplicate")
                    return row["tx_id"], None, "duplicate", {}
            else:
                cross_win = _cross_channel_window_sec(row["source"], tx["source"])
                if diff <= cross_win and (
                    _merchants_strictly_match(row["merchant"], tx["merchant"])
                    or _is_pay_gateway_link(
                        row["source"], row["merchant"], row["raw_snippet"],
                        tx["source"], tx["merchant"], tx.get("raw_snippet", ""),
                    )
                    or (norm_snip and row_norm_snip == norm_snip)
                ):
                    if approval_no and not row["approval_no"]:
                        conn.execute("UPDATE transactions SET approval_no = ? WHERE tx_id = ?", (approval_no, row["tx_id"]))
                    if order_no and not row["order_no"]:
                        conn.execute("UPDATE transactions SET order_no = ? WHERE tx_id = ?", (order_no, row["tx_id"]))
                    _upsert_processed_notification_conn(conn, pkg, nkey, posted_ms, ntitle, nbody, row["tx_id"], "duplicate")
                    return row["tx_id"], None, "duplicate", {}

        tx_id = _next_tx_id(conn)
        conn.execute(
            """
            INSERT INTO transactions (
                tx_id, pay_date, pay_time, is_online, category,
                pay_method, promo_level, note,
                amount, merchant, item_name, source, gmail_msg_id,
                is_excluded, raw_snippet, tx_status, canceled_amount, approval_no, order_no, revision, analysis_status, time_source
            ) VALUES (
                :tx_id, :pay_date, :pay_time, :is_online, :category,
                :pay_method, :promo_level, :note,
                :amount, :merchant, :item_name, :source, :gmail_msg_id,
                :is_excluded, :raw_snippet, :tx_status, :canceled_amount, :approval_no, :order_no, 1, :analysis_status, :time_source
            )
            """,
            {
                "tx_id": tx_id,
                "pay_date": tx["pay_date"],
                "pay_time": tx["pay_time"],
                "is_online": tx["is_online"],
                "category": tx["category"],
                "pay_method": tx["pay_method"],
                "promo_level": tx["promo_level"],
                "note": tx["note"],
                "amount": int(tx["amount"]),
                "merchant": tx["merchant"],
                "item_name": tx.get("item_name", ""),
                "source": tx["source"],
                "gmail_msg_id": tx.get("gmail_msg_id"),
                "is_excluded": int(tx.get("is_excluded", 0)),
                "raw_snippet": tx.get("raw_snippet", ""),
                "tx_status": tx_status,
                "canceled_amount": canceled_amount,
                "approval_no": approval_no,
                "order_no": order_no,
                "analysis_status": ANALYSIS_STATUS_HOLD,
                "time_source": tx.get("time_source", "message"),
            },
        )

        final_status, final_canceled, applied_held = _reconcile_waiting_refunds_conn(conn, tx_id, tx)
        if tx["source"] != "manual":
            _link_pending_transfers_to_tx_conn(conn, tx_id, tx)
        _upsert_processed_notification_conn(conn, pkg, nkey, posted_ms, ntitle, nbody, tx_id, "payment")
        _record_outbox_pending_csv_conn(conn, tx_id, "created", 1)

        return tx_id, 1, "created", {
            "tx_status": final_status,
            "canceled_amount": final_canceled,
            "reconciled_refunds": applied_held,
        }


def _store_pending_refund_conn(
    conn: sqlite3.Connection,
    state: str,
    target_tx_id: str,
    tx: dict,
    reason: str,
) -> int:
    now_kst = datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S")
    cur = conn.execute(
        """
        INSERT INTO pending_refunds (
            state, target_tx_id, event_date, event_time, cancel_amount,
            merchant, source, approval_no, cancel_no, order_no,
            is_partial_refund, raw_snippet, reason, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            state,
            target_tx_id or "",
            tx["pay_date"],
            tx["pay_time"],
            int(tx["amount"]),
            tx.get("merchant", ""),
            tx["source"],
            (tx.get("approval_no") or "").strip(),
            (tx.get("cancel_no") or "").strip(),
            (tx.get("order_no") or "").strip(),
            1 if tx.get("is_partial_refund") else 0,
            (tx.get("raw_snippet") or "").strip(),
            reason,
            now_kst,
        ),
    )
    return cur.lastrowid


# 카드 알림에 가게 이름 대신 찍히는 결제대행 이름. 일반 단어('결제', 카드사 이름 등)와 달리 취소 알림을 잇는 단서로 쓸 수 있다.
_GATEWAY_CANCEL_NAMES = {"네이버페이", "카카오페이", "토스페이", "페이코", "쿠페이"}


def _linked_notice_names_merchant_conn(conn: sqlite3.Connection, tx_id: str, package_name: str, merchant: str) -> bool:
    """이 거래로 묶인 결제 알림 중, 취소 알림과 같은 앱에서 온 것의 본문에 취소 알림의 가맹점 이름이 있는지. (2026-12-13 추가)

    같은 결제가 앱 알림('서울치과')과 카드 문자('네이버페이')로 오면 거래에는 먼저 온 쪽 이름만 남는다.
    나중 쪽 채널로 온 취소 알림은 이름이 달라 원거래를 못 찾으므로, 묶어 둔 알림의 본문으로 확인한다.
    """
    name = re.sub(r"[^0-9a-z가-힣]", "", str(merchant or "").lower())
    if not package_name or len(name) < 2 or name.isdigit():
        return False
    if _is_generic_merchant(merchant) and name not in _GATEWAY_CANCEL_NAMES:
        return False
    rows = conn.execute(
        "SELECT body FROM processed_notifications WHERE tx_id = ? AND package_name = ? "
        "AND event_kind IN ('payment', 'payment_updated', 'duplicate')",
        (tx_id, package_name),
    ).fetchall()
    return any(name in re.sub(r"[^0-9a-z가-힣]", "", str(r["body"] or "").lower()) for r in rows)


def _find_cancel_already_applied_conn(conn: sqlite3.Connection, tx: dict, cancel_amt: int, package_name: str) -> str | None:
    """방금 다른 채널의 취소 알림으로 이미 취소한 거래의 같은 취소이면 그 거래 번호. (이름이 다른 두 채널의 취소 알림용)"""
    if cancel_amt <= 0:
        return None
    cancel_no = (tx.get("cancel_no") or "").strip()
    approval_no = (tx.get("approval_no") or "").strip()
    rows = conn.execute(
        """
        SELECT e.*, t.merchant AS target_merchant FROM cancel_events e
        JOIN transactions t ON t.tx_id = e.target_tx_id
        WHERE e.cancel_amount = ? AND e.source != ?
        ORDER BY e.id DESC LIMIT 50
        """,
        (cancel_amt, tx["source"]),
    ).fetchall()
    for e in rows:
        if cancel_no and e["cancel_no"] and cancel_no != e["cancel_no"]:
            continue
        if approval_no and e["approval_no"] and approval_no != e["approval_no"]:
            continue
        if _issuers_conflict(e["source"], e["raw_snippet"], tx["source"], tx.get("raw_snippet", "")):
            continue
        diff = _dt_diff_seconds(e["event_date"], e["event_time"], tx["pay_date"], tx["pay_time"])
        if diff > _cross_channel_window_sec(e["source"], tx["source"]):
            continue
        already = conn.execute(
            "SELECT 1 FROM processed_notifications WHERE tx_id = ? AND package_name = ? "
            "AND event_kind IN ('refund', 'duplicate_cancel') LIMIT 1",
            (e["target_tx_id"], package_name),
        ).fetchone()
        if already:  # 이 채널의 취소 알림은 이미 받았다 → 다른 거래의 취소일 수 있다
            continue
        if _linked_notice_names_merchant_conn(conn, e["target_tx_id"], package_name, tx.get("merchant", "")):
            return e["target_tx_id"]
    return None


def apply_cancel_or_refund(
    db_path: str | Path,
    tx: dict,
    forced_target_tx_id: str | None = None,
) -> dict:
    cancel_amt = int(tx.get("amount") or 0)
    cum_cancel_amt = tx.get("cumulative_cancel_amount")
    amount_missing_review = bool(tx.get("amount_missing_review"))
    approval_no = (tx.get("approval_no") or "").strip()
    cancel_no = (tx.get("cancel_no") or "").strip()
    order_no = (tx.get("order_no") or "").strip()
    raw_snippet = (tx.get("raw_snippet") or "").strip()
    norm_snip = _norm_text(raw_snippet)
    d_prev, d_curr, d_next = _adjacent_dates(tx["pay_date"])

    pkg = tx.get("package_name", "")
    nkey = tx.get("notification_key", "")
    posted_ms = tx.get("posted_at_ms")
    ntitle = tx.get("notif_title", "")
    nbody = tx.get("notif_body", "")

    with get_conn(db_path) as conn:
        if cancel_no:
            dup_cn = conn.execute(
                "SELECT target_tx_id FROM cancel_events WHERE cancel_no = ? LIMIT 1",
                (cancel_no,),
            ).fetchone()
            if dup_cn:
                _upsert_processed_notification_conn(conn, pkg, nkey, posted_ms, ntitle, nbody, dup_cn["target_tx_id"], "duplicate_cancel")
                return {"action": "duplicate_cancel", "tx_id": None, "reason": f"중복 취소번호({cancel_no})"}

        target = None
        if forced_target_tx_id:
            target = conn.execute(
                "SELECT * FROM transactions WHERE tx_id = ?",
                (forced_target_tx_id,),
            ).fetchone()

        if target is None and approval_no:
            ap_cands = conn.execute(
                "SELECT * FROM transactions WHERE approval_no = ? ORDER BY pay_date DESC, pay_time DESC",
                (approval_no,),
            ).fetchall()
            compatible_ap = [
                c for c in ap_cands
                if not _issuers_conflict(c["source"], c["raw_snippet"], tx["source"], raw_snippet)
            ]
            if len(compatible_ap) == 1:
                target = compatible_ap[0]
            elif len(compatible_ap) > 1:
                matched_m = [c for c in compatible_ap if _merchants_strictly_match(c["merchant"], tx["merchant"])]
                target = matched_m[0] if len(matched_m) == 1 else compatible_ap[0]

        if target is None and order_no:
            target = conn.execute(
                "SELECT * FROM transactions WHERE order_no = ? ORDER BY pay_date DESC, pay_time DESC LIMIT 1",
                (order_no,),
            ).fetchone()

        if amount_missing_review:
            target_id = target["tx_id"] if target else ""
            pid = _store_pending_refund_conn(
                conn,
                REFUND_STATE_REVIEW,
                target_id,
                {**tx, "amount": 0},
                "부분취소 금액 미표시(확인 대기, 기존 지출 유지)",
            )
            _upsert_processed_notification_conn(conn, pkg, nkey, posted_ms, ntitle, nbody, target_id, "refund_review")
            return {
                "action": "pending_review",
                "tx_id": target_id or None,
                "pending_refund_id": pid,
                "refund_state": REFUND_STATE_REVIEW,
                "reason": "부분취소 금액 미표시(확인 대기, 기존 지출 유지)",
            }

        if target is None:
            done_tx_id = _find_cancel_already_applied_conn(conn, tx, cancel_amt, pkg)
            if done_tx_id:
                _upsert_processed_notification_conn(conn, pkg, nkey, posted_ms, ntitle, nbody, done_tx_id, "duplicate_cancel")
                return {"action": "duplicate_cancel", "tx_id": None, "reason": "교차 채널 중복 취소·환불 알림"}

            candidates = conn.execute(
                """
                SELECT * FROM transactions
                WHERE tx_status IN ('approved', 'partially_refunded')
                  AND pay_date <= ?
                ORDER BY pay_date DESC, pay_time DESC, tx_id DESC
                LIMIT 200
                """,
                (d_next,),
            ).fetchall()

            def _candidate_compatible(c) -> bool:
                c_ap = (c["approval_no"] or "").strip()
                c_or = (c["order_no"] or "").strip()
                if approval_no and c_ap and approval_no != c_ap:
                    return False
                if order_no and c_or and order_no != c_or:
                    return False
                if _issuers_conflict(c["source"], c["raw_snippet"], tx["source"], raw_snippet):
                    return False
                if not _is_valid_refund_time_order(c["pay_date"], c["pay_time"], tx["pay_date"], tx["pay_time"]):
                    return False
                return _merchants_strictly_match(c["merchant"], tx["merchant"]) or _linked_notice_names_merchant_conn(
                    conn, c["tx_id"], pkg, tx["merchant"]
                )

            exact_cands = [c for c in candidates if _candidate_compatible(c) and (c["amount"] - c["canceled_amount"]) == cancel_amt]
            partial_cands = [c for c in candidates if _candidate_compatible(c) and (c["amount"] - c["canceled_amount"]) > cancel_amt]

            if len(exact_cands) == 1:
                target = exact_cands[0]
            elif len(exact_cands) > 1:
                pid = _store_pending_refund_conn(conn, REFUND_STATE_REVIEW, "", tx, "대상 원거래 다수(확인 대기)")
                _upsert_processed_notification_conn(conn, pkg, nkey, posted_ms, ntitle, nbody, "", "refund_review")
                return {"action": "pending_review", "tx_id": None, "pending_refund_id": pid, "refund_state": REFUND_STATE_REVIEW, "reason": "대상 원거래 불확실(확인 대기)"}
            elif len(partial_cands) == 1:
                target = partial_cands[0]
            elif len(partial_cands) > 1:
                pid = _store_pending_refund_conn(conn, REFUND_STATE_REVIEW, "", tx, "부분환불 대상 원거래 다수(확인 대기)")
                _upsert_processed_notification_conn(conn, pkg, nkey, posted_ms, ntitle, nbody, "", "refund_review")
                return {"action": "pending_review", "tx_id": None, "pending_refund_id": pid, "refund_state": REFUND_STATE_REVIEW, "reason": "대상 원거래 불확실(확인 대기)"}

        if target is None:
            waiting_rows = conn.execute(
                "SELECT * FROM pending_refunds WHERE state = ? AND cancel_amount = ?",
                (REFUND_STATE_WAITING_ORIGINAL, cancel_amt),
            ).fetchall()
            for wr in waiting_rows:
                wr_cn = (wr["cancel_no"] or "").strip()
                wr_ap = (wr["approval_no"] or "").strip()
                if cancel_no and wr_cn and cancel_no == wr_cn:
                    _upsert_processed_notification_conn(conn, pkg, nkey, posted_ms, ntitle, nbody, "", "duplicate_cancel")
                    return {"action": "duplicate_cancel", "tx_id": None, "reason": f"보관 중인 동일 취소번호({cancel_no})"}
                if cancel_no and wr_cn and cancel_no != wr_cn:
                    continue
                if approval_no and wr_ap and approval_no != wr_ap:
                    continue
                diff = _dt_diff_seconds(wr["event_date"], wr["event_time"], tx["pay_date"], tx["pay_time"])
                if wr["source"] == tx["source"] and diff <= 60 and _norm_text(wr["raw_snippet"]) == norm_snip:
                    _upsert_processed_notification_conn(conn, pkg, nkey, posted_ms, ntitle, nbody, "", "duplicate_cancel")
                    return {"action": "duplicate_cancel", "tx_id": None, "reason": "보관 중인 중복 환불 알림"}
                if wr["source"] != tx["source"] and diff <= _cross_channel_window_sec(wr["source"], tx["source"]) and (
                    (approval_no and wr_ap and approval_no == wr_ap)
                    or _merchants_strictly_match(wr["merchant"], tx["merchant"])
                ):
                    _upsert_processed_notification_conn(conn, pkg, nkey, posted_ms, ntitle, nbody, "", "duplicate_cancel")
                    return {"action": "duplicate_cancel", "tx_id": None, "reason": "보관 중인 교차 채널 중복 환불"}

            pid = _store_pending_refund_conn(conn, REFUND_STATE_WAITING_ORIGINAL, "", tx, "원거래 미도착(원거래 도착 시 자동 반영)")
            _upsert_processed_notification_conn(conn, pkg, nkey, posted_ms, ntitle, nbody, "", "refund_waiting")
            return {
                "action": "waiting_original",
                "tx_id": None,
                "pending_refund_id": pid,
                "refund_state": REFUND_STATE_WAITING_ORIGINAL,
                "reason": "원래 결제가 아직 없어 보관 중(원거래 대기)",
            }

        if target["tx_status"] == "canceled":
            _upsert_processed_notification_conn(conn, pkg, nkey, posted_ms, ntitle, nbody, target["tx_id"], "duplicate_cancel")
            return {"action": "duplicate_cancel", "tx_id": None, "reason": "이미 전액 취소된 거래"}

        cur_canceled_on_target = int(target["canceled_amount"])
        if cum_cancel_amt is not None:
            cum_val = int(cum_cancel_amt)
            if cancel_amt <= 0:
                delta = cum_val - cur_canceled_on_target
                if delta == 0:
                    _upsert_processed_notification_conn(conn, pkg, nkey, posted_ms, ntitle, nbody, target["tx_id"], "duplicate_cancel")
                    return {"action": "duplicate_cancel", "tx_id": None, "reason": "이미 반영된 누적 취소액"}
                if delta < 0 or cum_val > int(target["amount"]):
                    pid = _store_pending_refund_conn(
                        conn, REFUND_STATE_REVIEW, target["tx_id"], {**tx, "amount": max(0, delta)},
                        f"누적 취소액({cum_val:,}원)과 기존 취소 누계({cur_canceled_on_target:,}원) 불일치(확인 대기)",
                    )
                    _upsert_processed_notification_conn(conn, pkg, nkey, posted_ms, ntitle, nbody, target["tx_id"], "refund_review")
                    return {
                        "action": "pending_review",
                        "tx_id": target["tx_id"],
                        "pending_refund_id": pid,
                        "refund_state": REFUND_STATE_REVIEW,
                        "reason": "누적 취소액 불일치(확인 대기)",
                    }
                cancel_amt = delta
            else:
                if cur_canceled_on_target == cum_val:
                    _upsert_processed_notification_conn(conn, pkg, nkey, posted_ms, ntitle, nbody, target["tx_id"], "duplicate_cancel")
                    return {"action": "duplicate_cancel", "tx_id": None, "reason": "이미 반영된 누적 취소액"}
                if cur_canceled_on_target + cancel_amt != cum_val:
                    pid = _store_pending_refund_conn(
                        conn, REFUND_STATE_REVIEW, target["tx_id"], {**tx, "amount": cancel_amt},
                        f"이번 취소({cancel_amt:,}원)와 누적 취소({cum_val:,}원) 불일치(기존 {cur_canceled_on_target:,}원, 확인 대기)",
                    )
                    _upsert_processed_notification_conn(conn, pkg, nkey, posted_ms, ntitle, nbody, target["tx_id"], "refund_review")
                    return {
                        "action": "pending_review",
                        "tx_id": target["tx_id"],
                        "pending_refund_id": pid,
                        "refund_state": REFUND_STATE_REVIEW,
                        "reason": "이번 취소액과 누적 취소액 불일치(확인 대기)",
                    }

        prior_same_target = conn.execute(
            """
            SELECT * FROM cancel_events
            WHERE target_tx_id = ? AND cancel_amount = ?
            ORDER BY id DESC
            """,
            (target["tx_id"], cancel_amt),
        ).fetchall()

        ambiguous_match = False
        for rc in prior_same_target:
            rc_cn = (rc["cancel_no"] or "").strip()
            rc_ap = (rc["approval_no"] or target["approval_no"] or "").strip()
            rc_or = (rc["order_no"] or target["order_no"] or "").strip()
            rc_snip = (rc["raw_snippet"] or "").strip()
            rc_norm = _norm_text(rc_snip)

            if cancel_no and rc_cn and cancel_no != rc_cn:
                continue
            if cancel_no and rc_cn and cancel_no == rc_cn:
                _upsert_processed_notification_conn(conn, pkg, nkey, posted_ms, ntitle, nbody, target["tx_id"], "duplicate_cancel")
                return {"action": "duplicate_cancel", "tx_id": None, "reason": f"중복 취소번호({cancel_no})"}

            diff = _dt_diff_seconds(rc["event_date"], rc["event_time"], tx["pay_date"], tx["pay_time"])

            if rc["source"] == tx["source"]:
                if (diff <= 60 and norm_snip and rc_norm == norm_snip) or diff <= 15:
                    _upsert_processed_notification_conn(conn, pkg, nkey, posted_ms, ntitle, nbody, target["tx_id"], "duplicate_cancel")
                    return {"action": "duplicate_cancel", "tx_id": None, "reason": "중복 취소·환불 알림"}
                ambiguous_match = True
            else:
                cross_win = _cross_channel_window_sec(rc["source"], tx["source"])
                if diff <= cross_win and (
                    (approval_no and rc_ap and approval_no == rc_ap)
                    or (order_no and rc_or and order_no == rc_or)
                    or _merchants_strictly_match(target["merchant"], tx["merchant"])
                    or _is_pay_gateway_link(
                        rc["source"], target["merchant"], rc_snip,
                        tx["source"], tx["merchant"], raw_snippet,
                    )
                    or (norm_snip and rc_norm == norm_snip)
                ):
                    _upsert_processed_notification_conn(conn, pkg, nkey, posted_ms, ntitle, nbody, target["tx_id"], "duplicate_cancel")
                    return {"action": "duplicate_cancel", "tx_id": None, "reason": "교차 채널 중복 취소·환불 알림"}
                ambiguous_match = True

        if ambiguous_match:
            pid = _store_pending_refund_conn(
                conn,
                REFUND_STATE_REVIEW,
                target["tx_id"],
                {**tx, "amount": cancel_amt},
                "취소번호 없는 동일 원거래·동일 금액 환불(중복 여부 확인 필요)",
            )
            _upsert_processed_notification_conn(conn, pkg, nkey, posted_ms, ntitle, nbody, target["tx_id"], "refund_review")
            return {
                "action": "pending_review",
                "tx_id": target["tx_id"],
                "pending_refund_id": pid,
                "refund_state": REFUND_STATE_REVIEW,
                "reason": "동일 환불 여부 불확실(확인 대기)",
            }

        remaining = int(target["amount"]) - int(target["canceled_amount"])
        if cancel_amt > remaining:
            pid = _store_pending_refund_conn(
                conn,
                REFUND_STATE_REVIEW,
                target["tx_id"],
                {**tx, "amount": cancel_amt},
                f"취소 금액({cancel_amt:,}원)이 남은 결제 금액({remaining:,}원) 초과(확인 대기)",
            )
            _upsert_processed_notification_conn(conn, pkg, nkey, posted_ms, ntitle, nbody, target["tx_id"], "refund_review")
            return {
                "action": "pending_review",
                "tx_id": target["tx_id"],
                "pending_refund_id": pid,
                "refund_state": REFUND_STATE_REVIEW,
                "reason": "취소 금액이 원거래 잔액 초과(확인 대기)",
            }

        new_canceled = int(target["canceled_amount"]) + cancel_amt
        new_status = "canceled" if new_canceled >= target["amount"] else "partially_refunded"
        if new_status == target["tx_status"] and new_canceled == target["canceled_amount"]:
            _upsert_processed_notification_conn(conn, pkg, nkey, posted_ms, ntitle, nbody, target["tx_id"], "duplicate_cancel")
            return {"action": "no_change", "tx_id": None, "reason": "변경 없음"}

        new_rev = int(target["revision"]) + 1
        conn.execute(
            "UPDATE transactions SET tx_status = ?, canceled_amount = ?, revision = ?, analysis_status = ? WHERE tx_id = ?",
            (new_status, new_canceled, new_rev, ANALYSIS_STATUS_HOLD, target["tx_id"]),
        )
        conn.execute(
            """
            INSERT INTO cancel_events (
                target_tx_id, event_date, event_time, cancel_amount,
                source, approval_no, cancel_no, order_no, raw_snippet
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                target["tx_id"],
                tx["pay_date"],
                tx["pay_time"],
                cancel_amt,
                tx["source"],
                approval_no or (target["approval_no"] or ""),
                cancel_no,
                order_no or (target["order_no"] or ""),
                raw_snippet,
            ),
        )
        if cancel_no:
            now_kst = datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S")
            conn.execute(
                "UPDATE pending_refunds SET state = ?, resolved_at = ? WHERE target_tx_id = ? AND cancel_no = ? AND cancel_amount = 0 AND state = ?",
                (REFUND_STATE_APPLIED, now_kst, target["tx_id"], cancel_no, REFUND_STATE_REVIEW),
            )
        _upsert_processed_notification_conn(conn, pkg, nkey, posted_ms, ntitle, nbody, target["tx_id"], "refund")
        _record_outbox_pending_csv_conn(conn, target["tx_id"], "refunded", new_rev)
        return {
            "action": "applied",
            "tx_id": target["tx_id"],
            "tx_status": new_status,
            "canceled_amount": new_canceled,
            "revision": new_rev,
            "approval_no": approval_no or (target["approval_no"] or ""),
            "cancel_no": cancel_no,
        }


def get_pending_refunds(db_path: str | Path, state: str | None = None) -> list[dict]:
    with get_conn(db_path) as conn:
        if state:
            rows = conn.execute(
                "SELECT * FROM pending_refunds WHERE state = ? ORDER BY id ASC",
                (state,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM pending_refunds WHERE state IN (?, ?) ORDER BY id ASC",
                (REFUND_STATE_WAITING_ORIGINAL, REFUND_STATE_REVIEW),
            ).fetchall()
        return [dict(r) for r in rows]


def get_cancel_events(db_path: str | Path, target_tx_id: str | None = None) -> list[dict]:
    with get_conn(db_path) as conn:
        if target_tx_id:
            rows = conn.execute(
                "SELECT * FROM cancel_events WHERE target_tx_id = ? ORDER BY id ASC",
                (target_tx_id,),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM cancel_events ORDER BY id ASC").fetchall()
        return [dict(r) for r in rows]


def get_processed_notifications(db_path: str | Path) -> list[dict]:
    with get_conn(db_path) as conn:
        rows = conn.execute("SELECT * FROM processed_notifications ORDER BY id ASC").fetchall()
        return [dict(r) for r in rows]


def record_foreign_transaction(db_path: str | Path, ftx: dict) -> int:
    """원화 환산액이 없는 외화 승인(예: USD 1.87, 39.99(USD))을 원화 장부와 분리해 구조화 저장한다(C18/R14)."""
    now_kst = datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S")
    with get_conn(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO foreign_transactions (
                pay_date, pay_time, time_source, currency, foreign_amount,
                merchant, source, raw_snippet, status, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, '원화 미확정', ?)
            """,
            (
                ftx["pay_date"],
                ftx["pay_time"],
                ftx.get("time_source", "message"),
                ftx["foreign_currency"],
                float(ftx["foreign_amount"]),
                ftx.get("merchant", ""),
                ftx.get("source", ""),
                ftx.get("raw_snippet", ""),
                now_kst,
            ),
        )
        _upsert_processed_notification_conn(
            conn,
            ftx.get("package_name", ""),
            ftx.get("notification_key", ""),
            ftx.get("posted_at_ms"),
            ftx.get("notif_title", ""),
            ftx.get("notif_body", ""),
            "",
            "foreign_pending_krw",
        )
        return cur.lastrowid


def get_foreign_transactions(db_path: str | Path) -> list[dict]:
    with get_conn(db_path) as conn:
        rows = conn.execute("SELECT * FROM foreign_transactions ORDER BY id ASC").fetchall()
        return [dict(r) for r in rows]

# ── 계좌이체·송금 확인 대기 ────────────────────────────────────────
TRANSFER_STATE_PENDING = "pending"        # 사용자가 아직 고르지 않음
TRANSFER_STATE_SPENT = "spent"            # 지출로 확정 → transactions에 저장됨
TRANSFER_STATE_NOT_SPENT = "not_spent"    # 지출 아님(저축·빌려준 돈 등)
TRANSFER_STATE_AUTO_LINKED = "auto_linked"  # 같은 금액의 카드·페이 결제 알림과 같은 출금으로 보고 자동 정리
TRANSFER_LINK_WINDOW_SEC = 180


def _link_pending_transfers_to_tx_conn(conn: sqlite3.Connection, tx_id: str, tx: dict) -> int:
    """새 결제가 저장될 때, 3분 안의 같은 금액 출금 대기 건은 그 결제의 계좌 출금으로 보고 자동 정리한다."""
    d_prev, d_curr, d_next = _adjacent_dates(tx["pay_date"])
    rows = conn.execute(
        "SELECT id, pay_date, pay_time, source FROM pending_transfers "
        "WHERE state = ? AND amount = ? AND pay_date IN (?, ?, ?)",
        (TRANSFER_STATE_PENDING, int(tx["amount"]), d_prev, d_curr, d_next),
    ).fetchall()
    now_kst = datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S")
    linked = 0
    for r in rows:
        if r["source"] == tx["source"]:
            continue
        if _dt_diff_seconds(r["pay_date"], r["pay_time"], tx["pay_date"], tx["pay_time"]) > TRANSFER_LINK_WINDOW_SEC:
            continue
        conn.execute(
            "UPDATE pending_transfers SET state = ?, tx_id = ?, decided_at = ? WHERE id = ?",
            (TRANSFER_STATE_AUTO_LINKED, tx_id, now_kst, r["id"]),
        )
        linked += 1
    return linked


def record_pending_transfer(
    db_path: str | Path,
    cand: dict,
    package_name: str = "",
    notification_key: str = "",
    posted_at_ms: int | None = None,
    title: str = "",
    body: str = "",
    notif_ref: str = "",
) -> dict:
    """이체·송금 알림을 '확인 대기'로 보관한다. 3분 안에 같은 금액의 결제가 이미 있으면 그 결제의 출금으로 보고 자동 정리."""
    now_kst = datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S")
    d_prev, d_curr, d_next = _adjacent_dates(cand["pay_date"])
    with get_conn(db_path) as conn:
        state, linked_tx = TRANSFER_STATE_PENDING, ""
        rows = conn.execute(
            "SELECT tx_id, pay_date, pay_time, source FROM transactions "
            "WHERE amount = ? AND pay_date IN (?, ?, ?) AND is_excluded = 0 AND source != 'manual'",
            (int(cand["amount"]), d_prev, d_curr, d_next),
        ).fetchall()
        for r in rows:
            if r["source"] == cand["source"]:
                continue
            if _dt_diff_seconds(r["pay_date"], r["pay_time"], cand["pay_date"], cand["pay_time"]) <= TRANSFER_LINK_WINDOW_SEC:
                state, linked_tx = TRANSFER_STATE_AUTO_LINKED, r["tx_id"]
                break
        cur = conn.execute(
            """
            INSERT INTO pending_transfers (
                pay_date, pay_time, time_source, amount, counterparty, bank, kind,
                source, raw_snippet, state, tx_id, created_at, decided_at, notif_ref
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                cand["pay_date"], cand["pay_time"], cand.get("time_source", "message"),
                int(cand["amount"]), cand.get("counterparty", ""), cand.get("bank", ""),
                cand.get("kind", "계좌이체"), cand["source"], cand.get("raw_snippet", ""),
                state, linked_tx, now_kst, now_kst if linked_tx else "", str(notif_ref or ""),
            ),
        )
        _upsert_processed_notification_conn(
            conn, package_name, notification_key, posted_at_ms, title, body,
            linked_tx, "transfer_review" if state == TRANSFER_STATE_PENDING else "duplicate",
        )
        return {"id": cur.lastrowid, "state": state, "tx_id": linked_tx}


def get_pending_transfers(db_path: str | Path, state: str | None = TRANSFER_STATE_PENDING) -> list[dict]:
    with get_conn(db_path) as conn:
        if state is None:
            rows = conn.execute("SELECT * FROM pending_transfers ORDER BY pay_date DESC, pay_time DESC, id DESC").fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM pending_transfers WHERE state = ? ORDER BY pay_date DESC, pay_time DESC, id DESC",
                (state,),
            ).fetchall()
        return [dict(r) for r in rows]


def get_pending_transfer(db_path: str | Path, transfer_id: int) -> dict | None:
    with get_conn(db_path) as conn:
        row = conn.execute("SELECT * FROM pending_transfers WHERE id = ?", (int(transfer_id),)).fetchone()
        return dict(row) if row else None


def set_pending_transfer_state(db_path: str | Path, transfer_id: int, state: str, tx_id: str = "") -> bool:
    """대기 중인 건만 바꾼다. 이미 정해진 건이면 False."""
    now_kst = datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S")
    with get_conn(db_path) as conn:
        cur = conn.execute(
            "UPDATE pending_transfers SET state = ?, tx_id = ?, decided_at = ? WHERE id = ? AND state = ?",
            (state, tx_id, now_kst, int(transfer_id), TRANSFER_STATE_PENDING),
        )
        return cur.rowcount == 1


def get_pending_transfer_by_ref(db_path: str | Path, notif_ref: str) -> dict | None:
    """휴대폰 알림 큐의 항목 id(팝업과 연결된 값)로 이체를 찾는다."""
    if not notif_ref:
        return None
    with get_conn(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM pending_transfers WHERE notif_ref = ? ORDER BY id DESC LIMIT 1", (str(notif_ref),)
        ).fetchone()
        return dict(row) if row else None
