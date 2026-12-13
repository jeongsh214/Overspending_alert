package dev.budget.notification_listener

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.util.UUID
import java.util.regex.Pattern

/**
 * 계좌이체·송금 알림이 오면 휴대폰 위에 "소비인가요?" 팝업 알림(버튼 2개)을 띄운다.
 * 앱이 꺼져 있어도 알림 수신 서비스에서 바로 띄우고, 누른 결과는 파일에 저장했다가
 * 앱이 켜지면 Python(조사 모듈)이 읽어 이체를 '지출' 또는 '지출 아님'으로 확정한다.
 *
 * 어떤 알림이 이체인지 판단하는 규칙(정규식·대상 앱)은 Python이 setTransferRules로 넘긴다.
 * (규칙을 한 곳에서 관리하려고 Kotlin에는 규칙을 직접 쓰지 않는다.)
 */
object TransferPrompt {
    const val CHANNEL_ID = "budget_transfer_prompt"
    const val ACTION_DECIDE = "dev.budget.notification_listener.TRANSFER_DECIDE"
    const val EXTRA_ITEM_ID = "item_id"
    const val EXTRA_DECISION = "decision"
    const val DECISION_SPENT = "spent"
    const val DECISION_NOT_SPENT = "not_spent"

    private const val PREFS = "budget_notification_listener"
    private const val KEY_RULES = "transfer_rules"
    private const val DECISION_FILE = "budget_transfer_decisions.json"
    private const val MAX_DECISIONS = 300

    private val lock = Any()
    private val REGEX_KEYS = listOf("outgoing", "incoming", "exclude", "sms_require", "sms_block", "sms_sender", "sms_web")

    fun setRules(context: Context, rules: Map<String, Any?>) {
        val json = JSONObject()
        json.put("packages", JSONArray((rules["packages"] as? List<*>)?.map { it.toString() } ?: emptyList<String>()))
        json.put("sms_packages", JSONArray((rules["sms_packages"] as? List<*>)?.map { it.toString() } ?: emptyList<String>()))
        for (k in REGEX_KEYS) json.put(k, rules[k]?.toString() ?: "")
        // 잘못된 정규식이면 저장하지 않는다(서비스가 매번 실패하지 않도록).
        for (k in REGEX_KEYS) {
            val p = json.optString(k)
            if (p.isNotEmpty()) Pattern.compile(p)
        }
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
            .putString(KEY_RULES, json.toString()).apply()
    }

    /** 이체로 보이는 알림이면 팝업을 띄우고 true. */
    fun maybePrompt(context: Context, itemId: String, pkg: String, title: String, body: String): Boolean {
        val raw = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getString(KEY_RULES, null) ?: return false
        val rules = JSONObject(raw)
        val pkgs = rules.optJSONArray("packages") ?: return false
        val smsPkgs = rules.optJSONArray("sms_packages") ?: JSONArray()
        val isBankApp = (0 until pkgs.length()).any { pkgs.optString(it) == pkg }
        val isSmsApp = (0 until smsPkgs.length()).any { smsPkgs.optString(it) == pkg }
        if (!isBankApp && !isSmsApp) return false
        val text = "$title\n$body"
        fun has(key: String): Boolean {
            val p = rules.optString(key)
            return p.isNotEmpty() && Pattern.compile(p, Pattern.CASE_INSENSITIVE).matcher(text).find()
        }
        if (isSmsApp) {
            // 문자: 은행 이름이 있어야 하고, 링크가 있거나 개인 번호(010)가 보낸 문자는 사칭일 수 있어 제외
            val digits = title.filter { it.isDigit() }
            if (digits.startsWith("010") && digits.length >= 10) return false
            if (!has("sms_require") || has("sms_block")) return false
            // 발신자가 대표번호·은행 이름이거나 [Web발신] 문자여야 한다('김철수' 같은 대화 제외)
            val senderP = rules.optString("sms_sender")
            val senderOk = senderP.isNotEmpty() && Pattern.compile(senderP, Pattern.CASE_INSENSITIVE).matcher(title).find()
            if (!senderOk && !has("sms_web")) return false
        }
        if (!has("outgoing") || has("incoming") || has("exclude")) return false
        if (!canPost(context)) return false
        post(context, itemId, title, body)
        return true
    }

    fun canPost(context: Context): Boolean {
        if (Build.VERSION.SDK_INT >= 33 &&
            context.checkSelfPermission("android.permission.POST_NOTIFICATIONS") != PackageManager.PERMISSION_GRANTED
        ) return false
        val nm = context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        return nm.areNotificationsEnabled()
    }

    fun notificationId(itemId: String) = 0x5A000000 or (itemId.hashCode() and 0x00FFFFFF)

    fun cancel(context: Context, itemIds: List<String>) {
        val nm = context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        itemIds.forEach { nm.cancel(notificationId(it)) }
    }

