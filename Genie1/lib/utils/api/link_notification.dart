/// Contract sent by itgenie.fcm.fcm_utils.send_fcm_link_notification.
class LinkNotification {
  const LinkNotification._(this.title, this.message, this.link, this.label);
  final String title, message, link, label;

  static LinkNotification? fromData(Map<String, dynamic> data) {
    if (data['type'] != 'LINK_NOTIFICATION') return null;
    String text(String key) => data[key]?.toString().trim() ?? '';
    final user = text('for_user').toLowerCase();
    if (user.isEmpty || user == 'guest') return null;
    final title = text('title');
    final label = text('link_label');
    // A message with an unusable link is still shown, without its button.
    return LinkNotification._(
      title.isEmpty ? 'New notification' : title,
      text('message'),
      safeLink(text('link')),
      label.isEmpty ? 'Open' : label,
    );
  }

  /// Returns the link unchanged when it is plain HTTPS, otherwise empty. The
  /// server decides which websites are approved; SessionWebView sends the ERP
  /// session only to the app's own site.
  static String safeLink(String value) {
    final uri = Uri.tryParse(value);
    return uri != null &&
            uri.scheme == 'https' &&
            uri.host.isNotEmpty &&
            uri.userInfo.isEmpty &&
            uri.port == 443
        ? value
        : '';
  }
}
