import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

from .db import (
    ANALYSIS_STATUS_DONE,
    ANALYSIS_STATUS_HOLD,
    ANALYSIS_STATUS_PENDING,
    CALLBACK_ID,
    REFUND_STATE_APPLIED,
    REFUND_STATE_DISCARDED,
    REFUND_STATE_REVIEW,
    REFUND_STATE_WAITING_ORIGINAL,
    _is_generic_merchant,
    _record_outbox_pending_csv_conn,
    _upsert_processed_notification_conn,
    apply_cancel_or_refund,
    find_processed_notification,
    get_cancel_events,
    get_conn,
    get_foreign_transactions,
    get_pending_callbacks,
    get_pending_csv_recoveries,
    get_pending_refunds,
    get_processed_notifications,
    init_db,
    insert_transaction,
    mark_callback_failed,
    mark_callback_sent,
    promote_csv_synced_callbacks,
    TRANSFER_STATE_NOT_SPENT,
    TRANSFER_STATE_PENDING,
    TRANSFER_STATE_SPENT,
    get_pending_transfer,
    get_pending_transfer_by_ref,
    get_pending_transfers,
    record_foreign_transaction,
    record_pending_transfer,
    record_processed_notification,
    set_pending_transfer_state,
)
from .export_csv import export_analysis_bundle, export_to_csv
from .notification_parser import (
    PAY_GATEWAY_MERCHANT_NAMES,
    _detect_category_and_online,
    _lookup_finance_package,
    fix_placeholder_merchant,
    classify_and_parse_notification,
    non_shopping_category,
    parse_transfer_candidate,
)
from .promo import enrich_promo_in_db, evaluate_promo_level, load_events

KST = timezone(timedelta(hours=9))

ALLOWED_UPDATE_FIELDS = {
    "pay_date",
    "pay_time",
    "is_online",
    "category",
    "pay_method",
    "note",
    "amount",
    "merchant",
    "item_name",
    "is_excluded",
    "tx_status",
    "canceled_amount",
}

VALID_TX_STATUSES = ("approved", "partially_refunded", "canceled")


def _validate_date_time(pay_date: str, pay_time: str) -> tuple[str, str]:
    d_str = str(pay_date or "").strip()
    t_str = str(pay_time or "").strip()
    try:
        dt_d = datetime.strptime(d_str, "%Y-%m-%d")
    except ValueError as e:
        raise ValueError(f"pay_date는 YYYY-MM-DD 형식의 유효한 날짜여야 합니다: {pay_date!r}") from e
    try:
        dt_t = datetime.strptime(t_str, "%H:%M:%S")
    except ValueError as e:
        raise ValueError(f"pay_time은 HH:MM:SS 형식의 유효한 시각이어야 합니다: {pay_time!r}") from e
    return dt_d.strftime("%Y-%m-%d"), dt_t.strftime("%H:%M:%S")


def _parse_int_field(val, field_name: str) -> int:
    if val is None or isinstance(val, bool):
        raise ValueError(f"{field_name}은(는) 정수여야 합니다: {val!r}")
    try:
        return int(val)
    except (ValueError, TypeError) as e:
        raise ValueError(f"{field_name}은(는) 정수여야 합니다: {val!r}") from e


def _normalize_status_and_amounts(
    amount: int,
    tx_status: str,
    canceled_amount: int,
    changed_keys: set[str] | None = None,
) -> tuple[int, str, int]:
    amount = _parse_int_field(amount, "amount")
    canceled_amount = _parse_int_field(canceled_amount, "canceled_amount")
    if amount <= 0:
        raise ValueError("결제 금액(amount)은 1원 이상이어야 합니다.")
    if canceled_amount < 0:
        raise ValueError("취소 금액(canceled_amount)은 0원 이상이어야 합니다.")

    changed = changed_keys or set()
    if "tx_status" in changed and tx_status == "approved" and "canceled_amount" not in changed:
        canceled_amount = 0
    elif "tx_status" in changed and tx_status == "canceled" and "canceled_amount" not in changed:
        canceled_amount = amount

    if canceled_amount >= amount:
        return amount, "canceled", amount
    if 0 < canceled_amount < amount:
        return amount, "partially_refunded", canceled_amount
    if tx_status == "partially_refunded" and canceled_amount == 0:
        raise ValueError("partially_refunded 상태는 1원 이상의 부분 취소 금액이 필요합니다.")
    if tx_status == "canceled":
        return amount, "canceled", amount
    return amount, "approved", 0


def _safe_evaluate_promo(
    pay_date: str,
    pay_time: str,
    merchant: str,
    item_name: str,
    is_online: str,
    promo_mode: str,
    events_json_path: str | Path | None,
):
    try:
        return evaluate_promo_level(
            pay_date=pay_date,
            pay_time=pay_time,
            merchant=merchant,
            item_name=item_name,
            is_online=is_online,
            mode=promo_mode,
            events=load_events(events_json_path),
        )
    except Exception:
        return None


_CALLBACK_REGISTRY: dict[str, Callable[[str, str, int], None]] = {}
# 알림 수집 스레드와 화면 입력이 동시에 저장해도 같은 대기 콜백을 두 번 보내지 않게 한다.
# RLock: 콜백 안에서 다시 조사 API를 불러도 멈추지 않도록.
_CALLBACK_FLUSH_LOCK = threading.RLock()


def get_storage_paths(data_dir: str | Path) -> dict[str, Path]:
    base = Path(data_dir)
    base.mkdir(parents=True, exist_ok=True)
    return {
        "db": base / "budget.db",
        "csv": base / "budget_transactions.csv",
        "meta": base / "budget_transactions.meta.json",
    }


def recover_pending_saves_and_callbacks(
    data_dir: str | Path,
    on_transaction_ready: Callable[[str, str, int], None] | None = None,
    callback_id: str = CALLBACK_ID,
    promo_mode: str = "option2",
) -> dict:
    paths = get_storage_paths(data_dir)
    init_db(paths["db"])

    pending_csv = get_pending_csv_recoveries(paths["db"], callback_id=callback_id)
    csv_missing_with_data = False
    if not pending_csv and not paths["csv"].exists():
        with get_conn(paths["db"]) as conn:
            cnt = conn.execute("SELECT COUNT(*) FROM transactions WHERE is_excluded = 0").fetchone()[0]
            csv_missing_with_data = cnt > 0

    csv_recovered = 0
    if pending_csv or csv_missing_with_data:
        try:
            export_to_csv(paths["db"], paths["csv"], promo_mode=promo_mode)
            if pending_csv:
                csv_recovered = promote_csv_synced_callbacks(paths["db"], callback_id=callback_id)
        except Exception as e:
            return {
                "callback_id": callback_id,
                "status": ANALYSIS_STATUS_HOLD,
                "csv_recovered": 0,
                "sent": 0,
                "failed": 0,
                "remaining_csv": len(pending_csv),
                "remaining": len(get_pending_callbacks(paths["db"], callback_id=callback_id)),
                "error": f"CSV 저장 복구 실패로 분석 보류 유지: {e}",
            }

    cb_res = flush_pending_callbacks(data_dir, on_transaction_ready=on_transaction_ready, callback_id=callback_id)
    cb_res["csv_recovered"] = csv_recovered
    cb_res["remaining_csv"] = 0
    return cb_res


