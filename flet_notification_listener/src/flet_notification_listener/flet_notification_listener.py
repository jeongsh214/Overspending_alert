from typing import Optional

import flet as ft

__all__ = ["NotificationListener"]


@ft.control("NotificationListener")
class NotificationListener(ft.Service):
    """
    Android 알림 수신 서비스(NotificationListenerService)와 연결하는 Flet 서비스.

    - Kotlin 서비스는 앱이 꺼져 있어도 알림을 받아, 허용된 앱(set_package_filter)의
      알림만 휴대폰 내부 큐에 저장한다.
    - 앱은 get_pending()으로 큐를 읽고, 처리한 항목을 ack()로 지운다.
    - 앱이 켜져 있을 때 새 알림이 오면 on_notification 이벤트가 발생한다.
    - Android 외 플랫폼에서는 모든 메서드가 빈 값/False를 돌려준다.
    """

    on_notification: Optional[ft.ControlEventHandler["NotificationListener"]] = None
    """큐에 새 알림이 저장될 때 발생한다. get_pending()으로 읽어 처리한다."""

    def _android(self) -> bool:
        return self.page is not None and self.page.platform == ft.PagePlatform.ANDROID

    async def is_permission_granted(self) -> bool:
        """사용자가 '알림 접근 허용'을 켰는지 확인한다."""
        if not self._android():
            return False
        return bool(await self._invoke_method("is_permission_granted"))

    async def open_permission_settings(self) -> bool:
        """'알림 접근 허용' 설정 화면을 연다."""
        if not self._android():
            return False
        return bool(await self._invoke_method("open_permission_settings"))

    async def set_package_filter(self, exact: list[str], prefixes: list[str]) -> bool:
        """큐에 저장할 앱 목록. 이 목록 밖 앱의 알림은 저장하지 않는다."""
        if not self._android():
            return False
        return bool(
            await self._invoke_method(
                "set_package_filter",
                arguments={"exact": list(exact), "prefixes": list(prefixes)},
            )
        )

    async def post_warning(self, key: str, title: str, text: str) -> bool:
        """경고 알림(예산·반복 결제)을 휴대폰 알림으로 띄운다. 알림 권한이 없으면 False."""
        if not self._android():
            return False
        return bool(await self._invoke_method("post_warning", arguments={"key": key, "title": title, "text": text}))

    async def get_diagnostics(self) -> dict:
        """수집 진단: 서비스 연결 시각, 필터 크기, 큐 건수, 최근 받은 알림의 앱 이름·처리 결과(내용 없음)."""
        if not self._android():
            return {}
        return dict(await self._invoke_method("get_diagnostics") or {})

    async def get_pending(self) -> list[dict]:
        """큐에 쌓인 알림 목록(오래된 순)."""
        if not self._android():
            return []
        return list(await self._invoke_method("get_pending") or [])

    async def ack(self, ids: list[str]) -> int:
        """처리를 마친 알림을 큐에서 지우고, 지운 개수를 돌려준다."""
        if not self._android() or not ids:
            return 0
        return int(await self._invoke_method("ack", arguments={"ids": list(ids)}) or 0)

    # ── 계좌이체 "소비인가요?" 팝업 알림 ──
    async def set_transfer_rules(self, packages: list[str], outgoing: str, incoming: str, exclude: str,
                                 sms_packages: list[str] | None = None, sms_require: str = "",
                                 sms_block: str = "", sms_sender: str = "", sms_web: str = "") -> bool:
        """이체로 볼 알림 규칙(대상 앱, 정규식). 맞는 알림이 오면 휴대폰 위에 팝업을 띄운다.
        sms_*: 문자 앱으로 온 은행 출금 문자용 규칙(은행 이름 필수, 링크 문자 제외)."""
        if not self._android():
            return False
        return bool(await self._invoke_method(
            "set_transfer_rules",
            arguments={"packages": list(packages), "outgoing": outgoing, "incoming": incoming, "exclude": exclude,
                       "sms_packages": list(sms_packages or []), "sms_require": sms_require,
                       "sms_block": sms_block, "sms_sender": sms_sender, "sms_web": sms_web},
        ))

    async def get_transfer_decisions(self) -> list[dict]:
        """팝업에서 누른 선택 목록: {id, item_id(큐 알림 id), decision('spent'|'not_spent'), decided_at_ms}."""
        if not self._android():
            return []
        return list(await self._invoke_method("get_transfer_decisions") or [])

    async def ack_transfer_decisions(self, ids: list[str]) -> int:
        if not self._android() or not ids:
            return 0
        return int(await self._invoke_method("ack_transfer_decisions", arguments={"ids": list(ids)}) or 0)

    async def cancel_transfer_prompts(self, item_ids: list[str]) -> bool:
        """앱 안에서 먼저 골랐거나 이체가 아니었던 알림의 팝업을 지운다."""
        if not self._android() or not item_ids:
            return False
        return bool(await self._invoke_method("cancel_transfer_prompts", arguments={"ids": list(item_ids)}))

    async def can_post_notifications(self) -> bool:
        """이 앱이 팝업 알림을 띄울 수 있는지(알림 권한·알림 켜짐)."""
        if not self._android():
            return False
        return bool(await self._invoke_method("can_post_notifications"))

    async def request_post_notifications(self, open_settings: bool = False) -> bool:
        """알림 권한을 요청한다(Android 13+ 시스템 창). open_settings=True면 앱 알림 설정 화면을 연다."""
        if not self._android():
            return False
        return bool(await self._invoke_method("request_post_notifications", arguments={"settings": open_settings}))
