import 'package:flutter_test/flutter_test.dart';
import 'package:homegenie/utils/event_location_selection.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

void main() {
  const event = {
    'location': 'Site',
    // Check-in replaces this with the employee's address.
    'custom_location': 'Plot 12, 4th Main Road, Chennai',
  };

  test('reads the map link only from a linked CRM Deal', () {
    Map details(String doctype) => {
      'reference_details': [
        {'doctype': doctype, 'name': 'X', 'map_link': ' 13.05,80.2 '},
      ],
    };
    expect(eventDealMapLink(details('CRM Deal')), '13.05,80.2');
    expect(eventDealMapLink(details('Opportunity')), '');
    expect(eventDealMapLink({}), '');
  });

  for (final link in [
    '13.05, 80.2',
    'https://www.google.com/maps?q=13.05,80.2',
    'https://www.google.com/maps/place/Site/@13.05,80.2,17z',
    'https://maps.app.goo.gl/abc123',
  ]) {
    test('resolves $link and survives check-in', () async {
      final row = await http.runWithClient(
        () => eventDealLocationRow(event, link),
        () => MockClient((request) async {
          if (request.url.host == 'maps.app.goo.gl') {
            return http.Response(
              '',
              302,
              headers: {
                'location':
                    'https://www.google.com/maps/place/Site/@13.05,80.2,17z',
              },
            );
          }
          return http.Response('', 200);
        }),
      );
      expect(row['location_type'], 'Site');
      expect(eventHasCheckInLocation(event, [row]), isTrue);
      final point = eventLocationCoordinates(row)!;
      expect((point.latitude, point.longitude), (13.05, 80.2));
    });
  }

  for (final link in [
    'not a link',
    '99.1, 200.5',
    'https://other.example.test/x',
  ]) {
    test('unreadable "$link" gives no map and sends no request', () async {
      var requests = 0;
      final row = await http.runWithClient(
        () => eventDealLocationRow(event, link),
        () => MockClient((_) async {
          requests++;
          return http.Response('', 200);
        }),
      );
      expect(eventLocationCoordinates(row), isNull);
      expect(requests, 0);
    });
  }
}
