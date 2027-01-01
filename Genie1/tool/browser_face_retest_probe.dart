// Public-fixture model investigation only. Does not call ERP or submit attendance.
import 'dart:convert';
import 'dart:js_interop';
import 'package:homegenie/utils/face/browser_face_runtime.dart';
import 'package:homegenie/utils/face/face_alignment.dart';
import 'package:image/image.dart' as image;

@JS('prepareRetestFace')
external set _probe(JSFunction callback);

void main() {
  _probe = ((JSString input) => _prepare(input.toDart).toJS).toJS;
}

Future<JSString> _prepare(String input) async {
  final decoded = image.decodeImage(base64Decode(input));
  if (decoded == null)
    throw StateError('Public fixture is not a readable image.');
  final upright = image.bakeOrientation(decoded);
  final face = await BrowserFaceRuntime.detect(
    image.encodeJpg(upright, quality: 95),
  );
  if (face['faceCount'] != 1) {
    throw StateError('Expected one face; found ${face['faceCount']}.');
  }
  final points =
      (face['landmarks'] as List)
          .map(
            (p) =>
                FacePoint((p[0] as num).toDouble(), (p[1] as num).toDouble()),
          )
          .toList();
  final aligned = FaceAlignment.align(upright, points);
  // Returning aligned public-fixture pixels lets the JS harness investigate
  // preprocessing independently from the production service's capture checks.
  return jsonEncode({
    'tensor': FaceAlignment.rgbNchw(aligned),
    'yaw': face['yaw'],
    'pitch': face['pitch'],
    'roll': face['roll'],
    'leftEyeOpen': face['leftEyeOpen'],
    'rightEyeOpen': face['rightEyeOpen'],
    'sourceWidth': upright.width,
    'sourceHeight': upright.height,
  }).toJS;
}
