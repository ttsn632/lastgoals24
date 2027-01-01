import 'dart:async';
import 'dart:io';

import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:lastgoals24/data/account_model.dart';
import 'package:lastgoals24/data/api.dart';
import 'package:lastgoals24/data/drawings.dart';
import 'package:lastgoals24/data/models.dart';
import 'package:lastgoals24/data/originals.dart';
import 'package:lastgoals24/widgets/pen.dart';

import 'support.dart';

/// Without files, for tests with a fake clock.
class _NoDrawings extends Drawings {
  _NoDrawings() : super(Directory(''));

  @override
  Future<void> load() async {}
}

/// A phone whose key store cannot be used.
class _BrokenSession implements SessionStore {
  @override
  Future<String?> read() async => throw PlatformException(code: 'decrypt');

  @override
  Future<void> write(String? token) async => throw PlatformException(code: 'encrypt');
}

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

  group('a login that worked', () {
    late FakeServer server;

    setUp(() {
      server = FakeServer(slips: [slipJson()]);
      server.answers['POST /api/app/account/login'] = (_) =>
          FakeServer.json({...server.account, 'session': 'neu'});
    });

    test('stands even if the slips cannot be loaded', () async {
      server.answers['GET /api/app/slips'] = (_) =>
          throw const SocketException('offline');
      final session = MemorySession();
      final account = accountFor(server, session: session);
      await account.logIn('token');
      expect(account.phase, AccountPhase.offline);
      expect(session.token, 'neu');

      server.answers.remove('GET /api/app/slips');
      await account.load();
      expect(account.loggedIn, isTrue);
      expect(account.slips, hasLength(1));
      expect(
        server.requests.where((r) => r.url.path == '/api/app/account/login'),
        hasLength(1),
      );
    });

    test('shows nothing of the account before', () async {
      final account = accountFor(server);
      await account.load();
      server.answers['GET /api/app/slips'] = (_) => http.Response('', 503);
      await account.logIn('token');
      expect(account.phase, AccountPhase.offline);
      expect(account.slips, isEmpty);
      expect(account.account, isNull);
    });

    test('is not undone by late answers for the account before', () async {
      final session = MemorySession('alt');
      final account = accountFor(server, session: session);
      await account.load();
      final answer = Completer<http.Response>();
      server.answers['GET /api/app/slips'] = (request) =>
          request.headers['Authorization'] == 'Bearer alt'
          ? answer.future
          : FakeServer.json([slipJson(id: 9)]);
      final refresh = expectLater(account.refresh(), throwsA(isA<ApiException>()));
      await account.logIn('token');
      answer.complete(FakeServer.json({'detail': 'Bitte melde dich an.'}, 401));
      await refresh;
      expect(account.loggedIn, isTrue);
      expect(account.slips.single.id, 9);
      expect(session.token, 'neu');
    });

    test('lasts until the end where the phone cannot store it', () async {
      final account = accountFor(server, session: _BrokenSession());
      await account.logIn('token');
      expect(account.loggedIn, isTrue);
    });
  });

  group('a list that was on its way', () {
    late FakeServer server;
    late AccountModel account;
    late Completer<http.Response> answer;
    late Future<void> refresh;

    setUp(() async {
      server = FakeServer(slips: [slipJson()]);
      account = accountFor(server);
      await account.load();
      answer = Completer();
      server.answers['GET /api/app/slips'] = (_) => answer.future;
      refresh = account.refresh();
    });

    test('does not hide a new slip', () async {
      await account.add(DraftSlip());
      answer.complete(FakeServer.json([slipJson()]));
      await refresh;
      expect(account.slips.map((slip) => slip.id), [7, 1]);
    });

    test('is asked for again when the answer to a new slip got lost', () async {
      answer.complete(FakeServer.json([slipJson()]));
      await refresh;
      server.answers.remove('GET /api/app/slips');
      server.answers['POST /api/app/slips'] = (_) {
        server.slips = [slipJson(id: 7), slipJson()];
        throw http.ClientException('Connection closed while receiving data');
      };
      await expectLater(account.add(DraftSlip()), throwsA(isA<ApiException>()));
      await pumpEventQueue();
      expect(account.slips.map((slip) => slip.id), [7, 1]);
    });

    test('still tells what changed on the other slips after a failed save', () async {
      answer.complete(FakeServer.json([slipJson()]));
      await refresh;
      final news = <String>[];
      account.news.listen(news.add);
      server.answers['GET /api/app/slips'] = (_) => FakeServer.json([
        slipJson(id: 7),
        slipJson(tips: [tipJson(10, 'Arsenal', 'Chelsea', '1', 'lost')]),
      ]);
      server.answers['POST /api/app/slips'] = (_) =>
          throw http.ClientException('Connection closed while receiving data');
      await expectLater(account.add(DraftSlip()), throwsA(isA<ApiException>()));
      await pumpEventQueue();
      expect(news, [contains('Arsenal – Chelsea, 1.')]);
    });

    test('does not bring back a deleted slip', () async {
      server.answers['DELETE /api/app/slips/1'] = (_) => http.Response('', 204);
      await account.delete(1);
      answer.complete(FakeServer.json([slipJson()]));
      await refresh;
      expect(account.slips, isEmpty);
    });
  });

  group('on a slow network', () {
    late FakeServer server;
    late AccountModel account;

    setUp(() {
      server = FakeServer(slips: [slipJson(status: 'open')]);
      account = AccountModel(
        Api(
          baseUrl: Uri.parse('https://test'),
          store: MemorySession('t'),
          client: server.client,
        ),
        _NoDrawings(),
        Originals(Directory('')),
      );
    });

    Future<http.Response> after(int seconds, Object? body) =>
        Future.delayed(Duration(seconds: seconds), () => FakeServer.json(body));

    testWidgets('the app still connects by itself', (tester) async {
      server.answers['GET /api/app/account'] = (_) =>
          throw const SocketException('offline');
      await account.load();
      expect(account.phase, AccountPhase.offline);
      server.answers['GET /api/app/account'] = (_) => after(10, server.account);
      server.answers['GET /api/app/slips'] = (_) => after(10, server.slips);
      account.setActive(true);
      await tester.pump(const Duration(seconds: 10));
      await tester.pump(const Duration(seconds: 10));
      expect(account.loggedIn, isTrue);
      account.setActive(false);
      await tester.pump(const Duration(seconds: 20));
    });

    testWidgets('the slips still follow the matches', (tester) async {
      await account.load();
      server.answers['GET /api/app/slips'] = (_) => after(18, [slipJson(status: 'good')]);
      account.setActive(true);
      await tester.pump(const Duration(seconds: 15));
      await tester.pump(const Duration(seconds: 3));
      expect(account.slips.single.status, TipStatus.good);
      account.setActive(false);
      await tester.pump(const Duration(seconds: 20));
    });

    testWidgets('own changes do not become news', (tester) async {
      Json slip(String status) => slipJson(tips: [tipJson(1, 'A', 'B', '1', status)]);
      server.slips = [slip('open')];
      await account.load();
      final news = <String>[];
      account.news.listen(news.add);
      account.setActive(true);
      await tester.pump(const Duration(seconds: 10));
      server.answers['GET /api/app/slips'] = (_) => after(10, [slip('won')]);
      final refresh = account.refresh(quiet: true);
      await tester.pump(const Duration(seconds: 5));
      await tester.pump(const Duration(seconds: 5));
      await refresh;
      expect(account.slips.single.tips.single.status, TipStatus.won);
      expect(news, isEmpty);
      account.setActive(false);
      await tester.pump(const Duration(seconds: 20));
    });
  });

  group('the start gets past', () {
    test('a session that cannot be read', () async {
      final account = accountFor(FakeServer(email: null), session: _BrokenSession());
      await account.load();
      expect(account.phase, AccountPhase.loggedOut);
    });

    test('drawings that cannot be read', () async {
      final file = File('${tempFolder().path}/file')..writeAsStringSync('');
      final folder = Directory('${file.path}/drawings');
      final account = accountFor(FakeServer(), folder: folder);
      await account.load();
      expect(account.loggedIn, isTrue);
    });

    test('an answer it does not understand', () async {
      final server = FakeServer();
      server.answers['GET /api/app/slips'] = (_) => FakeServer.json([
        {'id': 'eins'},
      ]);
      final account = accountFor(server);
      await account.load();
      expect(account.phase, AccountPhase.offline);
      expect(account.problem, contains('Unerwartete Antwort'));
    });

    test('a slip of unknown origin', () async {
      final account = accountFor(FakeServer(slips: [slipJson(origin: 'fax')]));
      await account.load();
      expect(account.slips.single.origin, SlipOrigin.unknown);
    });
  });

  group('the import from a bookmaker', () {
    const probe = 'POST /api/app/slips/scan-text';
    late FakeServer server;
    late AccountModel account;

    setUp(() {
      server = FakeServer(slips: [slipJson()]);
      account = accountFor(server);
    });

    int asked() =>
        server.requests.where((r) => '${r.method} ${r.url.path}' == probe).length;

    void status(int code) =>
        server.answers[probe] = (_) => FakeServer.json({'detail': 'x'}, code);

    test('is offered if the server refuses only the empty text', () async {
      status(422);
      await account.load();
      await pumpEventQueue();
      expect(account.importsFromBookmaker, isTrue);
      expect(server.body(probe), {'text': ''});
      await account.refresh();
      await pumpEventQueue();
      expect(asked(), 1);
    });

    for (final code in [404, 405]) {
      test('is not offered after $code', () async {
        status(code);
        await account.load();
        await pumpEventQueue();
        await account.refresh();
        await pumpEventQueue();
        expect(account.importsFromBookmaker, isFalse);
        expect(asked(), 1);
      });
    }

    test('is asked for again after an unclear answer', () async {
      status(503);
      await account.load();
      await pumpEventQueue();
      expect(account.importsFromBookmaker, isFalse);
      status(422);
      await account.refresh();
      await pumpEventQueue();
      expect(account.importsFromBookmaker, isTrue);
    });

    test('is not asked for while the server cannot read slips', () async {
      status(503);
      server.scanAvailable = false;
      await account.load();
      await pumpEventQueue();
      await account.refresh();
      await pumpEventQueue();
      expect(account.importsFromBookmaker, isFalse);
      expect(asked(), 0);
    });

    test('never holds up the slips', () async {
      server.answers[probe] = (_) => Completer<http.Response>().future;
      await account.load();
      expect(account.slips, hasLength(1));
      expect(account.importsFromBookmaker, isFalse);
    });

    test('notices a lost session', () async {
      status(401);
      await account.load();
      await pumpEventQueue();
      expect(account.phase, AccountPhase.loggedOut);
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
        isA<ApiException>().having((e) => e.message, 'message', contains('später')),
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

  group('originals', () {
    final image = Uint8List.fromList([1, 2, 3]);
    late FakeServer server;
    late Directory folder;
    late AccountModel account;

    setUp(() async {
      server = FakeServer(slips: [slipJson(), slipJson(id: 2)]);
      server.answers['DELETE /api/app/slips/1'] = (_) => http.Response('', 204);
      folder = tempFolder();
      account = accountFor(server, originals: folder);
      await account.load();
      await account.originals.save(server.email!, 1, image);
      await account.originals.save(server.email!, 2, image);
    });

    List<String> files() => [
      for (final file in folder.listSync(recursive: true).whereType<File>())
        file.uri.pathSegments.last,
    ]..sort();

    void allowLogin() {
      server.answers['POST /api/app/account/logout'] = (_) => http.Response('', 204);
      server.answers['POST /api/app/account/login'] = (_) =>
          FakeServer.json({...server.account, 'session': 'neu'});
    }

    test('are kept with the slip they were read from, and survive a restart', () async {
      final slip = await account.add(DraftSlip(), original: Uint8List.fromList([7]));
      expect(slip.id, 7);
      expect(await Originals(folder).read(server.email!, 7), [7]);
      expect(files(), ['1', '2', '7']);
    });

    test('never go to the server with the slip', () async {
      await account.add(DraftSlip(), original: image);
      final sent = server.body('POST /api/app/slips')! as Json;
      expect(sent.keys, DraftSlip().toJson().keys);
    });

    test('are not stored without a picture or without a slip', () async {
      await account.add(DraftSlip());
      server.answers['POST /api/app/slips'] = (_) => http.Response('', 503);
      await expectLater(
        account.add(DraftSlip(), original: image),
        throwsA(isA<ApiException>()),
      );
      expect(files(), ['1', '2']);
      expect(await account.original(7), isNull);
    });

    test('are stored when saving works at the second try', () async {
      final draft = DraftSlip();
      server.answers['POST /api/app/slips'] = (_) =>
          throw http.ClientException('Connection closed while receiving data');
      await expectLater(
        account.add(draft, original: image),
        throwsA(isA<ApiException>()),
      );
      server.answers.remove('POST /api/app/slips');
      await account.add(draft, original: image);
      expect(await account.original(7), image);
    });

    test('go with their slip', () async {
      await account.delete(1);
      expect(files(), ['2']);
    });

    test('stay when the slip could not be deleted', () async {
      server.answers['DELETE /api/app/slips/1'] = (_) => http.Response('', 503);
      await expectLater(account.delete(1), throwsA(isA<ApiException>()));
      await pumpEventQueue();
      expect(files(), ['1', '2']);
    });

    test('go when the answer to deleting the slip got lost', () async {
      server.answers['DELETE /api/app/slips/1'] = (_) {
        server.slips = [slipJson(id: 2)];
        throw http.ClientException('Connection closed while receiving data');
      };
      await expectLater(account.delete(1), throwsA(isA<ApiException>()));
      await pumpEventQueue();
      expect(account.slips.single.id, 2);
      expect(await account.original(1), isNull);
      expect(files(), ['2']);
    });

    test('stay after logging out and go with the account', () async {
      allowLogin();
      server.answers['DELETE /api/app/account'] = (_) => http.Response('', 204);
      await account.logOut();
      await account.logIn('token');
      expect(await account.original(1), image);
      expect(files(), ['1', '2']);
      await account.deleteAccount();
      expect(files(), isEmpty);
    });

    test('go when the slip was deleted elsewhere while the app was closed', () async {
      server.slips = [slipJson(id: 2)];
      final again = accountFor(server, originals: folder);
      await again.load();
      expect(await again.original(1), isNull);
      expect(await again.original(2), image);
      expect(files(), ['2']);
    });

    test('of a new slip survive a list that was on its way', () async {
      final answer = Completer<http.Response>();
      server.answers['GET /api/app/slips'] = (_) => answer.future;
      final refresh = account.refresh();
      await account.add(DraftSlip(), original: image);
      answer.complete(FakeServer.json(<Json>[]));
      await refresh;
      expect(await account.original(7), image);
      expect(files(), ['1', '2', '7']);
    });

    test('of two accounts on one phone are kept apart', () async {
      allowLogin();
      server.answers['DELETE /api/app/account'] = (_) => http.Response('', 204);
      final mine = server.slips;
      await account.logOut();
      server
        ..email = 'du@example.com'
        ..slips = [];
      await account.logIn('token');
      expect(await account.original(1), isNull);
      await account.add(DraftSlip(), original: image);
      expect(files(), ['1', '2', '7']);
      await account.deleteAccount();
      expect(files(), ['1', '2']);

      server
        ..email = ' Ich@Example.com'
        ..slips = mine;
      await account.logIn('token');
      expect(await account.original(1), image);
    });

    test('go when the answer to deleting the account got lost', () async {
      server.answers['DELETE /api/app/account'] = (_) =>
          throw http.ClientException('Connection closed while receiving data');
      await expectLater(account.deleteAccount(), throwsA(isA<ApiException>()));
      expect(files(), isEmpty);
    });

    test('stay when the account could not be deleted', () async {
      server.answers['DELETE /api/app/account'] = (_) => http.Response('', 503);
      await expectLater(account.deleteAccount(), throwsA(isA<ApiException>()));
      expect(await account.original(1), image);
      expect(files(), ['1', '2']);
    });

    test('stay when the session is lost', () async {
      server.answers['GET /api/app/slips'] = (_) => http.Response('', 401);
      await expectLater(account.refresh(), throwsA(isA<ApiException>()));
      expect(account.phase, AccountPhase.loggedOut);
      expect(await account.originals.read(server.email!, 1), image);
      expect(files(), ['1', '2']);
    });

    test('that cannot be stored do not cost the slip', () async {
      final file = File('${folder.path}/file')..writeAsStringSync('');
      final broken = accountFor(server, originals: Directory('${file.path}/originals'));
      await broken.load();
      final slip = await broken.add(DraftSlip(), original: image);
      expect(broken.slip(slip.id), isNotNull);
      expect(await broken.original(slip.id), isNull);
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
        ..down(1, from)
        ..move(1, to)
        ..up(1);
    }

    test('ignores a second finger until the first is lifted', () {
      pen
        ..toggle(PenTool.pen)
        ..down(1, Offset.zero)
        ..down(2, const Offset(200, 200))
        ..move(2, const Offset(210, 200))
        ..up(2)
        ..move(1, const Offset(20, 0))
        ..up(1);
      expect(pen.strokes.single.points, [0, 0, 20, 0]);
      expect(saved, [1]);
      draw(const Offset(50, 50), const Offset(60, 50));
      expect(pen.strokes, hasLength(2));
    });

    test('draws again after the tool was put down in the middle of a stroke', () {
      pen
        ..toggle(PenTool.pen)
        ..down(1, Offset.zero)
        ..toggle(PenTool.pen)
        ..toggle(PenTool.pen);
      draw(const Offset(50, 50), const Offset(60, 50));
      expect(pen.strokes, hasLength(2));
      expect(saved, [1, 2]);
    });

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
