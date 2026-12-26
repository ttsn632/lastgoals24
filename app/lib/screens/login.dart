import 'package:flutter/material.dart';

import '../config.dart';
import '../logic/login_link.dart';
import '../scope.dart';
import '../theme.dart';
import '../widgets/common.dart';

/// Login without a password: ask for a mail, then open its link or paste it.
class LoginForm extends StatefulWidget {
  const LoginForm({super.key});

  @override
  State<LoginForm> createState() => _LoginFormState();
}

class _LoginFormState extends State<LoginForm> {
  final _email = TextEditingController();
  final _code = TextEditingController();
  String? _sentTo;

  @override
  void dispose() {
    _email.dispose();
    _code.dispose();
    super.dispose();
  }

  Future<void> _send() async {
    final email = _email.text.trim();
    await AccountScope.read(context).api.requestLoginLink(email);
    if (mounted) setState(() => _sentTo = email);
  }

  @override
  Widget build(BuildContext context) => ListView(
    padding: const EdgeInsets.all(16),
    children: [
      Panel(
        padding: const EdgeInsets.all(18),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          spacing: 12,
          children: _sentTo == null ? _askForMail() : _askForCode(),
        ),
      ),
      const LegalNote(),
    ],
  );

  static const _title = TextStyle(fontSize: 20, fontWeight: FontWeight.w800);
  static const _body = TextStyle(color: Palette.text, height: 1.45);

  List<Widget> _askForMail() => [
    const Text('Anmelden', style: _title),
    const Text(
      'Leg deine Wettscheine als digitale Kopie ab und sieh live, wie jeder Tipp steht. '
      'Du bekommst einen Link per E-Mail, ein Passwort brauchst du nicht.',
      style: _body,
    ),
    TextField(
      controller: _email,
      keyboardType: TextInputType.emailAddress,
      autofillHints: const [AutofillHints.email],
      autocorrect: false,
      onChanged: (_) => setState(() {}),
      decoration: const InputDecoration(
        labelText: 'E-Mail-Adresse',
        hintText: 'deine@email.de',
      ),
    ),
    ActionButton(
      key: const ValueKey('send'),
      label: 'Anmeldelink schicken',
      enabled: _email.text.contains('@'),
      onPressed: _send,
    ),
    TextButton(
      onPressed: () => setState(() => _sentTo = ''),
      child: const Text('Ich habe schon einen Link'),
    ),
  ];

  List<Widget> _askForCode() {
    final token = tokenFromInput(_code.text, host: Config.baseUrl.host);
    return [
      const Text('Schau in dein Postfach', style: _title),
      Text(
        '${_sentTo!.isEmpty ? '' : 'Wir haben einen Link an $_sentTo geschickt. '}'
        'Öffne den Link auf diesem Handy. Geht dabei der Browser statt der App auf, '
        'kopiere den Link aus der E-Mail und füge ihn hier ein.',
        style: _body,
      ),
      TextField(
        controller: _code,
        autocorrect: false,
        enableSuggestions: false,
        onChanged: (_) => setState(() {}),
        decoration: const InputDecoration(labelText: 'Link oder Code aus der E-Mail'),
      ),
      ActionButton(
        key: const ValueKey('log in'),
        label: 'Anmelden',
        enabled: token != null,
        onPressed: () => AccountScope.read(context).logIn(token!),
      ),
      TextButton(
        onPressed: () => setState(() {
          _sentTo = null;
          _code.clear();
        }),
        child: const Text('Neuen Link anfordern'),
      ),
    ];
  }
}

/// Opened by a login link. Asks first, so that a link from someone else logs nobody in.
class ConfirmLogin extends StatelessWidget {
  const ConfirmLogin({super.key, required this.token});

  final String token;

  @override
  Widget build(BuildContext context) {
    final account = AccountScope.of(context);
    final current = account.account?.email;
    return Scaffold(
      appBar: AppBar(title: const Text('Anmelden')),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          Panel(
            padding: const EdgeInsets.all(18),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              spacing: 12,
              children: [
                const Text(
                  'Fast geschafft',
                  style: TextStyle(fontSize: 20, fontWeight: FontWeight.w800),
                ),
                Text(
                  current == null
                      ? 'Bestätige die Anmeldung auf diesem Handy. Nur, wenn du den Link '
                            'selbst angefordert hast.'
                      : 'Du bist schon als $current angemeldet. Mit diesem Link wechselst '
                            'du das Konto.',
                  style: const TextStyle(color: Palette.text, height: 1.45),
                ),
                ActionButton(
                  label: 'Jetzt anmelden',
                  onPressed: () async {
                    final close = closerOf(context);
                    await account.logIn(token);
                    close();
                  },
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}
