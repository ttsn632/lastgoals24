/// What the API sends (backend/accounts/routes.py and slips.py).
library;

import 'package:uuid/uuid.dart';

typedef Json = Map<String, dynamic>;

/// Status of a tip, and of a whole slip.
enum TipStatus {
  open,

  /// Running, and won if it ended like this.
  good,

  /// Running, and lost if it ended like this.
  shaky,
  won,
  lost,
  voided;

  static TipStatus parse(String name) => switch (name) {
    'good' => good,
    'shaky' => shaky,
    'won' => won,
    'lost' => lost,
    'void' => voided,
    _ => open,
  };

  bool get settled => this == won || this == lost || this == voided;
  bool get running => this == good || this == shaky;
}

/// How a slip got here (`SlipOrigin` of the backend).
enum SlipOrigin {
  photo('aus Foto oder Datei'),
  manual('von Hand eingetragen'),
  account('aus Wettkonto'),

  /// From a newer server; this version of the app has no words for it.
  unknown('andere Herkunft');

  const SlipOrigin(this.label);

  final String label;

  static SlipOrigin parse(String value) => values.asNameMap()[value] ?? unknown;
}

DateTime? _time(Object? iso) => iso is String ? DateTime.parse(iso).toLocal() : null;

/// A day without a time ("2026-12-26").
DateTime? _day(Object? iso) => iso is String ? DateTime.parse(iso) : null;

double? _number(Object? value) => (value as num?)?.toDouble();

/// Something that needs Claude.
class Feature {
  const Feature({required this.available, required this.leftToday});

  factory Feature.fromJson(Json json) =>
      Feature(available: json['available'] as bool, leftToday: json['left_today'] as int);

  final bool available;
  final int leftToday;
}

class Account {
  const Account({
    required this.email,
    required this.scan,
    required this.chat,
    required this.bookmakers,
  });

  factory Account.fromJson(Json json) => Account(
    email: json['email'] as String?,
    scan: Feature.fromJson(json['scan'] as Json),
    chat: Feature.fromJson(json['chat'] as Json),
    bookmakers: [for (final name in json['bookmakers'] as List) name as String],
  );

  /// Null for visitors.
  final String? email;
  final Feature scan;
  final Feature chat;

  /// Known betting companies, as suggestions for the form.
  final List<String> bookmakers;
}

/// The match a tip is on.
class Fixture {
  const Fixture({
    required this.id,
    required this.home,
    required this.away,
    required this.kickoff,
    required this.status,
    required this.minute,
    required this.addedTime,
    required this.homeGoals,
    required this.awayGoals,
  });

  factory Fixture.fromJson(Json json) => Fixture(
    id: json['id'] as String,
    home: json['home'] as String,
    away: json['away'] as String,
    kickoff: _time(json['kickoff'])!,
    status: json['status'] as String,
    minute: json['minute'] as int?,
    addedTime: json['added_time'] as int?,
    homeGoals: (json['score'] as Json)['home'] as int,
    awayGoals: (json['score'] as Json)['away'] as int,
  );

  final String id;
  final String home;
  final String away;
  final DateTime kickoff;

  /// `MatchStatus` of the backend, e.g. "first_half".
  final String status;
  final int? minute;
  final int? addedTime;
  final int homeGoals;
  final int awayGoals;

  bool get upcoming => status == 'scheduled' || status == 'postponed';
  bool get over => status == 'finished' || status == 'cancelled';
  bool get live => !upcoming && !over;
  String get score => '$homeGoals:$awayGoals';
}

/// A stored tip with its current status.
class Tip {
  const Tip({
    required this.id,
    required this.home,
    required this.away,
    required this.kickoff,
    required this.kickoffDate,
    required this.label,
    required this.odds,
    required this.status,
    required this.note,
    required this.manual,
    required this.fixture,
  });

