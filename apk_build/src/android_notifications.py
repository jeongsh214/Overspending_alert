"""Flet 화면에 결제 알림 자동 수집을 붙이는 부분.

Flet 앱의 main.py에서 조사 모듈(init_app_storage)과 분석 모듈(initialize)을 준비한 뒤:

    from android_notifications import NotificationCollector
    collector = NotificationCollector(page, DATA_DIR, on_saved=..., on_need_permission=...)
    collector.start()

- 앱을 켤 때, 앱이 다시 화면에 돌아올 때: 꺼져 있던 동안 쌓인 알림을 한꺼번에 조사 모듈로 넘긴다.
- 앱이 켜져 있을 때: 새 알림이 오면 바로 넘긴다.
- '알림 접근 허용'이 꺼져 있으면 on_need_permission이 호출된다.
  (화면에서 안내 후 collector.open_permission_settings()를 부르면 된다)
- Android가 아니면(PC 실행) 아무 것도 하지 않는다.
"""

import asyncio
import logging
import time
import traceback

import flet as ft

import notification_bridge

log = logging.getLogger(__name__)


class NotificationCollector:
    def __init__(self, page, data_dir, on_saved=None, on_need_permission=None,
                 on_transfers=None, on_transfer_decided=None):
        self.page = page
        self.data_dir = str(data_dir)
        self.on_saved = on_saved
        self.on_transfers = on_transfers  # 지출인지 확인할 계좌이체·송금이 새로 생겼을 때
        self.on_transfer_decided = on_transfer_decided  # 휴대폰 팝업에서 고른 결과가 반영됐을 때
        self.can_prompt = None  # '소비인가요?' 팝업 알림을 띄울 수 있는지(None: 확인 전)
        self._asked_post = False
        self.on_need_permission = on_need_permission
        self.available = page.platform == ft.PagePlatform.ANDROID
        self.permission_granted = None  # None: 아직 확인 전
        self.listener = None
        self._busy = asyncio.Lock()
        self._asked = False
        # ── 진단(설정 화면 '알림 진단'에 표시) ──
        self.setup_done = False
        self.last_error = None  # 마지막 오류(시각, 내용)
        self.diag = {}  # Kotlin 쪽 기록: 서비스 연결, 필터 크기, 큐 건수, 최근 받은 알림 앱
        self.recent_results = []  # 조사 모듈 처리 결과(앱 이름·판정·사유, 알림 내용 없음)

    def start(self):
        if not self.available:
            return
        from flet_notification_listener import NotificationListener

        # Flet 1.1.4의 Service는 만들 때 현재 page에 자동 등록된다.
        # 이벤트 처리기는 등록 전에 있어야 Dart 쪽이 구독을 시작하므로 생성자에서 넘긴다.
        self.listener = NotificationListener(on_notification=self._on_event)
        previous = self.page.on_app_lifecycle_state_change

        def on_lifecycle(e):
            if previous:
                previous(e)
            if e.state == ft.AppLifecycleState.RESUME:  # 설정에서 돌아왔을 때 등
                self.page.run_task(self.refresh)

        self.page.on_app_lifecycle_state_change = on_lifecycle
        self.page.run_task(self._setup)

    def _error(self, where):
        self.last_error = f"{time.strftime('%m-%d %H:%M:%S')} {where}\n{traceback.format_exc(limit=3)}"
        log.exception(where)

    async def _setup(self):
        try:
            f = notification_bridge.package_filter()
            await self.listener.set_package_filter(f["exact"], f["prefixes"])
            self.setup_done = True
        except Exception:
            self._error("수집 대상 앱 목록 설정 실패")
        try:
            r = notification_bridge.prompt_rules()
            await self.listener.set_transfer_rules(
                r["packages"], r["outgoing"], r["incoming"], r["exclude"],
                r.get("sms_packages", []), r.get("sms_require", ""), r.get("sms_block", ""),
                r.get("sms_sender", ""), r.get("sms_web", ""),
            )
        except Exception:
            log.exception("이체 팝업 규칙 설정 실패")
        await self.refresh()

    async def refresh(self):
        """권한을 다시 확인하고, 허용돼 있으면 쌓인 알림을 처리한다."""
        if not self.listener:
            return
        try:
            self.permission_granted = await self.listener.is_permission_granted()
            if not self.permission_granted:
                if self.on_need_permission and not self._asked:
                    self._asked = True  # 안내는 앱 실행마다 한 번만
                    self.on_need_permission()
                return
            await self._check_post_permission()
            await self._drain()
        except Exception:
            self._error("결제 알림 확인 실패")
        await self.load_diagnostics()

    async def load_diagnostics(self):
        if not self.listener:
            return
        try:
            self.diag = await self.listener.get_diagnostics()
        except Exception:
            self._error("진단 정보 읽기 실패")

    async def _check_post_permission(self):
        """'소비인가요?' 팝업을 띄우려면 이 앱의 알림 권한이 필요하다(Android 13+). 실행마다 한 번만 묻는다."""
        self.can_prompt = await self.listener.can_post_notifications()
        if not self.can_prompt and not self._asked_post:
            self._asked_post = True
            await self.listener.request_post_notifications()

    async def open_prompt_settings(self):
        """이 앱의 알림 설정 화면(팝업이 안 뜰 때)."""
        if self.listener:
            await self.listener.request_post_notifications(open_settings=True)

    async def cancel_prompt(self, notif_ref):
        """앱 안에서 먼저 고른 이체의 팝업 알림을 지운다."""
        if self.listener and notif_ref:
            try:
                await self.listener.cancel_transfer_prompts([notif_ref])
            except Exception:
                log.exception("이체 팝업 지우기 실패")

    async def post_warning(self, key, title, text):
        """경고 알림을 휴대폰 알림으로 띄운다(Android가 아니거나 권한이 없으면 아무 일도 하지 않음)."""
        if not self.listener:
            return False
        try:
            return await self.listener.post_warning(str(key), title, text)
        except Exception:
            self._error("경고 알림 띄우기 실패")
            return False

    async def open_permission_settings(self):
        if self.listener:
            await self.listener.open_permission_settings()

    async def _on_event(self, *_):
        try:
            await self._drain()
        except Exception:
            self._error("새 알림 처리 실패")
        await self.load_diagnostics()

    async def _drain(self, *_):
        async with self._busy:  # 이벤트가 연달아 와도 한 번에 하나씩 처리
            items = await self.listener.get_pending()
            decisions = await self.listener.get_transfer_decisions()
            if not items and not decisions:
                return
            res = {"done_ids": [], "errors": [], "saved": [], "transfers": [], "no_prompt_ids": []}
            if items:
                # 조사 모듈은 동기 함수(SQLite·네트워크)라 화면이 멈추지 않게 별도 스레드에서 실행
                res = await asyncio.to_thread(
                    notification_bridge.process_notifications, self.data_dir, items,
                )
                await self.listener.ack(res["done_ids"])
                if res.get("no_prompt_ids"):  # 이체가 아니었던 알림에 떠 있는 팝업 정리
                    await self.listener.cancel_transfer_prompts(res["no_prompt_ids"])
            if decisions:
                # 팝업에서 누른 선택: 알림을 먼저 처리한 뒤 반영(처리 실패로 큐에 남은 알림의 선택은 다음에)
                retry = [e["id"] for e in res["errors"]]
                dres = await asyncio.to_thread(
                    notification_bridge.apply_transfer_decisions, self.data_dir, decisions, retry,
                )
                await self.listener.ack_transfer_decisions(dres["done_ids"])
                for err in dres["errors"]:
                    log.warning("이체 선택 반영 실패(다음에 재시도): %s", err)
                if dres["applied"] and self.on_transfer_decided:
                    self.on_transfer_decided(dres["applied"])
            for r in res.get("results", []):
                self.recent_results.append({
                    "at": time.strftime("%m-%d %H:%M"), "package_name": r.get("package_name"),
                    "accepted": bool(r.get("accepted")),
                    "event_type": r.get("event_type") or r.get("change_type") or "",
                    "reason": r.get("reason") or "",
                })
            for err in res["errors"]:
                self.recent_results.append({
                    "at": time.strftime("%m-%d %H:%M"), "package_name": err.get("package_name"),
                    "accepted": False, "event_type": "error", "reason": err.get("error", ""),
                })
                log.warning("결제 알림 처리 실패(다음에 재시도): %s", err)
            self.recent_results = self.recent_results[-15:]
            if res["saved"] and self.on_saved:
                self.on_saved(res["saved"])
            if res.get("transfers") and self.on_transfers:
                self.on_transfers(res["transfers"])
