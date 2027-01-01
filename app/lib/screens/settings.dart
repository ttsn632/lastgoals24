import 'dart:async';

import 'package:flutter/material.dart';

import '../config.dart';
import '../data/account_model.dart';
import '../data/push.dart';
import '../data/web_data.dart';
import '../scope.dart';
import '../theme.dart';
import '../widgets/common.dart';

class SettingsScreen extends StatefulWidget {
  const SettingsScreen({super.key});

  @override
  State<SettingsScreen> createState() => _SettingsScreenState();
}

class _SettingsScreenState extends State<SettingsScreen> {
  @override
  void initState() {
    super.initState();
    // The limits of the day are only shown, so an error here does not matter.
    unawaited(AccountScope.read(context).refreshLimits().catchError((Object _) {}));
  }

  Future<void> _forgetBookmakers(BuildContext context) async {
    final messenger = ScaffoldMessenger.of(context);
    final yes = await confirm(
      context,
      'Bei allen Anbietern abmelden?',
      'Alle Daten der Webseiten in dieser App werden gelöscht: deine Anmeldungen bei '
          'Wettanbietern und auch deine Live-Einstellungen, zum Beispiel der Tor-Sound. '
          'Deine Scheine bleiben.',
      'Abmelden',
    );
    if (!yes) return;
    String message;
    try {
      await WebData.instance.clear();
      message =
          'Du bist bei allen Anbietern abgemeldet. '
          'Deine Live-Einstellungen wurden zurückgesetzt.';
    } on Exception {
      message = 'Das Abmelden hat nicht geklappt. Versuch es noch mal.';
    }
    messenger.showSnackBar(SnackBar(content: Text(message)));
  }

  Future<void> _deleteAccount(BuildContext context, AccountModel account) async {
    final close = closerOf(context);
    final yes = await confirm(
      context,
      'Konto löschen?',
      'Dein Konto wird mit allen Scheinen, Originalscheinen, Zeichnungen, '
          'Nachrichten und Anmeldungen gelöscht, sofort und endgültig.',
      'Alles löschen',
    );
    if (!yes) return;
    await account.deleteAccount();
    close();
  }

  @override
  Widget build(BuildContext context) {
    final account = AccountScope.of(context);
    final view = account.account;
    final left = [
      if (view?.scan.available ?? false) '${view!.scan.leftToday} Scheine lesen',
      if (view?.chat.available ?? false) '${view!.chat.leftToday} Fragen',
    ];
    return Scaffold(
      appBar: AppBar(title: const Text('Einstellungen')),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          if (view != null)
            Panel(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                spacing: 10,
                children: [
                  Text('Angemeldet als ${view.email}'),
                  if (left.isNotEmpty)
                    Text(
                      'Heute noch frei: ${left.join(', ')}',
                      style: const TextStyle(color: Palette.text, fontSize: 12),
                    ),
                  ActionButton(
                    label: 'Abmelden',
                    filled: false,
                    onPressed: () async {
                      final close = closerOf(context);
                      await account.logOut();
                      close();
                    },
                  ),
                ],
              ),
            ),
          const SizedBox(height: 12),
          Panel(
            padding: EdgeInsets.zero,
            child: ListTile(
              leading: const Icon(Icons.lock_reset),
              title: const Text('Bei Wettanbietern abmelden'),
              subtitle: const Text('Setzt auch deine Live-Einstellungen zurück'),
              onTap: () => _forgetBookmakers(context),
            ),
          ),
          const SizedBox(height: 12),
          const HelpPanel(),
          const SizedBox(height: 12),
          Panel(
            padding: EdgeInsets.zero,
            child: Column(
              children: [
                for (final (label, fragment) in const [
                  ('Impressum', 'impressum'),
                  ('Datenschutz', 'datenschutz'),
                ])
                  ListTile(
                    title: Text(label),
                    trailing: const Icon(Icons.open_in_new, size: 18),
                    onTap: () =>
                        openLink(Config.baseUrl.replace(fragment: fragment).toString()),
                  ),
                ListTile(
                  title: const Text('Lizenzen'),
                  trailing: const Icon(Icons.chevron_right),
                  onTap: () =>
                      showLicensePage(context: context, applicationName: 'Lastgoals24'),
                ),
              ],
            ),
          ),
          const SizedBox(height: 12),
          if (view != null)
            ActionButton(
              label: 'Konto löschen',
              filled: false,
              danger: true,
              onPressed: () => _deleteAccount(context, account),
            ),
        ],
      ),
    );
  }
}