  factory Tip.fromJson(Json json) => Tip(
    id: json['id'] as int,
    home: json['home'] as String,
    away: json['away'] as String,
    kickoff: _time(json['kickoff']),
    kickoffDate: _day(json['kickoff_date']),
    label: json['label'] as String,
    odds: _number(json['odds']),
    status: TipStatus.parse(json['status'] as String),
    note: json['note'] as String,
    manual: json['manual'] as bool,
    fixture: json['fixture'] == null ? null : Fixture.fromJson(json['fixture'] as Json),
  );

  final int id;
  final String home;
  final String away;
  final DateTime? kickoff;

  /// The day, if the slip printed no time and no match is known.
  final DateTime? kickoffDate;
  final String label;
  final double? odds;
  final TipStatus status;

  /// E.g. "noch 1 Tor nötig".
  final String note;

  /// The user set the result.
  final bool manual;
  final Fixture? fixture;

  String get match => '$home – $away';
}

/// A stored slip with its current status.
class Slip {
  const Slip({
    required this.id,
    required this.name,
    required this.bookmaker,
    required this.origin,
    required this.ticket,
    required this.createdAt,
    required this.stakeCents,
    required this.payoutCents,
    required this.status,
    required this.summary,
    required this.tips,
  });

  factory Slip.fromJson(Json json) => Slip(
    id: json['id'] as int,
    name: json['name'] as String,
    bookmaker: json['bookmaker'] as String,
    origin: SlipOrigin.parse(json['origin'] as String),
    ticket: json['ticket'] as String,
    createdAt: _time(json['created_at'])!,
    stakeCents: json['stake_cents'] as int,
    payoutCents: json['payout_cents'] as int,
    status: TipStatus.parse(json['status'] as String),
    summary: json['summary'] as String,
    tips: [for (final tip in json['tips'] as List) Tip.fromJson(tip as Json)],
  );

  final int id;
  final String name;
  final String bookmaker;
  final SlipOrigin origin;

  /// Number of the slip as printed, or empty.
  final String ticket;
  final DateTime createdAt;
  final int stakeCents;
  final int payoutCents;
  final TipStatus status;

  /// E.g. "1 sitzt · 1 wackelt".
  final String summary;
  final List<Tip> tips;

  /// "aus Wettkonto · Ticket 48213-77"
  String get via => [origin.label, if (ticket.isNotEmpty) 'Ticket $ticket'].join(' · ');

  /// What it pays or paid; nothing once it is lost.
  int get payout => status == TipStatus.lost ? 0 : payoutCents;

  /// The only tip still undecided on a slip with several, else null.
  Tip? get lastOpenTip {
    if (status.settled || tips.length < 2) return null;
    final open = tips.where((tip) => !tip.status.settled).toList();
    return open.length == 1 ? open.single : null;
  }
}

/// A tip as it was read or typed, before it is stored. Mutable: the form edits it.
class DraftTip {
  DraftTip({
    this.home = '',
    this.away = '',
    this.kickoff,
    this.kickoffDate,
    this.market = '1x2',
    this.selection = '1',
    this.line,
    this.text = '',
    this.odds,
    this.fixture,
  });

  factory DraftTip.fromJson(Json json) => DraftTip(
    home: json['home'] as String,
    away: json['away'] as String,
    kickoff: _time(json['kickoff']),
    kickoffDate: _day(json['kickoff_date']),
    market: json['market'] as String,
    selection: json['selection'] as String?,
    line: _number(json['line']),
    text: json['text'] as String,
    odds: _number(json['odds']),
    fixture: json['fixture'] == null ? null : Fixture.fromJson(json['fixture'] as Json),
  );

  String home;
  String away;
  DateTime? kickoff;
  DateTime? kickoffDate;
  String market;
  String? selection;
  double? line;
  String text;

  /// NaN while something unreadable is typed.
  double? odds;

  /// The odds as typed in the form, null if untouched.
  String? typedOdds;
  Fixture? fixture;

  /// The picked match that [home] and [away] were filled in from, if any.
  Fixture? _namesFrom;

