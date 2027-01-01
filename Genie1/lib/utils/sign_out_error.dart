import 'dart:convert';

import 'connection_notice.dart';

/// ERP answered, but did not complete the sign-out.
class SignOutRejected extends StateError {
  SignOutRejected(super.message);

  factory SignOutRejected.fromResponse(int statusCode, String body) {
    final reason = _serverReason(body);
    return SignOutRejected(
      reason ??
          'Could not sign out because of a problem on the ERP server '
              '(code $statusCode). Please try again later or contact your '
              'administrator.',
    );
  }

  /// Only messages written for people; never tracebacks or missing-method text.
  static String? _serverReason(String body) {
    try {
      final decoded = jsonDecode(body);
      if (decoded is! Map) return null;
      final message = decoded['message'];
      dynamic reason = message is Map ? message['message'] : null;
      final serverMessages = decoded['_server_messages'];
      if (reason == null && serverMessages is String) {
        final first = (jsonDecode(serverMessages) as List).first;
        final entry = first is String ? jsonDecode(first) : first;
        if (entry is Map) reason = entry['message'];
      }
      if (reason is! String) return null;
      final text = reason.trim();
      if (text.isEmpty ||
          text.contains('<') ||
          text.toLowerCase().contains('failed to get method')) {
        return null;
      }
      return text;
    } catch (_) {
      return null;
    }
  }
}

/// The message to show when sign-out fails, based on what actually failed.
String signOutErrorMessage(Object error) {
  if (error is SignOutRejected) return error.message;
  final connection = ConnectionNotice.fromError(error);
  if (connection != null) {
    // Warning recognizes these words and shows its connection popup.
    return connection.timedOut ? 'Connection timed out' : 'No internet connection';
  }
  return 'Could not sign out. Please try again. If it continues, contact your '
      'administrator.';
}
