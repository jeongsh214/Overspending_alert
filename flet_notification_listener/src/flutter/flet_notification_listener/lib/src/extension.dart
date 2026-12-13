import 'package:flet/flet.dart';

import 'notification_listener_service.dart';

class Extension extends FletExtension {
  @override
  FletService? createService(Control control) {
    switch (control.type) {
      case "NotificationListener":
        return NotificationListenerFletService(control: control);
      default:
        return null;
    }
  }
}
