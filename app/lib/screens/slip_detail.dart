import 'dart:typed_data';

import 'package:flutter/material.dart';

import '../data/api.dart';
import '../data/models.dart';
import '../logic/format.dart';
import '../scope.dart';
import '../theme.dart';
import '../widgets/common.dart';
import '../widgets/original_view.dart';
import '../widgets/paper_slip.dart';
import '../widgets/pen.dart';
import 'fixture_picker.dart';

Route<void> slipRoute(int id, {bool imported = false}) => MaterialPageRoute<void>(
  builder: (_) => SlipDetail(id: id, imported: imported),
);

Future<void> openSlip(BuildContext context, int id) =>
    Navigator.push(context, slipRoute(id));

enum _View {
  table('Tabelle'),
  paper('Papier'),
  original('Originalschein');

  const _View(this.label);

  final String label;
}

/// One slip, live: as a table, as paper, or the picture it was read from.
class SlipDetail extends StatefulWidget {
  const SlipDetail({super.key, required this.id, this.imported = false});

  final int id;

  /// Just added: say so on top.
  final bool imported;

  @override
  State<SlipDetail> createState() => _SlipDetailState();
}

class _SlipDetailState extends State<SlipDetail> {
  _View _view = _View.table;
  bool _deleting = false;
  PenController? _pen;
  late final Future<Uint8List?> _original = AccountScope.read(
    context,
  ).originals.read(widget.id);

  PenController _penFor(BuildContext context) {
    final drawings = AccountScope.read(context).drawings;
    return _pen ??= PenController(
      drawings[widget.id],
      onChanged: (strokes) => drawings.save(widget.id, strokes),
    );
  }

  @override
  void dispose() {
    _pen?.dispose();
    super.dispose();
  }

  Future<void> _delete() async {
    final account = AccountScope.read(context);
    final close = closerOf(context);
    final messenger = ScaffoldMessenger.of(context);
    final yes = await confirm(
      context,
      'Schein löschen?',
      'Der Schein, deine Zeichnung darauf und das Originalbild werden endgültig '
          'gelöscht.',
      'Löschen',
    );
    if (!yes || !mounted) return;
    setState(() => _deleting = true);
    try {
      await account.delete(widget.id);
      close();
    } on ApiException catch (error) {
      messenger.showSnackBar(SnackBar(content: Text(error.message)));
    } finally {
      if (mounted) setState(() => _deleting = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final account = AccountScope.of(context);
    final slip = account.slip(widget.id);
    if (slip == null) {
      return Scaffold(
        appBar: AppBar(title: const Text('Mein Schein')),
        body: const InfoPage(
          title: 'Nicht mehr da',
          text: 'Diesen Schein gibt es nicht (mehr).',
        ),
      );
    }
    return Scaffold(
      backgroundColor: _view == _View.paper ? const Color(0xFF2B2F36) : null,
      appBar: AppBar(
        title: Text(slip.name),
        actions: [
          BookmakerBadge(slip.bookmaker),
          if (_deleting)
            const Padding(
              padding: EdgeInsets.all(14),
              child: SizedBox.square(
                dimension: 20,
                child: CircularProgressIndicator(
                  strokeWidth: 2.4,
                  semanticsLabel: 'Schein wird gelöscht',
                ),
              ),
            )
          else
            PopupMenuButton<void>(
              tooltip: 'Mehr',
              itemBuilder: (_) => [
                PopupMenuItem(onTap: _delete, child: const Text('Schein löschen')),
              ],
            ),
        ],
        bottom: PreferredSize(
          preferredSize: const Size.fromHeight(60),
          child: Padding(
            padding: const EdgeInsets.fromLTRB(16, 0, 16, 12),
            child: SizedBox(
              width: double.infinity,
              child: SegmentedButton<_View>(
                showSelectedIcon: false,
                style: SegmentedButton.styleFrom(
                  backgroundColor: Palette.field,
                  selectedBackgroundColor: Colors.white,
                  foregroundColor: Palette.text,
                  selectedForegroundColor: Palette.ink,
                  side: const BorderSide(color: Palette.line),
                  padding: const EdgeInsets.symmetric(horizontal: 4),
                  shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
                ),
                segments: [
                  for (final view in _View.values)
                    ButtonSegment(
                      value: view,
                      // Smaller rather than cut off on narrow phones.
                      label: FittedBox(fit: BoxFit.scaleDown, child: Text(view.label)),
                    ),
                ],
                selected: {_view},
                onSelectionChanged: (value) => setState(() => _view = value.single),
              ),
            ),
          ),
        ),
      ),
      body: switch (_view) {
        _View.table => _table(context, slip),
        _View.paper => _paperView(context, slip),
        _View.original => OriginalView(_original),
      },
      bottomNavigationBar: _view == _View.paper ? PenBar(_penFor(context)) : null,
    );
  }

  Widget _paperView(BuildContext context, Slip slip) {
    final pen = _penFor(context);
    return ListenableBuilder(
      listenable: pen,
      builder: (context, child) => SingleChildScrollView(
        // While a tool is in hand, a finger draws and does not scroll.
        physics: pen.tool == PenTool.none ? null : const NeverScrollableScrollPhysics(),
        padding: const EdgeInsets.fromLTRB(26, 24, 26, 32),
        child: child,
      ),
      child: Center(
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 520),
          child: PaperSlip(slip: slip, pen: pen),
        ),
      ),
    );
  }

