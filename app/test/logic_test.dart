import 'package:flutter_test/flutter_test.dart';
import 'package:lastgoals24/data/models.dart';
import 'package:lastgoals24/logic/bookmakers.dart';
import 'package:lastgoals24/logic/format.dart';
import 'package:lastgoals24/logic/login_link.dart';
import 'package:lastgoals24/logic/slip_text.dart';
import 'package:lastgoals24/widgets/paper_slip.dart';

import 'support.dart';

const slipPage = '''
Meine Wetten
Ticket 48213-77
26.12.2026 12:58
Kombiwette · 3 Auswahlen
Arsenal – Chelsea
Endergebnis: 1
1,85
Einsatz 10,00 €
Mögl. Gewinn 50,90 €''';

void main() {
  group('amounts', () {
    test('are written the German way', () {
      expect(euros(5090), '50,90 €');
      expect(euros(123456789), '1.234.567,89 €');
      expect(euros(0), '0,00 €');
    });

    test('are read in German and English style', () {
      expect(parseNumber('1.234,50 €'), 1234.5);
      expect(parseNumber('1.85'), 1.85);
      expect(parseNumber('1.000'), 1000);
      expect(parseNumber('zehn'), isNull);
      expect(parseNumber(''), isNull);
      expect(parseNumber('-5'), isNull);
    });

    test('odds may have three decimals', () {
      expect(parseOdds('1.833'), 1.833);
      expect(parseOdds(' 1,833 '), 1.833);
      expect(parseOdds('12'), 12);
      for (final bad in ['1.234,50', '1.2.3', '1,', 'zwei', '']) {
        expect(parseOdds(bad), isNull, reason: bad);
      }
      for (final (odds, text) in [
        (1.833, '1,833'),
        (1.85, '1,85'),
        (2.0, '2,00'),
        (1500.0, '1500,00'),
      ]) {
        expect(oddsText(odds), text);
        expect(parseOdds(text), odds);
      }
    });
  });

  test('kickoffs show the day unless it is today', () {
    final time = DateTime(2026, 12, 26, 18, 30);
    expect(when(time, now: DateTime(2026, 12, 26, 9)), '18:30');
    expect(when(time, now: DateTime(2026, 12, 25, 9)), 'Sa 26.12. 18:30');
  });

  test('a tip shows minute, half-time or the end', () {
    String at(String status, {int? minute, int? added}) => tipClock(
      Tip.fromJson(
        tipJson(
          1,
          'A',
          'B',
          '1',
          'good',
          fixture: fixtureJson('m', status)
            ..['minute'] = minute
            ..['added_time'] = added,
        ),
      ),
    );
    expect(at('first_half', minute: 45, added: 2), "45+2'");
    expect(at('second_half', minute: 61), "61'");
    expect(at('half_time'), 'HZ');
    expect(at('finished'), 'Ende');
    expect(at('live'), 'live');
  });

  group('the page of a bookmaker', () {
    test('is understood from iOS and Android', () {
      const plain = r'{"login":false,"text":"a\nb \"c\""}';
      const quoted = r'"{\"login\":false,\"text\":\"a\\nb \\\"c\\\"\"}"';
      for (final result in [plain, quoted]) {
        final page = PageText.fromJavaScript(result);
        expect(page.login, isFalse);
        expect(page.text, 'a\nb "c"');
      }
    });

    PageText page(String text, {bool login = false}) =>
        PageText(login: login, text: text);

    test('shows a slip or not', () {
      expect(page(slipPage).showsSlip, isTrue);
      expect(page('Willkommen\nJetzt anmelden').showsSlip, isFalse);
      expect(page('Arsenal – Chelsea 1,85 2,10 4,00').showsSlip, isFalse);
      expect(page(slipPage, login: true).showsSlip, isFalse);
      expect(page(slipPage, login: true).mayShowSlip, isFalse);
      expect(page('Tipp 1\nBetrag 5,00').mayShowSlip, isTrue); // unknown wording
      expect(page('Einloggen und abgegebene Wetten aufrufen').mayShowSlip, isFalse);
    });

    test('loses customer data before it is sent', () {
      final text = page('''
Kundennummer: 123456
Guthaben
120,50 €
Mein Kontostand 99,00 €
max@example.com
DE89 3704 0044 0532 0130 00
$slipPage''').cleaned;
      for (final secret in ['123456', '120,50', '99,00', 'max@', '3704']) {
        expect(text, isNot(contains(secret)));
      }
      for (final line in slipPage.split('\n')) {
        expect(text, contains(line));
      }
    });

    test('loses customer data in all common wordings', () {
      for (final line in [
        'Aktueller Kontostand 99,00 €',
        'Ihre Kundennummer 123',
        'Meine Kundennummer: 123',
        'Kunden Nr. 123456',
        'Konto Nr. 5',
        'Kunde: 123456',
        'Name: Max Muster',
        'Max M. · Kundennummer: 123',
        'Max M. Kundennummer: 123',
        'Max M. · Guthaben 120,50 €',
        'Verfügbares Guthaben: 5,00 €',
        'Bonusguthaben 5,00 €',
        'Wettkonto: 123',
      ]) {
        expect(page('$line\n$slipPage').cleaned, slipPage, reason: line);
      }
      for (final label in [
        'Ihre Kundennummer:',
        'Anschrift',
        'Wohnort:',
        'Kunden Nr.:',
        'Kunde:',
        'Name',
        'Max M. · Kundennummer:',
      ]) {
        expect(page('$label\ngeheim\n$slipPage').cleaned, slipPage, reason: label);
      }
    });

    test('loses the balance next to its label, on one line or two', () {
      for (final balance in [
        'Aktueller Kontostand\n99,00 €',
        'Guthaben\n€\n120,50',
        'Guthaben\n120,50\nEUR',
        'Guthaben (EUR)\n120,50',
        'Guthaben (EUR)\n1.120,50',
        'Guthaben\n120,50  €',
        'Kontostand:\r\n\r\n99,00 €',
        '120,50 €\nGuthaben',
        '120,50\n€\nGuthaben',
        '120,50 € Guthaben',
        'Benutzer\nKontostand\n99,00 €',
      ]) {
        expect(page('$balance\n$slipPage').cleaned, slipPage, reason: balance);
      }
      expect(page('120,50 €\nGuthaben\nMeine Wetten').cleaned, 'Meine Wetten');
    });

    test('a label takes only its own value', () {
      for (final (text, expected) in [
        ('Guthaben\nArsenal – Chelsea', 'Arsenal – Chelsea'),
        ('Verfügbar\nArsenal', 'Arsenal'),
        ('Guthaben\nTicket 48213-77', 'Ticket 48213-77'),
        ('Kundennummer\nTicket 48213-77', 'Ticket 48213-77'),
        ('Name\nArsenal – Chelsea', 'Arsenal – Chelsea'),
        ('Benutzer\nGewinn 50,90 €', 'Gewinn 50,90 €'),
        ('Ticketnummer\n48213\nGuthaben', 'Ticketnummer\n48213'),
        ('Einsatz\n10,00 €\nGuthaben', 'Einsatz\n10,00 €'),
        ('Einsatz\n10,00 €\nKontostand\n99,00 €', 'Einsatz\n10,00 €'),
        ('Einsatz (EUR)\n10,00\nGuthaben', 'Einsatz (EUR)\n10,00'),
        ('Tipp 1\n1,85\nGuthaben\nEinsatz\n10,00 €', 'Tipp 1\n1,85\nEinsatz\n10,00 €'),
        ('120,50 € Guthaben\n10,00 €\nEinsatz', '10,00 €\nEinsatz'),
      ]) {
        expect(page(text).cleaned, expected, reason: text);
      }
    });

    test('loses postcode and town, but not the line after them', () {
      for (final line in [
        '61231 Bad Nauheim',
        '1010 Wien',
        'D-61231 Bad Nauheim',
        'A-1010 Wien',
        '3100 St. Pölten',
        '15230 Frankfurt (Oder)',
        '76530 Baden-Baden',
        '18055 Rostock',
        '35435 Wettenberg',
        '91443 Scheinfeld',
        '60311 Frankfurt/Main',
        '06108 Halle/Saale',
        '61231 Bad Nauheim, Deutschland',
        '48213 Bodø/Glimt',
      ]) {
        expect(page('$line\n$slipPage').cleaned, slipPage, reason: line);
      }
    });

    test('keeps everything that belongs to the slip', () {
      const lines = [
        'Mein Einsatz: 10,00 €',
        'Einsatz (Bonusguthaben): 10,00 €',
        'Gesamteinsatz 10,00 €',
        'Gesamtquote 5,09',
        'Auszahlung: 50,90 €',
        'Ticketnummer: 367374',
        'Ticket-Nr. 367374',
        'Wettschein Nr. 5',
        'Schein-ID 48213',
        'Union Berlin – Hertha BSC',
        'Bodø/Glimt – Molde',
        'Ibanez trifft',
        '48213 Kombi',
        '48213 Einzelwette',
        '48213 System-Wette',
        '1000 EUR',
        '1899 Hoffenheim',
        '1860 München',
        '1846 Ulm',
        '4711 Bayern - Dortmund',
        '48213 Arsenal 1,85',
        '48213 Arsenal 2:1',
      ];
      expect(page(lines.join('\n')).cleaned, lines.join('\n'));
    });

    test('is cut at the limit of the server', () {
      expect(page('Tipp 1\n' * 9000).cleaned.length, maxTextLength);
    });
  });

  test('companies have one name, whatever the slip says', () {
    expect(bookmakerLabel('TIPICO'), 'Tipico');
    expect(bookmakerLabel('Tipico Sportwetten'), 'Tipico');
    expect(bookmakerLabel(''), 'Wettbüro');
    expect(bookmakerLabel('Wettbüro/Papierschein'), 'Wettbüro');
    expect(bookmakerLabel('ODDSET'), 'Oddset');
    expect(bookmakerLabel(' Admiral '), 'Admiral');
  });

  test('typed addresses are opened encrypted only', () {
    expect(parseAddress('www.admiral.at').toString(), 'https://www.admiral.at');
    expect(parseAddress('http://admiral.at/x').toString(), 'https://admiral.at/x');
    for (final bad in [
      '',
      'admiral',
      'javascript:alert(1)',
      'a b.de',
      'https://u:p@a.de',
    ]) {
      expect(parseAddress(bad), isNull, reason: bad);
    }
    expect(nameFromHost('www.admiral.at'), 'Admiral');
  });

  test('every company opens over https', () {
    for (final bookmaker in bookmakers) {
      expect(Uri.parse(bookmaker.url).scheme, 'https');
    }
  });

  test('a login token comes from the link or is typed', () {
    const host = 'lastgoals24.com';
    const token = 'abc-DEF_1234567890';
    String? link(String text) => tokenFromLink(Uri.parse(text), host: host);
    expect(link('https://$host/app/login?token=$token'), token);
    expect(link('https://evil.com/app/login?token=$token'), isNull);
    expect(link('https://$host/?token=$token'), isNull);
    expect(link('https://$host/app/login'), isNull);
    expect(tokenFromInput(' https://$host/app/login?token=$token\n', host: host), token);
    expect(tokenFromInput(token, host: host), token);
    expect(tokenFromInput('hallo du', host: host), isNull);
  });

  test('a draft says what is missing', () {
    final draft = DraftSlip();
    expect(draft.missing, hasLength(3));
    draft
      ..stakeCents = 1000
      ..payoutCents = 5090;
    draft.tips.single
      ..home = 'A'
      ..away = 'B';
    expect(draft.missing, isEmpty);
    draft.tips.single.odds = double.nan;
    expect(draft.missing, ['eine gültige Quote (oder keine)']);
  });

  test('a draft goes to the server as it came', () {
    final body = DraftSlip.fromJson(draftJson).toJson();
    final tip = (body['tips'] as List).single as Json;
    expect(tip['kickoff_date'], '2026-12-26');
    expect(tip['kickoff'], isNull);
    expect((tip['market'], tip['selection'], tip['line']), ('over_under', 'over', 2.5));
    expect(body['stake_cents'], 1000);
  });

  test('the note on the paper follows the slip', () {
    Slip slip(List<String> states, String status, {String note = ''}) => Slip.fromJson(
      slipJson(
        status: status,
        tips: [
          for (final (i, state) in states.indexed)
            tipJson(i, 'A', 'B', '1', state, note: note),
        ],
      ),
    );
    expect(scribble(slip(['won', 'won'], 'won')), 'Gewonnen!');
    expect(scribble(slip(['won', 'lost'], 'lost')), 'leider verloren');
    expect(scribble(slip(['won', 'open'], 'good')), 'nur noch 1 Spiel!');
    expect(
      scribble(slip(['shaky', 'open'], 'shaky', note: 'noch 2 Tore nötig')),
      'noch 2 Tore!',
    );
    expect(scribble(slip(['open', 'open'], 'open')), '');
    expect(scribble(slip(['open'], 'open')), '');
  });
}