def register_analysis_callback(
    callback: Callable[[str, str, int], None] | None,
    callback_id: str = CALLBACK_ID,
    data_dir: str | Path | None = None,
    promo_mode: str = "option2",
) -> dict | None:
    if callback is None:
        _CALLBACK_REGISTRY.pop(callback_id, None)
        return None
    _CALLBACK_REGISTRY[callback_id] = callback
    if data_dir is not None:
        return recover_pending_saves_and_callbacks(
            data_dir, on_transaction_ready=callback, callback_id=callback_id, promo_mode=promo_mode
        )
    return None


def flush_pending_callbacks(
    data_dir: str | Path,
    on_transaction_ready: Callable[[str, str, int], None] | None = None,
    callback_id: str = CALLBACK_ID,
) -> dict:
    with _CALLBACK_FLUSH_LOCK:
        return _flush_pending_callbacks_locked(data_dir, on_transaction_ready, callback_id)


def _flush_pending_callbacks_locked(
    data_dir: str | Path,
    on_transaction_ready: Callable[[str, str, int], None] | None,
    callback_id: str,
) -> dict:
    cb = on_transaction_ready if on_transaction_ready is not None else _CALLBACK_REGISTRY.get(callback_id)
    paths = get_storage_paths(data_dir)
    init_db(paths["db"])

    pending = get_pending_callbacks(paths["db"], callback_id=callback_id)
    if cb is None:
        return {
            "callback_id": callback_id,
            "status": ANALYSIS_STATUS_PENDING if pending else ANALYSIS_STATUS_DONE,
            "sent": 0,
            "failed": 0,
            "remaining": len(pending),
        }

    sent, failed = 0, 0
    for item in pending:
        try:
            cb(item["tx_id"], item["change_type"], int(item["revision"]))
            mark_callback_sent(paths["db"], item["id"], item["tx_id"])
            sent += 1
        except Exception as e:
            mark_callback_failed(paths["db"], item["id"], item["tx_id"], str(e))
            failed += 1
            break

    remaining = len(get_pending_callbacks(paths["db"], callback_id=callback_id))
    return {
        "callback_id": callback_id,
        "status": ANALYSIS_STATUS_PENDING if remaining > 0 else ANALYSIS_STATUS_DONE,
        "sent": sent,
        "failed": failed,
        "remaining": remaining,
    }


def _finalize_save_and_dispatch(
    data_dir: str | Path,
    promo_mode: str = "option2",
    on_transaction_ready: Callable[[str, str, int], None] | None = None,
) -> tuple[bool, dict, str]:
    paths = get_storage_paths(data_dir)
    try:
        export_to_csv(paths["db"], paths["csv"], promo_mode=promo_mode)
    except Exception as e:
        return (
            False,
            {
                "callback_id": CALLBACK_ID,
                "status": ANALYSIS_STATUS_HOLD,
                "sent": 0,
                "failed": 0,
                "remaining_csv": len(get_pending_csv_recoveries(paths["db"])),
                "remaining": len(get_pending_callbacks(paths["db"])),
                "error": f"CSV 저장 실패로 분석 보류(다음 실행 시 자동 복구): {e}",
            },
            ANALYSIS_STATUS_HOLD,
        )

    promote_csv_synced_callbacks(paths["db"], callback_id=CALLBACK_ID)
    cb_res = flush_pending_callbacks(data_dir, on_transaction_ready=on_transaction_ready, callback_id=CALLBACK_ID)
    return True, cb_res, cb_res["status"]


def init_app_storage(
    data_dir: str | Path,
    on_transaction_ready: Callable[[str, str, int], None] | None = None,
    callback_id: str = CALLBACK_ID,
    promo_mode: str = "option2",
) -> dict[str, str]:
    paths = get_storage_paths(data_dir)
    init_db(paths["db"])
    if on_transaction_ready is not None:
        register_analysis_callback(on_transaction_ready, callback_id=callback_id, data_dir=data_dir, promo_mode=promo_mode)
    else:
        recover_pending_saves_and_callbacks(data_dir, on_transaction_ready=None, callback_id=callback_id, promo_mode=promo_mode)
    return {k: str(v) for k, v in paths.items()}


