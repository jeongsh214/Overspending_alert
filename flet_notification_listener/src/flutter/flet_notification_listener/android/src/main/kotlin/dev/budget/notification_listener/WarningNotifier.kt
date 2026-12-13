package dev.budget.notification_listener

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.os.Build

/** 앱이 보내는 경고 알림(예산 사용률, 반복 결제)을 휴대폰 알림으로 띄운다. */
object WarningNotifier {
    const val CHANNEL_ID = "budget_warning"

    private fun ensureChannel(context: Context) {
        if (Build.VERSION.SDK_INT < 26) return
        val nm = context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        if (nm.getNotificationChannel(CHANNEL_ID) != null) return
        val ch = NotificationChannel(CHANNEL_ID, "소비 경고", NotificationManager.IMPORTANCE_HIGH)
        ch.description = "목표 예산 사용률과 반복 결제를 알려줘요."
        nm.createNotificationChannel(ch)
    }

    /** 알림을 띄우면 true. 알림 권한이 없으면 false. */
    fun post(context: Context, key: String, title: String, text: String): Boolean {
        if (!TransferPrompt.canPost(context)) return false
        ensureChannel(context)
        val nid = 0x5B000000 or (key.hashCode() and 0x00FFFFFF)
        val builder = if (Build.VERSION.SDK_INT >= 26) Notification.Builder(context, CHANNEL_ID)
        else @Suppress("DEPRECATION") Notification.Builder(context).setPriority(Notification.PRIORITY_HIGH)
            .setDefaults(Notification.DEFAULT_ALL)
        builder
            .setSmallIcon(android.R.drawable.ic_dialog_alert)
            .setContentTitle(title)
            .setContentText(text)
            .setStyle(Notification.BigTextStyle().bigText(text))
            .setCategory(Notification.CATEGORY_REMINDER)
            .setAutoCancel(true)
        context.packageManager.getLaunchIntentForPackage(context.packageName)?.let { launch ->
            builder.setContentIntent(
                PendingIntent.getActivity(context, nid, launch, PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
            )
        }
        val nm = context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        nm.notify(nid, builder.build())
        return true
    }
}
