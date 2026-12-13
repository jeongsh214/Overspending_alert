import 'dart:async';

import 'package:flet/flet.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';

/// Python의 NotificationListener 서비스와 Kotlin 플러그인을 잇는다.
class NotificationListenerFletService extends FletService {
  NotificationListenerFletService({required super.control});

  static const MethodChannel _methods =
      MethodChannel("budget/notification_listener");
  static const EventChannel _events =
      EventChannel("budget/notification_listener/events");

  StreamSubscription<dynamic>? _subscription;

  bool get _isAndroid =>
      !kIsWeb && defaultTargetPlatform == TargetPlatform.android;

  @override
  void init() {
    super.init();
    control.addInvokeMethodListener(_invokeMethod);
    _registerEvents();
  }

  @override
  void update() {
    _registerEvents();
  }

  void _registerEvents() {
    _subscription?.cancel();
    _subscription = null;
    if (!_isAndroid || !control.hasEventHandler("notification")) {
      return;
    }
    _subscription = _events.receiveBroadcastStream().listen(
      (dynamic _) => control.triggerEvent("notification"),
      onError: (Object error) =>
          debugPrint("NotificationListener event error: $error"),
    );
  }

  Future<dynamic> _invokeMethod(String name, dynamic args) async {
    if (!_isAndroid) {
      return null;
    }
    switch (name) {
      case "is_permission_granted":
        return await _methods.invokeMethod<bool>("isPermissionGranted");
      case "open_permission_settings":
        return await _methods.invokeMethod<bool>("openPermissionSettings");
      case "set_package_filter":
        return await _methods.invokeMethod<bool>("setPackageFilter", {
          "exact": List<String>.from(args["exact"] ?? const []),
          "prefixes": List<String>.from(args["prefixes"] ?? const []),
        });
      case "post_warning":
        return await _methods.invokeMethod<bool>("postWarning", {
          "key": (args["key"] ?? "").toString(),
          "title": (args["title"] ?? "").toString(),
          "text": (args["text"] ?? "").toString(),
        });
      case "get_diagnostics":
        final Map<dynamic, dynamic>? diag =
            await _methods.invokeMethod<Map<dynamic, dynamic>>("getDiagnostics");
        if (diag == null) return null;
        final out = Map<String, dynamic>.from(diag);
        out["recent"] = ((diag["recent"] as List<dynamic>?) ?? const [])
            .map((e) => Map<String, dynamic>.from(e as Map))
            .toList();
        return out;
      case "get_pending":
        final List<dynamic>? items =
            await _methods.invokeMethod<List<dynamic>>("getPending");
        return (items ?? const [])
            .map((e) => Map<String, dynamic>.from(e as Map))
            .toList();
      case "ack":
        return await _methods.invokeMethod<int>("ack", {
          "ids": List<String>.from(args["ids"] ?? const []),
        });
      case "set_transfer_rules":
        return await _methods.invokeMethod<bool>("setTransferRules", {
          "packages": List<String>.from(args["packages"] ?? const []),
          "outgoing": (args["outgoing"] ?? "").toString(),
          "incoming": (args["incoming"] ?? "").toString(),
          "exclude": (args["exclude"] ?? "").toString(),
          // 문자 앱으로 온 은행 출금 문자 규칙
          "sms_packages": List<String>.from(args["sms_packages"] ?? const []),
          "sms_require": (args["sms_require"] ?? "").toString(),
          "sms_block": (args["sms_block"] ?? "").toString(),
          "sms_sender": (args["sms_sender"] ?? "").toString(),
          "sms_web": (args["sms_web"] ?? "").toString(),
        });
      case "get_transfer_decisions":
        final List<dynamic>? items =
            await _methods.invokeMethod<List<dynamic>>("getTransferDecisions");
        return (items ?? const [])
            .map((e) => Map<String, dynamic>.from(e as Map))
            .toList();
      case "ack_transfer_decisions":
        return await _methods.invokeMethod<int>("ackTransferDecisions", {
          "ids": List<String>.from(args["ids"] ?? const []),
        });
      case "cancel_transfer_prompts":
        return await _methods.invokeMethod<bool>("cancelTransferPrompts", {
          "ids": List<String>.from(args["ids"] ?? const []),
        });
      case "can_post_notifications":
        return await _methods.invokeMethod<bool>("canPostNotifications");
      case "request_post_notifications":
        return await _methods.invokeMethod<bool>("requestPostNotifications", {
          "settings": args?["settings"] == true,
        });
      default:
        throw Exception("Unknown NotificationListener method: $name");
    }
  }

  @override
  void dispose() {
    control.removeInvokeMethodListener(_invokeMethod);
    _subscription?.cancel();
    super.dispose();
  }
}