def _handle_changed_notification_body(
    data_dir: str | Path,
    prev_notif: dict,
    tx: dict,
    package_name: str,
    notification_key: str,
    posted_at_ms: int | None,
    title: str,
    body: str,
    promo_mode: str,
    events_json_path: str | Path | None,
    enable_promo: bool,
    on_transaction_ready: Callable[[str, str, int], None] | None,
) -> dict:
    paths = get_storage_paths(data_dir)
    prev_tx_id = (prev_notif.get("tx_id") or "").strip()

    if tx.get("is_cancel_event"):
        res = apply_cancel_or_refund(paths["db"], tx, forced_target_tx_id=prev_tx_id or None)
        if res["action"] == "applied":
            saved_ok, cb_res, analysis_status = _finalize_save_and_dispatch(
                data_dir, promo_mode=promo_mode, on_transaction_ready=on_transaction_ready
            )
            return {
                "accepted": saved_ok,
                "saved": saved_ok,
                "body_changed": True,
                "tx_id": res["tx_id"],
                "change_type": "refunded",
                "revision": res["revision"],
                "tx_status": res["tx_status"],
                "canceled_amount": res["canceled_amount"],
                "approval_no": res["approval_no"],
                "cancel_no": res["cancel_no"],
                "analysis_status": analysis_status,
                "csv_path": str(paths["csv"]),
                "callback": cb_res,
            }
        return {
            "accepted": False,
            "body_changed": True,
            "change_type": res["action"],
            "tx_status": res.get("tx_status"),
            "tx_id": res.get("tx_id"),
            "refund_state": res.get("refund_state"),
            "pending_refund_id": res.get("pending_refund_id"),
            "reason": res.get("reason", "변경된 환불 알림 처리 보류"),
        }

    if prev_tx_id:
        with get_conn(paths["db"]) as conn:
            row = conn.execute("SELECT * FROM transactions WHERE tx_id = ?", (prev_tx_id,)).fetchone()
            if row:
                orig = dict(row)
                if (
                    (tx.get("approval_no") and orig["approval_no"] and tx["approval_no"] != orig["approval_no"])
                    or (tx.get("order_no") and orig["order_no"] and tx["order_no"] != orig["order_no"])
                ):
                    return {"accepted": False, "body_changed": True, "fallback_new": True}

                changed: dict = {}
                if int(tx["amount"]) != int(orig["amount"]):
                    changed["amount"] = int(tx["amount"])
                if tx.get("approval_no") and not orig["approval_no"]:
                    changed["approval_no"] = tx["approval_no"]
                if tx.get("order_no") and not orig["order_no"]:
                    changed["order_no"] = tx["order_no"]
                if not _is_generic_merchant(tx["merchant"]) and (
                    _is_generic_merchant(orig["merchant"]) or tx["merchant"] != orig["merchant"]
                ):
                    changed["merchant"] = tx["merchant"]
                if tx["category"] != "미상" and orig["category"] == "미상":
                    changed["category"] = tx["category"]
                if tx["pay_method"] != "모름" and tx["pay_method"] != orig["pay_method"]:
                    changed["pay_method"] = tx["pay_method"]
                if tx["is_online"] != "모름" and orig["is_online"] == "모름":
                    changed["is_online"] = tx["is_online"]

                if not changed:
                    _upsert_processed_notification_conn(
                        conn, package_name, notification_key, posted_at_ms, title, body, prev_tx_id, prev_notif["event_kind"]
                    )
                    return {
                        "accepted": False,
                        "body_changed": True,
                        "updated": False,
                        "tx_id": prev_tx_id,
                        "reason": "동일 알림 본문 변경 확인(거래 변동 없음)",
                    }

                merged = {**orig, **changed}
                if "amount" in changed:
                    norm_amt, norm_st, norm_can = _normalize_status_and_amounts(
                        merged["amount"], merged["tx_status"], merged["canceled_amount"], {"amount"}
                    )
                    changed["amount"] = norm_amt
                    changed["tx_status"] = norm_st
                    changed["canceled_amount"] = norm_can
                if enable_promo and (set(changed.keys()) & {"merchant", "is_online"}):
                    changed["promo_level"] = _safe_evaluate_promo(
                        merged["pay_date"],
                        merged["pay_time"],
                        merged["merchant"],
                        tx.get("item_name") or merged.get("item_name") or "",
                        merged["is_online"],
                        promo_mode,
                        events_json_path,
                    )
                new_rev = int(orig["revision"]) + 1
                changed["revision"] = new_rev
                changed["raw_snippet"] = tx["raw_snippet"]
                changed["analysis_status"] = ANALYSIS_STATUS_HOLD

                cols = list(changed.keys())
                set_clause = ", ".join(f"{c} = ?" for c in cols)
                conn.execute(f"UPDATE transactions SET {set_clause} WHERE tx_id = ?", [changed[c] for c in cols] + [prev_tx_id])
                _upsert_processed_notification_conn(
                    conn, package_name, notification_key, posted_at_ms, title, body, prev_tx_id, "payment_updated"
                )
                _record_outbox_pending_csv_conn(conn, prev_tx_id, "updated", new_rev)

        saved_ok, cb_res, analysis_status = _finalize_save_and_dispatch(
            data_dir, promo_mode=promo_mode, on_transaction_ready=on_transaction_ready
        )
        return {
            "accepted": saved_ok,
            "saved": saved_ok,
            "updated": saved_ok,
            "body_changed": True,
            "tx_id": prev_tx_id,
            "change_type": "updated",
            "revision": new_rev,
            "analysis_status": analysis_status,
            "csv_path": str(paths["csv"]),
            "callback": cb_res,
        }

    return {"accepted": False, "body_changed": True, "fallback_new": True}


def _fix_gateway_category_from_duplicate(
    db_path: str | Path, tx_id: str, tx: dict,
    enable_promo: bool, promo_mode: str, events_json_path: str | Path | None,
) -> int | None:
    """카드 알림에 결제대행 이름('네이버페이'·'카카오페이' 등)만 찍혀 '쇼핑'이나 '미상'으로 저장된 뒤,
    같은 결제의 다른 알림에서 가게 이름이 확인되면 그 가게의 분류로 바로잡는다. 바꿨으면 새 revision을 돌려준다. (2026-12-13 추가)

    가맹점 이름은 '네이버페이' 등 그대로 둔다. 이름을 바꾸면 나중에 오는 카드 취소 문자('네이버페이')가 이 거래를 찾지 못한다.

    사용자가 고친 적 있는 거래(revision 2 이상)는 그대로 둔다.
    """
    gateways = {name for name, _ in PAY_GATEWAY_MERCHANT_NAMES}
    if _is_generic_merchant(tx["merchant"]) or tx["merchant"] in gateways:
        return None
    if tx["category"] == "미상" and non_shopping_category(tx["merchant"]) is None:
        return None
    with get_conn(db_path) as conn:
        orig = conn.execute("SELECT * FROM transactions WHERE tx_id = ?", (tx_id,)).fetchone()
        if (
            orig is None
            or int(orig["revision"]) != 1
            or orig["category"] not in ("쇼핑", "미상")
            or orig["category"] == tx["category"]
            or orig["merchant"] not in gateways
            or not str(orig["source"] or "").startswith("notification:")
        ):
            return None
        changed = {"category": tx["category"], "is_online": tx["is_online"]}
        if enable_promo:
            changed["promo_level"] = _safe_evaluate_promo(
                orig["pay_date"], orig["pay_time"], orig["merchant"], orig["item_name"] or "",
                tx["is_online"], promo_mode, events_json_path,
            )
        changed["revision"] = 2
        changed["analysis_status"] = ANALYSIS_STATUS_HOLD
        conn.execute(
            f"UPDATE transactions SET {', '.join(c + ' = ?' for c in changed)} WHERE tx_id = ?",
            [*changed.values(), tx_id],
        )
        _record_outbox_pending_csv_conn(conn, tx_id, "updated", 2)
    return 2


