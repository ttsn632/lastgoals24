import 'package:flutter/material.dart';

import '../data/account_model.dart';
import '../data/api.dart';
import '../data/models.dart';
import '../logic/bookmakers.dart';
import '../scope.dart';
import '../theme.dart';
import '../widgets/common.dart';
import 'account_gate.dart';
import 'slip_detail.dart';

/// What the assistant points out by itself: slips with a single game left.
List<(Slip, String)> hints(List<Slip> slips) => [
  for (final slip in slips)
    if (slip.lastOpenTip case final tip?)
      (
        slip,
        'Check mal ${slip.ticket.isEmpty ? '„${slip.name}“' : 'Schein Nr. ${slip.ticket}'} '
            '(${bookmakerLabel(slip.bookmaker)}): '
            'nur noch ein Spiel offen, ${tip.match}, dein Tipp ${tip.label}.',
      ),
];

class AssistantTab extends StatelessWidget {
  const AssistantTab({super.key});

  @override
  Widget build(BuildContext context) => AccountGate(
    title: 'Dein Assistent',
    // Another account starts with its own conversation.
    builder: (context) => _Chat(key: ValueKey(AccountScope.of(context).account?.email)),
  );
}

class _Chat extends StatefulWidget {
  const _Chat({super.key});

  @override
  State<_Chat> createState() => _ChatState();
}

class _ChatState extends State<_Chat> {
  static const _questions = {
    'Offene Scheine': 'Welche Scheine sind offen?',
    'Gewinn diesen Monat': 'Was habe ich diesen Monat gewonnen?',
    'Was fehlt noch?': 'Was fehlt meinen offenen Scheinen noch?',
  };
  static const _maxQuestion = 500;

  final _input = TextEditingController();
  final _scroll = ScrollController();
  List<ChatMessage> _messages = const [];
  bool _waiting = false;
  String _error = '';

  /// The request for the earlier conversation while it runs.
  Future<void>? _loading;
  bool _loaded = false;

  /// Why the earlier conversation is missing.
  String _historyError = '';

  @override
  void initState() {
    super.initState();
    _loadHistory();
  }

  @override
  void dispose() {
    _input.dispose();
    _scroll.dispose();
    super.dispose();
  }

  void _loadHistory() => setState(() {
    _historyError = '';
    _loading = _fetchHistory();
  });

  /// Never runs next to a question, so the server's list has every answer shown so far. Only
  /// a question that waits for this is not in it.
  Future<void> _fetchHistory() async {
    try {
      final history = await AccountScope.read(context).request((api) => api.chat());
      if (!mounted || _loaded) return;
      setState(() {
        _messages = [...history, if (_waiting) _messages.last];
        _loaded = true;
      });
      _toEnd();
    } on ApiException catch (error) {
      if (mounted && !_loaded) setState(() => _historyError = error.message);
    } finally {
      if (mounted) setState(() => _loading = null);
    }
  }

  Future<void> _guard(Future<void> Function() run) async {
    setState(() => _error = '');
    try {
      await run();
    } on ApiException catch (error) {
      if (mounted) setState(() => _error = error.message);
    }
  }

  void _toEnd() => WidgetsBinding.instance.addPostFrameCallback((_) {
    if (_scroll.hasClients) {
      _scroll.animateTo(
        0, // the list is reversed
        duration: const Duration(milliseconds: 250),
        curve: Curves.easeOut,
      );
    }
  });

  Future<void> _ask(String text) async {
    final question = text.trim();
    if (question.isEmpty || _waiting) return;
    final account = AccountScope.read(context);
    final message = ChatMessage(fromUser: true, text: question);
    setState(() {
      _messages = [..._messages, message];
      _waiting = true;
    });
    _input.clear();
    _toEnd();
    await _loading;
    if (!mounted) return;
    await _guard(() async {
      try {
        final answer = await account.request((api) => api.ask(question));
        if (mounted) setState(() => _messages = [..._messages, answer]);
      } on ApiException {
        if (mounted) {
          // The server did not keep the question either.
          setState(() => _messages = [..._messages]..remove(message));
          if (_input.text.isEmpty) _input.text = question;
        }
        rethrow;
      } finally {
        if (mounted) setState(() => _waiting = false);
      }
    });
    _toEnd();
  }

  Future<void> _clear() async {
    final yes = await confirm(
      context,
      'Unterhaltung löschen?',
      'Alle Fragen und Antworten werden gelöscht. Deine Scheine bleiben.',
      'Löschen',
    );
    if (!yes || !mounted) return;
    await _guard(() async {
      await AccountScope.read(context).request((api) => api.clearChat());
      if (!mounted) return;
      setState(() {
        _messages = const [];
        _loaded = true;
        _historyError = '';
      });
    });
  }

