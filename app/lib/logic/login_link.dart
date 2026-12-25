/// The token of a login link (https://lastgoals24.com/app/login?token=...), or null.
String? tokenFromLink(Uri link, {required String host}) {
  if (link.host != host || link.path != '/app/login') return null;
  return _valid(link.queryParameters['token']);
}

/// The token of what the user pasted: the whole link, or just the code.
String? tokenFromInput(String text, {required String host}) {
  final typed = text.trim();
  final link = Uri.tryParse(typed);
  if (link != null && link.hasScheme) return tokenFromLink(link, host: host);
  return _valid(typed);
}

String? _valid(String? token) =>
    token != null && RegExp(r'^[\w-]{6,100}$').hasMatch(token) ? token : null;