def on_android_notification(
    data_dir: str | Path,
    package_name: str,
    title: str,
    body: str,
    posted_at_ms: int | None = None,
    promo_mode: str = "option2",
    events_json_path: str | Path | None = None,
    enable_promo: bool = True,
    on_transaction_ready: Callable[[str, str, int], None] | None = None,
    notification_key: str = "",
    is_group_summary: bool = False,
    is_official_channel: bool | None = None,
    notif_ref: str = "",
) -> dict:
    """notif_ref: 휴대폰 알림 큐 항목 id. 이체 '소비인가요?' 팝업에서 누른 선택을 이 이체와 잇는 데 쓴다."""
    paths = get_storage_paths(data_dir)
    init_db(paths["db"])

    prev_notif, _, cur_hash = find_processed_notification(
        paths["db"], package_name, notification_key, posted_at_ms, title, body
    )
    if prev_notif is not None and prev_notif["content_hash"] == cur_hash:
        return {
            "accepted": False,
            "skipped": True,
            "reason": "이미 처리한 동일 알림(건너뜀)",
            "tx_id": prev_notif["tx_id"] or None,
        }

    tx, reason = classify_and_parse_notification(
        package_name=package_name,
        title=title,
        body=body,
        posted_at_ms=posted_at_ms,
        notification_key=notification_key,
        is_group_summary=is_group_summary,
        is_official_channel=is_official_channel,
    )
    if not tx:
        transfer = parse_transfer_candidate(package_name, title, body, posted_at_ms, reason)
        if transfer is not None and prev_notif is None:
            try:
                held = record_pending_transfer(
                    paths["db"], transfer, package_name, notification_key, posted_at_ms, title, body,
                    notif_ref=notif_ref,
                )
            except Exception as e:
                return {"accepted": False, "saved": False, "reason": f"DB 저장 실패: {e}", "tx_id": None}
            linked = held["state"] != TRANSFER_STATE_PENDING
            return {
                "accepted": False,
                "saved": True,
                "event_type": "transfer_linked" if linked else "transfer_review",
                "status": "transfer_linked" if linked else "transfer_review",
                "transfer_id": held["id"],
                "amount": transfer["amount"],
                "counterparty": transfer["counterparty"],
                "reason": (
                    "같은 금액의 결제 알림과 같은 출금으로 보고 정리"
                    if linked
                    else "계좌이체·송금(지출인지 사용자 확인 필요)"
                ),
                "tx_id": held["tx_id"] or None,
            }
        if reason and ("금액 표기 오류" in reason or "비개인" in reason):
            event_kind = "review"
        elif reason and ("사칭" in reason or "출처 불명" in reason):
            event_kind = "unverified"
        elif reason and "실패·미완료" in reason:
            event_kind = "cancel_failed"
        elif reason and "접수" in reason:
            event_kind = "refund_requested"
        else:
            event_kind = "ignored"
        record_processed_notification(
            paths["db"], package_name, notification_key, posted_at_ms, title, body,
            tx_id=(prev_notif["tx_id"] if prev_notif else ""), event_kind=event_kind,
        )
        return {
            "accepted": False,
            "event_type": event_kind,
            "status": event_kind,
            "reason": reason,
            "tx_id": None,
        }

    if tx.get("is_foreign_only"):
        fid = record_foreign_transaction(paths["db"], tx)
        return {
            "accepted": False,
            "saved": True,
            "event_type": "foreign_pending_krw",
            "status": "foreign_pending_krw",
            "foreign_tx_id": fid,
            "foreign_currency": tx["foreign_currency"],
            "foreign_amount": tx["foreign_amount"],
            "reason": "외화 승인(원화 미확정, 별도 외화 내역에 보관)",
            "tx_id": None,
        }

    if prev_notif is not None and prev_notif["content_hash"] != cur_hash:
        upd_res = _handle_changed_notification_body(
            data_dir=data_dir,
            prev_notif=prev_notif,
            tx=tx,
            package_name=package_name,
            notification_key=notification_key,
            posted_at_ms=posted_at_ms,
            title=title,
            body=body,
            promo_mode=promo_mode,
            events_json_path=events_json_path,
            enable_promo=enable_promo,
            on_transaction_ready=on_transaction_ready,
        )
        if not upd_res.get("fallback_new"):
            return upd_res

    if tx.get("is_cancel_event"):
        try:
            res = apply_cancel_or_refund(paths["db"], tx)
        except Exception as e:
            return {
                "accepted": False,
                "saved": False,
                "analysis_status": ANALYSIS_STATUS_HOLD,
                "reason": f"DB 저장 실패: {e}",
                "tx_id": None,
            }

        if res["action"] != "applied":
            return {
                "accepted": False,
                "saved": res["action"] in ("waiting_original", "pending_review"),
                "change_type": res["action"],
                "tx_status": res.get("tx_status"),
                "refund_state": res.get("refund_state"),
                "pending_refund_id": res.get("pending_refund_id"),
                "reason": res.get("reason", "중복 취소·환불 알림"),
                "tx_id": res.get("tx_id"),
            }

        saved_ok, cb_res, analysis_status = _finalize_save_and_dispatch(
            data_dir, promo_mode=promo_mode, on_transaction_ready=on_transaction_ready
        )
        return {
            "accepted": saved_ok,
            "saved": saved_ok,
            "tx_id": res["tx_id"],
            "change_type": "refunded",
            "revision": res["revision"],
            "merchant": tx["merchant"],
            "amount": tx["amount"],
            "tx_status": res["tx_status"],
            "canceled_amount": res["canceled_amount"],
            "approval_no": res["approval_no"],
            "cancel_no": res["cancel_no"],
            "promo_level": None,
            "analysis_status": analysis_status,
            "csv_path": str(paths["csv"]),
            "callback": cb_res,
        }

    tx["promo_level"] = (
        _safe_evaluate_promo(
            tx["pay_date"], tx["pay_time"], tx["merchant"], tx["item_name"],
            tx["is_online"], promo_mode, events_json_path,
        )
        if enable_promo
        else None
    )

    try:
        tx_id, rev, status_code, extra = insert_transaction(paths["db"], tx)
    except Exception as e:
        return {
            "accepted": False,
            "saved": False,
            "analysis_status": ANALYSIS_STATUS_HOLD,
            "reason": f"DB 저장 실패: {e}",
            "tx_id": None,
        }

    if status_code == "duplicate":
        result = {"accepted": False, "reason": "중복 알림 연결(동일 결제 1건 유지)", "tx_id": tx_id}
        new_rev = _fix_gateway_category_from_duplicate(
            paths["db"], tx_id, tx, enable_promo, promo_mode, events_json_path
        )
        if new_rev is not None:
            saved_ok, cb_res, analysis_status = _finalize_save_and_dispatch(
                data_dir, promo_mode=promo_mode, on_transaction_ready=on_transaction_ready
            )
            result.update(updated=saved_ok, change_type="updated", revision=new_rev,
                          analysis_status=analysis_status, callback=cb_res)
        return result

    saved_ok, cb_res, analysis_status = _finalize_save_and_dispatch(
        data_dir, promo_mode=promo_mode, on_transaction_ready=on_transaction_ready
    )
    return {
        "accepted": saved_ok,
        "saved": saved_ok,
        "tx_id": tx_id,
        "change_type": "created",
        "revision": rev,
        "merchant": tx["merchant"],
        "amount": tx["amount"],
        "category": tx["category"],
        "pay_method": tx["pay_method"],
        "tx_status": extra.get("tx_status", "approved"),
        "canceled_amount": extra.get("canceled_amount", 0),
        "reconciled_refunds": extra.get("reconciled_refunds", 0),
        "promo_level": tx["promo_level"],
        "analysis_status": analysis_status,
        "csv_path": str(paths["csv"]),
        "callback": cb_res,
    }


