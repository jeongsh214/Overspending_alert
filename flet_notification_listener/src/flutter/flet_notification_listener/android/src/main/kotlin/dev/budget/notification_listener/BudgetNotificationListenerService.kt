package dev.budget.notification_listener

import android.app.Notification
import android.os.Handler
import android.os.Looper
import android.service.notification.NotificationListenerService
import android.service.notification.StatusBarNotification
import org.json.JSONObject

/**
 * 안드로이드가 다른 앱의 알림을 전달해 주는 서비스.
 * 사용자가 설정 > 알림 접근 허용에서 이 앱을 켜야 동작한다.
 */
class BudgetNotificationListenerService : NotificationListenerService() {

    override fun onListenerConnected() {
        super.onListenerConnected()
        Diagnostics.connected(applicationContext)
    }

    override fun onListenerDisconnected() {
        super.onListenerDisconnected()
        Diagnostics.disconnected(applicationContext)
    }

    override fun onNotificationPosted(sbn: StatusBarNotification?) {
        if (sbn == null) return
        try {
            val pkg = sbn.packageName ?: return
            if (pkg == applicationContext.packageName) return // 우리 앱의 경고 알림은 제외
            if (!NotificationQueue.isAllowed(applicationContext, pkg)) {
                Diagnostics.posted(applicationContext, pkg, "filtered")
                return
            }

            val n = sbn.notification ?: return
            val extras = n.extras
            val title = extras.getCharSequence(Notification.EXTRA_TITLE)?.toString() ?: ""
            // 긴 본문(bigText)이 있으면 그것을, 없으면 짧은 본문을 쓴다.
            val bigText = extras.getCharSequence(Notification.EXTRA_BIG_TEXT)?.toString()
            val text = extras.getCharSequence(Notification.EXTRA_TEXT)?.toString()
            val lines = extras.getCharSequenceArray(Notification.EXTRA_TEXT_LINES)
                ?.joinToString("\n") { it.toString() }
            val body = listOf(bigText, text, lines).firstOrNull { !it.isNullOrBlank() } ?: ""
            if (title.isBlank() && body.isBlank()) {
                Diagnostics.posted(applicationContext, pkg, "empty")
                return
            }

            val item = JSONObject()
                .put("package_name", pkg)
                .put("title", title)
                .put("body", body)
                .put("posted_at_ms", sbn.postTime)
                .put("notification_key", sbn.key ?: "")
                .put("is_group_summary", (n.flags and Notification.FLAG_GROUP_SUMMARY) != 0)
                .put("received_at_ms", System.currentTimeMillis())
            NotificationQueue.add(applicationContext, item)
            Diagnostics.posted(applicationContext, pkg, "saved")

            // 계좌이체로 보이면 "소비인가요?" 팝업을 띄운다(실패해도 수집은 그대로 진행).
            if (!item.optBoolean("is_group_summary")) {
                try {
                    TransferPrompt.maybePrompt(applicationContext, item.optString("id"), pkg, title, body)
                } catch (e: Exception) {
                    android.util.Log.w("BudgetNotification", "이체 팝업 실패: $e")
                }
            }

            // 앱이 켜져 있으면 Python에 "새 알림" 신호를 보낸다.
            Handler(Looper.getMainLooper()).post { NotificationListenerPlugin.notifyNewItem() }
        } catch (e: Exception) {
            android.util.Log.w("BudgetNotification", "알림 저장 실패: $e")
            try { Diagnostics.posted(applicationContext, sbn.packageName ?: "", "error") } catch (_: Exception) {}
        }
    }
}
