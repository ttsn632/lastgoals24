import 'dart:async';
import 'dart:math' as math;
import 'dart:typed_data';

import 'package:flutter/material.dart';

import '../data/api.dart';
import '../data/models.dart';
import '../logic/format.dart';
import '../scope.dart';
import '../theme.dart';
import '../widgets/common.dart';
import 'fixture_picker.dart';
import 'slip_detail.dart';

/// Let the server read a slip, then have it checked. Nothing is stored before that.
Future<void> readSlip(
  BuildContext context, {
  required Future<DraftSlip> Function(Api api) read,
  required SlipOrigin origin,
  String? bookmaker,
  Uint8List? preview,
}) => Navigator.push(
  context,
  MaterialPageRoute<void>(
    builder: (_) => _ReadingScreen(
      read: read,
      origin: origin,
      bookmaker: bookmaker,
      preview: preview,
    ),
  ),
);

Future<void> openDraft(BuildContext context, DraftSlip draft) => Navigator.push(
  context,
  MaterialPageRoute<void>(builder: (_) => DraftScreen(draft: draft)),
);

class _ReadingScreen extends StatefulWidget {
  const _ReadingScreen({
    required this.read,
    required this.origin,
    required this.bookmaker,
    required this.preview,
  });

  final Future<DraftSlip> Function(Api api) read;
  final SlipOrigin origin;
  final String? bookmaker;
  final Uint8List? preview;

  @override
  State<_ReadingScreen> createState() => _ReadingScreenState();
}

class _ReadingScreenState extends State<_ReadingScreen> {
  String _error = '';
  DraftSlip? _draft;

  @override
  void initState() {
    super.initState();
    _read();
  }

  Future<void> _read() async {
    setState(() => _error = '');
    final account = AccountScope.read(context);
    final DraftSlip draft;
    try {
      draft = await account.request(widget.read);
    } on ApiException catch (error) {
      if (mounted) setState(() => _error = error.message);
      return;
    }
    if (!mounted) return;
    if (!draft.supported) {
      setState(
        () => _error =
            'Systemwetten und mehrere Wetten auf einmal kann Lastgoals24 noch nicht '
            'auswerten. Öffne genau einen Schein und versuch es noch mal.',
      );
      return;
    }
    draft
      ..origin = widget.origin
      ..bookmaker = widget.bookmaker ?? draft.bookmaker;
    setState(() => _draft = draft);
  }

  @override
  Widget build(BuildContext context) => _draft == null
      ? _buildReading()
      : DraftScreen(draft: _draft!, preview: widget.preview);

  Widget _buildReading() => Scaffold(
    appBar: AppBar(title: const Text('Schein lesen')),
    body: _error.isNotEmpty
        ? InfoPage(
            icon: Icons.receipt_long_outlined,
            title: 'Das hat nicht geklappt',
            text: _error,
            action: Column(
              spacing: 8,
              children: [
                FilledButton(onPressed: _read, child: const Text('Nochmal versuchen')),
                OutlinedButton(
                  onPressed: () => Navigator.pop(context),
                  child: const Text('Zurück'),
                ),
              ],
            ),
          )
        : Column(
            children: [
              if (widget.preview != null) Expanded(child: _Preview(widget.preview!)),
              const Padding(
                padding: EdgeInsets.all(32),
                child: Column(
                  spacing: 16,
                  children: [
                    CircularProgressIndicator(),
                    Text(
                      'Schein wird gelesen …',
                      style: TextStyle(fontWeight: FontWeight.w700),
                    ),
                    Text(
                      'Das dauert meist nur ein paar Sekunden.',
                      style: TextStyle(color: Palette.text),
                    ),
                  ],
                ),
              ),
            ],
          ),
  );
}

class _Preview extends StatelessWidget {
  const _Preview(this.image);

  final Uint8List image;

  @override
  Widget build(BuildContext context) => InteractiveViewer(
    child: Center(
      child: Image.memory(
        image,
        cacheWidth: 1200,
        fit: BoxFit.contain,
        semanticLabel: 'Dein Schein',
        errorBuilder: (_, _, _) => const SizedBox.shrink(),
      ),
    ),
  );
}

/// Check what was read, correct it, or type a slip in; then store it.
class DraftScreen extends StatefulWidget {
  const DraftScreen({super.key, required this.draft, this.preview});

  final DraftSlip draft;
  final Uint8List? preview;

  @override
  State<DraftScreen> createState() => _DraftScreenState();
}

class _DraftScreenState extends State<DraftScreen> {
  late bool _editing = widget.draft.missing.isNotEmpty;

