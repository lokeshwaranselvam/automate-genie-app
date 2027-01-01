import 'notification_inbox.dart';
import 'notification_inbox_taps.dart';
import 'sales_summary_notification.dart';
import 'document_notification.dart';
import 'package:flutter_dotenv/flutter_dotenv.dart';
import 'lead_call_notification.dart';
import 'link_notification.dart';
import 'event_assignment_notification.dart';
import 'package:event_assignment_alarm/event_assignment_alarm.dart';
import 'dart:async';
import 'dart:convert';

import 'package:firebase_core/firebase_core.dart';
import 'package:firebase_messaging/firebase_messaging.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter_local_notifications/flutter_local_notifications.dart';
import 'package:shared_preferences/shared_preferences.dart';

import '../../firebase_options.dart';
import '../widget/pending_work_alarm_player.dart';

const String _leadCallChannelId = 'crm_lead_calls';

const String _pendingWorkChannelId = 'work_assignment';
const String _pendingWorkSilentChannelId = 'pending_work_alarm_playback';
const String _pendingWorkChannelMigrationKey =
    'pending_work_alarm_channel_refreshed_v1';
const String _eventAssignmentVisualChannelId = 'event_assignment_visual_v1';
const String _eventAssignmentAlarmChannelId = 'event_assignment_alarm_v1';
const String _documentVisualChannelId = 'document_notification_visual_v1';
const String _documentAlarmChannelId = 'document_notification_alarm_v1';
const String _documentDefaultChannelId = 'document_notification_default_v1';

const AndroidNotificationChannel _pendingWorkChannel =
    AndroidNotificationChannel(
      _pendingWorkChannelId,
      'Pending Work',
      description: 'Alerts when new work is assigned to you',
      importance: Importance.high,
      playSound: true,
      sound: RawResourceAndroidNotificationSound('work_assigned'),
      enableVibration: true,
      showBadge: true,
      audioAttributesUsage: AudioAttributesUsage.alarm,
    );

const AndroidNotificationChannel _pendingWorkSilentChannel =
    AndroidNotificationChannel(
      _pendingWorkSilentChannelId,
      'Pending Work Alerts',
      description: 'Visual alerts while the pending-work alarm is playing',
      importance: Importance.high,
      playSound: false,
      enableVibration: false,
    );

final FlutterLocalNotificationsPlugin _localNotifications =
    FlutterLocalNotificationsPlugin();

bool _isPendingWork(RemoteMessage message) {
  final type =
      [
            message.data['type'],
            message.data['event'],
            message.data['event_type'],
            message.data['notification_type'],
            message.data['section'],
          ]
          .where((value) => value != null && value.toString().trim().isNotEmpty)
          .join('_')
          .toUpperCase();
  final isKnownPendingType = const {
    'PENDING_WORK_ASSIGNED',
    'PENDING_WORK_CREATED',
    'WORK_ASSIGNED',
    'TASK_ASSIGNED',
    'LEAD_ASSIGNED',
    'OPPORTUNITY_ASSIGNED',
  }.contains(type);
  if (isKnownPendingType) return true;
  if (type.contains('PENDING') &&
      (type.contains('WORK') || type.contains('TASK'))) {
    return true;
  }

  final isPendingSection =
      type.contains('STOCK') ||
      type.contains('MANUFACTUR') ||
      type.contains('PROJECT');
  final indicatesNewWork =
      type.contains('PENDING') ||
      type.contains('WORK') ||
      type.contains('ASSIGNED') ||
      type.contains('CREATED');
  return isPendingSection && indicatesNewWork;
}

