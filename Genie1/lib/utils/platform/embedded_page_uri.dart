/// Preserves the requested webpage. Local testing may route the configured
/// ERP origin through its same-origin proxy; other hosts are never replaced.
Uri? embeddedPageUri(
  String value, {
  required Uri app,
  String? site,
  String? proxyErpOrigin,
}) {
  final page = Uri.tryParse(value);
  final localSite = Uri.tryParse(site ?? '');
  final sameOriginSite =
      localSite != null &&
      localSite.hasAuthority &&
      localSite.userInfo.isEmpty &&
      (localSite.scheme == 'http' || localSite.scheme == 'https') &&
      localSite.origin == app.origin;
  final localApp =
      app.scheme == 'http' && app.host == 'localhost' && sameOriginSite;
  // The test server explicitly supplies both SITE_URL and WEB_PROXY_ERP_ORIGIN.
  // HTTPS LAN addresses and HTTPS tunnels need the same routing as localhost.
  final proxyApp = sameOriginSite && (app.scheme == 'https' || localApp);
  if (page == null ||
      page.host.isEmpty ||
      page.userInfo.isNotEmpty ||
      (page.scheme != 'https' &&
          !(localApp && page.scheme == 'http' && page.origin == app.origin))) {
    return null;
  }
  final upstream = Uri.tryParse(proxyErpOrigin ?? '');
  if (proxyApp &&
      upstream != null &&
      upstream.scheme == 'https' &&
      upstream.userInfo.isEmpty &&
      upstream.host.isNotEmpty &&
      page.origin == upstream.origin) {
    return page.replace(scheme: app.scheme, host: app.host, port: app.port);
  }
  return page;
}
