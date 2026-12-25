import 'package:flutter/material.dart';

import '../data/account_model.dart';
import '../scope.dart';
import '../widgets/common.dart';
import 'login.dart';

/// Shows [builder] to logged-in users, and to all others what is in the way.
class AccountGate extends StatelessWidget {
  const AccountGate({super.key, required this.title, required this.builder});

  final String title;
  final WidgetBuilder builder;

  @override
  Widget build(BuildContext context) {
    final account = AccountScope.of(context);
    if (account.loggedIn) return builder(context);
    return Scaffold(
      appBar: AppBar(title: Text(title)),
      body: switch (account.phase) {
        AccountPhase.offline => InfoPage(
          icon: Icons.wifi_off,
          title: 'Keine Verbindung',
          text: account.problem,
          action: FilledButton(
            onPressed: account.load,
            child: const Text('Nochmal versuchen'),
          ),
        ),
        AccountPhase.disabled => InfoPage(
          icon: Icons.receipt_long_outlined,
          title: 'Bald verfügbar',
          text:
              'Konten und Wettscheine sind auf dem Server noch nicht eingeschaltet. '
              'Die Live-Ergebnisse kannst du schon ansehen.',
          action: OutlinedButton(
            onPressed: account.load,
            child: const Text('Nochmal prüfen'),
          ),
        ),
        AccountPhase.loggedOut => const LoginForm(),
        _ => const Center(child: CircularProgressIndicator()),
      },
    );
  }
}
