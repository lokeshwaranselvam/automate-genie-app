import 'dart:convert';

import 'package:firebase_messaging/firebase_messaging.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_dotenv/flutter_dotenv.dart';
import 'package:flutter_local_notifications/flutter_local_notifications.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:homegenie/Screen/notifications_page.dart';
import 'package:homegenie/Screen/session_webview.dart';
import 'package:homegenie/utils/api/fcm_notification_service.dart';
import 'package:homegenie/utils/api/link_notification.dart';
import 'package:homegenie/utils/api/notification_inbox.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  const channel = MethodChannel('dexterous.com/flutter/local_notifications');
  const link = 'https://erp.example.test/app/material-request/BIO-MR-1526';
  const data = <String, dynamic>{
    'type': 'LINK_NOTIFICATION',
    'for_user': 'staff@example.test',
    'title': 'Material Request Assigned',
    'message': 'A new Material Request has been assigned to you.',
    'link': link,
    'link_label': 'View Material Request',
  };
  RemoteMessage message([Map<String, dynamic> changes = const {}]) =>
      RemoteMessage(messageId: 'link-1', data: {...data, ...changes});
  final shows = <Map>[];

  setUp(() {
    dotenv.testLoad(fileInput: 'SITE_URL=https://erp.example.test');
    SharedPreferences.setMockInitialValues({
      'session_sid': 'sid',
      'session_username': 'staff@example.test',
    });
    shows.clear();
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(channel, (call) async {
          if (call.method == 'initialize') return true;
          if (call.method == 'show') shows.add(call.arguments as Map);
          return null;
        });
  });
  tearDown(() async {
    await NotificationInbox.cached();
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(channel, null);
  });

  test('shows a phone alert and keeps the link after a reload', () async {
    debugDefaultTargetPlatformOverride = TargetPlatform.android;
    AndroidFlutterLocalNotificationsPlugin.registerWith();
    try {
      expect(await showLinkNotification(message()), isTrue);
    } finally {
      debugDefaultTargetPlatformOverride = null;
    }
    expect(shows.single['title'], data['title']);
    expect(shows.single['body'], data['message']);
    expect(jsonDecode(shows.single['payload'])['link'], link);
    final item = (await NotificationInbox.cached()).single;
    expect(item.body, data['message']);
    expect((item.link, item.linkLabel), (link, 'View Material Request'));
  });

  test(
    'ignores another user, a missing recipient and a signed-out app',
    () async {
      expect(
        await showLinkNotification(message({'for_user': 'other@example.test'})),
        isFalse,
      );
      expect(await showLinkNotification(message({'for_user': ''})), isFalse);
      await (await SharedPreferences.getInstance()).remove('session_sid');
      expect(await showLinkNotification(message()), isFalse);
      expect(shows, isEmpty);
    },
  );

  test('unsafe links lose the button but keep the message', () async {
    for (final bad in [
      '',
      'http://erp.example.test/app',
      'javascript:alert(1)',
      'https://user:pw@erp.example.test/',
      'https://erp.example.test:8443/',
      '/app/material-request/1',
    ]) {
      expect(LinkNotification.fromData({...data, 'link': bad})!.link, '');
    }
    expect(
      LinkNotification.fromData({...data, 'link_label': ''})!.label,
      'Open',
    );
    await NotificationInbox.capture(message({'link': 'http://x.test'}));
    expect((await NotificationInbox.cached()).single.link, '');
  });

  test('other notification types never gain a link button', () async {
    await NotificationInbox.capture(message({'type': 'DOCUMENT_NOTIFICATION'}));
    final item = (await NotificationInbox.cached()).single;
    expect(item.link, '');
    expect(item.toJson().containsKey('link'), isFalse);
  });

  testWidgets('button uses the sent label and opens exactly the sent link', (
    tester,
  ) async {
    Future<void> settle() async {
      await tester.pump();
      await tester.runAsync(
        () => Future<void>.delayed(const Duration(milliseconds: 20)),
      );
      await tester.pumpAndSettle();
    }

    await tester.runAsync(() => NotificationInbox.capture(message()));
    await http.runWithClient(
      () async {
        await tester.pumpWidget(const MaterialApp(home: NotificationsPage()));
        await settle();
        await tester.tap(find.text('Material Request Assigned'));
        await settle();
        expect(find.text('Open in ERP'), findsNothing);
        await tester.tap(find.text('View Material Request'));
        await settle();
        expect(
          tester.widget<SessionWebView>(find.byType(SessionWebView)).url,
          link,
        );
        await tester.pumpWidget(const SizedBox.shrink());
      },
      () => MockClient(
        (_) async =>
            http.Response(jsonEncode({'message': 'staff@example.test'}), 200),
      ),
    );
  });
}