  bool _saving = false;

  bool get _typed => widget.draft.origin == SlipOrigin.manual;

  Future<void> _save() async {
    final missing = widget.draft.missing;
    if (missing.isNotEmpty) {
      throw ApiException(0, 'Es fehlt noch: ${missing.join(', ')}.');
    }
    final route = ModalRoute.of(context)!;
    final navigator = Navigator.of(context);
    final account = AccountScope.read(context);
    final Slip slip;
    setState(() => _saving = true);
    try {
      slip = await account.add(widget.draft, original: widget.preview);
    } finally {
      if (mounted) setState(() => _saving = false);
    }
    if (route.isCurrent) {
      navigator.popUntil((route) => route.isFirst);
      unawaited(navigator.push(slipRoute(slip.id, imported: true)));
    } else if (route.isActive) {
      navigator.removeRoute(route);
    }
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(
      title: Text(
        _typed
            ? 'Schein eintragen'
            : _editing
            ? 'Schein korrigieren'
            : 'Erkannt · bitte prüfen',
      ),
    ),
    body: ListView(
      padding: const EdgeInsets.all(16),
      children: [
        if (widget.preview != null) ...[
          ClipRRect(
            borderRadius: BorderRadius.circular(14),
            child: ColoredBox(
              color: Palette.ink,
              child: SizedBox(height: 220, child: _Preview(widget.preview!)),
            ),
          ),
          const SizedBox(height: 12),
        ],
        for (final child in _editing ? _form() : _summary())
          ExcludeFocus(
            key: child.key,
            excluding: _saving,
            child: AbsorbPointer(absorbing: _saving, child: child),
          ),
      ],
    ),
    bottomNavigationBar: _saveBar(context),
  );

