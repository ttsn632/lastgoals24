import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/semantics.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:image/image.dart' as img;
import 'package:lastgoals24/app.dart';
import 'package:lastgoals24/data/account_model.dart';
import 'package:lastgoals24/data/models.dart';
import 'package:lastgoals24/screens/age_gate.dart';
import 'package:lastgoals24/screens/assistant_tab.dart';
import 'package:lastgoals24/screens/bookmaker_picker.dart';
import 'package:lastgoals24/screens/draft_screen.dart';
import 'package:lastgoals24/screens/login.dart';
import 'package:lastgoals24/screens/settings.dart';
import 'package:lastgoals24/screens/slip_detail.dart';
import 'package:lastgoals24/screens/slips_tab.dart';
import 'package:lastgoals24/widgets/common.dart';
import 'package:lastgoals24/widgets/original_view.dart';
import 'package:lastgoals24/widgets/paper_slip.dart';

import 'support.dart';

void main() {
  final slips = [
    slipJson(id: 1, ticket: '48213-77'),
    slipJson(
      id: 2,
      name: 'Kombi Süper Lig',
      bookmaker: 'bet365',
      payout: 7400,
      stake: 500,
    ),
    slipJson(
      id: 3,
      name: 'Einzel Bayern Sieg',
      bookmaker: '',
      status: 'won',
      payout: 1740,
    ),
  ];

  testWidgets('the list has totals and filters', (tester) async {
    final account = await loadedAccount(tester, FakeServer(slips: slips));
    await pumpApp(tester, account, const SlipsTab());

    expect(find.text('15,00 €'), findsOneWidget); // open stakes
    expect(find.text('124,90 €'), findsOneWidget); // possible
    expect(find.byType(SlipCard), findsNWidgets(2));

    await tester.tap(find.text('bet365 · 1'));
    await tester.pumpAndSettle();
    expect(find.text('Kombi Süper Lig'), findsOneWidget);
    expect(find.text('Kombi Boxing Day'), findsNothing);

    await tester.tap(find.text('Gewonnen'));
    await tester.pumpAndSettle();
    expect(find.text('Einzel Bayern Sieg'), findsOneWidget);
    expect(find.text('Wettbüro'), findsOneWidget);
    expect(find.text('Storniert'), findsNothing); // no such slip, no tab
  });

  testWidgets('the import from a bookmaker shows once the server has it', (tester) async {
    for (final (status, shown) in [(405, findsNothing), (422, findsOneWidget)]) {
      final server = FakeServer();
      server.answers['POST /api/app/slips/scan-text'] = (_) =>
          FakeServer.json({'detail': 'x'}, status);
      final account = await loadedAccount(tester, server);
      await pumpApp(tester, account, const SlipsTab());
      expect(find.text('Noch keine Scheine'), findsOneWidget);
      expect(find.textContaining('Wettkonto'), shown);

      await tester.tap(find.text('+ Schein hinzufügen'));
      await tester.pumpAndSettle();
      expect(find.text('Aus Wettkonto importieren'), shown);
      for (final way in [
        'Papierschein scannen',
        'Foto oder Screenshot',
        'Datei wählen',
        'Von Hand eintragen',
      ]) {
        expect(find.text(way), findsOneWidget);
      }
      await tester.pumpWidget(const SizedBox());
    }
  });

  testWidgets('the settings show what is left today, and no push', (tester) async {
    final server = FakeServer();
    final account = await loadedAccount(tester, server);
    server.answers['GET /api/app/account'] = (_) => FakeServer.json({
      ...server.account,
      'chat': {'available': true, 'left_today': 20},
    });
    await pumpApp(tester, account, const SettingsScreen());
    expect(find.textContaining('20 Fragen'), findsOneWidget);
    expect(find.text('Bei Wettanbietern abmelden'), findsOneWidget);
    expect(find.text('Benachrichtigungen'), findsNothing);
  });

  Future<void> startApp(WidgetTester tester, FakeServer server) async {
    const links = EventChannel('com.llfbandit.app_links/events');
    tester.binding.defaultBinaryMessenger.setMockStreamHandler(
      links,
      MockStreamHandler.inline(onListen: (_, _) {}),
    );
    await pumpApp(
      tester,
      accountFor(server),
      const HomeShell(live: SizedBox()),
      settle: false,
    );
    for (var i = 0; i < 20 && find.byType(SlipCard).evaluate().isEmpty; i++) {
      // Files need real time, the answers the clock of the test.
      await tester.runAsync(() => Future<void>.delayed(const Duration(milliseconds: 20)));
      await tester.pump();
    }
  }

  testWidgets('the app starts with the account of the last time', (tester) async {
    await startApp(tester, FakeServer(slips: slips));
    await tester.tap(find.text('Meine Scheine'));
    await tester.pumpAndSettle();
    expect(find.byType(SlipCard), findsNWidgets(2));
    await tester.pumpWidget(const SizedBox()); // stops the regular refresh
  });

  group('news about a tip', () {
    final news = find.textContaining('nur noch ein Spiel offen');

    Future<void> start(WidgetTester tester, {Widget? onTop}) async {
      Json slip(String first) => slipJson(
        tips: [tipJson(1, 'A', 'B', '1', first), tipJson(2, 'C', 'D', 'X', 'open')],
      );
      final server = FakeServer(slips: [slip('good')]);
      await startApp(tester, server);
      if (onTop != null) {
        unawaited(
          tester
              .state<NavigatorState>(find.byType(Navigator))
              .push(MaterialPageRoute<void>(builder: (_) => onTop)),
        );
        await tester.pumpAndSettle();
      }
      server.slips = [slip('won')];
      await tester.pump(AccountModel.refreshInterval);
      await tester.pump();
      await tester.pump(const Duration(seconds: 1));
      expect(news.hitTestable(), findsOneWidget);
    }

    testWidgets('goes away by itself', (tester) async {
      await start(tester);
      await tester.pump(const Duration(seconds: 5));
      await tester.pumpAndSettle();
      expect(news, findsNothing);
      await tester.pumpWidget(const SizedBox());
    });

    for (final keyboard in [0.0, 300.0]) {
      testWidgets('leaves the button to save free (keyboard: $keyboard)', (tester) async {
        final draft = DraftSlip(
          stakeCents: 1000,
          payoutCents: 5090,
          tips: [DraftTip(home: 'Heim', away: 'Gast')],
        );
        await start(tester, onTop: DraftScreen(draft: draft));
        tester.view.viewInsets = FakeViewPadding(bottom: keyboard * 2);
        await tester.pump();
        final save = find.widgetWithText(FilledButton, 'Schein speichern');
        expect(news.hitTestable(), findsOneWidget);
        expect(
          tester.getRect(find.byType(SnackBar)).bottom,
          lessThanOrEqualTo(tester.getRect(save).top),
        );
        await tester.tap(save);
        await tester.pumpAndSettle();
        expect(find.byType(DraftScreen), findsNothing);
        await tester.pumpWidget(const SizedBox());
      });
    }

    testWidgets('leads to the slips from every screen', (tester) async {
      await start(tester, onTop: const SettingsScreen());
      await tester.tap(find.text('Ansehen').hitTestable());
      await tester.pumpAndSettle();
      expect(find.byType(SettingsScreen), findsNothing);
      expect(find.byType(SlipCard).hitTestable(), findsOneWidget);
      await tester.pumpWidget(const SizedBox());
    });
  });

  testWidgets('a visitor is asked to log in, by link or code', (tester) async {
    final server = FakeServer(email: null);
    server.answers['POST /api/app/account/login-link'] = (_) =>
        FakeServer.json(null, 202);
    final account = await loadedAccount(tester, server);
    await pumpApp(tester, account, const SlipsTab());
    await tester.enterText(find.byType(TextField), 'ich@example.com');
    await tester.pump();
    await tester.tap(find.text('Anmeldelink schicken'));
    await tester.pumpAndSettle();
    expect(find.text('Schau in dein Postfach'), findsOneWidget);

    server.email = 'ich@example.com';
    server.answers['POST /api/app/account/login'] = (_) =>
        FakeServer.json({...server.account, 'session': 'neu'});
    await tester.enterText(
      find.byType(TextField),
      'https://lastgoals24.com/app/login?token=abcdefgh1234',
    );
    await tester.pump();
    await tester.tap(find.text('Anmelden').last);
    await tester.pumpAndSettle();
    expect(find.text('+ Schein hinzufügen'), findsOneWidget);
    expect(
      server.body('POST /api/app/account/login'),
      containsPair('token', 'abcdefgh1234'),
    );
  });

  testWidgets('an error of the login mail does not stay for the code', (tester) async {
    final server = FakeServer(email: null);
    server.answers['POST /api/app/account/login-link'] = (_) =>
        FakeServer.json({'detail': 'Zu viele Versuche.'}, 429);
    server.answers['POST /api/app/account/login'] = (_) =>
        FakeServer.json({'detail': 'Der Link ist abgelaufen.'}, 400);
    final account = await loadedAccount(tester, server);
    await pumpApp(tester, account, const SlipsTab());
    await tester.enterText(find.byType(TextField), 'ich@example.com');
    await tester.pump();
    await tester.tap(find.text('Anmeldelink schicken'));
    await tester.pumpAndSettle();
    expect(find.text('Zu viele Versuche.'), findsOneWidget);
    await tester.tap(find.text('Ich habe schon einen Link'));
    await tester.pumpAndSettle();
    expect(find.text('Zu viele Versuche.'), findsNothing);

    await tester.enterText(find.byType(TextField), 'abcdefgh1234');
    await tester.pump();
    await tester.tap(find.text('Anmelden').last);
    await tester.pumpAndSettle();
    expect(find.text('Der Link ist abgelaufen.'), findsOneWidget);
    await tester.tap(find.text('Neuen Link anfordern'));
    await tester.pumpAndSettle();
    expect(find.text('Der Link ist abgelaufen.'), findsNothing);
  });

  testWidgets('a slip is shown as a table and as paper to draw on', (tester) async {
    final account = await loadedAccount(tester, FakeServer(slips: slips));
    await pumpApp(tester, account, const SlipDetail(id: 1));
    expect(find.text('Wackelt · noch 1 Tor nötig'), findsOneWidget);
    expect(find.text('2:0'), findsOneWidget);

    await tester.tap(find.text('Papier'));
    await tester.pumpAndSettle();
    expect(find.textContaining('TICKET 48213-77'), findsOneWidget);
    expect(find.text('ARSENAL - CHELSEA'), findsOneWidget);
    expect(find.text('TIPP ÜBER 2,5'), findsOneWidget);
    expect(find.text("61' 1:1"), findsOneWidget);
    expect(find.text('noch 1 Tor!'), findsOneWidget);
    expect(find.text('5,09'), findsOneWidget); // 1.85 * 1.6 * 1.72

    final paper = find.byType(PaperSlip);
    await tester.drag(paper, const Offset(0, 40)); // the pen is not in hand yet
    await tester.pumpAndSettle();
    expect(account.drawings[1], isEmpty);

    await tester.tap(find.byTooltip('Rot'));
    await tester.pumpAndSettle();
    await tester.runAsync(() async {
      await tester.drag(paper, const Offset(60, 20));
      await Future<void>.delayed(const Duration(milliseconds: 100));
    });
    await tester.pumpAndSettle();
    expect(account.drawings[1].single.color, 2);

    // The blank margin is paper as well.
    await tester.runAsync(() async {
      await tester.dragFrom(
        tester.getTopLeft(paper) + const Offset(10, 90),
        const Offset(0, 60),
      );
      await Future<void>.delayed(const Duration(milliseconds: 100));
    });
    await tester.pumpAndSettle();
    expect(account.drawings[1], hasLength(2));

    // A second finger does not add to the stroke of the first.
    await tester.runAsync(() async {
      final first = await tester.startGesture(tester.getCenter(paper));
      final palm = await tester.startGesture(
        tester.getTopLeft(paper) + const Offset(30, 90),
      );
      await palm.moveBy(const Offset(0, 40));
      await palm.up();
      await first.moveBy(const Offset(40, 0));
      await first.up();
      await Future<void>.delayed(const Duration(milliseconds: 100));
    });
    await tester.pumpAndSettle();
    expect(account.drawings[1], hasLength(3));
    expect(account.drawings[1].last.points, hasLength(4));

    await tester.runAsync(() async {
      await tester.tap(find.byTooltip('Rückgängig'));
      await tester.tap(find.byTooltip('Rückgängig'));
      await tester.tap(find.byTooltip('Rückgängig'));
      await Future<void>.delayed(const Duration(milliseconds: 100));
    });
    await tester.pumpAndSettle();
    expect(account.drawings[1], isEmpty);
  });

  group('the original of a slip', () {
    final photo = img.encodePng(
      img.fill(img.Image(width: 60, height: 90), color: img.ColorRgb8(200, 30, 60)),
    );

    /// Files and pictures need real time.
    Future<void> settle(WidgetTester tester) async {
      var rounds = 0;
      do {
        await tester.runAsync(
          () => Future<void>.delayed(const Duration(milliseconds: 20)),
        );
        await tester.pump(const Duration(milliseconds: 20));
      } while (++rounds < 10 ||
          rounds < 100 && find.byType(CircularProgressIndicator).evaluate().isNotEmpty);
      await tester.pumpAndSettle();
    }

    double scale(WidgetTester tester) => tester
        .widget<InteractiveViewer>(find.byType(InteractiveViewer))
        .transformationController!
        .value
        .getMaxScaleOnAxis();

    Future<void> doubleTap(WidgetTester tester) async {
      await tester.tap(find.byType(ZoomableImage));
      await tester.pump(const Duration(milliseconds: 80));
      await tester.tap(find.byType(ZoomableImage));
      await tester.pumpAndSettle();
    }

    testWidgets('can be zoomed and opened on the full screen', (tester) async {
      final account = await loadedAccount(
        tester,
        FakeServer(slips: slips),
        originals: {1: photo},
      );
      await pumpApp(tester, account, const SlipDetail(id: 1));
      await tester.tap(find.text('Originalschein'));
      await settle(tester);
      expect(find.bySemanticsLabel('Dein Originalschein'), findsOneWidget);
      expect(find.byTooltip('Rot'), findsNothing); // the pen belongs to the paper
      expect(tester.widget<RawImage>(find.byType(RawImage)).image, isNotNull);

      await doubleTap(tester);
      expect(scale(tester), moreOrLessEquals(3));
      await doubleTap(tester);
      expect(scale(tester), moreOrLessEquals(1));

      final center = tester.getCenter(find.byType(ZoomableImage));
      final one = await tester.startGesture(center - const Offset(20, 0));
      final two = await tester.startGesture(center + const Offset(20, 0));
      await one.moveBy(const Offset(-60, 0));
      await two.moveBy(const Offset(60, 0));
      await one.up();
      await two.up();
      await tester.pumpAndSettle();
      expect(scale(tester), greaterThan(1.5));

      await tester.tap(find.byType(ZoomableImage));
      await settle(tester);
      expect(find.text('Originalschein'), findsNothing);
      expect(tester.getSize(find.byType(ZoomableImage)), const Size(390, 844));
      await doubleTap(tester);
      expect(scale(tester), moreOrLessEquals(3));
      await tester.tap(find.byType(CloseButton));
      await tester.pumpAndSettle();
      expect(find.text('Originalschein'), findsOneWidget);
    });

    testWidgets('is missed with a short note', (tester) async {
      final account = await loadedAccount(tester, FakeServer(slips: slips));
      await pumpApp(tester, account, const SlipDetail(id: 1));
      await tester.tap(find.text('Originalschein'));
      await settle(tester);
      expect(find.text('Kein Originalschein gespeichert'), findsOneWidget);
      expect(find.byType(ZoomableImage), findsNothing);
      await tester.tap(find.text('Tabelle'));
      await tester.pumpAndSettle();
      expect(find.text('Wackelt · noch 1 Tor nötig'), findsOneWidget);
    });

    testWidgets('that cannot be shown says so', (tester) async {
      final account = await loadedAccount(
        tester,
        FakeServer(slips: slips),
        originals: {
          1: Uint8List.fromList([1, 2, 3]),
        },
      );
      await pumpApp(tester, account, const SlipDetail(id: 1));
      await tester.tap(find.text('Originalschein'));
      await settle(tester);
      expect(find.text('Dieses Bild kann dein Handy nicht anzeigen.'), findsOneWidget);
    });

    testWidgets('is the photo that was read', (tester) async {
      final server = FakeServer();
      server.answers['POST /api/app/slips/scan'] = (_) => FakeServer.json(draftJson);
      final account = await loadedAccount(tester, server);
      await pumpApp(
        tester,
        account,
        Builder(
          builder: (context) => TextButton(
            onPressed: () => readSlip(
              context,
              preview: photo,
              read: (api) => api.scanPhoto(photo),
              origin: SlipOrigin.photo,
            ),
            child: const Text('los'),
          ),
        ),
      );
      await tester.tap(find.text('los'));
      await settle(tester);
      await tester.tap(find.text('Schein speichern'));
      await settle(tester);
      expect(find.textContaining('Schein importiert'), findsOneWidget);
      await tester.tap(find.text('Originalschein'));
      await settle(tester);
      expect(tester.widget<ZoomableImage>(find.byType(ZoomableImage)).image, photo);
    });
  });

  testWidgets('what was read is checked, corrected and stored', (tester) async {
    final server = FakeServer();
    final account = await loadedAccount(tester, server);
    server.answers['POST /api/app/slips/scan-text'] = (_) => FakeServer.json(draftJson);
    await pumpApp(
      tester,
      account,
      Builder(
        builder: (context) => TextButton(
          onPressed: () => readSlip(
            context,
            read: (api) => api.scanText('Ticket 48213-77'),
            bookmaker: 'Tipico',
            origin: SlipOrigin.account,
          ),
          child: const Text('los'),
        ),
      ),
    );
    await tester.tap(find.text('los'));
    await tester.pumpAndSettle();
    expect(find.text('Erkannt · bitte prüfen'), findsOneWidget);
    expect(find.text('Spiel nicht gefunden, bitte korrigieren'), findsOneWidget);

    await tester.tap(find.text('Korrigieren'));
    await tester.pumpAndSettle();
    await tester.enterText(find.widgetWithText(TextField, 'Heim'), 'Arsenal');
    await tester.enterText(find.widgetWithText(TextField, 'Quote'), '1,9x');
    final save = find.text('Schein speichern');
    Future<void> scrollToSave() async {
      await tester.scrollUntilVisible(
        save,
        200,
        scrollable: find.byType(Scrollable).first,
      );
      await tester.ensureVisible(save);
      await tester.pumpAndSettle();
    }

    await scrollToSave();
    await tester.tap(save);
    await tester.pumpAndSettle();
    expect(find.textContaining('eine gültige Quote'), findsOneWidget);

    await tester.scrollUntilVisible(
      find.widgetWithText(TextField, 'Quote'),
      -200,
      scrollable: find.byType(Scrollable).first,
    );
    await tester.enterText(find.widgetWithText(TextField, 'Quote'), '1,95');
    await scrollToSave();
    await tester.runAsync(() async {
      await tester.tap(save);
      await Future<void>.delayed(const Duration(milliseconds: 200));
    });
    await tester.pumpAndSettle();

    final body = server.body('POST /api/app/slips')! as Json;
    expect((body['ticket'], body['origin']), ('48213-77', 'account'));
    expect(body['bookmaker'], 'Tipico');
    final tip = (body['tips'] as List).single as Json;
    expect((tip['home'], tip['odds'], tip['line']), ('Arsenal', 1.95, 2.5));
    expect(find.text('Schein importiert · 3 Tipps zugeordnet'), findsOneWidget);
  });

  group('deleting a slip', () {
    late Completer<http.Response> answer;

    Future<void> start(WidgetTester tester) async {
      answer = Completer();
      final server = FakeServer(slips: slips);
      server.answers['DELETE /api/app/slips/1'] = (_) => answer.future;
      final account = await loadedAccount(tester, server);
      await pumpApp(tester, account, const SlipsTab());
      await tester.tap(find.text('Kombi Boxing Day'));
      await tester.pumpAndSettle();
      await tester.tap(find.byTooltip('Mehr'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Schein löschen'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Löschen'));
      await tester.pump();
      await tester.pump(const Duration(seconds: 1));
      expect(find.byType(CircularProgressIndicator), findsOneWidget);
      expect(find.byTooltip('Mehr'), findsNothing);
    }

    Future<void> finish(WidgetTester tester) async {
      await tester.runAsync(() async {
        answer.complete(http.Response('', 204));
        await Future<void>.delayed(const Duration(milliseconds: 50));
      });
      await tester.pump();
      await tester.runAsync(() => Future<void>.delayed(const Duration(milliseconds: 50)));
      await tester.pumpAndSettle();
      expect(find.byType(SlipDetail), findsNothing);
      expect(find.text('+ Schein hinzufügen'), findsOneWidget);
      expect(find.text('Kombi Boxing Day'), findsNothing);
    }

    testWidgets('leads back to the list', (tester) async {
      await start(tester);
      await finish(tester);
    });

    for (final (moment, wait) in [
      ('has left', const Duration(seconds: 1)),
      ('is leaving', const Duration(milliseconds: 50)),
    ]) {
      testWidgets('does not close the list if the user $moment', (tester) async {
        await start(tester);
        await tester.binding.handlePopRoute();
        await tester.pump();
        await tester.pump(wait);
        await finish(tester);
      });
    }

    testWidgets('can be tried again after an error', (tester) async {
      await start(tester);
      answer.complete(FakeServer.json({'detail': 'Gerade nicht.'}, 503));
      await tester.pumpAndSettle();
      expect(find.text('Gerade nicht.'), findsOneWidget);
      expect(find.byType(SlipDetail), findsOneWidget);
      expect(find.byTooltip('Mehr'), findsOneWidget);
    });
  });

  testWidgets('a slip read too late does not replace the list', (tester) async {
    final answer = Completer<http.Response>();
    final server = FakeServer();
    server.answers['POST /api/app/slips/scan'] = (_) => answer.future;
    final account = await loadedAccount(tester, server);
    await pumpApp(
      tester,
      account,
      Builder(
        builder: (context) => TextButton(
          onPressed: () => readSlip(
            context,
            read: (api) => api.scanPhoto(Uint8List(0)),
            origin: SlipOrigin.photo,
          ),
          child: const Text('los'),
        ),
      ),
    );
    await tester.tap(find.text('los'));
    await tester.pump();
    await tester.pump(const Duration(seconds: 1));
    await tester.binding.handlePopRoute();
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));
    answer.complete(FakeServer.json(draftJson));
    await tester.pumpAndSettle();
    expect(find.text('los'), findsOneWidget);
    expect(find.byType(DraftScreen), findsNothing);
  });

  group('an answer that arrives under another screen', () {
    late Completer<http.Response> answer;
    late NavigatorState navigator;

    Future<void> open(
      WidgetTester tester,
      String request,
      Widget Function() screen,
    ) async {
      answer = Completer();
      final server = FakeServer();
      server.answers[request] = (_) => answer.future;
      final account = await loadedAccount(tester, server);
      await pumpApp(tester, account, const Scaffold(body: Text('Start')));
      navigator = tester.state<NavigatorState>(find.byType(Navigator));
      unawaited(navigator.push(MaterialPageRoute<void>(builder: (_) => screen())));
      await tester.pumpAndSettle();
    }

    Future<void> cover(WidgetTester tester) async {
      unawaited(
        navigator.push(
          MaterialPageRoute<void>(builder: (_) => const ConfirmLogin(token: 'x')),
        ),
      );
      await tester.pump();
      await tester.pump(const Duration(seconds: 1));
    }

    Future<void> save(WidgetTester tester) async {
      await open(
        tester,
        'POST /api/app/slips',
        () => DraftScreen(
          draft: DraftSlip(
            stakeCents: 1000,
            payoutCents: 5090,
            tips: [DraftTip(home: 'A', away: 'B')],
          ),
        ),
      );
      await tester.ensureVisible(find.text('Schein speichern'));
      await tester.tap(find.text('Schein speichern'));
      await tester.pump();
    }

    Future<void> saved(WidgetTester tester) async {
      answer.complete(FakeServer.json(slipJson(id: 7), 201));
      await tester.pumpAndSettle();
      expect(find.byType(ConfirmLogin), findsOneWidget);
      expect(find.byType(SlipDetail), findsNothing);
      navigator.pop();
      await tester.pumpAndSettle();
      expect(find.text('Start'), findsOneWidget); // no form to save it twice
    }

    testWidgets('does not close it when the user had left the draft', (tester) async {
      await save(tester);
      navigator.pop();
      await tester.pump();
      await tester.pump(const Duration(seconds: 1));
      await cover(tester);
      await saved(tester);
    });

    testWidgets('does not close it when it covers the draft', (tester) async {
      await save(tester);
      await cover(tester);
      await saved(tester);
    });

    testWidgets('waits below it with the slip that was read', (tester) async {
      await open(
        tester,
        'POST /api/app/slips/scan',
        () => Builder(
          builder: (context) => TextButton(
            onPressed: () => readSlip(
              context,
              read: (api) => api.scanPhoto(Uint8List(0)),
              origin: SlipOrigin.photo,
            ),
            child: const Text('los'),
          ),
        ),
      );
      await tester.tap(find.text('los'));
      await tester.pump();
      await tester.pump(const Duration(seconds: 1));
      await cover(tester);
      answer.complete(FakeServer.json(draftJson));
      await tester.pump();
      await tester.pump(const Duration(seconds: 1));
      expect(find.byType(ConfirmLogin), findsOneWidget);
      navigator.pop();
      await tester.pumpAndSettle();
      expect(find.text('Erkannt · bitte prüfen'), findsOneWidget);
      navigator.pop();
      await tester.pumpAndSettle();
      expect(find.text('los'), findsOneWidget);
    });
  });

  testWidgets('system bets are explained, not half imported', (tester) async {
    final server = FakeServer();
    final account = await loadedAccount(tester, server);
    server.answers['POST /api/app/slips/scan-text'] = (_) =>
        FakeServer.json({...draftJson, 'supported': false, 'tips': <Object>[]});
    await pumpApp(
      tester,
      account,
      Builder(
        builder: (context) => TextButton(
          onPressed: () => readSlip(
            context,
            read: (api) => api.scanText('x'),
            origin: SlipOrigin.photo,
          ),
          child: const Text('los'),
        ),
      ),
    );
    await tester.tap(find.text('los'));
    await tester.pumpAndSettle();
    expect(find.textContaining('genau einen Schein'), findsOneWidget);
    expect(find.text('Schein speichern'), findsNothing);
  });

  testWidgets('the assistant points out the last game and answers', (tester) async {
    final server = FakeServer(
      slips: [
        slipJson(
          ticket: '367374',
          tips: [tipJson(1, 'A', 'B', '1', 'won'), tipJson(2, 'C', 'D', 'X', 'open')],
        ),
      ],
    );
    server.answers['POST /api/app/chat'] = (_) => FakeServer.json({
      'role': 'assistant',
      'text': 'Du hast einen offenen Schein.',
      'note': '',
      'slips': server.slips,
    });
    final account = await loadedAccount(tester, server);
    await pumpApp(tester, account, const AssistantTab());
    expect(find.textContaining('Check mal Schein Nr. 367374 (Tipico)'), findsOneWidget);

    await tester.tap(find.text('Offene Scheine'));
    await tester.pumpAndSettle();
    expect(find.text('Welche Scheine sind offen?'), findsOneWidget);
    expect(find.text('Du hast einen offenen Schein.'), findsOneWidget);

    server.answers['POST /api/app/chat'] = (_) =>
        FakeServer.json({'detail': 'Der KI-Dienst ist gerade nicht erreichbar.'}, 502);
    await tester.enterText(find.byType(TextField), 'Und jetzt?');
    await tester.tap(find.byTooltip('Senden'));
    await tester.pumpAndSettle();
    expect(find.textContaining('nicht erreichbar'), findsOneWidget);
    expect(find.text('Und jetzt?'), findsOneWidget); // back in the input
  });

  group('the earlier conversation', () {
    Json message(String role, String text) => {
      'role': role,
      'text': text,
      'note': '',
      'slips': <Object>[],
    };
    final earlier = [message('user', 'Alte Frage'), message('assistant', 'Alte Antwort')];
    const question = 'Welche Scheine sind offen?';

    testWidgets('can be loaded again, and nothing is lost or doubled', (tester) async {
      final server = FakeServer();
      server.answers['GET /api/app/chat'] = (_) => http.Response('', 503);
      server.answers['POST /api/app/chat'] = (_) =>
          FakeServer.json(message('assistant', 'Keiner.'));
      final account = await loadedAccount(tester, server);
      await pumpApp(tester, account, const AssistantTab());
      final retry = find.text('Nochmal laden');
      expect(retry, findsOneWidget);

      await tester.tap(find.text('Offene Scheine'));
      await tester.pumpAndSettle();
      expect(find.text('Keiner.'), findsOneWidget);
      expect(retry, findsOneWidget); // still missing
      await tester.enterText(find.byType(TextField), 'Halb getippt');

      server.answers['GET /api/app/chat'] = (_) => FakeServer.json([
        ...earlier,
        message('user', question),
        message('assistant', 'Keiner.'),
      ]);
      await tester.tap(retry);
      await tester.pumpAndSettle();
      expect(retry, findsNothing);
      for (final text in [
        'Alte Frage',
        'Alte Antwort',
        question,
        'Keiner.',
        'Halb getippt',
      ]) {
        expect(find.text(text), findsOneWidget, reason: text);
      }
      expect(find.byTooltip('Unterhaltung löschen'), findsOneWidget);
    });

    testWidgets('comes before a question asked meanwhile', (tester) async {
      final history = Completer<http.Response>();
      final server = FakeServer();
      server.answers['GET /api/app/chat'] = (_) => history.future;
      server.answers['POST /api/app/chat'] = (_) =>
          FakeServer.json(message('assistant', 'Keiner.'));
      final account = await loadedAccount(tester, server);
      await pumpApp(tester, account, const AssistantTab());
      await tester.tap(find.text('Offene Scheine'));
      await tester.pump();
      expect(find.text(question), findsOneWidget);

      history.complete(FakeServer.json(earlier));
      await tester.pumpAndSettle();
      final heights = [
        for (final text in ['Alte Frage', 'Alte Antwort', question, 'Keiner.'])
          tester.getTopLeft(find.text(text)).dy,
      ];
      expect(heights, [...heights]..sort());
    });
  });

  testWidgets('a void tip does not count in the total odds on paper', (tester) async {
    Json tip(int id, String status, double? odds) =>
        tipJson(id, 'A', 'B', '1', status, odds: odds);
    for (final (odds, total) in [(3.0, '2,50'), (null, '2,50')]) {
      final server = FakeServer(
        slips: [
          slipJson(tips: [tip(1, 'open', 2.5), tip(2, 'void', odds)]),
        ],
      );
      final account = await loadedAccount(tester, server);
      await pumpApp(tester, account, const SlipDetail(id: 1));
      await tester.tap(find.text('Papier'));
      await tester.pumpAndSettle();
      final row = find.ancestor(of: find.text('GESAMTQUOTE'), matching: find.byType(Row));
      expect(find.descendant(of: row.first, matching: find.text(total)), findsOneWidget);
      await tester.pumpWidget(const SizedBox());
    }
  });

  group('the button to save', () {
    final save = find.text('Schein speichern');
    DraftSlip complete() => DraftSlip(
      origin: SlipOrigin.photo,
      stakeCents: 1000,
      payoutCents: 5090,
      tips: [for (var i = 0; i < 20; i++) DraftTip(home: 'Heim $i', away: 'Gast $i')],
    );

    for (final (view, correct) in [('check', false), ('form', true)]) {
      testWidgets('sends the slip once and keeps its error ($view)', (tester) async {
        final server = FakeServer();
        final answer = Completer<http.Response>();
        server.answers['POST /api/app/slips'] = (_) => answer.future;
        int sent() => server.requests
            .where((r) => r.method == 'POST' && r.url.path == '/api/app/slips')
            .length;
        final account = await loadedAccount(tester, server);
        await pumpApp(tester, account, DraftScreen(draft: complete()));
        Future<void> scroll(double by) async {
          for (var i = 0; i < 3; i++) {
            await tester.drag(find.byType(ListView), Offset(0, by));
            await tester.pump();
            await tester.pump(const Duration(seconds: 1));
          }
        }

        if (correct) {
          await scroll(-3000);
          await tester.tap(find.text('Korrigieren'));
          await tester.pumpAndSettle();
        }
        await scroll(-3000);
        await tester.tap(save);
        await tester.pump();
        expect(sent(), 1);
        await scroll(3000);
        await scroll(-3000);
        await tester.tap(save);
        await tester.pump();
        expect(sent(), 1);

        await scroll(3000);
        answer.complete(FakeServer.json({'detail': 'Gerade überlastet.'}, 503));
        await tester.pumpAndSettle();
        expect(find.text('Gerade überlastet.').hitTestable(), findsOneWidget);
        await scroll(-3000);
        expect(find.text('Gerade überlastet.').hitTestable(), findsOneWidget);
        await tester.tap(save);
        await tester.pumpAndSettle();
        expect(sent(), 2);
      });
    }

    testWidgets('sends the same key again after a lost answer', (tester) async {
      final server = FakeServer();
      server.answers['POST /api/app/slips'] = (_) =>
          throw http.ClientException('Connection closed while receiving data');
      final account = await loadedAccount(tester, server);
      Iterable<String?> keys() => server.requests
          .where((r) => r.method == 'POST' && r.url.path == '/api/app/slips')
          .map((r) => r.headers['Idempotency-Key']);
      await pumpApp(tester, account, DraftScreen(draft: complete()));
      await tester.tap(save);
      await tester.pumpAndSettle();
      expect(find.textContaining('Keine Verbindung zum Server'), findsOneWidget);
      server.answers.remove('POST /api/app/slips');
      await tester.tap(save);
      await tester.pumpAndSettle();
      expect(keys(), hasLength(2));
      expect(keys().toSet().single, matches(RegExp(r'^[0-9a-f]{8}(-[0-9a-f]{4}){3}-')));
      expect(find.byType(DraftScreen), findsNothing);
      await tester.pumpWidget(const SizedBox());
    });

    testWidgets('sends the slip once for two taps in one frame', (tester) async {
      final server = FakeServer();
      final answer = Completer<http.Response>();
      server.answers['POST /api/app/slips'] = (_) => answer.future;
      final account = await loadedAccount(tester, server);
      await pumpApp(tester, account, DraftScreen(draft: complete()));
      await tester.tap(save);
      await tester.tap(save); // no frame in between
      await tester.pump();
      final sent = server.requests.where(
        (r) => r.method == 'POST' && r.url.path == '/api/app/slips',
      );
      expect(sent, hasLength(1));

      answer.complete(FakeServer.json({'detail': 'Gerade überlastet.'}, 503));
      await tester.pumpAndSettle();
      expect(find.text('Gerade überlastet.'), findsOneWidget);
      await tester.tap(save);
      await tester.pumpAndSettle();
      expect(sent, hasLength(2));
    });

    testWidgets('locks the draft until there is an answer', (tester) async {
      final semantics = tester.ensureSemantics();
      final server = FakeServer();
      final answer = Completer<http.Response>();
      server.answers['POST /api/app/slips'] = (_) => answer.future;
      final account = await loadedAccount(tester, server);
      final draft = complete()..tips.removeRange(2, 20);
      await pumpApp(
        tester,
        account,
        DraftScreen(draft: draft),
        size: const Size(390, 2400),
      );
      await tester.tap(find.text('Korrigieren'));
      await tester.pumpAndSettle();
      final odds = find.widgetWithText(TextField, 'Quote').first;
      final add = find.widgetWithText(OutlinedButton, '+ Tipp');
      bool canTap(Finder finder) =>
          tester.getSemantics(finder).getSemanticsData().hasAction(SemanticsAction.tap);
      String shown() => tester.widget<TextField>(odds).controller!.text;
      await tester.enterText(odds, '1,85');
      expect((canTap(add), canTap(odds)), (true, true));

      await tester.tap(save);
      await tester.pump();
      await tester.pump();
      tester.testTextInput.updateEditingValue(const TextEditingValue(text: '9'));
      await tester.pump();
      expect((shown(), draft.tips.first.odds), ('1,85', 1.85));
      await tester.tap(odds, warnIfMissed: false);
      await tester.pump();
      expect(tester.testTextInput.isVisible, isFalse);
      for (final target in [
        add,
        find.text('Entfernen').first,
        find.text('1 · Heimsieg').first,
        find.text('Anstoß wählen').first,
        find.text('Spiel suchen').first,
      ]) {
        await tester.tap(target, warnIfMissed: false);
        await tester.pump(const Duration(milliseconds: 500));
      }
      expect((shown(), draft.tips.first.odds, draft.tips.length), ('1,85', 1.85, 2));
      expect(save.hitTestable(), findsOneWidget);
      expect((canTap(add), canTap(odds)), (false, false));
      for (var i = 0; i < 12; i++) {
        await tester.sendKeyEvent(LogicalKeyboardKey.tab);
        await tester.pump();
        final focused = FocusManager.instance.primaryFocus?.context;
        expect(
          focused?.findAncestorWidgetOfExactType<ListView>(),
          isNull,
          reason: 'after $i tabs',
        );
      }

      answer.complete(FakeServer.json({'detail': 'Gerade überlastet.'}, 503));
      await tester.pumpAndSettle();
      expect(find.text('Gerade überlastet.'), findsOneWidget);
      expect((canTap(add), canTap(odds)), (true, true));
      await tester.tap(odds);
      await tester.pump();
      expect(tester.testTextInput.isVisible, isTrue);
      await tester.enterText(odds, '2,10');
      await tester.tap(add);
      await tester.pumpAndSettle();
      expect((shown(), draft.tips.first.odds, draft.tips.length), ('2,10', 2.1, 3));
      semantics.dispose();
    });

    testWidgets('locks the way from the check to the form as well', (tester) async {
      final server = FakeServer();
      final answer = Completer<http.Response>();
      server.answers['POST /api/app/slips'] = (_) => answer.future;
      final account = await loadedAccount(tester, server);
      await pumpApp(
        tester,
        account,
        DraftScreen(draft: complete()..tips.removeRange(2, 20)),
      );
      await tester.tap(save);
      await tester.pump();
      await tester.tap(find.text('Korrigieren'), warnIfMissed: false);
      await tester.pump();
      expect(find.byType(TextField), findsNothing);

      answer.complete(FakeServer.json({'detail': 'Gerade überlastet.'}, 503));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Korrigieren'));
      await tester.pumpAndSettle();
      expect(find.byType(TextField), findsWidgets);
    });

    testWidgets('is in reach with the keyboard open and large text', (tester) async {
      final account = await loadedAccount(tester, FakeServer());
      tester.platformDispatcher.textScaleFactorTestValue = 2;
      addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
      await pumpApp(
        tester,
        account,
        DraftScreen(draft: DraftSlip()),
        size: const Size(320, 568),
      );
      tester.view.viewInsets = const FakeViewPadding(bottom: 520);
      await tester.pumpAndSettle();
      for (var i = 0; i < 2; i++) {
        expect(save.hitTestable(), findsOneWidget);
        expect(tester.getRect(save).bottom, lessThan(568 - 260));
        await tester.tap(save);
        await tester.pumpAndSettle();
      }
      final error = find.textContaining('Es fehlt noch');
      await tester.ensureVisible(error);
      await tester.pumpAndSettle();
      expect(error.hitTestable(), findsOneWidget);
      expect(tester.takeException(), isNull);
    });
  });

  for (final (name, text) in [
    (
      'a special bet',
      'Spieler erzielt 2 oder mehr Tore - reguläre Spielzeit? Tipp: Arda Guler',
    ),
    ('a bet of 200 characters', 'Mehr Ecken als X. ' * 11 + 'ja'),
  ]) {
    testWidgets('the summary of a scan shows all of $name', (tester) async {
      final account = await loadedAccount(tester, FakeServer());
      final draft = DraftSlip(
        stakeCents: 1000,
        payoutCents: 5000,
        tips: [
          DraftTip(
            home: 'Real Madrid',
            away: 'Sevilla',
            market: 'other',
            selection: null,
            text: text,
            odds: 5,
          ),
        ],
      );
      await pumpApp(tester, account, DraftScreen(draft: draft));
      expect(tester.takeException(), isNull);

      final label = tester.getRect(find.text(text));
      expect(label.left, greaterThanOrEqualTo(0));
      expect(label.right, lessThanOrEqualTo(390));
      // The match keeps its one line next to the odds.
      final match = tester.getSize(find.textContaining('Real Madrid'));
      expect(match.height, lessThan(30));
      expect(find.text('5,00').hitTestable(), findsOneWidget);
      await tester.pumpWidget(const SizedBox());
    });
  }

  group('a picked match', () {
    Future<FakeServer> open(WidgetTester tester, DraftTip tip) async {
      final server = FakeServer();
      server.answers['GET /api/app/fixtures'] = (_) => FakeServer.json([
        fixtureJson('m1', 'scheduled'),
        fixtureJson('m2', 'scheduled'),
      ]);
      final account = await loadedAccount(tester, server);
      final draft = DraftSlip(stakeCents: 1000, payoutCents: 2000, tips: [tip]);
      await pumpApp(
        tester,
        account,
        DraftScreen(draft: draft),
        size: const Size(390, 2000),
      );
      return server;
    }

    Future<void> pick(WidgetTester tester, String button, String id) async {
      await tester.tap(find.text(button));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Heim $id – Gast $id'));
      await tester.pumpAndSettle();
      expect(find.textContaining('✓ Heim $id – Gast $id'), findsOneWidget);
    }

    Future<(Object?, Object?, Object?)> saved(
      WidgetTester tester,
      FakeServer server,
    ) async {
      await tester.tap(find.text('Schein speichern'));
      await tester.pumpAndSettle();
      final body = server.body('POST /api/app/slips')! as Json;
      final tip = (body['tips'] as List).single as Json;
      await tester.pumpWidget(const SizedBox());
      return (tip['home'], tip['away'], tip['fixture_id']);
    }

    String shown(WidgetTester tester, String label) =>
        tester.widget<TextField>(find.widgetWithText(TextField, label)).controller!.text;

    testWidgets('keeps the names and their order on the slip', (tester) async {
      final server = await open(tester, DraftTip(home: 'Sevilla', away: 'Real'));
      await tester.tap(find.text('Korrigieren'));
      await tester.pumpAndSettle();
      await pick(tester, 'Spiel suchen', 'm1');
      expect((shown(tester, 'Heim'), shown(tester, 'Auswärts')), ('Sevilla', 'Real'));
      await pick(tester, 'Ändern', 'm2');
      expect(await saved(tester, server), ('Sevilla', 'Real', 'm2'));
    });

    for (final (home, away) in [('', ''), ('Sevilla', ''), ('', 'Real')]) {
      testWidgets('fills in both names if one is empty ("$home", "$away")', (
        tester,
      ) async {
        final server = await open(tester, DraftTip(home: home, away: away));
        await pick(tester, 'Spiel suchen', 'm1');
        expect(
          (shown(tester, 'Heim'), shown(tester, 'Auswärts')),
          ('Heim m1', 'Gast m1'),
        );
        expect(await saved(tester, server), ('Heim m1', 'Gast m1', 'm1'));
      });
    }

    testWidgets('replaces the names of the one picked before', (tester) async {
      final server = await open(tester, DraftTip());
      await pick(tester, 'Spiel suchen', 'm1');
      await pick(tester, 'Ändern', 'm2');
      expect(await saved(tester, server), ('Heim m2', 'Gast m2', 'm2'));
    });

    testWidgets('keeps names typed over those of the one before', (tester) async {
      final server = await open(tester, DraftTip());
      await pick(tester, 'Spiel suchen', 'm1');
      await tester.enterText(find.widgetWithText(TextField, 'Heim'), 'Sevilla');
      await tester.enterText(find.widgetWithText(TextField, 'Auswärts'), 'Real');
      await tester.pumpAndSettle();
      await pick(tester, 'Spiel suchen', 'm2');
      expect(await saved(tester, server), ('Sevilla', 'Real', 'm2'));
    });
  });

  testWidgets('typed odds keep three decimals, amounts their thousands', (tester) async {
    final draft = DraftSlip();
    final account = await loadedAccount(tester, FakeServer());
    await pumpApp(
      tester,
      account,
      DraftScreen(draft: draft),
      size: const Size(390, 2000),
    );
    for (final typed in ['1.833', '1,833']) {
      await tester.enterText(find.widgetWithText(TextField, 'Quote'), typed);
      expect(draft.tips.single.odds, 1.833, reason: typed);
    }
    await tester.enterText(find.widgetWithText(TextField, 'Einsatz in €'), '1.000');
    expect(draft.stakeCents, 100000);
  });

  group('another bet leaves the texts in their fields', () {
    String shown(WidgetTester tester, String label) =>
        tester.widget<TextField>(find.widgetWithText(TextField, label)).controller!.text;

    Future<void> pick(WidgetTester tester, String from, String to) async {
      await tester.tap(find.text(from));
      await tester.pumpAndSettle();
      await tester.tap(find.text(to).last);
      await tester.pumpAndSettle();
    }

    const description = 'Wette genau wie auf dem Schein';

    testWidgets('to another tip', (tester) async {
      final draft = DraftSlip();
      final tip = draft.tips.single;
      final account = await loadedAccount(tester, FakeServer());
      await pumpApp(
        tester,
        account,
        DraftScreen(draft: draft),
        size: const Size(390, 2000),
      );
      await tester.enterText(find.widgetWithText(TextField, 'Quote'), '1,85');
      await pick(tester, '1 · Heimsieg', 'Anderer Tipp');
      expect((shown(tester, description), tip.text), ('', ''));
      expect((shown(tester, 'Quote'), tip.odds), ('1,85', 1.85));
    });

    testWidgets('from another tip', (tester) async {
      final tip = DraftTip(
        market: 'other',
        selection: null,
        text: 'Handicap 0:1',
        odds: 2.1,
      );
      final account = await loadedAccount(tester, FakeServer());
      await pumpApp(
        tester,
        account,
        DraftScreen(draft: DraftSlip(tips: [tip])),
        size: const Size(390, 2000),
      );
      await pick(tester, 'Anderer Tipp', '1 · Heimsieg');
      expect(find.widgetWithText(TextField, description), findsNothing);
      expect((shown(tester, 'Quote'), tip.odds), ('2,10', 2.1));
      await pick(tester, '1 · Heimsieg', 'Anderer Tipp');
      expect((shown(tester, description), tip.text), ('Handicap 0:1', 'Handicap 0:1'));
      expect((shown(tester, 'Quote'), tip.odds), ('2,10', 2.1));
    });
  });

  testWidgets('typed texts are still shown after scrolling', (tester) async {
    final draft = DraftSlip(tips: [for (var i = 0; i < 6; i++) DraftTip()]);
    final account = await loadedAccount(tester, FakeServer());
    await pumpApp(tester, account, DraftScreen(draft: draft));
    final list = find
        .descendant(of: find.byType(ListView), matching: find.byType(Scrollable))
        .first;
    Finder field(String label) => find.widgetWithText(TextField, label);
    String shown(String label) =>
        tester.widget<TextField>(field(label).first).controller!.text;
    Future<void> scrollTo(Finder target, double step) async {
      await tester.scrollUntilVisible(target, step, scrollable: list);
      await tester.pumpAndSettle();
    }

    await tester.enterText(field('Quote').first, '2,');
    await scrollTo(field('Einsatz in €'), 300);
    await tester.enterText(field('Einsatz in €'), '10,');
    await tester.enterText(field('Möglicher Gewinn in €'), '1,2,3');
    await scrollTo(field('Name (optional)'), 300);
    await tester.enterText(field('Ticketnummer (optional)'), '48213-77');
    await tester.enterText(field('Name (optional)'), 'Kombi');
    expect(find.text('Tipp 1'), findsNothing);

    await scrollTo(find.text('Tipp 1'), -300);
    expect((shown('Quote'), draft.tips.first.odds!.isNaN), ('2,', true));
    await tester.enterText(field('Heim').first, 'Arsenal');
    await tester.pumpAndSettle();
    expect(field('Einsatz in €'), findsNothing);

    await scrollTo(field('Einsatz in €'), 300);
    expect((shown('Einsatz in €'), draft.stakeCents), ('10,', null));
    expect((shown('Möglicher Gewinn in €'), draft.payoutCents), ('1,2,3', null));
    await scrollTo(field('Name (optional)'), 300);
    expect((shown('Ticketnummer (optional)'), draft.ticket), ('48213-77', '48213-77'));
    expect((shown('Name (optional)'), draft.name), ('Kombi', 'Kombi'));
  });

  testWidgets('without a Firebase project push stays off', (tester) async {
    final account = await loadedAccount(tester, FakeServer());
    await pumpApp(tester, account, const NotificationsScreen());
    final [main, goal, ...] = tester
        .widgetList<SwitchListTile>(find.byType(SwitchListTile))
        .toList();
    expect((main.value, main.onChanged), (false, null));
    expect(goal.value, isTrue);
    await tester.tap(find.text('Tor betrifft Schein'));
    await tester.pumpAndSettle();
    expect(
      tester.widgetList<SwitchListTile>(find.byType(SwitchListTile)).elementAt(1).value,
      isFalse,
    );
  });

  testWidgets('minors do not get past the first start', (tester) async {
    var confirmed = false;
    await pumpApp(
      tester,
      accountFor(FakeServer()),
      AgeGate(onConfirmed: () => confirmed = true),
    );
    expect(find.textContaining('buwei.de'), findsWidgets);
    await tester.tap(find.text('Nein'));
    await tester.pumpAndSettle();
    expect(find.text('Ja, ich bin 18 oder älter'), findsNothing);
    expect(confirmed, isFalse);
  });

  testWidgets('nothing overflows with large text on a small phone', (tester) async {
    final account = await loadedAccount(tester, FakeServer(slips: slips));
    tester.platformDispatcher.textScaleFactorTestValue = 1.6;
    addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
    for (final screen in [
      const SlipsTab(),
      const SlipDetail(id: 1),
      const BookmakerPicker(),
      const SettingsScreen(),
      const AssistantTab(),
      DraftScreen(draft: DraftSlip()),
      DraftScreen(draft: DraftSlip.fromJson(draftJson)),
    ]) {
      await pumpApp(tester, account, screen, size: const Size(320, 568));
      expect(tester.takeException(), isNull, reason: '$screen');
    }
  });
}