@pragma('vm:entry-point')
Future<void> firebaseMessagingBackgroundHandler(RemoteMessage message) async {
  await Firebase.initializeApp(options: DefaultFirebaseOptions.currentPlatform);

  if (message.data['type'] == 'DOCUMENT_NOTIFICATION') {
    await showDocumentNotification(message);
    return;
  }
  if (message.data['type'] == 'LINK_NOTIFICATION') {
    await showLinkNotification(message);
    return;
  }
  if (EventAssignmentNotification.fromData(message.data) != null) {
    await showEventAssignmentNotification(message);
    return;
  }
  await NotificationInbox.capture(message);
  if (LeadCallNotification.fromData(message.data) != null) {
    if (message.notification == null) {
      await _initializeLocalNotifications();
      await showLeadCallNotification(message);
    }
    return;
  }
  if (!_isPendingWork(message) || message.notification != null) return;
  if (!await _isForSignedInUser(message)) return;

  await _initializeLocalNotifications();
  await showPendingWorkNotification(message);
}

Future<void> _initializeLocalNotifications() async {
  await _localNotifications.initialize(
    const InitializationSettings(
      android: AndroidInitializationSettings('ic_notification'),
    ),
    onDidReceiveNotificationResponse: (response) {
      final payload = response.payload;
      if (payload == null) return;
      unawaited(_openNotificationPayload(payload));
    },
  );

  final android =
      _localNotifications
          .resolvePlatformSpecificImplementation<
            AndroidFlutterLocalNotificationsPlugin
          >();

  // Android keeps a channel's original sound settings after it is created.
  // Refresh this channel once so installs that had a silent version receive
  // the alarm sound configuration below.
  final preferences = await SharedPreferences.getInstance();
  if (android != null &&
      preferences.getBool(_pendingWorkChannelMigrationKey) != true) {
    await android.deleteNotificationChannel(_pendingWorkChannelId);
    await preferences.setBool(_pendingWorkChannelMigrationKey, true);
  }
  await android?.createNotificationChannel(_pendingWorkChannel);
  await android?.createNotificationChannel(_pendingWorkSilentChannel);
  for (final sound in [false, true]) {
    await android?.createNotificationChannel(
      AndroidNotificationChannel(
        sound ? _documentAlarmChannelId : _documentVisualChannelId,
        sound ? 'Document Notification Alarm' : 'Document Notifications',
        importance: Importance.high,
        playSound: sound,
        sound:
            sound
                ? const RawResourceAndroidNotificationSound('work_assigned')
                : null,
        audioAttributesUsage: AudioAttributesUsage.alarm,
        enableVibration: true,
      ),
    );
  }
  await android?.createNotificationChannel(
    const AndroidNotificationChannel(
      _eventAssignmentVisualChannelId,
      'Visit Assignments',
      description: 'Visit alerts accompanied by the Event alarm player',
      importance: Importance.high,
      playSound: false,
      enableVibration: true,
    ),
  );
  await android?.createNotificationChannel(
    const AndroidNotificationChannel(
      _eventAssignmentAlarmChannelId,
      'Visit Assignment Alarm',
      description:
          'Alarm sound when Android cannot start the Event alarm player',
      importance: Importance.high,
      sound: RawResourceAndroidNotificationSound('work_assigned'),
      audioAttributesUsage: AudioAttributesUsage.alarm,
      playSound: true,
      enableVibration: true,
    ),
  );
  await android?.createNotificationChannel(
    const AndroidNotificationChannel(
      _leadCallChannelId,
      'Lead and Opportunity Calls',
      description: 'Assigned customers awaiting a call',
      importance: Importance.high,
    ),
  );
}

class FcmNotificationService {
  static bool _initialized = false;

