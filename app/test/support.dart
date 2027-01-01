import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:lastgoals24/app.dart';
import 'package:lastgoals24/data/account_model.dart';
import 'package:lastgoals24/data/api.dart';
import 'package:lastgoals24/data/drawings.dart';
import 'package:lastgoals24/data/models.dart';
import 'package:lastgoals24/data/originals.dart';
import 'package:lastgoals24/data/push.dart';
import 'package:shared_preferences/shared_preferences.dart';

class MemorySession implements SessionStore {
  MemorySession([this.token]);

  String? token;

  @override
  Future<String?> read() async => token;

  @override
  Future<void> write(String? token) async => this.token = token;
}

Json fixtureJson(String id, String status, [int home = 0, int away = 0]) => {
  'id': id,
  'home': 'Heim $id',
  'away': 'Gast $id',
  'league': 'pl',
  'kickoff': '2026-12-26T15:00:00Z',
  'status': status,
  'minute': status == 'second_half' ? 61 : null,
  'added_time': null,
  'score': {'home': home, 'away': away},
};

Json tipJson(
  int id,
  String home,
  String away,
  String label,
  String status, {
  String note = '',
  double? odds = 1.85,
  Json? fixture,
}) => {
  'id': id,
  'home': home,
  'away': away,
  'kickoff': '2026-12-26T15:00:00Z',
  'kickoff_date': null,
  'label': label,
  'odds': odds,
  'status': status,
  'note': note,
  'manual': false,
  'fixture': fixture,
};

Json slipJson({
  int id = 1,
  String name = 'Kombi Boxing Day',
  String bookmaker = 'Tipico',
  String origin = 'account',
  String ticket = '',
  String status = 'shaky',
  int stake = 1000,
  int payout = 5090,
  List<Json>? tips,
}) => {
  'id': id,
  'name': name,
  'bookmaker': bookmaker,
  'origin': origin,
  'ticket': ticket,
  'created_at': '2026-12-26T11:58:00Z',
  'stake_cents': stake,
  'payout_cents': payout,
  'status': status,
  'summary': '1 sitzt · 1 wackelt · 1 noch nicht angefangen',
  'tips':
      tips ??
      [
        tipJson(
          id * 10,
          'Arsenal',
          'Chelsea',
          '1',
          'won',
          fixture: fixtureJson('m1', 'finished', 2),
        ),
        tipJson(
          id * 10 + 1,
          'Liverpool',
          'Everton',
          'Über 2,5',
          'shaky',
          note: 'noch 1 Tor nötig',
          odds: 1.6,
          fixture: fixtureJson('m2', 'second_half', 1, 1),
        ),
        tipJson(
          id * 10 + 2,
          'Man City',
          'Tottenham',
          'Beide treffen',
          'open',
          odds: 1.72,
          fixture: fixtureJson('m3', 'scheduled'),
        ),
      ],
};

const draftJson = {
  'bookmaker': 'Wettbüro/Papierschein',
  'ticket': '48213-77',
  'supported': true,
  'stake_cents': 1000,
  'payout_cents': 5090,
  'tips': [
    {
      'home': 'ARSENAL',
      'away': 'CHELSEA',
      'kickoff': null,
      'kickoff_date': '2026-12-26',
      'market': 'over_under',
      'selection': 'over',
      'line': 2.5,
      'text': '',
      'odds': 1.85,
      'fixture': null,
    },
  ],
};

/// The server, as far as a test needs it; keeps the requests.
class FakeServer {
  FakeServer({this.email = 'ich@example.com', this.slips = const []});

  String? email;
  List<Json> slips;
  bool scanAvailable = true;
  final requests = <http.Request>[];

  /// Answers for "METHOD /path" that replace the usual ones.
  final answers = <String, FutureOr<http.Response> Function(http.Request request)>{};

  static http.Response json(
    Object? body, [
    int status = 200,
    Map<String, String>? headers,
  ]) => http.Response.bytes(
    utf8.encode(jsonEncode(body)),
    status,
    headers: {'content-type': 'application/json', ...?headers},
  );

  http.Client get client => MockClient((request) async {
    requests.add(request);
    final key = '${request.method} ${request.url.path}';
    final answer = answers[key];
    if (answer != null) return answer(request);
    return switch (key) {
      'GET /api/app/account' => json(account),
      'GET /api/app/slips' => json(slips),
      'GET /api/app/chat' => json(<Object>[]),
      'POST /api/app/slips' => json(slipJson(id: 7), 201),
      _ => json({'detail': 'Not Found'}, 404),
    };
  });

  Json get account => {
    'email': email,
    'scan': {'available': scanAvailable, 'left_today': 15},
    'chat': {'available': true, 'left_today': 30},
    'bookmakers': ['Tipico', 'bet365', 'Wettbüro/Papierschein'],
  };

  Object? body(String key) =>
      jsonDecode(requests.lastWhere((r) => '${r.method} ${r.url.path}' == key).body);
}

Directory tempFolder() {
  final folder = Directory.systemTemp.createTempSync('lg24');
  addTearDown(() => folder.deleteSync(recursive: true));
  return folder;
}

AccountModel accountFor(
  FakeServer server, {
  SessionStore? session,
  Directory? folder,
  Directory? originals,
}) => AccountModel(
  Api(
    baseUrl: Uri.parse('https://test'),
    store: session ?? MemorySession('token'),
    client: server.client,
  ),
  Drawings(folder ?? tempFolder()),
  Originals(originals ?? tempFolder()),
);

/// A loaded account for a widget test. Files need real time, so it is made outside of the
/// test's fake clock.
Future<AccountModel> loadedAccount(
  WidgetTester tester,
  FakeServer server, {
  Map<int, List<Stroke>> drawings = const {},
  Map<int, Uint8List> originals = const {},
}) async => (await tester.runAsync(() async {
  final account = accountFor(server);
  await account.load();
  for (final MapEntry(:key, :value) in drawings.entries) {
    await account.drawings.save(key, value);
  }
  for (final MapEntry(:key, :value) in originals.entries) {
    await account.originals.save(server.email!, key, value);
  }
  await pumpEventQueue(); // the question for the text import
  return account;
}))!;

/// Real fonts, so that texts take the space they take on a phone.
Future<void> loadFonts() async {
  for (final (family, files) in [
    ('Inter', ['Inter']),
    ('Caveat', ['Caveat']),
    ('IBMPlexMono', ['IBMPlexMono-Regular', 'IBMPlexMono-SemiBold']),
  ]) {
    final loader = FontLoader(family);
    for (final file in files) {
      loader.addFont(rootBundle.load('assets/fonts/$file.ttf'));
    }
    await loader.load();
  }
  final icons = FontLoader('MaterialIcons')
    ..addFont(rootBundle.load('fonts/MaterialIcons-Regular.otf'));
  await icons.load();
}

/// Show [home] inside the app on a phone of 390 x 844 points.
Future<void> pumpApp(
  WidgetTester tester,
  AccountModel account,
  Widget home, {
  Size size = const Size(390, 844),
  bool settle = true,
}) async {
  tester.view
    ..physicalSize = size * 2
    ..devicePixelRatio = 2;
  addTearDown(tester.view.reset);
  SharedPreferences.setMockInitialValues({});
  final prefs = await SharedPreferences.getInstance();
  await tester.runAsync(loadFonts);
  await tester.pumpWidget(
    Lastgoals24App(account: account, push: Push(prefs), prefs: prefs, home: home),
  );
  if (settle) await tester.pumpAndSettle();
}
