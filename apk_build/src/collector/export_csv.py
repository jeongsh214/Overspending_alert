import csv
import hashlib
import json
import os
import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .db import CALLBACK_ID, get_conn

KST = timezone(timedelta(hours=9))
_CSV_EXPORT_LOCK = threading.RLock()

CSV_HEADERS = [
    "결제 날짜",
    "결제 시각",
    "결제 번호",
    "온라인 구매 여부",
    "구매한 물품 분류",
    "결제 수단",
    "행사 수준",
    "비고",
    "결제 상태",
    "부분 취소 금액",
]


def _format_promo(val, promo_mode: str) -> str:
    if val is None:
        return ""
    if promo_mode == "option2":
        return str(int(round(float(val))))
    return str(val)


def _format_partial_cancel_amount(tx_status: str, canceled_amount) -> str:
    if tx_status == "partially_refunded":
        amt = int(canceled_amount or 0)
        return str(amt) if amt > 0 else ""
    return ""


# Windows에서는 다른 프로그램(앱의 분석용 CSV 읽기·백신·OneDrive 동기화 등)이 파일을 잠깐 열고 있으면
# 파일 바꾸기(os.replace)가 PermissionError로 거부된다. 잠깐 기다렸다가 다시 시도한다. (2026-12-13 추가)
REPLACE_RETRY_WAITS = (0.1, 0.2, 0.3, 0.5, 0.5)  # 처음 1번 + 다시 시도 5번 (최대 약 1.6초)


def _replace_with_retry(src: Path, dst: Path) -> None:
    for wait in REPLACE_RETRY_WAITS:
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            time.sleep(wait)
    os.replace(src, dst)  # 마지막 시도: 그래도 잠겨 있으면 오류를 그대로 올려 '다음 저장 때 복구'로 넘긴다


def _atomic_write_text(target: Path, content: str, encoding: str = "utf-8") -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding=encoding) as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        _replace_with_retry(tmp_path, target)
    except Exception:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise


def export_to_csv(
    db_path: str | Path,
    output_csv_path: str | Path,
    promo_mode: str = "option2",
) -> dict:
    with _CSV_EXPORT_LOCK:
        with get_conn(db_path) as conn:
            rows = conn.execute(
                """
                SELECT pay_date, pay_time, tx_id, is_online, category,
                       pay_method, promo_level, note,
                       tx_status, canceled_amount
                FROM transactions
                WHERE is_excluded = 0
                ORDER BY pay_date ASC, pay_time ASC, tx_id ASC
                """
            ).fetchall()

        out = Path(output_csv_path)
        out.parent.mkdir(parents=True, exist_ok=True)

        fd, tmp_name = tempfile.mkstemp(prefix=f".{out.name}.", suffix=".tmp", dir=str(out.parent))
        tmp_out = Path(tmp_name)
        try:
            with os.fdopen(fd, "w", newline="", encoding="utf-8-sig") as f:
                writer = csv.writer(f)
                writer.writerow(CSV_HEADERS)
                for r in rows:
                    status = r["tx_status"] or "approved"
                    writer.writerow(
                        [
                            r["pay_date"],
                            r["pay_time"],
                            r["tx_id"],
                            r["is_online"],
                            r["category"],
                            r["pay_method"],
                            _format_promo(r["promo_level"], promo_mode),
                            r["note"] or "none",
                            status,
                            _format_partial_cancel_amount(status, r["canceled_amount"]),
                        ]
                    )
                f.flush()
                os.fsync(f.fileno())
            _replace_with_retry(tmp_out, out)
        except Exception:
            if tmp_out.exists():
                try:
                    tmp_out.unlink()
                except OSError:
                    pass
            raise

        meta = {
            "csv_file": out.name,
            "exported_at_kst": datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S"),
            "encoding": "utf-8-sig",
            "timezone": "KST",
            "column_count": len(CSV_HEADERS),
            "row_count": len(rows),
            "promo_mode": promo_mode,
            "promo_mode_label": "1안 화제성(F)" if promo_mode == "option1" else "2안 행사 유무(0/1)",
            "tx_status_values": ["approved", "partially_refunded", "canceled"],
            "callback_id": CALLBACK_ID,
        }
        meta_path = out.with_suffix(".meta.json")
        _atomic_write_text(meta_path, json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

        return {
            "csv_path": str(out.resolve()),
            "meta_path": str(meta_path.resolve()),
            "row_count": len(rows),
            "promo_mode": promo_mode,
        }


def export_analysis_bundle(
    db_path: str | Path,
    output_csv_path: str | Path,
    output_manifest_path: str | Path,
    user_id: str = "default_user",
    dataset_id: str = "my-ledger",
    promo_mode: str = "option2",
) -> dict:
    """분석 모듈 import_bundle(csv_path, manifest_path)용 10열 CSV + selection_evidence 포함 JSON 매니페스트 생성."""
    with _CSV_EXPORT_LOCK:
        csv_res = export_to_csv(db_path, output_csv_path, promo_mode=promo_mode)
        csv_bytes = Path(output_csv_path).read_bytes()
        csv_sha256 = hashlib.sha256(csv_bytes).hexdigest()

        with get_conn(db_path) as conn:
            rows = conn.execute(
                """
                SELECT tx_id, amount, tx_status, canceled_amount, revision, time_source
                FROM transactions
                WHERE is_excluded = 0
                ORDER BY pay_date ASC, pay_time ASC, tx_id ASC
                """
            ).fetchall()

        tx_map = {}
        for r in rows:
            orig_won = int(r["amount"])
            canceled_won = int(r["canceled_amount"] or 0)
            status = r["tx_status"] or "approved"
            evidence = {
                "original": {
                    "role": "purchase_amount",
                    "currency": "KRW",
                    "value_won": orig_won,
                }
            }
            if status == "partially_refunded" and canceled_won > 0:
                evidence["partial_total"] = {
                    "role": "cumulative_refund_amount",
                    "currency": "KRW",
                    "value_won": canceled_won,
                }
            tx_map[r["tx_id"]] = {
                "revision": int(r["revision"]),
                "original_won": orig_won,
                "time_source": r["time_source"] or "message",
                "selection_evidence": evidence,
            }

        manifest = {
            "user_id": user_id,
            "dataset_id": dataset_id,
            "csv_file": Path(output_csv_path).name,
            "csv_sha256": csv_sha256,
            "promo_mode": promo_mode,
            "exported_at_kst": datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S"),
            "transactions": tx_map,
        }
        m_path = Path(output_manifest_path)
        _atomic_write_text(m_path, json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        return {
            **csv_res,
            "manifest_path": str(m_path.resolve()),
            "csv_sha256": csv_sha256,
        }