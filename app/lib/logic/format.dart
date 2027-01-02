/// Texts for slips and tips, worded like the website.
library;

import '../data/models.dart';

const _weekdays = ['Mo', 'Di', 'Mi', 'Do', 'Fr', 'Sa', 'So'];

String _two(int n) => n.toString().padLeft(2, '0');

/// "18:30"
String clock(DateTime time) => '${_two(time.hour)}:${_two(time.minute)}';

/// "Sa 26.12."
String shortDay(DateTime day) =>
    '${_weekdays[day.weekday - 1]} ${_two(day.day)}.${_two(day.month)}.';

/// "2026-12-26"
String isoDay(DateTime day) => '${day.year}-${_two(day.month)}-${_two(day.day)}';

bool sameDay(DateTime a, DateTime b) =>
    a.year == b.year && a.month == b.month && a.day == b.day;

/// "18:30" today, else "Sa 26.12. 18:30".
String when(DateTime time, {DateTime? now}) => sameDay(time, now ?? DateTime.now())
    ? clock(time)
    : '${shortDay(time)} ${clock(time)}';

/// "26.12.2026 12:58"
String fullTime(DateTime time) =>
    '${_two(time.day)}.${_two(time.month)}.${time.year} ${clock(time)}';

/// 509000 -> "5.090,00 €"
String euros(int cents) => '${amount(cents / 100)} €';

/// 1234.5 -> "1.234,50"
String amount(double value) {
  final [whole, decimals] = value.toStringAsFixed(2).split('.');
  final grouped = whole.replaceAllMapped(
    RegExp(r'(\d)(?=(\d{3})+$)'),
    (digit) => '${digit[1]}.',
  );
  return '$grouped,$decimals';
}

/// Odds with their third decimal, if they have one: 1.85 -> "1,85", 1.833 -> "1,833".
/// [parseOdds] reads it back.
String oddsText(double odds) =>
    odds.toStringAsFixed(3).replaceFirst(RegExp(r'0$'), '').replaceFirst('.', ',');

/// Typed odds, null if it is no number. A comma or a dot is always the decimal separator:
/// "1.833" is not a thousand as in an amount.
double? parseOdds(String text) => _decimal(text.trim().replaceAll(',', '.'));

/// Typed amounts in German or English style: "1.234,50 €" -> 1234.5; null if it is none.
double? parseNumber(String text) {
  var value = text.replaceAll(RegExp(r'[€\s]'), '');
  if (value.contains(',')) {
    value = value.replaceAll('.', '').replaceFirst(',', '.');
  } else if (RegExp(r'^\d{1,3}(\.\d{3})+$').hasMatch(value)) {
    value = value.replaceAll('.', '');
  }
  return _decimal(value);
}

double? _decimal(String text) =>
    RegExp(r'^\d+(\.\d+)?$').hasMatch(text) ? double.parse(text) : null;

/// 2.5 -> "2,5"
String lineText(double line) => line.toString().replaceAll('.', ',');

/// "market:selection" and how it is offered in the form. Any other bet is sent as text, and
/// the server tries to read it.
const bets = {
  '1x2:1': '1 · Heimsieg',
  '1x2:X': 'X · Unentschieden',
  '1x2:2': '2 · Auswärtssieg',
  'double_chance:1X': '1X · Heim oder Unentschieden',
  'double_chance:X2': 'X2 · Auswärts oder Unentschieden',
  'double_chance:12': '12 · kein Unentschieden',
  'over_under:over': 'Über … Tore',
  'over_under:under': 'Unter … Tore',
  'btts:yes': 'Beide treffen: Ja',
  'btts:no': 'Beide treffen: Nein',
  'other': 'Anderer Tipp',
};

/// Short name of a bet, like `bet_label` in the backend.
String betLabel(DraftTip tip) => switch (tip.market) {
  'over_under' =>
    '${tip.selection == 'over' ? 'Über' : 'Unter'} ${lineText(tip.line ?? 0)}',
  'btts' => tip.selection == 'yes' ? 'Beide treffen' : 'Nicht beide treffen',
  _ => tip.selection ?? tip.text,
};

const _statusWords = {
  TipStatus.open: 'Offen',
  TipStatus.good: 'Läuft gut',
  TipStatus.shaky: 'Wackelt',
  TipStatus.won: 'Gewonnen',
  TipStatus.lost: 'Verloren',
  TipStatus.voided: 'Storniert',
};

String statusWord(TipStatus status) => _statusWords[status]!;

/// "Wackelt · noch 1 Tor nötig"
String tipState(Tip tip) =>
    [statusWord(tip.status), if (tip.note.isNotEmpty) tip.note].join(' · ');

/// Kickoff of a tip, or only the day; "" if neither is known.
String tipWhen(DateTime? kickoff, DateTime? day) => kickoff != null
    ? when(kickoff)
    : day != null
    ? shortDay(day)
    : '';

/// What stands in front of a tip's match: minute, "HZ", "Ende" or the kickoff.
String tipClock(Tip tip) {
  final fixture = tip.fixture;
  if (fixture == null || fixture.upcoming) {
    final text = tipWhen(fixture?.kickoff ?? tip.kickoff, tip.kickoffDate);
    return text.isEmpty ? 'ohne Datum' : text;
  }
  return switch (fixture.status) {
    'finished' => 'Ende',
    'cancelled' => 'Abg.',
    'half_time' => 'HZ',
    'extra_time_break' => 'Pause',
    'penalties' => 'Elfm.',
    'interrupted' => 'Unterbr.',
    _ => switch ((fixture.minute, fixture.addedTime)) {
      (null, _) => 'live',
      (final minute?, null) => "$minute'",
      (final minute?, final added?) => "$minute+$added'",
    },
  };
}