  /// A bottom bar and not part of the body, so that messages appear above the button. The
  /// Scaffold leaves such a bar behind the keyboard, hence the padding.
  Widget _saveBar(BuildContext context) {
    final media = MediaQuery.of(context);
    final keyboard = media.viewInsets.bottom;
    final free = media.size.height - media.padding.top - kToolbarHeight - keyboard;
    return Padding(
      padding: EdgeInsets.only(bottom: keyboard),
      child: Material(
        color: Colors.white,
        child: SafeArea(
          top: false,
          child: ConstrainedBox(
            constraints: BoxConstraints(maxHeight: math.max(0, free / 2)),
            child: SingleChildScrollView(
              padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 10),
              child: ActionButton(label: 'Schein speichern', onPressed: _save),
            ),
          ),
        ),
      ),
    );
  }

  List<Widget> _summary() {
    final draft = widget.draft;
    return [
      Panel(
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          spacing: 10,
          children: [
            Row(
              spacing: 8,
              children: [
                BookmakerBadge(draft.bookmaker),
                Expanded(
                  child: Text(
                    draft.ticket.isEmpty ? '' : 'Ticket ${draft.ticket}',
                    overflow: TextOverflow.ellipsis,
                    style: _small,
                  ),
                ),
                Text(
                  draft.tips.length == 1 ? '1 Tipp' : '${draft.tips.length} Tipps',
                  style: const TextStyle(fontWeight: FontWeight.w700),
                ),
              ],
            ),
            for (final tip in draft.tips) ...[const Divider(height: 1), _summaryTip(tip)],
            const Divider(height: 1),
            Wrap(
              spacing: 16,
              runSpacing: 4,
              children: [
                Text('Einsatz ${euros(draft.stakeCents!)}'),
                Text(
                  'Möglicher Gewinn ${euros(draft.payoutCents!)}',
                  style: const TextStyle(fontWeight: FontWeight.w700),
                ),
              ],
            ),
          ],
        ),
      ),
      const SizedBox(height: 14),
      OutlinedButton(
        onPressed: () => setState(() => _editing = true),
        child: const Text('Korrigieren'),
      ),
    ];
  }

  Widget _summaryTip(DraftTip tip) {
    final start = tipWhen(tip.start, tip.kickoffDate);
    final fixture = tip.fixture;
    return Row(
      spacing: 10,
      children: [
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            spacing: 2,
            children: [
              Text(
                fixture == null
                    ? '${tip.home} – ${tip.away}'
                    : '${fixture.home} – ${fixture.away}',
                style: const TextStyle(fontWeight: FontWeight.w600),
              ),
              if (start.isNotEmpty) Text(start, style: _small),
              if (fixture == null)
                const Text(
                  'Spiel nicht gefunden, bitte korrigieren',
                  style: TextStyle(
                    fontSize: 12,
                    color: Color(0xFFB45309),
                    fontWeight: FontWeight.w600,
                  ),
                ),
            ],
          ),
        ),
        Flexible(
          flex: 0,
          child: Text(betLabel(tip), style: const TextStyle(fontWeight: FontWeight.w700)),
        ),
        if (tip.odds != null) Text(oddsText(tip.odds!)),
      ],
    );
  }

  static const _small = TextStyle(fontSize: 12, color: Palette.text);

  List<Widget> _form() {
    final draft = widget.draft;
    int? cents(String text) => switch (parseNumber(text)) {
      final value? => (value * 100).round(),
      null => null,
    };
    String money(int? cents) => cents == null ? '' : amount(cents / 100);
    return [
      if (!_typed)
        const Padding(
          padding: EdgeInsets.only(bottom: 12),
          child: Text(
            'Prüf bitte alle Angaben. Leere Felder waren nicht lesbar.',
            style: TextStyle(color: Palette.text),
          ),
        ),
      for (final (index, tip) in draft.tips.indexed) ...[
        _TipFields(
          key: ObjectKey(tip),
          tip: tip,
          number: index + 1,
          onRemove: draft.tips.length > 1
              ? () => setState(() => draft.tips.remove(tip))
              : null,
        ),
        const SizedBox(height: 10),
      ],
      if (draft.tips.length < 20)
        OutlinedButton(
          onPressed: () =>
              setState(() => draft.tips.add(DraftTip(kickoff: draft.tips.last.start))),
          child: const Text('+ Tipp'),
        ),
      const SizedBox(height: 10),
      Panel(
        child: Builder(
          builder: (context) => Column(
            spacing: 10,
            children: [
              _Field(
                label: 'Einsatz in €',
                value: draft.typedStake ?? money(draft.stakeCents),
                number: true,
                onChanged: (text) => draft
                  ..typedStake = text
                  ..stakeCents = cents(text),
              ),
              _Field(
                label: 'Möglicher Gewinn in €',
                value: draft.typedPayout ?? money(draft.payoutCents),
                number: true,
                onChanged: (text) => draft
                  ..typedPayout = text
                  ..payoutCents = cents(text),
              ),
              _Field(
                label: 'Wettanbieter (leer = Wettbüro)',
                value: draft.bookmaker,
                suggestions: AccountScope.read(context).account?.bookmakers ?? const [],
                onChanged: (text) => draft.bookmaker = text,
              ),
              _Field(
                label: 'Ticketnummer (optional)',
                value: draft.ticket,
                maxLength: 40,
                onChanged: (text) => draft.ticket = text,
              ),
              _Field(
                label: 'Name (optional)',
                value: draft.name,
                onChanged: (text) => draft.name = text,
              ),
            ],
          ),
        ),
      ),
    ];
  }
}

/// The fields of one tip; writes into [tip].
class _TipFields extends StatefulWidget {
  const _TipFields({super.key, required this.tip, required this.number, this.onRemove});

  final DraftTip tip;
  final int number;
  final VoidCallback? onRemove;

  @override
  State<_TipFields> createState() => _TipFieldsState();
}

class _TipFieldsState extends State<_TipFields> {
  static const _lines = [0.5, 1.5, 2.5, 3.5, 4.5, 5.5, 6.5];

  DraftTip get tip => widget.tip;

  /// Fields start over when a match fills them in.
  int _version = 0;

  /// Other names or another time may mean another match: the server looks for it on saving.
  void _rename(VoidCallback change) => setState(() {
    change();
    tip.fixture = null;
  });

  Future<void> _pickMatch() async {
    final fixture = await pickFixture(context, day: tip.start ?? tip.kickoffDate);
    if (fixture == null || !mounted) return;
    setState(() {
      tip
        ..fixture = fixture
        ..home = fixture.home
        ..away = fixture.away;
      _version++;
    });
  }

  Future<void> _pickKickoff() async {
    final before = tip.start ?? tip.kickoffDate ?? DateTime.now();
    final day = await showDatePicker(
      context: context,
      initialDate: before,
      firstDate: before.subtract(const Duration(days: 400)),
      lastDate: before.add(const Duration(days: 400)),
    );
    if (day == null || !mounted) return;
    final time = await showTimePicker(
      context: context,
      initialTime: TimeOfDay.fromDateTime(before),
    );
    if (time == null || !mounted) return;
    _rename(
      () => tip.kickoff = DateTime(day.year, day.month, day.day, time.hour, time.minute),
    );
  }