  Widget _table(BuildContext context, Slip slip) {
    final account = AccountScope.of(context);
    final assigned = slip.tips.where((tip) => tip.fixture != null).length;
    return RefreshIndicator(
      onRefresh: () async {
        try {
          await account.refresh();
        } on ApiException catch (error) {
          if (!context.mounted) return;
          ScaffoldMessenger.of(
            context,
          ).showSnackBar(SnackBar(content: Text(error.message)));
        }
      },
      child: ListView(
        physics: const AlwaysScrollableScrollPhysics(),
        padding: const EdgeInsets.all(16),
        children: [
          if (widget.imported) ...[
            _Imported(tips: slip.tips.length, assigned: assigned),
            const SizedBox(height: 12),
          ],
          _Head(slip),
          const SizedBox(height: 12),
          for (final tip in slip.tips) ...[_TipCard(tip), const SizedBox(height: 8)],
          const LegalNote(),
        ],
      ),
    );
  }
}

class _Imported extends StatelessWidget {
  const _Imported({required this.tips, required this.assigned});

  final int tips;
  final int assigned;

  @override
  Widget build(BuildContext context) {
    final all = assigned == tips;
    final ink = all ? const Color(0xFF14532D) : const Color(0xFF78350F);
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
      decoration: BoxDecoration(
        color: all ? const Color(0xFFDCFCE7) : const Color(0xFFFEF3C7),
        borderRadius: BorderRadius.circular(12),
      ),
      child: Row(
        spacing: 10,
        children: [
          Icon(all ? Icons.check_circle : Icons.info, color: ink),
          Expanded(
            child: Text(
              all
                  ? 'Schein importiert · $tips ${tips == 1 ? 'Tipp' : 'Tipps'} zugeordnet'
                  : 'Schein importiert · $assigned von $tips Tipps zugeordnet. '
                        'Wähl bei den anderen das Spiel selbst.',
              style: TextStyle(color: ink, fontWeight: FontWeight.w700),
            ),
          ),
        ],
      ),
    );
  }
}

class _Head extends StatelessWidget {
  const _Head(this.slip);

  final Slip slip;

  @override
  Widget build(BuildContext context) {
    const label = TextStyle(color: Palette.faint, fontSize: 12);
    return DefaultTextStyle.merge(
      style: const TextStyle(color: Colors.white),
      child: Container(
        padding: const EdgeInsets.all(16),
        decoration: BoxDecoration(
          color: Palette.ink,
          borderRadius: BorderRadius.circular(16),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          spacing: 10,
          children: [
            Row(
              spacing: 8,
              children: [
                Expanded(
                  child: Text(
                    slip.via,
                    style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 13),
                  ),
                ),
                _StatusPill(slip.status),
              ],
            ),
            Row(
              crossAxisAlignment: CrossAxisAlignment.end,
              children: [
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      const Text('Einsatz', style: label),
                      Text(
                        euros(slip.stakeCents),
                        style: const TextStyle(fontWeight: FontWeight.w700),
                      ),
                    ],
                  ),
                ),
                Column(
                  crossAxisAlignment: CrossAxisAlignment.end,
                  children: [
                    Text(
                      slip.status.settled ? 'Auszahlung' : 'Möglicher Gewinn',
                      style: label,
                    ),
                    Text(
                      euros(slip.payout),
                      style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 22),
                    ),
                  ],
                ),
              ],
            ),
            TipBars(slip.tips, height: 6),
            Text(
              slip.summary,
              style: const TextStyle(color: Color(0xFFD1D5DB), fontSize: 12),
            ),
          ],
        ),
      ),
    );
  }
}

class _StatusPill extends StatelessWidget {
  const _StatusPill(this.status);

  final TipStatus status;