def add_manual_transaction(
    data_dir: str | Path,
    pay_date: str,
    pay_time: str,
    amount: int,
    merchant: str,
    category: str = "미상",
    pay_method: str = "현금",
    is_online: str = "아니오",
    item_name: str = "",
    note: str = "none",
    tx_status: str = "approved",
    canceled_amount: int = 0,
    promo_mode: str = "option2",
    events_json_path: str | Path | None = None,
    enable_promo: bool = True,
    on_transaction_ready: Callable[[str, str, int], None] | None = None,
) -> dict:
    pay_date, pay_time = _validate_date_time(pay_date, pay_time)
    merchant = str(merchant or "").strip()
    if not merchant:
        raise ValueError("가맹점명(merchant)은 비어 있을 수 없습니다.")
    if note not in ("none", "계획된 구매", "계획 밖 구매"):
        raise ValueError("비고(note)는 'none', '계획된 구매', '계획 밖 구매' 중 하나여야 합니다.")
    if tx_status not in VALID_TX_STATUSES:
        raise ValueError(f"tx_status는 {VALID_TX_STATUSES} 중 하나여야 합니다.")

    amount, tx_status, canceled_amount = _normalize_status_and_amounts(
        amount, tx_status, canceled_amount, changed_keys={"amount", "tx_status", "canceled_amount"}
    )

    paths = get_storage_paths(data_dir)
    init_db(paths["db"])

    promo_level = (
        _safe_evaluate_promo(
            pay_date, pay_time, merchant, item_name or merchant,
            is_online, promo_mode, events_json_path,
        )
        if enable_promo
        else None
    )

    tx = {
        "pay_date": pay_date,
        "pay_time": pay_time,
        "time_source": "manual",
        "is_online": is_online,
        "category": category or "미상",
        "pay_method": pay_method or "모름",
        "promo_level": promo_level,
        "note": note,
        "amount": int(amount),
        "merchant": merchant,
        "item_name": item_name or merchant,
        "source": "manual",
        "gmail_msg_id": None,
        "is_excluded": 0,
        "raw_snippet": f"수동입력: {merchant} {amount}원",
        "tx_status": tx_status,
        "canceled_amount": int(canceled_amount),
        "approval_no": "",
        "order_no": "",
    }

    try:
        tx_id, rev, status_code, extra = insert_transaction(paths["db"], tx)
    except Exception as e:
        return {
            "accepted": False,
            "saved": False,
            "analysis_status": ANALYSIS_STATUS_HOLD,
            "reason": f"DB 저장 실패: {e}",
            "tx_id": None,
        }

    if status_code == "duplicate":
        return {"accepted": False, "reason": "중복 거래", "tx_id": tx_id}

    saved_ok, cb_res, analysis_status = _finalize_save_and_dispatch(
        data_dir, promo_mode=promo_mode, on_transaction_ready=on_transaction_ready
    )
    return {
        "accepted": saved_ok,
        "saved": saved_ok,
        # DB 저장은 이미 끝났다. saved=False는 'CSV 반영이 늦어짐'(다음 저장·실행 때 자동 복구)이라는 뜻이므로,
        # 화면이 '저장 실패'로 잘못 보이지 않게 db_saved와 실제 오류 문구를 함께 돌려준다. (2026-12-13 추가)
        "db_saved": True,
        "csv_error": None if saved_ok else cb_res.get("error"),
        "tx_id": tx_id,
        "change_type": "created",
        "revision": rev,
        "tx_status": extra.get("tx_status", tx_status),
        "canceled_amount": extra.get("canceled_amount", int(canceled_amount)),
        "promo_level": promo_level,
        "analysis_status": analysis_status,
        "csv_path": str(paths["csv"]),
        "callback": cb_res,
    }


def update_transaction(
    data_dir: str | Path,
    tx_id: str,
    updates: dict,
    promo_mode: str = "option2",
    events_json_path: str | Path | None = None,
    on_transaction_ready: Callable[[str, str, int], None] | None = None,
) -> dict:
    if not isinstance(updates, dict) or not updates:
        return {"updated": False, "reason": "수정할 항목이 없습니다."}

    invalid = set(updates.keys()) - ALLOWED_UPDATE_FIELDS
    if invalid:
        raise ValueError(f"수정할 수 없는 항목입니다: {sorted(invalid)}")

    if "note" in updates and updates["note"] not in ("none", "계획된 구매", "계획 밖 구매"):
        raise ValueError("비고(note)는 'none', '계획된 구매', '계획 밖 구매' 중 하나여야 합니다.")

    if "tx_status" in updates and updates["tx_status"] not in VALID_TX_STATUSES:
        raise ValueError(f"결제 상태(tx_status)는 {VALID_TX_STATUSES} 중 하나여야 합니다.")

    if "merchant" in updates and not str(updates["merchant"] or "").strip():
        raise ValueError("가맹점명(merchant)은 비어 있을 수 없습니다.")

    paths = get_storage_paths(data_dir)
    init_db(paths["db"])

    try:
        with get_conn(paths["db"]) as conn:
            row = conn.execute("SELECT * FROM transactions WHERE tx_id = ?", (tx_id,)).fetchone()
            if not row:
                return {"updated": False, "reason": f"존재하지 않는 결제 번호: {tx_id}"}

            orig = dict(row)
            merged = dict(row)
            changed_input_keys = set()
            for k, v in updates.items():
                if k in ("amount", "is_excluded", "canceled_amount"):
                    new_val = _parse_int_field(v, k)
                elif k == "merchant":
                    new_val = str(v).strip()
                else:
                    new_val = v
                if merged[k] != new_val:
                    merged[k] = new_val
                    changed_input_keys.add(k)

            if not changed_input_keys:
                return {
                    "updated": False,
                    "reason": "변경된 내용이 없습니다.",
                    "tx_id": tx_id,
                    "revision": int(orig["revision"]),
                }

            if changed_input_keys & {"pay_date", "pay_time"}:
                d_norm, t_norm = _validate_date_time(merged["pay_date"], merged["pay_time"])
                merged["pay_date"], merged["pay_time"] = d_norm, t_norm

            if changed_input_keys & {"amount", "tx_status", "canceled_amount"}:
                norm_amt, norm_st, norm_can = _normalize_status_and_amounts(
                    merged["amount"], merged["tx_status"], merged["canceled_amount"], changed_input_keys
                )
                merged["amount"] = norm_amt
                merged["tx_status"] = norm_st
                merged["canceled_amount"] = norm_can
                changed_input_keys = {
                    k for k in (changed_input_keys | {"amount", "tx_status", "canceled_amount"})
                    if merged[k] != orig[k]
                }
                if not changed_input_keys:
                    return {
                        "updated": False,
                        "reason": "정규화 후 변경된 내용이 없습니다.",
                        "tx_id": tx_id,
                        "revision": int(orig["revision"]),
                    }

            if changed_input_keys & {"pay_date", "pay_time", "merchant", "item_name", "is_online"}:
                merged["promo_level"] = _safe_evaluate_promo(
                    merged["pay_date"],
                    merged["pay_time"],
                    merged["merchant"],
                    merged.get("item_name") or "",
                    merged["is_online"],
                    promo_mode,
                    events_json_path,
                )

            new_rev = int(orig["revision"]) + 1
            merged["revision"] = new_rev
            merged["analysis_status"] = ANALYSIS_STATUS_HOLD

            if (
                ("tx_status" in changed_input_keys and merged["tx_status"] in ("canceled", "partially_refunded"))
                or ("canceled_amount" in changed_input_keys and merged["canceled_amount"] > orig["canceled_amount"])
            ):
                change_type = "refunded"
            else:
                change_type = "updated"

            cols = list(dict.fromkeys(list(changed_input_keys) + ["promo_level", "revision", "analysis_status"]))
            set_clause = ", ".join(f"{c} = ?" for c in cols)
            values = [merged[c] for c in cols] + [tx_id]
            conn.execute(f"UPDATE transactions SET {set_clause} WHERE tx_id = ?", values)
            _record_outbox_pending_csv_conn(conn, tx_id, change_type, new_rev)
    except ValueError:
        raise
    except Exception as e:
        return {
            "updated": False,
            "saved": False,
            "analysis_status": ANALYSIS_STATUS_HOLD,
            "reason": f"DB 수정 실패: {e}",
        }

    saved_ok, cb_res, analysis_status = _finalize_save_and_dispatch(
        data_dir, promo_mode=promo_mode, on_transaction_ready=on_transaction_ready
    )
    return {
        "updated": saved_ok,
        "saved": saved_ok,
        # DB 저장은 이미 끝났다. saved=False는 'CSV 반영이 늦어짐'(다음 저장·실행 때 자동 복구)이라는 뜻이므로,
        # 화면이 '저장 실패'로 잘못 보이지 않게 db_saved와 실제 오류 문구를 함께 돌려준다. (2026-12-13 추가)
        "db_saved": True,
        "csv_error": None if saved_ok else cb_res.get("error"),
        "tx_id": tx_id,
        "change_type": change_type,
        "revision": new_rev,
        "tx_status": merged["tx_status"],
        "canceled_amount": merged["canceled_amount"],
        "promo_level": merged["promo_level"],
        "analysis_status": analysis_status,
        "csv_path": str(paths["csv"]),
        "callback": cb_res,
    }


