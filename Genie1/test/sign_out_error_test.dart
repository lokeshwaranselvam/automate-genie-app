import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:homegenie/utils/connection_notice.dart';
import 'package:homegenie/utils/sign_out_error.dart';
import 'package:http/http.dart' as http;

void main() {
  String shown(int code, Object body) => signOutErrorMessage(
    SignOutRejected.fromResponse(code, body is String ? body : jsonEncode(body)),
  );
  String serverMessages(String text) => jsonEncode([
    jsonEncode({'message': text}),
  ]);

  test('a server failure never blames the connection', () {
    for (final body in [
      {'exc_type': 'ImportError'},
      '<html>Bad gateway</html>',
      '',
      {
        '_server_messages': serverMessages(
          'Failed to get method for command x.y',
        ),
      },
    ]) {
      final text = shown(500, body);
      expect(text, contains('problem on the ERP server (code 500)'));
      expect(text.toLowerCase(), isNot(contains('connection')));
      expect(ConnectionNotice.fromError(text), isNull);
    }
  });

  test('the reason written by ERP is shown', () {
    expect(
      shown(403, {
        'message': {'key': 0, 'message': 'This phone cannot sign out that account.'},
      }),
      'This phone cannot sign out that account.',
    );
    expect(
      shown(417, {
        '_server_messages': serverMessages(
          'Another sign-in is being processed. Please retry.',
        ),
      }),
      'Another sign-in is being processed. Please retry.',
    );
  });

  test('real connection failures show the connection popup', () {
    final offline = ConnectionNotice.fromError(
      signOutErrorMessage(const SocketException('Failed host lookup')),
    );
    expect(offline?.title, 'No internet connection');
    final dropped = ConnectionNotice.fromError(
      signOutErrorMessage(http.ClientException('Connection closed')),
    );
    expect(dropped?.title, 'No internet connection');
    final slow = ConnectionNotice.fromError(
      signOutErrorMessage(TimeoutException('slow')),
    );
    expect(slow?.timedOut, isTrue);
  });

  test('an unknown failure gives a general message', () {
    final text = signOutErrorMessage(StateError('storage'));
    expect(text, contains('Could not sign out'));
    expect(ConnectionNotice.fromError(text), isNull);
  });
}