  static Future<void> initialize() async {
    if (_initialized) return;

    FirebaseMessaging.onBackgroundMessage(firebaseMessagingBackgroundHandler);
    await _initializeLocalNotifications();

    FirebaseMessaging.onMessage.listen((message) async {
      if (message.data['type'] == 'DOCUMENT_NOTIFICATION') {
        await showDocumentNotification(message, playAlarm: true);
        return;
      }
      if (message.data['type'] == 'LINK_NOTIFICATION') {
        await showLinkNotification(message);
        return;
      }
      if (EventAssignmentNotification.fromData(message.data) != null) {
        await showEventAssignmentNotification(message, playAlarm: true);
        return;
      }
      await NotificationInbox.capture(message);
      if (LeadCallNotification.fromData(message.data) != null) {
        await showLeadCallNotification(message);
      } else if (_isPendingWork(message) && await _isForSignedInUser(message)) {
        final audioUrl = message.data['alarm_audio_url']?.toString().trim();
        await showPendingWorkNotification(message, playChannelSound: false);
        await PendingWorkAlarmPlayer.play(url: audioUrl);
      }
    });

    FirebaseMessaging.onMessageOpenedApp.listen((message) async {
      await NotificationInboxTaps.open(message);
    });
    // Reading a launch notification should not delay opening the app.
    unawaited(() async {
      try {
        final initial = await FirebaseMessaging.instance
            .getInitialMessage()
            .timeout(const Duration(seconds: 5));
        if (initial != null) {
          await NotificationInboxTaps.open(initial);
        }
        final launch =
            await _localNotifications.getNotificationAppLaunchDetails();
        final payload = launch?.notificationResponse?.payload;
        if (launch?.didNotificationLaunchApp == true && payload != null) {
          await _openNotificationPayload(payload);
        }
      } catch (error) {
        debugPrint('Could not read initial notification: ${error.runtimeType}');
      }
    }());
    _initialized = true;
    debugPrint('FCM pending-work notification listener initialized.');
  }
}

String _documentReceipt(RemoteMessage message) {
  if (isSalesSummaryPush(message.data) &&
      (message.data['notification_log']?.toString().trim().isNotEmpty ??
          false)) {
    return 'sales-summary:${message.data['notification_log']}';
  }
  if (message.messageId?.isNotEmpty == true) return message.messageId!;
  final keys = message.data.keys.toList()..sort();
  return jsonEncode([
    message.sentTime?.millisecondsSinceEpoch,
    {for (final key in keys) key: message.data[key]},
  ]);
}

/// A new generic path; legacy Event/call/work handlers retain their contracts.
Future<bool> showDocumentNotification(
  RemoteMessage message, {
  bool playAlarm = false,
}) async {
  final notification = DocumentNotification.fromData(message.data);
  if (notification == null) return false;
  final nativeAlarm =
      !kIsWeb && defaultTargetPlatform == TargetPlatform.android;
  Future<void> show({required bool sound}) async {
    final normalSound = !sound && notification.soundMode == 'default';
    await _localNotifications.show(
      _documentReceipt(message).hashCode & 0x7fffffff,
      notification.title,
      notification.body,
      NotificationDetails(
        android: AndroidNotificationDetails(
          sound
              ? _documentAlarmChannelId
              : normalSound
              ? _documentDefaultChannelId
              : _documentVisualChannelId,
          sound
              ? 'Document Notification Alarm'
              : normalSound
              ? 'Document Notifications with Sound'
              : 'Document Notifications',
          importance: Importance.high,
          priority: Priority.high,
          visibility: NotificationVisibility.private,
          playSound: sound || normalSound,
          sound:
              sound
                  ? const RawResourceAndroidNotificationSound('work_assigned')
                  : null,
          audioAttributesUsage:
              sound
                  ? AudioAttributesUsage.alarm
                  : AudioAttributesUsage.notification,
          onlyAlertOnce: false,
          icon: 'ic_notification',
        ),
      ),
      payload: jsonEncode(_notificationTapData(message)),
    );
  }

  return DocumentNotificationAlerts.deliver(
    data: message.data,
    receipt: _documentReceipt(message),
    notify: () async {
      await _initializeLocalNotifications();
      await show(
        sound: !nativeAlarm && notification.alarmEnabled && !playAlarm,
      );
      await NotificationInbox.capture(message);
    },
    playSound: () async {
      if (nativeAlarm) {
        if (!await EventAssignmentAlarm.play()) await show(sound: true);
      } else if (playAlarm) {
        await PendingWorkAlarmPlayer.play();
      }
    },
  );
}

