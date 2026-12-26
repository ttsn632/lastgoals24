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

  // The labels and amounts are those of `backend/accounts/page_text.py`. The server filters
  // what is left once more, so a label must never go without its value.
  static const _gap = r'[\s-]{0,3}';
  static const _wordEnd = r'(?![\p{L}\p{N}_])';
  static const _currency = '(?:€|euro?$_wordEnd|chf$_wordEnd|fr\\.|usd$_wordEnd|\\\$)';
  static const _number =
      r"[+−-]?(?:\d{1,3}(?:[.,'’ ]\d{3})+(?:[.,]\d{2})?(?!\d)|"
      r'\d+(?:[.,]\d{1,2}(?!\d)|,[-–]{1,2})?)';
  static const _amount = '(?:$_currency\\s?)?$_number(?:\\s?$_currency)?';

  /// Labels that say enough wherever they stand, as in "Max M. Kundennummer: 123".
  static const _balance = 'konto${_gap}stand';
  static const _person =
      '(?:kunden|(?<![\\p{L}\\p{N}_])kd\\.?|konto|customer|account)$_gap'
      '(?:nummer|number|nr\\.?|no\\.?|id)|'
      '(?:kunden|benutzer|nutzer|user|vor|nach)${_gap}name|geburtsdatum|kontoinhaber';

  /// Everyday words, or money as on a slip: only at the start of a line or of a part of it.
  static const _balanceAtStart =
      '(?:bonus|wett|spiel|konto)?$_gap(?:guthaben|saldo)|balance|'
      'verfügbar(?:e[rs]? betrag)?';
  static const _personAtStart =
      r'benutzer|user|(?:wohn)?adresse|anschrift|wohnort|iban|'
      r'(?:name|kunde|kundin)(?=\s*(?::|\d|$))|(?:wett|spiel)?konto(?=\s*(?::|\d))';
  static const _before =
      '(?:(?:mein|dein|ihr|aktuell|verfügbar|gesamt)(?:e[rsnm]?)?$_gap)*';
  static const _partStart = r'(?:^|[·•|,;/])\s*';
  static const _labelOnlyEnd = '\\s*:?\\s*(?:\\(?$_currency\\)?)?\\s*:?\$';

  static const _balanceLabel =
      '(?:$_balance|$_partStart$_before(?:$_balanceAtStart))(?!\\p{L})';
  static const _personLabel =
      '(?:$_person|$_partStart$_before(?:$_personAtStart))(?!\\p{L})';

  static RegExp _pattern(String source) =>
      RegExp(source, caseSensitive: false, unicode: true);

  static final _privateLine = _pattern('$_balanceLabel|$_personLabel');
  static final _balanceBeforeLabel = _pattern(
    '(?:^|[·•|;])\\s*$_amount\\s*$_before(?:$_balance|$_balanceAtStart)(?!\\p{L})',
  );
  static final _balanceLabelOnly = _pattern('$_balanceLabel$_labelOnlyEnd');
  static final _personLabelOnly = _pattern('$_personLabel$_labelOnlyEnd');
  static final _amountLine = _pattern('^(?:$_amount)\$');
  static final _currencySign = _pattern(_currency);
  static final _currencyLine = _pattern('^$_currency\$');
  static final _digit = RegExp(r'\d');

  /// The kind of bet, two teams or an amount.
  static final _slipLine = _pattern(
    '(?:(?<![\\p{L}\\p{N}_])(?:kombi(?:nation)?|einzel|system|einsatz|ticket[\\p{L}\\p{N}_]*)|'
    'wetten?|quoten?|scheine?|tipps?)$_wordEnd|'
    '\\S (?:vs\\.?|v|gegen|[-–—]) \\p{L}|\\d\\s?$_currency',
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

  /// The lines next to a label with an amount: one, or two if the currency is apart.
  static List<int> _amountNextTo(List<String> lines, int label, int step) {
    for (final count in [2, 1]) {
      final first = step > 0 ? label + 1 : label - count;
      if (first < 0 || first + count > lines.length) continue;
      final found = lines.sublist(first, first + count);
      if (count == 2 && !found.any(_currencyLine.hasMatch)) continue;
      if (_amountLine.hasMatch(found.join(' '))) {
        return [for (var i = 0; i < count; i++) first + i];
      }
    }
    return const [];
  }

  /// The amount below a label, else the one above unless it has a label of its own.
  static List<int> _balanceOf(List<String> lines, int label) {
    final below = _amountNextTo(lines, label, 1);
    if (below.isNotEmpty) return below;
    final above = _amountNextTo(lines, label, -1);
    if (!above.any((i) => _currencySign.hasMatch(lines[i]))) return const [];
    final labelled = above.first > 0 && !_digit.hasMatch(lines[above.first - 1]);
    return labelled ? const [] : above;
  }

  static Set<int> _privateLines(List<String> lines) {
    final private = <int>{};
    for (final (index, line) in lines.indexed) {
      if (_balanceBeforeLabel.hasMatch(line)) {
        private.add(index);
      } else if (_privateLine.hasMatch(line)) {
        private.add(index);
        if (_balanceLabelOnly.hasMatch(line)) {
          private.addAll(_balanceOf(lines, index));
        } else if (_personLabelOnly.hasMatch(line) &&
            index + 1 < lines.length &&
            !_slipLine.hasMatch(lines[index + 1])) {
          private.add(index + 1);
        }
      } else if (_town.hasMatch(line) && !_slipWord.hasMatch(line)) {
        private.add(index);
      }
    }
    return private;
  }

  /// The text to send: without lines on the customer and the balance, and not too long.
  String get cleaned {
    final lines = [
      for (final raw in const LineSplitter().convert(text))
        if (raw.trim().isNotEmpty) raw.trim().replaceAll(RegExp(r'\s+'), ' '),
    ];
    final private = _privateLines(lines);
    final result = [
      for (final (index, line) in lines.indexed)
        if (!private.contains(index)) line.replaceAll(_mail, '…').replaceAll(_iban, '…'),
    ].join('\n');
    return result.length <= maxTextLength ? result : result.substring(0, maxTextLength);
  }
}