/// The free help of the Bundesinstitut für Öffentliche Gesundheit.
class HelpPanel extends StatelessWidget {
  const HelpPanel({super.key});

  @override
  Widget build(BuildContext context) => Panel(
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 10,
      children: const [
        Text(
          'Spielen kann süchtig machen',
          style: TextStyle(fontSize: 16, fontWeight: FontWeight.w800),
        ),
        Text(
          'Lastgoals24 zeigt nur deine eigenen Scheine. In der App kann man nicht wetten, '
          'und sie ist nur für Menschen ab 18. Wird dir das Spielen zu viel, gibt es unter '
          'buwei.de kostenlose und anonyme Hilfe.',
          style: TextStyle(color: Palette.text, height: 1.45),
        ),
        OutlinedButton(onPressed: _openHelp, child: Text('Hilfe auf buwei.de')),
      ],
    ),
  );

  static void _openHelp() => openLink('https://www.buwei.de');
}

/// "Benachrichtigungen": what to be told about. Nothing opens it until the server sends push
/// messages.
class NotificationsScreen extends StatefulWidget {
  const NotificationsScreen({super.key});

  @override
  State<NotificationsScreen> createState() => _NotificationsScreenState();
}

class _NotificationsScreenState extends State<NotificationsScreen> {
  bool _busy = false;

  Future<void> _switch(Push push, bool on) async {
    final messenger = ScaffoldMessenger.of(context);
    setState(() => _busy = true);
    if (on) {
      if (!await push.enable()) {
        messenger.showSnackBar(
          const SnackBar(
            content: Text(
              'Benachrichtigungen sind nicht erlaubt. Schalte sie in den Einstellungen '
              'des Handys für Lastgoals24 ein.',
            ),
          ),
        );
      }
    } else {
      await push.disable();
    }
    if (mounted) setState(() => _busy = false);
  }

  @override
  Widget build(BuildContext context) {
    final push = AccountScope.pushOf(context);
    return Scaffold(
      appBar: AppBar(title: const Text('Benachrichtigungen')),
      body: ListenableBuilder(
        listenable: push,
        builder: (context, _) => ListView(
          padding: const EdgeInsets.all(16),
          children: [
            if (!push.available) ...[
              const Panel(
                child: Text(
                  'Benachrichtigungen kommen mit einem der nächsten Updates. '
                  'Deine Auswahl kannst du schon jetzt treffen.',
                  style: TextStyle(color: Palette.text, height: 1.45),
                ),
              ),
              const SizedBox(height: 12),
            ],
            Panel(
              padding: EdgeInsets.zero,
              child: Column(
                children: [
                  SwitchListTile(
                    title: const Text(
                      'Benachrichtigungen',
                      style: TextStyle(fontWeight: FontWeight.w700),
                    ),
                    subtitle: Text(push.enabled ? 'An' : 'Aus'),
                    value: push.enabled,
                    onChanged: !push.available || _busy
                        ? null
                        : (on) => _switch(push, on),
                  ),
                  const Divider(height: 1),
                  for (final notice in Notice.values)
                    SwitchListTile(
                      title: Text(notice.title),
                      subtitle: Text(notice.description),
                      value: push.wants(notice),
                      onChanged: push.available && !push.enabled
                          ? null
                          : (on) => push.setWants(notice, on),
                    ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}