  /// Assign a match the user picked. Names from the slip stay as they are: the bet counts
  /// for their order, which may differ from the match.
  void pick(Fixture picked) {
    bool isOpen(String name, String? filledIn) => name.trim().isEmpty || name == filledIn;
    if (isOpen(home, _namesFrom?.home) || isOpen(away, _namesFrom?.away)) {
      home = picked.home;
      away = picked.away;
      _namesFrom = picked;
    }
    fixture = picked;
  }

  /// The time of the assigned match, else what was read or typed.
  DateTime? get start => fixture?.kickoff ?? kickoff;

  Json toJson() => {
    'home': home.trim(),
    'away': away.trim(),
    'kickoff': start?.toUtc().toIso8601String(),
    'kickoff_date': kickoffDate == null
        ? null
        : '${kickoffDate!.year.toString().padLeft(4, '0')}-'
              '${kickoffDate!.month.toString().padLeft(2, '0')}-'
              '${kickoffDate!.day.toString().padLeft(2, '0')}',
    'market': market,
    'selection': selection,
    'line': line,
    'text': text.trim(),
    'odds': odds,
    'fixture_id': fixture?.id,
  };
}

/// A slip before it is stored.
class DraftSlip {
  DraftSlip({
    this.name = '',
    this.bookmaker = '',
    this.ticket = '',
    this.origin = SlipOrigin.manual,
    this.stakeCents,
    this.payoutCents,
    this.supported = true,
    List<DraftTip>? tips,
  }) : tips = tips ?? [DraftTip()];

  factory DraftSlip.fromJson(Json json) => DraftSlip(
    bookmaker: json['bookmaker'] as String,
    ticket: json['ticket'] as String,
    supported: json['supported'] as bool,
    stakeCents: json['stake_cents'] as int?,
    payoutCents: json['payout_cents'] as int?,
    tips: [for (final tip in json['tips'] as List) DraftTip.fromJson(tip as Json)],
  );

  /// Sent with every try to store this draft, so that the server stores it only once.
  final String key = const Uuid().v4();

  String name;
  String bookmaker;
  String ticket;
  SlipOrigin origin;
  int? stakeCents;
  int? payoutCents;

  /// The amounts as typed in the form, null if untouched.
  String? typedStake;
  String? typedPayout;

  /// False for system bets and several bets on one slip.
  final bool supported;
  final List<DraftTip> tips;

  /// What still keeps it from being saved, in words; empty when it is complete.
  List<String> get missing => [
    if (tips.isEmpty) 'mindestens ein Tipp',
    if (tips.any((t) => t.home.trim().isEmpty || t.away.trim().isEmpty))
      'die Namen beider Teams',
    if (tips.any((t) => t.market == 'other' && t.text.trim().isEmpty))
      'die Beschreibung des anderen Tipps',
    if (tips.any((t) => t.odds != null && !(t.odds! >= 1)))
      'eine gültige Quote (oder keine)',
    if (stakeCents == null) 'der Einsatz',
    if (payoutCents == null) 'der mögliche Gewinn',
  ];

  Json toJson() => {
    'name': name.trim(),
    'bookmaker': bookmaker.trim(),
    'ticket': ticket.trim(),
    'origin': origin.name,
    'stake_cents': stakeCents,
    'payout_cents': payoutCents,
    'tips': [for (final tip in tips) tip.toJson()],
  };
}

class ChatMessage {
  const ChatMessage({
    required this.fromUser,
    required this.text,
    this.note = '',
    this.slips = const [],
  });

  factory ChatMessage.fromJson(Json json) => ChatMessage(
    fromUser: json['role'] == 'user',
    text: json['text'] as String,
    note: json['note'] as String,
    slips: [for (final slip in json['slips'] as List) Slip.fromJson(slip as Json)],
  );

  final bool fromUser;
  final String text;
  final String note;
  final List<Slip> slips;
}
