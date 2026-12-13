"""앱 알림함 기록 (홈 화면 종 아이콘 → 알림함).

- 지출 탭(category="spend"): 계좌이체 "소비인가요?" 알림
- 경고 탭(category="warning"): 앱이 보내는 경고 알림
- 30일이 지난 알림은 자동으로 지운다(읽거나 쓸 때마다 정리).
- 사용자가 지운 알림은 "deleted" 표시만 남겨 화면에서 숨긴다. 같은 알림(key)이 다시 들어와도
  되살아나지 않게 하기 위해서다. 이 표시도 30일이 지나면 함께 지워진다.

알림함은 "그때 온 알림"의 기록이다. 실제 지출 장부(collector의 budget.db)와는 따로 저장하므로,
여기서 지워도 지출 내역에는 영향이 없다.
파일 하나(JSON)에 저장하고, 임시 파일에 다 쓴 뒤 바꿔치기해서 쓰는 도중 앱이 꺼져도 원래 파일은 남는다.
"""

import json
import os
import threading
import uuid
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))
KEEP_DAYS = 30
CATEGORIES = ("spend", "warning")

_STATE = {"path": None}
_LOCK = threading.RLock()


def init(path):
    """저장 파일 경로(쓰기 가능한 폴더 안)를 정한다. 앱 시작 시 한 번 부른다."""
    path = str(path)
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    _STATE["path"] = path


def _now():
    return datetime.now(KST)


def _load():
    path = _STATE["path"]
    if not path:
        raise RuntimeError("alert_log.init()을 먼저 호출하세요.")
    try:
        with open(path, "r", encoding="utf-8") as f:
            items = json.load(f)
        return items if isinstance(items, list) else []
    except (FileNotFoundError, ValueError):
        return []


def _save(items):
    path = _STATE["path"]
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False)
    os.replace(tmp, path)


def _prune(items):
    """30일 지난 알림을 뺀다. 날짜를 읽을 수 없는 항목도 뺀다."""
    cutoff = _now() - timedelta(days=KEEP_DAYS)
    kept = []
    for it in items:
        try:
            if datetime.fromisoformat(it["created_at"]) >= cutoff:
                kept.append(it)
        except (KeyError, TypeError, ValueError):
            continue
    return kept


def _load_pruned():
    items = _load()
    kept = _prune(items)
    if len(kept) != len(items):
        _save(kept)
    return kept


def add(category, title, message="", data=None, key=None, created_at=None):
    """알림 1건 추가. key가 같은 알림이 이미 있으면 새로 넣지 않는다(재시도·중복 방지).
    created_at: 알림이 생긴 시각(datetime). 없으면 지금."""
    if category not in CATEGORIES:
        raise ValueError(f"알 수 없는 알림 종류: {category}")
    with _LOCK:
        items = _load_pruned()
        if key is not None:
            for it in items:
                if it.get("category") == category and it.get("key") == key:
                    return it
        when = created_at.astimezone(KST) if created_at is not None else _now()
        if when < _now() - timedelta(days=KEEP_DAYS):
            return None  # 이미 보관 기간이 지난 알림
        item = {
            "id": uuid.uuid4().hex,
            "category": category,
            "key": key,
            "title": title,
            "message": message,
            "data": data or {},
            "created_at": when.isoformat(timespec="seconds"),
            "read": False,
        }
        items.append(item)
        _save(items)
        return item


def items(category):
    """그 종류의 알림, 최근 것부터 (30일 이내, 지운 것 제외)."""
    with _LOCK:
        found = [it for it in _load_pruned() if it.get("category") == category and not it.get("deleted")]
    found.reverse()  # 같은 초에 생긴 알림은 나중에 들어온 것이 위로
    found.sort(key=lambda it: it["created_at"], reverse=True)
    return found


def unread_count(category=None):
    with _LOCK:
        return sum(1 for it in _load_pruned()
                   if not it.get("read") and not it.get("deleted") and (category is None or it.get("category") == category))


def mark_read(category):
    """그 종류의 알림을 모두 읽음으로 표시한다."""
    with _LOCK:
        items_ = _load_pruned()
        changed = False
        for it in items_:
            if it.get("category") == category and not it.get("read"):
                it["read"] = True
                changed = True
        if changed:
            _save(items_)


def delete(item_id):
    """알림 1건을 지운다. 지웠으면 True."""
    with _LOCK:
        items_ = _load_pruned()
        for it in items_:
            if it.get("id") == item_id and not it.get("deleted"):
                it["deleted"] = True
                _save(items_)
                return True
    return False


def delete_all(category):
    """그 종류의 알림을 모두 지운다. 지운 개수를 돌려준다."""
    with _LOCK:
        items_ = _load_pruned()
        n = 0
        for it in items_:
            if it.get("category") == category and not it.get("deleted"):
                it["deleted"] = True
                n += 1
        if n:
            _save(items_)
        return n
