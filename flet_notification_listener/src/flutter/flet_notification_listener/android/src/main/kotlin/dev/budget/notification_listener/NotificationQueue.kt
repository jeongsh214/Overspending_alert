package dev.budget.notification_listener

import android.content.Context
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.util.UUID

/**
 * 앱 내부 저장소(filesDir)에 두는 알림 큐.
 * 앱이 꺼져 있을 때 온 알림도 여기 쌓였다가, 앱이 켜지면 Python이 읽어 간다.
 * 허용된 금융·결제 앱의 알림만 저장한다(필터는 Python이 setPackageFilter로 넘긴다).
 */
object NotificationQueue {
    private const val QUEUE_FILE = "budget_notification_queue.json"
    private const val PREFS = "budget_notification_listener"
    private const val KEY_EXACT = "filter_exact"
    private const val KEY_PREFIXES = "filter_prefixes"
    private const val MAX_ITEMS = 500
    private const val MAX_AGE_MS = 7L * 24 * 60 * 60 * 1000

    private val lock = Any()

    fun setFilter(context: Context, exact: List<String>, prefixes: List<String>) {
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
            .putStringSet(KEY_EXACT, exact.toSet())
            .putStringSet(KEY_PREFIXES, prefixes.toSet())
            .apply()
    }

    fun filterSizes(context: Context): Pair<Int, Int> {
        val prefs = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        return Pair(prefs.getStringSet(KEY_EXACT, emptySet())?.size ?: 0,
            prefs.getStringSet(KEY_PREFIXES, emptySet())?.size ?: 0)
    }

    fun isAllowed(context: Context, packageName: String): Boolean {
        val prefs = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        val exact = prefs.getStringSet(KEY_EXACT, emptySet()) ?: emptySet()
        if (packageName in exact) return true
        val low = packageName.lowercase()
        val prefixes = prefs.getStringSet(KEY_PREFIXES, emptySet()) ?: emptySet()
        return prefixes.any { low.startsWith(it.lowercase()) }
    }

    fun add(context: Context, item: JSONObject) {
        synchronized(lock) {
            val items = read(context)
            item.put("id", UUID.randomUUID().toString())
            items.add(item)
            write(context, prune(items))
        }
    }

    fun pending(context: Context): List<Map<String, Any?>> {
        synchronized(lock) {
            val items = prune(read(context))
            return items.map { obj ->
                mapOf(
                    "id" to obj.optString("id"),
                    "package_name" to obj.optString("package_name"),
                    "title" to obj.optString("title"),
                    "body" to obj.optString("body"),
                    "posted_at_ms" to obj.optLong("posted_at_ms"),
                    "notification_key" to obj.optString("notification_key"),
                    "is_group_summary" to obj.optBoolean("is_group_summary"),
                )
            }
        }
    }

    fun ack(context: Context, ids: List<String>): Int {
        synchronized(lock) {
            val remove = ids.toSet()
            val items = read(context)
            val kept = items.filter { it.optString("id") !in remove }
            write(context, kept)
            return items.size - kept.size
        }
    }

    /** 7일 넘은 항목과 500건 초과분(오래된 것부터)을 버린다. */
    private fun prune(items: List<JSONObject>): List<JSONObject> {
        val cutoff = System.currentTimeMillis() - MAX_AGE_MS
        return items.filter { it.optLong("received_at_ms", 0) >= cutoff }.takeLast(MAX_ITEMS)
    }

    private fun file(context: Context) = File(context.filesDir, QUEUE_FILE)

    private fun read(context: Context): MutableList<JSONObject> {
        val f = file(context)
        if (!f.exists()) return mutableListOf()
        return try {
            val arr = JSONArray(f.readText(Charsets.UTF_8))
            MutableList(arr.length()) { arr.getJSONObject(it) }
        } catch (e: Exception) {
            mutableListOf() // 깨진 파일은 버리고 새로 시작
        }
    }

    private fun write(context: Context, items: List<JSONObject>) {
        val arr = JSONArray()
        items.forEach { arr.put(it) }
        val f = file(context)
        val tmp = File(f.parentFile, "$QUEUE_FILE.tmp")
        tmp.writeText(arr.toString(), Charsets.UTF_8)
        if (!tmp.renameTo(f)) {
            f.delete()
            tmp.renameTo(f)
        }
    }
}