def update_transaction_note(
    data_dir: str | Path,
    tx_id: str,
    note: str,
    promo_mode: str = "option2",
    on_transaction_ready: Callable[[str, str, int], None] | None = None,
) -> bool:
    res = update_transaction(
        data_dir,
        tx_id,
        {"note": note},
        promo_mode=promo_mode,
        on_transaction_ready=on_transaction_ready,
    )
    return bool(res.get("updated"))


def delete_transaction(
    data_dir: str | Path,
    tx_id: str,
    promo_mode: str = "option2",
    on_transaction_ready: Callable[[str, str, int], None] | None = None,
) -> bool:
    """거래 삭제. False는 '없는 거래' 또는 'DB에서는 지웠지만 CSV 반영이 늦어짐'(다음 저장·실행 때 자동 복구)이다.
    화면에서는 transaction_exists()로 실제로 지워졌는지 확인한다."""
    paths = get_storage_paths(data_dir)
    init_db(paths["db"])
    with get_conn(paths["db"]) as conn:
        row = conn.execute("SELECT revision FROM transactions WHERE tx_id = ?", (tx_id,)).fetchone()
        if not row:
            return False
        new_rev = int(row["revision"]) + 1
        conn.execute("DELETE FROM transactions WHERE tx_id = ?", (tx_id,))
        _record_outbox_pending_csv_conn(conn, tx_id, "deleted", new_rev)

    saved_ok, _, _ = _finalize_save_and_dispatch(
        data_dir, promo_mode=promo_mode, on_transaction_ready=on_transaction_ready
    )
    return saved_ok


