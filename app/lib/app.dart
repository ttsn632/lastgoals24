import 'dart:async';

import 'package:app_links/app_links.dart';
import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'config.dart';
import 'data/account_model.dart';
import 'data/push.dart';
import 'logic/login_link.dart';
import 'scope.dart';
import 'screens/age_gate.dart';
import 'screens/assistant_tab.dart';
import 'screens/live_tab.dart';
import 'screens/login.dart';
import 'screens/slips_tab.dart';
import 'theme.dart';

class Lastgoals24App extends StatelessWidget {
  const Lastgoals24App({
    super.key,
    required this.account,
    required this.push,
    required this.prefs,
    this.home,
  });

  final AccountModel account;
  final Push push;
  final SharedPreferences prefs;

  /// Another start screen, for tests.
  final Widget? home;

  @override
  Widget build(BuildContext context) => AccountScope(
    account: account,
    push: push,
    child: MaterialApp(
      title: 'Lastgoals24',
      theme: buildTheme(),
      debugShowCheckedModeBanner: false,
      locale: const Locale('de'),
      supportedLocales: const [Locale('de')],
      localizationsDelegates: GlobalMaterialLocalizations.delegates,
      home: home ?? _Start(prefs: prefs),
    ),
  );
}

/// The question for the age, once; then the app.
class _Start extends StatefulWidget {
  const _Start({required this.prefs});

  final SharedPreferences prefs;

  @override
  State<_Start> createState() => _StartState();
}

class _StartState extends State<_Start> {
  static const _key = 'adult.confirmed';

  late bool _adult = widget.prefs.getBool(_key) ?? false;

  @override
  Widget build(BuildContext context) => _adult
      ? const HomeShell()
      : AgeGate(
          onConfirmed: () {
            widget.prefs.setBool(_key, true);
            setState(() => _adult = true);
          },
        );
}

/// The three tabs. All stay alive, so the goal sound of "Live" is heard everywhere.
class HomeShell extends StatefulWidget {
  const HomeShell({super.key, this.live = const LiveTab()});

  final Widget live;

  @override
  State<HomeShell> createState() => _HomeShellState();
}

class _HomeShellState extends State<HomeShell> with WidgetsBindingObserver {
  static const _slips = 1;

  late final AccountModel _account = AccountScope.read(context);
  StreamSubscription<Uri>? _links;
  StreamSubscription<String>? _news;
  int _tab = 0;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _news = _account.news.listen(_tell);
    _links = AppLinks().uriLinkStream.listen(_open, onError: (Object _) {});
    unawaited(_account.load());
    _account.setActive(true);
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _account.setActive(false);
    _links?.cancel();
    _news?.cancel();
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.inactive) return; // e.g. a system dialog on top
    _account.setActive(state == AppLifecycleState.resumed);
  }

  void _tell(String text) => ScaffoldMessenger.of(context)
    ..clearSnackBars()
    ..showSnackBar(
      SnackBar(
        content: Text(text),
        persist: false,
        action: _tab == _slips
            ? null
            : SnackBarAction(label: 'Ansehen', onPressed: _showSlips),
      ),
    );

  void _showSlips() {
    Navigator.popUntil(context, (route) => route.isFirst);
    setState(() => _tab = _slips);
  }

  void _open(Uri link) {
    final token = tokenFromLink(link, host: Config.baseUrl.host);
    if (token == null || !mounted) return;
    setState(() => _tab = _slips);
    Navigator.push(
      context,
      MaterialPageRoute<void>(builder: (_) => ConfirmLogin(token: token)),
    );
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    body: IndexedStack(
      index: _tab,
      children: [widget.live, const SlipsTab(), const AssistantTab()],
    ),
    bottomNavigationBar: NavigationBar(
      height: 64,
      selectedIndex: _tab,
      onDestinationSelected: (tab) => setState(() => _tab = tab),
      destinations: const [
        NavigationDestination(icon: Icon(Icons.sports_soccer), label: 'Live'),
        NavigationDestination(
          icon: Icon(Icons.receipt_long_outlined),
          selectedIcon: Icon(Icons.receipt_long),
          label: 'Meine Scheine',
        ),
        NavigationDestination(
          icon: Icon(Icons.forum_outlined),
          selectedIcon: Icon(Icons.forum),
          label: 'Assistent',
        ),
      ],
    ),
  );
}