    private fun ensureChannel(context: Context) {
        if (Build.VERSION.SDK_INT < 26) return
        val nm = context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        if (nm.getNotificationChannel(CHANNEL_ID) != null) return
        // IMPORTANCE_HIGH: 카톡 메시지처럼 화면 위에 잠깐 뜨는 팝업(헤드업) 알림
        val ch = NotificationChannel(CHANNEL_ID, "계좌이체 소비 확인", NotificationManager.IMPORTANCE_HIGH)
        ch.description = "계좌이체가 감지되면 소비인지 물어봐요."
        nm.createNotificationChannel(ch)
    }

    private fun decideIntent(context: Context, itemId: String, decision: String, req: Int): PendingIntent {
        val i = Intent(context, TransferDecisionReceiver::class.java)
            .setAction(ACTION_DECIDE)
            .putExtra(EXTRA_ITEM_ID, itemId)
            .putExtra(EXTRA_DECISION, decision)
        return PendingIntent.getBroadcast(
            context, req, i, PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
    }

    private fun post(context: Context, itemId: String, title: String, body: String) {
        ensureChannel(context)
        val nid = notificationId(itemId)
        val summary = listOf(title, body).filter { it.isNotBlank() }.joinToString(" · ")
            .replace(Regex("\\s+"), " ").take(120)
        val builder = if (Build.VERSION.SDK_INT >= 26) Notification.Builder(context, CHANNEL_ID)
        else @Suppress("DEPRECATION") Notification.Builder(context).setPriority(Notification.PRIORITY_HIGH)
            .setDefaults(Notification.DEFAULT_ALL)
        builder
            .setSmallIcon(android.R.drawable.ic_dialog_info)
            .setContentTitle("계좌이체가 감지됐어요. 소비인가요?")
            .setContentText(summary)
            .setStyle(Notification.BigTextStyle().bigText("$summary\n\n물건·서비스를 산 돈이면 '소비예요', 저축·카드값·빌려준 돈이면 '소비 아니에요'를 눌러 주세요."))
            .setCategory(Notification.CATEGORY_REMINDER)
            .setAutoCancel(true)
            .addAction(Notification.Action.Builder(null as android.graphics.drawable.Icon?, "소비예요", decideIntent(context, itemId, DECISION_SPENT, nid)).build())
            .addAction(Notification.Action.Builder(null as android.graphics.drawable.Icon?, "소비 아니에요", decideIntent(context, itemId, DECISION_NOT_SPENT, nid + 1)).build())
        context.packageManager.getLaunchIntentForPackage(context.packageName)?.let { launch ->
            builder.setContentIntent(
                PendingIntent.getActivity(context, nid + 2, launch, PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
            )
        }
        val nm = context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        nm.notify(nid, builder.build())
    }

    // ── 버튼 선택 저장(앱이 꺼져 있어도 남는다) ──
    fun addDecision(context: Context, itemId: String, decision: String) {
        synchronized(lock) {
            val items = readDecisions(context).filter { it.optString("item_id") != itemId }.toMutableList()
            items.add(
                JSONObject().put("id", UUID.randomUUID().toString()).put("item_id", itemId)
                    .put("decision", decision).put("decided_at_ms", System.currentTimeMillis())
            )
            writeDecisions(context, items.takeLast(MAX_DECISIONS))
        }
    }

    fun decisions(context: Context): List<Map<String, Any?>> {
        synchronized(lock) {
            return readDecisions(context).map {
                mapOf(
                    "id" to it.optString("id"),
                    "item_id" to it.optString("item_id"),
                    "decision" to it.optString("decision"),
                    "decided_at_ms" to it.optLong("decided_at_ms"),
                )
            }
        }
    }

    fun ackDecisions(context: Context, ids: List<String>): Int {
        synchronized(lock) {
            val remove = ids.toSet()
            val items = readDecisions(context)
            val kept = items.filter { it.optString("id") !in remove }
            writeDecisions(context, kept)
            return items.size - kept.size
        }
    }

    private fun readDecisions(context: Context): List<JSONObject> {
        val f = File(context.filesDir, DECISION_FILE)
        if (!f.exists()) return emptyList()
        return try {
            val arr = JSONArray(f.readText(Charsets.UTF_8))
            List(arr.length()) { arr.getJSONObject(it) }
        } catch (e: Exception) {
            emptyList()
        }
    }

    private fun writeDecisions(context: Context, items: List<JSONObject>) {
        val arr = JSONArray()
        items.forEach { arr.put(it) }
        val f = File(context.filesDir, DECISION_FILE)
        val tmp = File(f.parentFile, "$DECISION_FILE.tmp")
        tmp.writeText(arr.toString(), Charsets.UTF_8)
        if (!tmp.renameTo(f)) {
            f.delete()
            tmp.renameTo(f)
        }
    }
}