def resolve_pending_refund(
    data_dir: str | Path,
    pending_refund_id: int,
    action: str,
    target_tx_id: str | None = None,
    promo_mode: str = "option2",
    on_transaction_ready: Callable[[str, str, int], None] | None = None,
) -> dict:
    if action not in ("apply", "discard"):
        raise ValueError("action은 'apply' 또는 'discard'여야 합니다.")

    paths = get_storage_paths(data_dir)
    init_db(paths["db"])
    now_kst = datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S")

    with get_conn(paths["db"]) as conn:
        pr = conn.execute("SELECT * FROM pending_refunds WHERE id = ?", (pending_refund_id,)).fetchone()
        if not pr:
            return {"resolved": False, "reason": f"존재하지 않는 대기 환불 ID: {pending_refund_id}"}
        if pr["state"] not in (REFUND_STATE_REVIEW, REFUND_STATE_WAITING_ORIGINAL):
            return {"resolved": False, "reason": f"이미 처리된 대기 환불({pr['state']})"}

        if action == "discard":
            conn.execute(
                "UPDATE pending_refunds SET state = ?, resolved_at = ? WHERE id = ?",
                (REFUND_STATE_DISCARDED, now_kst, pending_refund_id),
            )
            return {"resolved": True, "action": "discarded", "pending_refund_id": pending_refund_id}

        chosen_tx_id = (target_tx_id or pr["target_tx_id"] or "").strip()
        if not chosen_tx_id:
            return {"resolved": False, "reason": "반영할 원거래 결제 번호(target_tx_id)가 필요합니다."}

        target = conn.execute("SELECT * FROM transactions WHERE tx_id = ?", (chosen_tx_id,)).fetchone()
        if not target:
            return {"resolved": False, "reason": f"존재하지 않는 원거래: {chosen_tx_id}"}

        new_canceled = min(target["amount"], target["canceled_amount"] + int(pr["cancel_amount"]))
        new_status = "canceled" if new_canceled >= target["amount"] else "partially_refunded"
        new_rev = int(target["revision"]) + 1

        conn.execute(
            "UPDATE transactions SET tx_status = ?, canceled_amount = ?, revision = ?, analysis_status = ? WHERE tx_id = ?",
            (new_status, new_canceled, new_rev, ANALYSIS_STATUS_HOLD, chosen_tx_id),
        )
        conn.execute(
            """
            INSERT INTO cancel_events (
                target_tx_id, event_date, event_time, cancel_amount,
                source, approval_no, cancel_no, order_no, raw_snippet
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                chosen_tx_id,
                pr["event_date"],
                pr["event_time"],
                int(pr["cancel_amount"]),
                pr["source"],
                pr["approval_no"] or (target["approval_no"] or ""),
                pr["cancel_no"] or "",
                pr["order_no"] or (target["order_no"] or ""),
                pr["raw_snippet"],
            ),
        )
        conn.execute(
            "UPDATE pending_refunds SET state = ?, target_tx_id = ?, resolved_at = ? WHERE id = ?",
            (REFUND_STATE_APPLIED, chosen_tx_id, now_kst, pending_refund_id),
        )
        _record_outbox_pending_csv_conn(conn, chosen_tx_id, "refunded", new_rev)

    saved_ok, cb_res, analysis_status = _finalize_save_and_dispatch(
        data_dir, promo_mode=promo_mode, on_transaction_ready=on_transaction_ready
    )
    return {
        "resolved": saved_ok,
        "saved": saved_ok,
        "action": "applied",
        "tx_id": chosen_tx_id,
        "tx_status": new_status,
        "canceled_amount": new_canceled,
        "revision": new_rev,
        "analysis_status": analysis_status,
        "callback": cb_res,
    }


def get_pending_save_recoveries(data_dir: str | Path, callback_id: str = CALLBACK_ID) -> list[dict]:
    paths = get_storage_paths(data_dir)
    init_db(paths["db"])
    return get_pending_csv_recoveries(paths["db"], callback_id=callback_id)


def get_pending_analysis_tasks(data_dir: str | Path, callback_id: str = CALLBACK_ID) -> list[dict]:
    paths = get_storage_paths(data_dir)
    init_db(paths["db"])
    return get_pending_callbacks(paths["db"], callback_id=callback_id)


def get_pending_refund_list(data_dir: str | Path, state: str | None = None) -> list[dict]:
    paths = get_storage_paths(data_dir)
    init_db(paths["db"])
    return get_pending_refunds(paths["db"], state=state)


def get_refund_history(data_dir: str | Path, target_tx_id: str | None = None) -> list[dict]:
    paths = get_storage_paths(data_dir)
    init_db(paths["db"])
    return get_cancel_events(paths["db"], target_tx_id=target_tx_id)


def get_processed_notification_log(data_dir: str | Path) -> list[dict]:
    paths = get_storage_paths(data_dir)
    init_db(paths["db"])
    return get_processed_notifications(paths["db"])


def get_foreign_transaction_list(data_dir: str | Path) -> list[dict]:
    """원화 환산액 미확정 외화 승인 보관 내역(C18)을 조회한다."""
    paths = get_storage_paths(data_dir)
    init_db(paths["db"])
    return get_foreign_transactions(paths["db"])


def get_pending_transfer_list(data_dir: str | Path, state: str | None = TRANSFER_STATE_PENDING) -> list[dict]:
    """지출인지 사용자가 골라야 하는 계좌이체·송금 목록(기본: 아직 고르지 않은 것만)."""
    paths = get_storage_paths(data_dir)
    init_db(paths["db"])
    return get_pending_transfers(paths["db"], state)


def resolve_pending_transfer(
    data_dir: str | Path,
    transfer_id: int,
    is_spending: bool,
    merchant: str = "",
    category: str = "미상",
    is_online: str = "모름",
    note: str = "none",
    promo_mode: str = "option2",
    events_json_path: str | Path | None = None,
    enable_promo: bool = True,
    on_transaction_ready: Callable[[str, str, int], None] | None = None,
) -> dict:
    """확인 대기 이체를 '지출' 또는 '지출 아님'으로 정한다. 지출이면 결제 수단 '계좌이체'로 거래에 저장."""
    paths = get_storage_paths(data_dir)
    init_db(paths["db"])
    item = get_pending_transfer(paths["db"], transfer_id)
    if item is None:
        return {"ok": False, "reason": "해당 이체를 찾을 수 없음"}
    if item["state"] != TRANSFER_STATE_PENDING:
        return {"ok": False, "reason": "이미 처리한 이체", "state": item["state"], "tx_id": item["tx_id"] or None}

    if not is_spending:
        ok = set_pending_transfer_state(paths["db"], transfer_id, TRANSFER_STATE_NOT_SPENT)
        return {"ok": ok, "state": TRANSFER_STATE_NOT_SPENT, "tx_id": None}

    name = str(merchant or "").strip() or item["counterparty"] or f"{item['kind']}({item['bank']})"
    res = add_manual_transaction(
        data_dir,
        pay_date=item["pay_date"],
        pay_time=item["pay_time"],
        amount=int(item["amount"]),
        merchant=name,
        category=category or "미상",
        pay_method="계좌이체",
        is_online=is_online or "모름",
        note=note,
        promo_mode=promo_mode,
        events_json_path=events_json_path,
        enable_promo=enable_promo,
        on_transaction_ready=on_transaction_ready,
    )
    tx_id = res.get("tx_id") or ""
    if not tx_id:
        return {"ok": False, "reason": res.get("reason", "거래 저장 실패"), "tx_id": None}
    set_pending_transfer_state(paths["db"], transfer_id, TRANSFER_STATE_SPENT, tx_id)
    return {"ok": True, "state": TRANSFER_STATE_SPENT, "tx_id": tx_id, "save_result": res}


def resolve_pending_transfer_by_ref(
    data_dir: str | Path,
    notif_ref: str,
    is_spending: bool,
    on_transaction_ready: Callable[[str, str, int], None] | None = None,
    enable_promo: bool = True,
) -> dict:
    """휴대폰 팝업('소비예요'/'소비 아니에요')에서 고른 결과를 해당 이체에 반영한다.

    found=False: 그 알림은 확인 대기 이체가 아니었음(결제로 자동 정리됐거나 이체가 아님) → 선택은 버린다.
    """
    paths = get_storage_paths(data_dir)
    init_db(paths["db"])
    item = get_pending_transfer_by_ref(paths["db"], notif_ref)
    if item is None:
        return {"ok": False, "found": False, "reason": "확인 대기 이체가 아님"}
    res = resolve_pending_transfer(
        data_dir, item["id"], is_spending,
        on_transaction_ready=on_transaction_ready, enable_promo=enable_promo,
    )
    res["found"] = True
    res["transfer"] = item
    return res


def transaction_exists(data_dir: str | Path, tx_id: str) -> bool:
    """원장(DB)에 이 결제 번호가 남아 있는지. 삭제 결과를 화면에 정확히 알리기 위해 쓴다. (2026-12-13 추가)"""
    paths = get_storage_paths(data_dir)
    init_db(paths["db"])
    with get_conn(paths["db"]) as conn:
        return conn.execute("SELECT 1 FROM transactions WHERE tx_id = ?", (tx_id,)).fetchone() is not None


def get_transactions(data_dir: str | Path, include_excluded: bool = False) -> list[dict]:
    paths = get_storage_paths(data_dir)
    init_db(paths["db"])
    where = "" if include_excluded else "WHERE is_excluded = 0"
    with get_conn(paths["db"]) as conn:
        rows = conn.execute(
            f"""
            SELECT * FROM transactions
            {where}
            ORDER BY pay_date DESC, pay_time DESC, tx_id DESC
            """
        ).fetchall()
    return [dict(r) for r in rows]


def reclassify_unknown_categories(
    data_dir: str | Path,
    promo_mode: str = "option2",
    on_transaction_ready: Callable[[str, str, int], None] | None = None,
) -> dict:
    """분류 규칙을 고친 뒤, 이미 '미상'으로 저장된 자동 기록을 저장된 원문으로 한 번 더 분류한다. (2026-12-13 추가)

    - 대상: 알림으로 들어온 거래(source가 notification:)이면서 분류가 '미상'이고, 한 번도 고친 적 없는 것(revision 1)
      → 사용자가 거래 수정 화면에서 고친 거래나 수기 입력은 건드리지 않는다.
    - 결제 앱 이름이나 안내 문구 때문에 '쇼핑' 등으로 저장됐지만 가맹점이 병원·미용실 등인 자동 기록도, 고친 적 없으면 새 규칙으로 바로잡는다.
    - 온라인 여부는 '모름'일 때만 새 값으로 채운다. (위 바로잡기는 자동으로 넣은 값이므로 함께 바꾼다)
    - 가맹점이 발신번호(숫자만)·앱 이름으로 저장된 알림 거래는, 원문에 '네이버페이' 등이 있으면 그 이름으로 고친다.
      (사용자가 가맹점을 발신번호로 직접 적을 일은 없으므로 이 항목은 고친 적 있는 거래도 대상)
    - 바뀐 거래는 일반 수정과 같이 revision을 올리고 분석 대기(outbox)에 넣어, 분석 모듈이 다시 읽게 한다.
    """
    paths = get_storage_paths(data_dir)
    init_db(paths["db"])
    changed = []
    with get_conn(paths["db"]) as conn:
        rows = conn.execute(
            """
            SELECT tx_id, merchant, category, raw_snippet, source, is_online, revision FROM transactions
            WHERE source LIKE 'notification:%'
            """
        ).fetchall()
        for r in rows:
            package_name = str(r["source"] or "")[len("notification:"):]
            snippet = r["raw_snippet"] or ""
            updates = {}
            # ① 가맹점: 발신번호·앱 이름 → 결제대행 이름 (raw_snippet 첫 줄은 알림 제목이라 빼고 본문만 본다)
            pkg_info = _lookup_finance_package(package_name)
            fallback_app = pkg_info[0] if pkg_info else ""
            body_only = snippet.split("\n", 1)[1] if "\n" in snippet else snippet
            new_merchant = fix_placeholder_merchant(r["merchant"] or "", body_only, fallback_app)
            if new_merchant != (r["merchant"] or ""):
                updates["merchant"] = new_merchant
            # ② 분류: '미상'이고 한 번도 고친 적 없는 거래만, 저장된 원문(알림 제목+본문 앞 200자)으로 새 규칙을 다시 적용
            if r["category"] == "미상" and int(r["revision"]) == 1:
                new_cat, new_online = _detect_category_and_online(
                    updates.get("merchant", r["merchant"] or ""), snippet, package_name
                )
                if new_cat != "미상":
                    updates["category"] = new_cat
                    if r["is_online"] == "모름":
                        updates["is_online"] = new_online
            # ③ 병원·미용실 등인데 다른 분류로 저장된 것 중 한 번도 고친 적 없는 것만
            elif (
                int(r["revision"]) == 1
                and r["category"] != "미상"
                and non_shopping_category(r["merchant"] or "") is not None
            ):
                new_cat, new_online = _detect_category_and_online(r["merchant"] or "", snippet, package_name)
                if new_cat != r["category"]:
                    updates["category"] = new_cat
                    updates["is_online"] = new_online
            if not updates:
                continue
            new_rev = int(r["revision"]) + 1
            cols = list(updates) + ["revision", "analysis_status"]
            values = list(updates.values()) + [new_rev, ANALYSIS_STATUS_HOLD, r["tx_id"]]
            conn.execute(f"UPDATE transactions SET {', '.join(c + ' = ?' for c in cols)} WHERE tx_id = ?", values)
            _record_outbox_pending_csv_conn(conn, r["tx_id"], "updated", new_rev)
            changed.append({"tx_id": r["tx_id"], **updates})
    if not changed:
        return {"changed": 0, "items": []}
    # CSV를 다시 쓰고, 분석 콜백이 연결돼 있으면 바로 넘긴다(없으면 대기열에 남았다가 연결될 때 전달).
    saved_ok, cb_res, _ = _finalize_save_and_dispatch(
        data_dir, promo_mode=promo_mode, on_transaction_ready=on_transaction_ready
    )
    return {"changed": len(changed), "items": changed, "saved": saved_ok, "callback": cb_res}


def get_effective_spend_summary(data_dir: str | Path) -> dict:
    txs = get_transactions(data_dir)
    active_count = 0
    net_amount = 0
    for t in txs:
        st = t["tx_status"]
        if st == "approved":
            active_count += 1
            net_amount += int(t["amount"])
        elif st == "partially_refunded":
            active_count += 1
            net_amount += max(0, int(t["amount"]) - int(t["canceled_amount"]))
    return {"active_count": active_count, "net_amount": net_amount, "total_rows": len(txs)}


def refresh_promo(
    data_dir: str | Path,
    promo_mode: str = "option2",
    events_json_path: str | Path | None = None,
    on_transaction_ready: Callable[[str, str, int], None] | None = None,
) -> dict:
    paths = get_storage_paths(data_dir)
    init_db(paths["db"])
    with get_conn(paths["db"]) as conn:
        before = {
            r["tx_id"]: (r["promo_level"], int(r["revision"]))
            for r in conn.execute("SELECT tx_id, promo_level, revision FROM transactions").fetchall()
        }

    try:
        p_res = enrich_promo_in_db(paths["db"], mode=promo_mode, events_json_path=events_json_path)
    except Exception as e:
        p_res = {"error": str(e), "updated": 0}

    changed_txs: list[tuple[str, int]] = []
    with get_conn(paths["db"]) as conn:
        after = conn.execute("SELECT tx_id, promo_level, revision FROM transactions").fetchall()
        for r in after:
            prev = before.get(r["tx_id"])
            if prev and prev[0] != r["promo_level"]:
                new_rev = prev[1] + 1
                conn.execute(
                    "UPDATE transactions SET revision = ?, analysis_status = ? WHERE tx_id = ?",
                    (new_rev, ANALYSIS_STATUS_HOLD, r["tx_id"]),
                )
                _record_outbox_pending_csv_conn(conn, r["tx_id"], "updated", new_rev)
                changed_txs.append((r["tx_id"], new_rev))

    if changed_txs:
        saved_ok, cb_res, _ = _finalize_save_and_dispatch(
            data_dir, promo_mode=promo_mode, on_transaction_ready=on_transaction_ready
        )
        csv_res = {"csv_path": str(paths["csv"]), "saved": saved_ok}
    else:
        try:
            csv_res = export_to_csv(paths["db"], paths["csv"], promo_mode=promo_mode)
            csv_res["saved"] = True
        except Exception as e:
            csv_res = {"csv_path": str(paths["csv"]), "saved": False, "error": str(e)}
        cb_res = {"callback_id": CALLBACK_ID, "status": ANALYSIS_STATUS_DONE, "sent": 0, "failed": 0, "remaining": 0}
    return {"promo": p_res, "csv": csv_res, "callback": cb_res}


def export_local_csv(data_dir: str | Path, promo_mode: str = "option2") -> dict:
    paths = get_storage_paths(data_dir)
    init_db(paths["db"])
    return export_to_csv(paths["db"], paths["csv"], promo_mode=promo_mode)


def export_local_analysis_bundle(
    data_dir: str | Path,
    user_id: str = "default_user",
    dataset_id: str = "my-ledger",
    promo_mode: str = "option2",
) -> dict:
    """분석 모듈 import_bundle용 10열 CSV + selection_evidence 포함 JSON 매니페스트를 내보낸다."""
    paths = get_storage_paths(data_dir)
    init_db(paths["db"])
    manifest_path = Path(data_dir) / "budget_transactions.bundle.json"
    return export_analysis_bundle(
        paths["db"],
        paths["csv"],
        manifest_path,
        user_id=user_id,
        dataset_id=dataset_id,
        promo_mode=promo_mode,
    )


def delete_all_local_data(data_dir: str | Path) -> None:
    paths = get_storage_paths(data_dir)
    for p in paths.values():
        if p.exists():
            p.unlink()