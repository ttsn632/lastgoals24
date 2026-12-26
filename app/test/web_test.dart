import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lastgoals24/data/web_data.dart';
import 'package:lastgoals24/screens/bookmaker_browser.dart';
import 'package:lastgoals24/screens/live_tab.dart';
import 'package:lastgoals24/screens/settings.dart';
import 'package:webview_flutter_platform_interface/webview_flutter_platform_interface.dart';

import 'fake_web.dart';
import 'support.dart';

const _noNetwork = WebResourceError(
  errorCode: -1009,
  description: 'offline',
  isForMainFrame: true,
);

void main() {
  late FakeWeb web;

  setUp(() => WebViewPlatform.instance = web = FakeWeb());

  group('the live page', () {
    Future<void> open(WidgetTester tester) async {
      final account = await loadedAccount(tester, FakeServer());
      await pumpApp(tester, account, const LiveTab(), settle: false);
      web.page.started('');
    }

    testWidgets('without network iOS only reports the error', (tester) async {
      await open(tester);
      expect(find.byType(CircularProgressIndicator), findsOneWidget);

      web.page.failed(_noNetwork);
      await tester.pump();
      expect(find.text('Keine Verbindung'), findsOneWidget);
      expect(find.byType(CircularProgressIndicator), findsNothing);

      await tester.pump(const Duration(seconds: 15)); // tries again by itself
      expect(web.loads, hasLength(2));
      web.page
        ..started('')
        ..finished('');
      await tester.pump();
      expect(find.text('Keine Verbindung'), findsNothing);
      expect(find.byType(CircularProgressIndicator), findsNothing);
    });

    testWidgets('without network Android also reports the end', (tester) async {
      await open(tester);
      web.page
        ..failed(_noNetwork)
        ..finished('');
      await tester.pump();
      expect(find.text('Keine Verbindung'), findsOneWidget);

      await tester.tap(find.text('Nochmal versuchen'));
      await tester.pump(const Duration(seconds: 20));
      expect(web.loads, hasLength(2)); // the button replaces the timer
    });

    testWidgets('stays when only a part or a replaced load fails', (tester) async {
      await open(tester);
      web.page
        ..failed(
          const WebResourceError(
            errorCode: -1009,
            description: 'crest',
            isForMainFrame: false,
          ),
        )
        ..failed(
          const WebResourceError(
            errorCode: -999,
            description: 'cancelled',
            isForMainFrame: true,
          ),
        )
        ..finished('');
      await tester.pump();
      expect(find.text('Keine Verbindung'), findsNothing);
    });
  });

  group('logging out of the bookmakers', () {
    Future<void> logOut(WidgetTester tester) async {
      final account = await loadedAccount(tester, FakeServer());
      await pumpApp(
        tester,
        account,
        const Column(
          children: [
            Expanded(child: LiveTab()),
            Expanded(flex: 4, child: SettingsScreen()),
          ],
        ),
        settle: false,
      );
      web.page
        ..started('')
        ..finished('');
      await tester.pumpAndSettle();
      await tester.tap(find.text('Bei Wettanbietern abmelden'));
      await tester.pumpAndSettle();
      expect(
        find.descendant(
          of: find.byType(AlertDialog),
          matching: find.textContaining('auch deine Live-Einstellungen'),
        ),
        findsOneWidget,
      );
      await tester.tap(find.text('Abmelden').last);
      await tester.pump();
      await tester.pump(const Duration(seconds: 1));
    }

    void answer(WidgetTester tester, Future<Object?> Function(MethodCall call) handler) {
      final messenger = tester.binding.defaultBinaryMessenger;
      messenger.setMockMethodCallHandler(WebData.channel, handler);
      addTearDown(() => messenger.setMockMethodCallHandler(WebData.channel, null));
    }

    testWidgets('clears everything, then loads the live page again', (tester) async {
      final calls = <String>[];
      answer(tester, (call) async {
        calls.add(call.method);
        expect(web.loads, hasLength(1)); // not before it is done
        return null;
      });
      await logOut(tester);
      expect(calls, ['clear']);
      expect(web.loads, hasLength(2));
      expect(
        find.text(
          'Du bist bei allen Anbietern abgemeldet. '
          'Deine Live-Einstellungen wurden zurückgesetzt.',
        ),
        findsWidgets,
      );
    });

    testWidgets('does not claim success after an error', (tester) async {
      answer(tester, (_) async => throw PlatformException(code: 'error'));
      await logOut(tester);
      expect(web.loads, hasLength(1));
      expect(find.textContaining('nicht geklappt'), findsWidgets);
      expect(find.textContaining('Du bist bei allen'), findsNothing);
    });
  });

  group('the page of a bookmaker', () {
    Future<void> open(WidgetTester tester) async {
      final account = await loadedAccount(tester, FakeServer());
      await pumpApp(
        tester,
        account,
        BookmakerBrowser(name: 'Tipico', url: Uri.parse('https://t.de'), direct: true),
        settle: false,
      );
      web.page.started('https://t.de');
      await tester.pump();
    }

    testWidgets('that cannot be loaded is no longer loading', (tester) async {
      await open(tester);
      expect(find.byType(LinearProgressIndicator), findsOneWidget);
      web.page.failed(_noNetwork);
      await tester.pump();
      expect(find.text('Seite nicht erreichbar'), findsOneWidget);
      expect(find.byType(LinearProgressIndicator), findsNothing);
      await tester.pumpWidget(const SizedBox()); // stops looking for slips
    });

    testWidgets('closes once, however often back is pressed', (tester) async {
      final account = await loadedAccount(tester, FakeServer());
      await pumpApp(
        tester,
        account,
        Builder(
          builder: (context) => TextButton(
            onPressed: () => Navigator.push(
              context,
              MaterialPageRoute<void>(
                builder: (_) => BookmakerBrowser(
                  name: 'Tipico',
                  url: Uri.parse('https://t.de'),
                  direct: true,
                ),
              ),
            ),
            child: const Text('los'),
          ),
        ),
      );
      await tester.tap(find.text('los'));
      await tester.pump();
      await tester.pump(const Duration(seconds: 1));
      await tester.binding.handlePopRoute();
      await tester.binding.handlePopRoute();
      await tester.pump(const Duration(milliseconds: 20)); // the web view answers
      await tester.pumpAndSettle();
      expect(find.byType(BookmakerBrowser), findsNothing);
      expect(find.text('los'), findsOneWidget);
    });

    testWidgets('says so when it can no longer be read', (tester) async {
      await open(tester);
      web.script = () =>
          jsonEncode({'login': false, 'text': 'Einsatz 10,00 €\nQuote 1,85'});
      for (var i = 0; i < 5; i++) {
        // The script is a file and needs real time.
        await tester.runAsync(
          () => Future<void>.delayed(const Duration(milliseconds: 20)),
        );
        await tester.pump(const Duration(milliseconds: 2500));
      }
      expect(find.text('Schein auf dieser Seite erkannt'), findsOneWidget);

      web.script = () => throw StateError('the page is changing');
      await tester.tap(find.text('Diesen Schein importieren'));
      await tester.pump();
      await tester.pump();
      expect(find.textContaining('lässt sich gerade nicht lesen'), findsOneWidget);
      await tester.pumpWidget(const SizedBox());
    });
  });
}