/// Message with a link button. Tapping the alert opens the inbox like every
/// other push; the button there opens the supplied link.
Future<bool> showLinkNotification(RemoteMessage message) async {
  final notification = LinkNotification.fromData(message.data);
  if (notification == null || !await _isForSignedInUser(message)) return false;
  if (!dotenv.isInitialized) await dotenv.load(fileName: '.env');
  await _initializeLocalNotifications();
  await _localNotifications.show(
    _documentReceipt(message).hashCode & 0x7fffffff,
    notification.title,
    notification.message,
    NotificationDetails(
      android: AndroidNotificationDetails(
        _documentDefaultChannelId,
        'Document Notifications with Sound',
        importance: Importance.high,
        priority: Priority.high,
        visibility: NotificationVisibility.private,
        styleInformation: BigTextStyleInformation(notification.message),
        icon: 'ic_notification',
      ),
    ),
    payload: jsonEncode(_notificationTapData(message)),
  );
  await NotificationInbox.capture(message);
  return true;
}

Map<String, dynamic> _notificationTapData(RemoteMessage message) => {
  ...message.data,
  '_genie_site': dotenv.env['SITE_URL'],
  if (message.messageId != null) '_genie_message_id': message.messageId,
  if (message.sentTime != null)
    '_genie_sent_at': message.sentTime!.toIso8601String(),
  if (message.notification?.title != null)
    '_genie_title': message.notification!.title,
  if (message.notification?.body != null)
    '_genie_body': message.notification!.body,
};

Future<void> _openNotificationPayload(String payload) async {
  try {
    final decoded = jsonDecode(payload);
    if (decoded is! Map) return;
    final data = Map<String, dynamic>.from(decoded);
    await NotificationInboxTaps.open(
      RemoteMessage(
        data: data,
        messageId: data['_genie_message_id']?.toString(),
        sentTime: DateTime.tryParse(data['_genie_sent_at']?.toString() ?? ''),
        notification:
            data['_genie_title'] != null || data['_genie_body'] != null
                ? RemoteNotification(
                  title: data['_genie_title']?.toString(),
                  body: data['_genie_body']?.toString(),
                )
                : null,
      ),
    );
  } catch (error) {
    debugPrint('Could not open notification: ${error.runtimeType}');
  }
}

/// Android uses native alarm-stream playback in both foreground and background.
/// The plugin is registered in Firebase's engine as well as the Activity engine.
Future<bool> showEventAssignmentNotification(
  RemoteMessage message, {
  bool playAlarm = false,
}) async {
  if (EventAssignmentNotification.fromData(message.data) == null) return false;
  await _initializeLocalNotifications();
  final nativeAlarm =
      !kIsWeb && defaultTargetPlatform == TargetPlatform.android;
  // The sender derives this flag from the assignee's ERP roles. Missing or
  // unrecognized flags keep the push visible without starting alarm audio.
  final alarmEnabled = message.data['alarm_enabled'] == '1';
  Future<void> Function()? playSound;
  if (alarmEnabled) {
    if (nativeAlarm) {
      playSound = () async {
        if (!await EventAssignmentAlarm.play()) {
          await _showEventAssignmentAlert(message, sound: true);
        }
      };
    } else if (playAlarm) {
      playSound = () => PendingWorkAlarmPlayer.play();
    }
  }
  return EventAssignmentAlerts.deliver(
    data: message.data,
    notify: () async {
      if (nativeAlarm) {
        await _showEventAssignmentAlert(message, sound: false);
      } else {
        await showPendingWorkNotification(
          message,
          playChannelSound: alarmEnabled && !playAlarm,
        );
      }
      await NotificationInbox.capture(message);
    },
    playSound: playSound,
  );
}

