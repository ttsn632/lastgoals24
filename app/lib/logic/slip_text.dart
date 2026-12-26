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

  /// Labels that say enough wherever they stand, as in "Max M. Kundennummer: 123".
  static const _customer =
      r'(?:kunden|\bkd\.?|konto|customer|account)[\s-]*(?:nummer|number|nr\.?|no\.?|id)|'
      r'konto[\s-]*stand|(?:kunden|benutzer|nutzer|user|vor|nach)[\s-]*name|geburtsdatum|'
      r'kontoinhaber';

  /// Everyday words, or money as on a slip: only at the start of a line or of a part of it.
  static const _customerAtStart =
      r'(?:bonus|wett|spiel|konto)?[\s-]*(?:guthaben|saldo)|balance|benutzer|user|adresse|'
      r'verfügbar(?:e[rs]? betrag)?|iban|(?:name|kunde|kundin)(?=\s*(?::|\d|$))|'
      r'(?:wett|spiel)?konto(?=\s*(?::|\d))';
  static const _before =
      r'(?:(?:mein|dein|ihr|aktuell|verfügbar|gesamt)(?:e[rsnm]?)?[\s-]*)*';
  static const _private =
      '(?:$_customer|(?:^|[·•|,;/])\\s*$_before(?:$_customerAtStart))'
      r'(?!\p{L})';
  static final _privateLine = RegExp(_private, caseSensitive: false, unicode: true);
  static final _privateLabelOnly = RegExp(
    '$_private\\s*:?\\s*\$',
    caseSensitive: false,
    unicode: true,
  );
  static const _place = r'\p{L}[\p{L}\p{M}.()]*(?:(?:\s+|-|\s*/\s*)[\p{L}\p{M}.()]+)*';

  /// Postcode and town, also with a country. 1800 to 1999 is no postcode here but a founding
  /// year, as in "1860 München". Privacy comes first: "48213 Bodø/Glimt" is taken for a town.
  static final _town = RegExp(
    r'^(?:[A-Z]{1,3}-)?(?!1[89]\d\d\s)\d{4,5}\s+'
    '$_place(?:\\s*,\\s*$_place)?\$',
    unicode: true,
  );
  static final _slipWord = RegExp(
    r'(?<!\p{L})(?:(?:kombi|einzel|system)(?:wette)?|wette|(?:wett)?schein|ticket|quote|'
    r'tipp|einsatz|gewinn|auszahlung|euro?)(?!\p{L})',
    caseSensitive: false,
    unicode: true,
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
      if (_town.hasMatch(line) && !_slipWord.hasMatch(line)) continue;
      kept.add(line.replaceAll(_mail, '…').replaceAll(_iban, '…'));
    }
    final result = kept.join('\n');
    return result.length <= maxTextLength ? result : result.substring(0, maxTextLength);
  }
}
