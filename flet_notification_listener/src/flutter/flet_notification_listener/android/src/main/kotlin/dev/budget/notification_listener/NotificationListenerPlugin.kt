package dev.budget.notification_listener

import android.app.Activity
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.provider.Settings
import io.flutter.embedding.engine.plugins.FlutterPlugin
import io.flutter.embedding.engine.plugins.activity.ActivityAware
import io.flutter.embedding.engine.plugins.activity.ActivityPluginBinding
import io.flutter.plugin.common.EventChannel
import io.flutter.plugin.common.MethodCall
import io.flutter.plugin.common.MethodChannel

/** Dart(notification_listener_service.dart)와 Kotlin 사이의 채널. */
class NotificationListenerPlugin : FlutterPlugin, MethodChannel.MethodCallHandler,
    EventChannel.StreamHandler, ActivityAware {

    companion object {
        private var eventSink: EventChannel.EventSink? = null

        /** 메인 스레드에서 호출한다. 앱이 꺼져 있으면 아무 일도 하지 않는다. */
        fun notifyNewItem() {
            eventSink?.success(null)
        }
    }

    private lateinit var context: Context
    private var activity: Activity? = null

    override fun onAttachedToActivity(binding: ActivityPluginBinding) {
        activity = binding.activity
    }

    override fun onDetachedFromActivityForConfigChanges() {
        activity = null
    }

    override fun onReattachedToActivityForConfigChanges(binding: ActivityPluginBinding) {
        activity = binding.activity
    }

    override fun onDetachedFromActivity() {
        activity = null
    }
    private lateinit var methods: MethodChannel
    private lateinit var events: EventChannel

    override fun onAttachedToEngine(binding: FlutterPlugin.FlutterPluginBinding) {
        context = binding.applicationContext
        methods = MethodChannel(binding.binaryMessenger, "budget/notification_listener")
        methods.setMethodCallHandler(this)
        events = EventChannel(binding.binaryMessenger, "budget/notification_listener/events")
        events.setStreamHandler(this)
    }

    override fun onDetachedFromEngine(binding: FlutterPlugin.FlutterPluginBinding) {
        methods.setMethodCallHandler(null)
        events.setStreamHandler(null)
        eventSink = null
    }

    override fun onListen(arguments: Any?, sink: EventChannel.EventSink?) {
        eventSink = sink
    }

    override fun onCancel(arguments: Any?) {
        eventSink = null
    }

    override fun onMethodCall(call: MethodCall, result: MethodChannel.Result) {
        try {
            when (call.method) {
                "isPermissionGranted" -> result.success(isPermissionGranted())
                "openPermissionSettings" -> {
                    val intent = Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS)
                        .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                    context.startActivity(intent)
                    result.success(true)
                }
                "setPackageFilter" -> {
                    val exact = call.argument<List<String>>("exact") ?: emptyList()
                    val prefixes = call.argument<List<String>>("prefixes") ?: emptyList()
                    NotificationQueue.setFilter(context, exact, prefixes)
                    result.success(true)
                }
                "getPending" -> result.success(NotificationQueue.pending(context))
                "getDiagnostics" -> result.success(Diagnostics.snapshot(context))
                "postWarning" -> result.success(WarningNotifier.post(
                    context,
                    call.argument<String>("key") ?: "",
                    call.argument<String>("title") ?: "",
                    call.argument<String>("text") ?: "",
                ))
                "ack" -> {
                    val ids = call.argument<List<String>>("ids") ?: emptyList()
                    result.success(NotificationQueue.ack(context, ids))
                }
                "setTransferRules" -> {
                    TransferPrompt.setRules(context, call.arguments as? Map<String, Any?> ?: emptyMap())
                    result.success(true)
                }
                "getTransferDecisions" -> result.success(TransferPrompt.decisions(context))
                "ackTransferDecisions" -> {
                    val ids = call.argument<List<String>>("ids") ?: emptyList()
                    result.success(TransferPrompt.ackDecisions(context, ids))
                }
                "cancelTransferPrompts" -> {
                    val ids = call.argument<List<String>>("ids") ?: emptyList()
                    TransferPrompt.cancel(context, ids)
                    result.success(true)
                }
                "canPostNotifications" -> result.success(TransferPrompt.canPost(context))
                "requestPostNotifications" -> {
                    // Android 13 이상: 시스템 허용 창. 그 아래 버전이나 이미 거절한 경우: 앱 알림 설정 화면.
                    val act = activity
                    if (Build.VERSION.SDK_INT >= 33 && act != null &&
                        act.checkSelfPermission("android.permission.POST_NOTIFICATIONS") != android.content.pm.PackageManager.PERMISSION_GRANTED &&
                        call.argument<Boolean>("settings") != true
                    ) {
                        act.requestPermissions(arrayOf("android.permission.POST_NOTIFICATIONS"), 4711)
                    } else {
                        val intent = if (Build.VERSION.SDK_INT >= 26) {
                            Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS)
                                .putExtra(Settings.EXTRA_APP_PACKAGE, context.packageName)
                        } else {
                            Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:${context.packageName}"))
                        }
                        context.startActivity(intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
                    }
                    result.success(true)
                }
                else -> result.notImplemented()
            }
        } catch (e: Exception) {
            result.error("NOTIFICATION_LISTENER_ERROR", e.toString(), null)
        }
    }

    private fun isPermissionGranted(): Boolean {
        val enabled = Settings.Secure.getString(
            context.contentResolver, "enabled_notification_listeners"
        ) ?: return false
        val mine = ComponentName(context, BudgetNotificationListenerService::class.java)
        return enabled.split(":").any {
            ComponentName.unflattenFromString(it) == mine
        }
    }
}