Future<void> _showEventAssignmentAlert(
  RemoteMessage message, {
  required bool sound,
}) async {
  final assignment = EventAssignmentNotification.fromData(message.data)!;
  final id =
      'event:${assignment.eventId}:${assignment.assignmentId}'.hashCode &
      0x7fffffff;
  await _localNotifications.show(
    id,
    message.data['title']?.toString() ?? 'New event assigned',
    message.data['body']?.toString() ?? 'A new visit has been assigned to you.',
    NotificationDetails(
      android: AndroidNotificationDetails(
        sound
            ? _eventAssignmentAlarmChannelId
            : _eventAssignmentVisualChannelId,
        sound ? 'Visit Assignment Alarm' : 'Visit Assignments',
        importance: Importance.high,
        priority: Priority.high,
        category: AndroidNotificationCategory.alarm,
        visibility: NotificationVisibility.private,
        playSound: sound,
        sound:
            sound
                ? const RawResourceAndroidNotificationSound('work_assigned')
                : null,
        audioAttributesUsage: AudioAttributesUsage.alarm,
        enableVibration: true,
        icon: 'ic_notification',
      ),
    ),
    payload: jsonEncode(_notificationTapData(message)),
  );
}

Future<void> showPendingWorkNotification(
  RemoteMessage message, {
  bool playChannelSound = true,
}) async {
  final data = message.data;
  final title =
      message.notification?.title ??
      data['title']?.toString() ??
      'New pending work';
  final body =
      message.notification?.body ??
      data['body']?.toString() ??
      'New work has been assigned to you.';

  final notificationId =
      message.messageId?.hashCode ?? DateTime.now().microsecondsSinceEpoch;

  final androidDetails = AndroidNotificationDetails(
    playChannelSound ? _pendingWorkChannelId : _pendingWorkSilentChannelId,
    'Pending Work',
    channelDescription: 'Alerts when new work is assigned to you',
    importance: Importance.high,
    priority: Priority.high,
    playSound: playChannelSound,
    sound:
        playChannelSound
            ? const RawResourceAndroidNotificationSound('work_assigned')
            : null,
    enableVibration: true,
    channelShowBadge: true,
    audioAttributesUsage: AudioAttributesUsage.alarm,
    icon: 'ic_notification',
  );

  await _localNotifications.show(
    notificationId & 0x7fffffff,
    title,
    body,
    NotificationDetails(android: androidDetails),
    payload: jsonEncode(_notificationTapData(message)),
  );

  debugPrint('Displayed pending-work alarm notification: $title');
}

/// Same session/recipient rule as lead-call and inbox notifications: drop
/// pushes that arrive after sign-out or are addressed to another user.
Future<bool> _isForSignedInUser(RemoteMessage message) async {
  final prefs = await SharedPreferences.getInstance();
  await prefs.reload();
  final user = prefs.getString('session_username');
  if (user == null || prefs.getString('session_sid') == null) return false;
  final recipient = message.data['for_user'] ?? message.data['recipient'];
  return recipient == null ||
      recipient.toString().trim().toLowerCase() == user.trim().toLowerCase();
}

Future<void> showLeadCallNotification(RemoteMessage message) async {
  final lead = LeadCallNotification.fromData(message.data);
  if (lead == null) return;
  final prefs = await SharedPreferences.getInstance();
  await prefs.reload();
  final user = prefs.getString('session_username');
  if (user == null || prefs.getString('session_sid') == null) return;
  final recipient = message.data['for_user'] ?? message.data['recipient'];
  if (recipient != null &&
      recipient.toString().toLowerCase() != user.toLowerCase()) {
    return;
  }
  // Stable document ID replaces repeat updates to the same assignment alert.
  final id = 'lead-call:${lead.doctype}:${lead.docname}'.hashCode & 0x7fffffff;
  await _localNotifications.show(
    id,
    lead.title,
    lead.body,
    const NotificationDetails(
      android: AndroidNotificationDetails(
        _leadCallChannelId,
        'Lead and Opportunity Calls',
        channelDescription: 'Assigned customers awaiting a call',
        importance: Importance.high,
        priority: Priority.high,
        icon: 'ic_notification',
      ),
    ),
    payload: jsonEncode({
      ..._notificationTapData(message),
      '_genie_user': user,
    }),
  );
}
