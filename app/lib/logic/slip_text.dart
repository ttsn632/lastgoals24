/// The text of a bookmaker's page: is there a slip on it, and what of it may leave the phone.
library;

import 'dart:convert';

/// Same limit as in the backend.
const maxTextLength = 20000;

/// What `assets/js/read_page.js` returns.
class PageText {
  const PageText({required this.login, required this.text});

  /// The value arrives as a string on iOS and as a quoted string on Android.
  factory PageText.fromJavaScript(Object result) {
    Object? value = result;
    for (var i = 0; i < 2 && value is String; i++) {
      value = jsonDecode(value);
    }
    final page = value! as Map<String, dynamic>;
    return PageText(login: page['login'] as bool, text: page['text'] as String);
  }

  /// A password field is visible. Such a page is never read.
  final bool login;
  final String text;

  static final _money = RegExp(r'\d+[.,]\d{2}');
  static final _stake = RegExp(r'einsatz|stake', caseSensitive: false);
  static final _slip = RegExp(
    r'gewinn|auszahlung|quote|ticket|wettschein|kombi|payout|returns',
    caseSensitive: false,
  );

  /// Without any amount there is certainly no slip, and reading would only use up the limit.
  bool get mayShowSlip => !login && _money.hasMatch(text);

  bool get showsSlip => mayShowSlip && _stake.hasMatch(text) && _slip.hasMatch(text);

  static const _privateLabels =
      r'kunden(?:nummer|-?nr\.?|-?id)|konto(?:nummer|-?nr\.?|stand|-?id)|benutzer(?:name)?|'
      r'user(?:name)?|guthaben|saldo|balance|verfügbar|vorname|nachname|geburtsdatum|adresse|iban';
  static final _privateLine = RegExp(
    '^(?:mein |dein |ihr |aktuelles? |bonus)?(?:$_privateLabels)\\b',
    caseSensitive: false,
  );
  static final _privateLabelOnly = RegExp(
    '^(?:mein |dein |ihr |aktuelles? |bonus)?(?:$_privateLabels)\\s*:?\$',
    caseSensitive: false,
  );
  static final _mail = RegExp(r'[\w.+-]+@[\w-]+\.[\w.-]+');
  static final _iban = RegExp(
    r'\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){3,7}(?: ?[A-Z0-9]{1,3})?\b',
  );

  /// The text to send: without lines on the customer and the balance, and not too long.
  String get cleaned {
    final kept = <String>[];
    var skipNext = false;
    for (final raw in text.split('\n')) {
      final line = raw.trim();
      if (line.isEmpty) continue;
      if (skipNext) {
        skipNext = false;
        continue; // the value under a label such as "Kontostand"
      }
      if (_privateLine.hasMatch(line)) {
        skipNext = _privateLabelOnly.hasMatch(line);
        continue;
      }
      kept.add(line.replaceAll(_mail, '…').replaceAll(_iban, '…'));
    }
    final result = kept.join('\n');
    return result.length <= maxTextLength ? result : result.substring(0, maxTextLength);
  }
}
