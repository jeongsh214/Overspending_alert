package dev.budget.notification_listener

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.os.Handler
import android.os.Looper
import android.widget.Toast

/** 팝업 알림의 '소비예요' / '소비 아니에요' 버튼을 받는다. 앱이 꺼져 있어도 동작한다. */
class TransferDecisionReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != TransferPrompt.ACTION_DECIDE) return
        val itemId = intent.getStringExtra(TransferPrompt.EXTRA_ITEM_ID) ?: return
        val decision = intent.getStringExtra(TransferPrompt.EXTRA_DECISION) ?: return
        if (decision != TransferPrompt.DECISION_SPENT && decision != TransferPrompt.DECISION_NOT_SPENT) return
        try {
            TransferPrompt.addDecision(context, itemId, decision)
            TransferPrompt.cancel(context, listOf(itemId))
            val msg = if (decision == TransferPrompt.DECISION_SPENT) "소비로 기록할게요." else "소비가 아닌 이체로 표시할게요."
            Toast.makeText(context, msg, Toast.LENGTH_SHORT).show()
            // 앱이 켜져 있으면 바로 반영하도록 Python에 신호를 보낸다.
            Handler(Looper.getMainLooper()).post { NotificationListenerPlugin.notifyNewItem() }
        } catch (e: Exception) {
            android.util.Log.w("BudgetNotification", "이체 선택 저장 실패: $e")
        }
    }
}
