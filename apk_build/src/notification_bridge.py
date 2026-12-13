"""안드로이드 결제 알림 → 조사 모듈(collector.api.on_android_notification) 연결.

[역할]
- Kotlin 알림 수신 서비스(flet_notification_listener)가 모아 둔 알림 목록을 받아
  금융·결제 앱 알림만 on_android_notification()에 넘긴다.
- Flet에 의존하지 않는 순수 Python이라 PC에서도 테스트할 수 있다.
  (Flet 화면에 붙이는 부분은 android_notifications.py)

알림 한 건의 형식 (Kotlin 서비스가 만드는 dict):
    {"id": "큐 항목 번호", "package_name": "...", "title": "...", "body": "...",
     "posted_at_ms": 1765000000000, "notification_key": "...", "is_group_summary": False}
"""

import threading

try:  # APK 안에서는 collector 폴더가 앱 최상위에 있다
    from collector import api
    from collector.notification_parser import (
        FINANCE_PACKAGES,
        OFFICIAL_BANK_NAMESPACE_PREFIXES,
        _lookup_finance_package,
        transfer_prompt_rules,
    )
except ImportError:  # PC의 과소비/ 폴더에서는 budget_collector_v21/budget_project 아래에 있다
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent / "budget_collector_v21" / "budget_project"))
    from collector import api
    from collector.notification_parser import (
        FINANCE_PACKAGES,
        OFFICIAL_BANK_NAMESPACE_PREFIXES,
        _lookup_finance_package,
        transfer_prompt_rules,
    )

_LOCK = threading.Lock()


def package_filter():
    """Kotlin 서비스에 넘길 저장 대상 앱 목록.

    조사 모듈이 처리하는 앱(FINANCE_PACKAGES, 하나은행 계열 접두어) 외의 알림은
    휴대폰에 저장조차 하지 않도록, 조사 모듈의 목록을 그대로 쓴다.
    (접두어는 넓게 거르고, 최종 판정은 is_finance_package()가 한다.)
    """
    return {
        "exact": sorted(FINANCE_PACKAGES),
        "prefixes": [prefix for prefix, _ in OFFICIAL_BANK_NAMESPACE_PREFIXES],
    }


def is_finance_package(package_name):
    return _lookup_finance_package(str(package_name or "").strip()) is not None


def process_notifications(data_dir, items, enable_promo=True):
    """알림 목록을 조사 모듈에 넘기고, 처리가 끝난 큐 항목 id 목록과 결과를 돌려준다.

    - 금융 앱이 아닌 알림은 조사 모듈에 넘기지 않고 처리 완료(ack)로 본다.
    - on_android_notification이 예외를 던진 항목은 ack하지 않아 다음에 다시 시도한다.
      (조사 모듈이 notification_key·본문 해시로 중복을 막으므로 재시도해도 두 번 저장되지 않는다.)
    """
    done_ids, results, errors = [], [], []
    with _LOCK:  # 실시간 이벤트와 앱 시작 시 일괄 처리가 겹쳐도 한 번에 하나씩
        for item in items or []:
            item_id = item.get("id")
            pkg = str(item.get("package_name") or "").strip()
            if not is_finance_package(pkg):
                done_ids.append(item_id)
                continue
            try:
                res = api.on_android_notification(
                    data_dir=data_dir,
                    package_name=pkg,
                    title=str(item.get("title") or ""),
                    body=str(item.get("body") or ""),
                    posted_at_ms=item.get("posted_at_ms"),
                    enable_promo=enable_promo,
                    notification_key=str(item.get("notification_key") or ""),
                    is_group_summary=bool(item.get("is_group_summary")),
                    notif_ref=str(item_id or ""),
                )
            except Exception as e:  # 한 건 실패가 나머지 알림 처리를 막지 않게 한다
                errors.append({"id": item_id, "package_name": pkg, "error": str(e)})
                continue
            done_ids.append(item_id)
            results.append({"id": item_id, "package_name": pkg, **res})
    return {
        "done_ids": [i for i in done_ids if i is not None],
        "results": results,
        "saved": [r for r in results if r.get("accepted")],
        # 지출인지 사용자가 골라야 하는 계좌이체·송금(앱의 '확인할 이체'에 표시)
        "transfers": [r for r in results if r.get("event_type") == "transfer_review"],
        # 휴대폰에 '소비인가요?' 팝업이 떠 있을 수 있지만 확인 대기 이체가 아닌 알림(지우면 됨)
        "no_prompt_ids": [r["id"] for r in results if r.get("event_type") != "transfer_review" and r.get("id")],
        "errors": errors,
    }


def apply_transfer_decisions(data_dir, decisions, retry_item_ids=(), enable_promo=True):
    """휴대폰 팝업에서 누른 '소비예요'/'소비 아니에요'를 이체에 반영한다.

    decisions: [{"id": 선택 id, "item_id": 큐 알림 id, "decision": "spent"|"not_spent"}]
    retry_item_ids: 아직 처리하지 못해 큐에 남은 알림 id. 그 알림의 선택은 다음에 다시 시도한다.
    돌려주는 값: done_ids(지워도 되는 선택 id), applied(실제로 반영된 결과)
    """
    retry = {str(i) for i in retry_item_ids or ()}
    done_ids, applied, errors = [], [], []
    with _LOCK:
        for d in decisions or []:
            did, item_id, decision = d.get("id"), str(d.get("item_id") or ""), d.get("decision")
            if decision not in ("spent", "not_spent"):
                done_ids.append(did)
                continue
            if item_id in retry:
                continue
            try:
                res = api.resolve_pending_transfer_by_ref(
                    data_dir, item_id, decision == "spent", enable_promo=enable_promo
                )
            except Exception as e:
                errors.append({"id": did, "error": str(e)})
                continue
            done_ids.append(did)
            if res.get("ok"):
                applied.append({"decision": decision, **res})
    return {"done_ids": [i for i in done_ids if i], "applied": applied, "errors": errors}


def prompt_rules():
    """Kotlin에 넘길 '소비인가요?' 팝업 규칙(조사 모듈의 이체 판정과 같은 정규식)."""
    return transfer_prompt_rules()