  @override
  Widget build(BuildContext context) {
    final account = AccountScope.of(context);
    if (!account.account!.chat.available) {
      return Scaffold(
        appBar: AppBar(title: const Text('Dein Assistent')),
        body: const InfoPage(
          icon: Icons.forum_outlined,
          title: 'Gerade nicht da',
          text: 'Der Assistent ist auf dem Server gerade nicht eingerichtet.',
        ),
      );
    }
    final items = [
      const _Answer(
        'Hallo! Frag mich, welche Scheine offen sind, wie es gerade steht oder wie dein '
        'Monat lief.',
      ),
      for (final (slip, text) in hints(account.slips)) ...[
        _Answer(text),
        _card(account, slip),
      ],
      for (final message in _messages) ..._bubbles(account, message),
      if (_waiting) const _Typing(),
    ];
    return Scaffold(
      appBar: AppBar(
        title: const Text('Dein Assistent'),
        actions: [
          if (_messages.isNotEmpty && !_waiting && _loading == null)
            IconButton(
              tooltip: 'Unterhaltung löschen',
              icon: const Icon(Icons.delete_outline),
              onPressed: _clear,
            ),
        ],
      ),
      body: Column(
        children: [
          Expanded(
            child: Align(
              alignment: Alignment.topCenter,
              child: ListView.separated(
                controller: _scroll,
                reverse: true,
                shrinkWrap: true,
                padding: const EdgeInsets.all(16),
                itemCount: items.length,
                separatorBuilder: (_, _) => const SizedBox(height: 8),
                itemBuilder: (_, index) => items[items.length - 1 - index],
              ),
            ),
          ),
          Material(
            color: Colors.white,
            child: Padding(
              padding: const EdgeInsets.fromLTRB(12, 8, 12, 10),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                spacing: 8,
                children: [
                  if (_historyError.isNotEmpty)
                    Row(
                      spacing: 8,
                      children: [
                        Expanded(
                          child: ErrorText(
                            'Deine bisherige Unterhaltung fehlt hier. $_historyError',
                          ),
                        ),
                        TextButton(
                          onPressed: _waiting ? null : _loadHistory,
                          child: const Text('Nochmal laden'),
                        ),
                      ],
                    ),
                  if (_error.isNotEmpty) ErrorText(_error),
                  SingleChildScrollView(
                    scrollDirection: Axis.horizontal,
                    child: Row(
                      spacing: 6,
                      children: [
                        for (final MapEntry(:key, :value) in _questions.entries)
                          ActionChip(
                            label: Text(key),
                            shape: const StadiumBorder(),
                            onPressed: _waiting ? null : () => _ask(value),
                          ),
                      ],
                    ),
                  ),
                  Row(
                    spacing: 8,
                    children: [
                      Expanded(
                        child: TextField(
                          controller: _input,
                          maxLength: _maxQuestion,
                          minLines: 1,
                          maxLines: 4,
                          textInputAction: TextInputAction.send,
                          onSubmitted: _ask,
                          decoration: const InputDecoration(
                            hintText: 'Frag nach deinen Scheinen …',
                            counterText: '',
                          ),
                        ),
                      ),
                      IconButton.filled(
                        tooltip: 'Senden',
                        icon: const Icon(Icons.arrow_upward),
                        onPressed: _waiting ? null : () => _ask(_input.text),
                      ),
                    ],
                  ),
                ],
              ),
            ),
          ),
        ],
      ),
    );
  }

  /// Cards show the slip as it stands now, not as it stood when the answer came.
  Widget _card(AccountModel account, Slip slip) => SlipCard(
    slip: account.slip(slip.id) ?? slip,
    onTap: () => openSlip(context, slip.id),
  );

  Iterable<Widget> _bubbles(AccountModel account, ChatMessage message) => [
    if (message.fromUser) _Question(message.text) else _Answer(message.text),
    for (final slip in message.slips) _card(account, slip),
    if (message.note.isNotEmpty) _Answer(message.note),
  ];
}

class _Bubble extends StatelessWidget {
  const _Bubble({required this.mine, required this.child});

  final bool mine;
  final Widget child;

  @override
  Widget build(BuildContext context) => Align(
    alignment: mine ? Alignment.centerRight : Alignment.centerLeft,
    child: Container(
      constraints: const BoxConstraints(maxWidth: 320),
      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
      decoration: BoxDecoration(
        color: mine ? Palette.ink : Colors.white,
        borderRadius: BorderRadius.circular(16),
      ),
      child: child,
    ),
  );
}

class _Question extends StatelessWidget {
  const _Question(this.text);

  final String text;

  @override
  Widget build(BuildContext context) => _Bubble(
    mine: true,
    child: Text(text, style: const TextStyle(color: Colors.white, height: 1.4)),
  );
}

class _Answer extends StatelessWidget {
  const _Answer(this.text);

  final String text;

  @override
  Widget build(BuildContext context) =>
      _Bubble(mine: false, child: Text(text, style: const TextStyle(height: 1.4)));
}

class _Typing extends StatelessWidget {
  const _Typing();

  @override
  Widget build(BuildContext context) => const _Bubble(
    mine: false,
    child: SizedBox.square(
      dimension: 18,
      child: CircularProgressIndicator(
        strokeWidth: 2.4,
        semanticsLabel: 'Assistent schreibt',
      ),
    ),
  );
}