  void _pickBet(String? value) => setState(() {
    final parts = value!.split(':');
    tip
      ..market = parts[0]
      ..selection = parts.length > 1 ? parts[1] : null
      ..line = parts[0] == 'over_under' ? tip.line ?? 2.5 : null;
  });

  @override
  Widget build(BuildContext context) {
    final fixture = tip.fixture;
    final start = tipWhen(tip.start, tip.kickoffDate);
    final lines = {..._lines, ?tip.line}.toList()..sort();
    return Panel(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        spacing: 10,
        children: [
          Row(
            children: [
              Expanded(
                child: Text(
                  'Tipp ${widget.number}',
                  style: const TextStyle(fontWeight: FontWeight.w800),
                ),
              ),
              if (widget.onRemove != null)
                TextButton(onPressed: widget.onRemove, child: const Text('Entfernen')),
            ],
          ),
          _Field(
            key: ValueKey('home $_version'),
            label: 'Heim',
            value: tip.home,
            onChanged: (text) => _rename(() => tip.home = text),
          ),
          _Field(
            key: ValueKey('away $_version'),
            label: 'Auswärts',
            value: tip.away,
            onChanged: (text) => _rename(() => tip.away = text),
          ),
          OutlinedButton(
            onPressed: _pickKickoff,
            child: Text(start.isEmpty ? 'Anstoß wählen' : 'Anstoß: $start'),
          ),
          DropdownButtonFormField<String>(
            isExpanded: true,
            initialValue: tip.selection == null
                ? tip.market
                : '${tip.market}:${tip.selection}',
            decoration: const InputDecoration(labelText: 'Tipp'),
            items: [
              for (final MapEntry(:key, :value) in bets.entries)
                DropdownMenuItem(value: key, child: Text(value)),
            ],
            onChanged: _pickBet,
          ),
          if (tip.market == 'over_under')
            DropdownButtonFormField<double>(
              initialValue: tip.line,
              decoration: const InputDecoration(labelText: 'Tore'),
              items: [
                for (final line in lines)
                  DropdownMenuItem(value: line, child: Text(lineText(line))),
              ],
              onChanged: (line) => tip.line = line,
            ),
          if (tip.market == 'other')
            _Field(
              key: const ValueKey('text'),
              label: 'Wette genau wie auf dem Schein',
              value: tip.text,
              maxLength: 200,
              onChanged: (text) => tip.text = text,
            ),
          _Field(
            key: const ValueKey('odds'),
            label: 'Quote',
            value: tip.typedOdds ?? (tip.odds == null ? '' : oddsText(tip.odds!)),
            number: true,
            onChanged: (text) => tip
              ..typedOdds = text
              ..odds = text.trim().isEmpty ? null : parseOdds(text) ?? double.nan,
          ),
          Row(
            children: [
              Expanded(
                child: Text(
                  fixture == null
                      ? 'Noch keinem Spiel zugeordnet'
                      : '✓ ${fixture.home} – ${fixture.away}, ${when(fixture.kickoff)}',
                  style: TextStyle(
                    fontSize: 12,
                    color: fixture == null ? Palette.text : const Color(0xFF15803D),
                  ),
                ),
              ),
              TextButton(
                onPressed: _pickMatch,
                child: Text(fixture == null ? 'Spiel suchen' : 'Ändern'),
              ),
            ],
          ),
        ],
      ),
    );
  }
}

class _Field extends StatelessWidget {
  const _Field({
    super.key,
    required this.label,
    required this.value,
    required this.onChanged,
    this.number = false,
    this.maxLength = 80,
    this.suggestions = const [],
  });

  final String label;
  final String value;
  final ValueChanged<String> onChanged;
  final bool number;

  /// Same limits as in the backend.
  final int maxLength;
  final List<String> suggestions;

  @override
  Widget build(BuildContext context) => Autocomplete<String>(
    initialValue: TextEditingValue(text: value),
    optionsBuilder: (typed) => suggestions.where(
      (name) =>
          name != typed.text && name.toLowerCase().startsWith(typed.text.toLowerCase()),
    ),
    onSelected: onChanged,
    fieldViewBuilder: (context, controller, focus, _) => TextField(
      controller: controller,
      focusNode: focus,
      autocorrect: false,
      maxLength: maxLength,
      keyboardType: number
          ? const TextInputType.numberWithOptions(decimal: true)
          : TextInputType.text,
      decoration: InputDecoration(labelText: label, counterText: ''),
      onChanged: onChanged,
    ),
  );
}
