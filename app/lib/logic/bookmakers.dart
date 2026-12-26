import 'dart:ui';

/// A betting company whose "Meine Wetten" page can be opened.
class Bookmaker {
  const Bookmaker(this.name, this.initials, this.color, this.url, {this.direct = false});

  final String name;
  final String initials;
  final Color color;
  final String url;

  /// True if [url] is the page with the user's bets. The other companies have no address
  /// for it that is known to work; the user opens the page from the start page.
  final bool direct;
}

/// No links to offers or odds: the user logs in and opens an own slip.
const bookmakers = [
  Bookmaker(
    'Tipico',
    'T',
    Color(0xFF1F2937),
    'https://sports.tipico.de/de/myBets',
    direct: true,
  ),
  Bookmaker('bet365', 'B3', Color(0xFF0F766E), 'https://www.bet365.de/'),
  Bookmaker('Interwetten', 'IW', Color(0xFFB45309), 'https://www.interwetten.de/'),
  Bookmaker(
    'bwin',
    'BW',
    Color(0xFF111111),
    'https://www.bwin.de/de/sports/meine-wetten',
    direct: true,
  ),
  Bookmaker('Betano', 'BE', Color(0xFFC2410C), 'https://www.betano.de/'),
  Bookmaker(
    'Oddset',
    'OD',
    Color(0xFF1D4ED8),
    'https://www.oddset.de/de/sports/meine-wetten',
    direct: true,
  ),
];

/// Label of slips that name no company: usually paper from a betting shop. The server says
/// "Wettbüro/Papierschein".
const shopName = 'Wettbüro';
const _shopColor = Color(0xFF7C3AED);
const _otherColors = [
  Color(0xFF475569),
  Color(0xFF9D174D),
  Color(0xFF3F6212),
  Color(0xFF155E75),
];

Bookmaker? _known(String name) {
  final wanted = name.trim().toLowerCase();
  for (final bookmaker in bookmakers) {
    if (wanted.startsWith(bookmaker.name.toLowerCase())) return bookmaker;
  }
  return null;
}

/// One spelling per company: "TIPICO" and "Tipico Sportwetten" are "Tipico".
String bookmakerLabel(String name) => name.trim().isEmpty || name.startsWith(shopName)
    ? shopName
    : _known(name)?.name ?? name.trim();

Color bookmakerColor(String name) {
  final label = bookmakerLabel(name);
  if (label == shopName) return _shopColor;
  final sum = label.codeUnits.fold(0, (total, unit) => total + unit);
  return _known(label)?.color ?? _otherColors[sum % _otherColors.length];
}

/// An address typed by the user as an https link, or null if it is none.
Uri? parseAddress(String text) {
  final typed = text.trim();
  if (typed.isEmpty || typed.contains(RegExp(r'\s'))) return null;
  final uri = Uri.tryParse(
    typed.contains('://')
        ? typed.replaceFirst(RegExp('^http://'), 'https://')
        : 'https://$typed',
  );
  if (uri == null || uri.scheme != 'https' || uri.userInfo.isNotEmpty) return null;
  return RegExp(r'^([a-z0-9-]+\.)+[a-z]{2,}$').hasMatch(uri.host) ? uri : null;
}

/// "https://www.admiral.at/x" -> "Admiral"
String nameFromHost(String host) {
  final parts = host.split('.');
  final name = parts[parts.length - 2];
  return name[0].toUpperCase() + name.substring(1);
}
