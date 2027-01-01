import 'package:flutter_dotenv/flutter_dotenv.dart';

/// The ERP site configured as SITE_URL in .env, or null when it is missing.
Uri? configuredSite() {
  if (!dotenv.isInitialized) return null;
  final site = Uri.tryParse(dotenv.env['SITE_URL']?.trim() ?? '');
  return site == null || site.host.isEmpty ? null : site;
}

/// Full address of an ERP web page, such as `/TG`, on the configured site.
String sitePageUrl(String path) =>
    configuredSite()?.resolve(path).toString() ?? '';