  @override
  Widget build(BuildContext context) => Container(
    padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 3),
    decoration: BoxDecoration(
      color: switch (status) {
        TipStatus.open || TipStatus.voided => Palette.text,
        TipStatus.shaky => const Color(0xFFB45309),
        TipStatus.good || TipStatus.won => const Color(0xFF15803D),
        TipStatus.lost => Palette.red,
      },
      borderRadius: BorderRadius.circular(999),
    ),
    child: Text(
      status.running ? '● LIVE' : statusWord(status).toUpperCase(),
      style: const TextStyle(fontSize: 11, fontWeight: FontWeight.w700),
    ),
  );
}

class _TipCard extends StatelessWidget {
  const _TipCard(this.tip);

  final Tip tip;

  @override
  Widget build(BuildContext context) {
    final fixture = tip.fixture;
    return Material(
      color: Colors.white,
      elevation: 1,
      shadowColor: const Color(0x33000000),
      borderRadius: BorderRadius.circular(12),
      clipBehavior: Clip.antiAlias,
      child: InkWell(
        onTap: () => _editTip(context, tip),
        child: Container(
          decoration: BoxDecoration(
            border: Border(left: BorderSide(color: statusColor(tip.status), width: 6)),
          ),
          padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
          child: Row(
            spacing: 12,
            children: [
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  spacing: 3,
                  children: [
                    Text(tip.match, style: const TextStyle(fontWeight: FontWeight.w600)),
                    Text(
                      [
                        'Tipp ${tip.label}',
                        if (tip.odds != null) 'Quote ${oddsText(tip.odds!)}',
                        tipClock(tip),
                      ].join(' · '),
                      style: const TextStyle(fontSize: 12, color: Palette.text),
                    ),
                    Text(
                      tipState(tip),
                      style: TextStyle(
                        fontSize: 12,
                        fontWeight: FontWeight.w600,
                        color: switch (tip.status) {
                          TipStatus.good || TipStatus.won => const Color(0xFF15803D),
                          TipStatus.shaky => const Color(0xFFB45309),
                          TipStatus.lost => Palette.red,
                          _ => Palette.muted,
                        },
                      ),
                    ),
                  ],
                ),
              ),
              if (fixture == null && !tip.manual)
                const Text(
                  'Spiel\nzuordnen',
                  textAlign: TextAlign.right,
                  style: TextStyle(
                    color: Palette.brand,
                    fontSize: 12,
                    fontWeight: FontWeight.w700,
                  ),
                )
              else
                Text(
                  fixture == null || fixture.upcoming ? '-:-' : fixture.score,
                  style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w800),
                ),
            ],
          ),
        ),
      ),
    );
  }
}

/// Change a stored tip: its match, or its result by hand.
Future<void> _editTip(BuildContext context, Tip tip) => showModalBottomSheet<void>(
  context: context,
  isScrollControlled: true,
  useSafeArea: true,
  builder: (sheet) {
    final account = AccountScope.read(context);
    final close = closerOf(sheet);
    Future<void> change(Future<void> Function(Api api) run) async {
      await account.request(run);
      close();
      await account.refresh(quiet: true);
    }

    return Padding(
      padding: const EdgeInsets.fromLTRB(16, 0, 16, 16),
      child: SingleChildScrollView(
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          spacing: 10,
          children: [
            Text(
              tip.match,
              style: const TextStyle(fontSize: 17, fontWeight: FontWeight.w800),
            ),
            Text('Tipp: ${tip.label}', style: const TextStyle(color: Palette.text)),
            ActionButton(
              label: tip.fixture == null ? 'Spiel zuordnen' : 'Anderes Spiel wählen',
              icon: Icons.sports_soccer,
              onPressed: () async {
                final fixture = await pickFixture(
                  sheet,
                  day: tip.fixture?.kickoff ?? tip.kickoff ?? tip.kickoffDate,
                );
                if (fixture != null) {
                  await change((api) => api.setTipFixture(tip.id, fixture));
                }
              },
            ),
            const Padding(
              padding: EdgeInsets.only(top: 6),
              child: Text(
                'Ergebnis selbst eintragen',
                style: TextStyle(fontWeight: FontWeight.w700),
              ),
            ),
            for (final (value, label) in [
              ('won', 'Gewonnen'),
              ('lost', 'Verloren'),
              ('void', 'Storniert'),
              if (tip.manual) ('auto', 'Wieder automatisch auswerten'),
            ])
              ActionButton(
                label: label,
                filled: false,
                onPressed: () => change((api) => api.setTipResult(tip.id, value)),
              ),
          ],
        ),
      ),
    );
  },
);
