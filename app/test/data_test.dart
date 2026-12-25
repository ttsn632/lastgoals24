import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:lastgoals24/data/account_model.dart';
import 'package:lastgoals24/data/api.dart';
import 'package:lastgoals24/data/drawings.dart';
import 'package:lastgoals24/data/models.dart';
import 'package:lastgoals24/widgets/pen.dart';

import 'support.dart';

void main() {
  group('login', () {
    test('keeps the session and sends it along', () async {
      final server = FakeServer();
      server.answers['POST /api/app/account/login'] = (_) =>
          FakeServer.json({...server.account, 'session': 'abc_1-2'});
      final session = MemorySession();
      final account = accountFor(server, session: session);
      await account.logIn('token');
      expect(session.token, 'abc_1-2');
      expect(account.phase, AccountPhase.loggedIn);
      expect(server.body('POST /api/app/account/login'), {
        'token': 'token',
        'adult': true,
      });
      expect(server.requests.last.headers['Authorization'], 'Bearer abc_1-2');
    });

    test('ends when the server no longer knows the session', () async {
      final server = FakeServer();
      final session = MemorySession('old');
      final account = accountFor(server, session: session);
      await account.load();
      expect(account.loggedIn, isTrue);
      server.answers['GET /api/app/slips'] = (_) =>
          FakeServer.json({'detail': 'Bitte melde dich an.'}, 401);
      await expectLater(account.refresh(), throwsA(isA<ApiException>()));
      expect(account.phase, AccountPhase.loggedOut);
      expect(session.token, isNull);
    });

    test('tells a server without accounts from a missing connection', () async {
      final server = FakeServer();
      server.answers['GET /api/app/account'] = (_) =>
          FakeServer.json({'detail': 'Not Found'}, 404);
      final account = accountFor(server);
      await account.load();
      expect(account.phase, AccountPhase.disabled);

      server.answers['GET /api/app/account'] = (_) =>
          throw const SocketException('offline');
      await account.load();
      expect(account.phase, AccountPhase.offline);
      expect(account.problem, contains('Keine Verbindung'));
    });

    test('comes back by itself with the network', () async {
      final server = FakeServer(slips: [slipJson()]);
      server.answers['GET /api/app/account'] = (_) =>
          throw const SocketException('offline');
      final account = accountFor(server);
      await account.load();
      expect(account.phase, AccountPhase.offline);
      server.answers.clear();
      account.setActive(true); // looks at once, then regularly
      addTearDown(() => account.setActive(false));
      await expectLater(
        Stream.periodic(const Duration(milliseconds: 5), (_) => account.phase),
        emitsThrough(AccountPhase.loggedIn),
      );
      expect(account.slips, hasLength(1));
    });

    test('is not dropped when only the network fails', () async {
      final server = FakeServer(slips: [slipJson()]);
      final session = MemorySession('t');
      final account = accountFor(server, session: session);
      await account.load();
      server.answers['GET /api/app/slips'] = (_) =>
          throw const SocketException('offline');
      await expectLater(account.refresh(), throwsA(isA<ApiException>()));
      expect(account.loggedIn, isTrue);
      expect(account.slips, hasLength(1));
      expect(session.token, 't');
    });
  });

  test('errors of the server are shown, its English ones are not', () async {
    final server = FakeServer();
    final api = accountFor(server).api;
    server.answers['POST /api/app/slips/scan-text'] = (_) =>
        FakeServer.json({'detail': 'Dein Tageslimit von 15 ist erreicht.'}, 429);
    await expectLater(
      api.scanText('x'),
      throwsA(
        isA<ApiException>().having((e) => e.message, 'message', contains('Tageslimit')),
      ),
    );
    server.answers['POST /api/app/slips/scan-text'] = (_) =>
        FakeServer.json({'detail': 'Method Not Allowed'}, 405);
    await expectLater(
      api.scanText('x'),
      throwsA(
        isA<ApiException>().having((e) => e.message, 'message', contains('Screenshot')),
      ),
    );
    server.answers['GET /api/app/chat'] = (_) => http.Response('<html>Bad gateway', 502);
    await expectLater(
      api.chat(),
      throwsA(
        isA<ApiException>().having((e) => e.message, 'message', contains('später')),
      ),
    );
  });

  test('changed tips are news, own changes are not', () async {
    Json slip(String last) => slipJson(
      tips: [tipJson(1, 'A', 'B', '1', 'won'), tipJson(2, 'C', 'D', 'X', last)],
    );
    final server = FakeServer(slips: [slip('good')]);
    final account = accountFor(server);
    final news = <String>[];
    account.news.listen(news.add);
    await account.load();
    await account.refresh();
    server.slips = [slip('shaky')];
    await account.refresh();
    server.slips = [slip('good')];
    await account.refresh(quiet: true);
    await pumpEventQueue();
    expect(news, ['Kombi Boxing Day: C – D, X. Wackelt.']);
  });

  test('the last open game is news of its own', () async {
    Json slip(String first) => slipJson(
      tips: [tipJson(1, 'A', 'B', '1', first), tipJson(2, 'C', 'D', 'X', 'open')],
    );
    final server = FakeServer(slips: [slip('good')]);
    final account = accountFor(server);
    final news = <String>[];
    account.news.listen(news.add);
    await account.load();
    server.slips = [slip('won')];
    await account.refresh();
    await pumpEventQueue();
    expect(news, ['Kombi Boxing Day: nur noch ein Spiel offen, C – D']);
  });

  group('drawings', () {
    test('survive a restart and go with their slip', () async {
      final folder = tempFolder();
      final drawings = Drawings(folder);
      await drawings.load();
      await drawings.save(3, [
        Stroke(2, [1.04, 2, 3, 4]),
      ]);

      final again = Drawings(folder);
      await again.load();
      expect(again[3].single.color, 2);
      expect(again[3].single.points, [1.0, 2, 3, 4]);
      await again.remove(3);
      expect(folder.listSync(), isEmpty);
      expect(again[3], isEmpty);
    });

    test('a damaged file does not hide the others', () async {
      final folder = tempFolder();
      File('${folder.path}/1.json').writeAsStringSync('{');
      File('${folder.path}/2.json').writeAsStringSync('[{"c":1,"p":[1,2]}]');
      final drawings = Drawings(folder);
      await drawings.load();
      expect(drawings[1], isEmpty);
      expect(drawings[2], hasLength(1));
    });
  });

  group('pen', () {
    late List<int> saved;
    late PenController pen;

    setUp(() {
      saved = [];
      pen = PenController(const [], onChanged: (strokes) => saved.add(strokes.length));
    });

    void draw(Offset from, Offset to) {
      pen
        ..down(from)
        ..move(to)
        ..up();
    }

    test('draws, erases and takes back', () {
      pen.pickColor(1);
      draw(Offset.zero, const Offset(100, 0));
      draw(const Offset(0, 50), const Offset(100, 50));
      expect(pen.strokes.map((s) => s.color), [1, 1]);

      pen.toggle(PenTool.eraser);
      draw(const Offset(50, 48), const Offset(50, 47));
      expect(pen.strokes, hasLength(1));
      pen.undo();
      expect(pen.strokes, hasLength(2));
      pen
        ..undo()
        ..undo();
      expect(pen.strokes, isEmpty);
      expect(pen.canUndo, isFalse);
      expect(saved, [1, 2, 1, 2, 1, 0]);
    });

    test('an eraser that touches nothing changes nothing', () {
      pen.toggle(PenTool.pen);
      draw(Offset.zero, const Offset(20, 0));
      pen.toggle(PenTool.eraser);
      draw(const Offset(200, 200), const Offset(210, 200));
      expect(saved, [1]);
    });

    test('strokes of an earlier visit can be taken back', () {
      pen = PenController([
        Stroke(0, [1, 1]),
      ], onChanged: (strokes) => saved.add(strokes.length));
      pen.undo();
      expect(saved, [0]);
    });

    test('the same tool again puts it down', () {
      pen
        ..toggle(PenTool.pen)
        ..toggle(PenTool.pen);
      expect(pen.tool, PenTool.none);
    });
  });
}
