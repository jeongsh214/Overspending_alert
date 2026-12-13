package dev.budget.notification_listener

import android.content.Context
import org.json.JSONArray
import org.json.JSONObject

/**
 * 알림 수집이 어디서 멈추는지 앱 화면에서 확인하기 위한 기록.
 * 알림 내용은 남기지 않고, 앱 이름(패키지)·시각·저장 여부만 최근 30건 남긴다.
 */
object Diagnostics {
    private const val PREFS = "budget_notification_diag"
    private const val KEY_CONNECTED = "listener_connected_at"
    private const val KEY_DISCONNECTED = "listener_disconnected_at"
    private const val KEY_RECENT = "recent_posted"
    private const val MAX_RECENT = 30
    private val lock = Any()

    private fun prefs(context: Context) = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)

    fun connected(context: Context) {
        prefs(context).edit().putLong(KEY_CONNECTED, System.currentTimeMillis()).apply()
    }

    fun disconnected(context: Context) {
        prefs(context).edit().putLong(KEY_DISCONNECTED, System.currentTimeMillis()).apply()
    }

    /** result: saved(큐에 저장) / filtered(수집 대상 앱 아님) / empty(제목·본문 없음) / error */
    fun posted(context: Context, packageName: String, result: String) {
        synchronized(lock) {
            val p = prefs(context)
            val arr = try { JSONArray(p.getString(KEY_RECENT, "[]")) } catch (e: Exception) { JSONArray() }
            arr.put(JSONObject().put("package_name", packageName).put("result", result)
                .put("at_ms", System.currentTimeMillis()))
            val start = maxOf(0, arr.length() - MAX_RECENT)
            val kept = JSONArray()
            for (i in start until arr.length()) kept.put(arr.get(i))
            p.edit().putString(KEY_RECENT, kept.toString()).apply()
        }
    }

    fun snapshot(context: Context): Map<String, Any?> {
        val p = prefs(context)
        val arr = try { JSONArray(p.getString(KEY_RECENT, "[]")) } catch (e: Exception) { JSONArray() }
        val recent = (0 until arr.length()).map { i ->
            val o = arr.getJSONObject(i)
            mapOf("package_name" to o.optString("package_name"), "result" to o.optString("result"),
                "at_ms" to o.optLong("at_ms"))
        }
        val filter = NotificationQueue.filterSizes(context)
        return mapOf(
            "listener_connected_at" to p.getLong(KEY_CONNECTED, 0L),
            "listener_disconnected_at" to p.getLong(KEY_DISCONNECTED, 0L),
            "filter_exact" to filter.first,
            "filter_prefixes" to filter.second,
            "queue_size" to NotificationQueue.pending(context).size,
            "recent" to recent,
        )
    }
}
