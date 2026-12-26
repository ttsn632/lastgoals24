import 'package:flutter/material.dart';

import '../data/api.dart';
import '../data/models.dart';
import '../logic/bookmakers.dart';
import '../logic/format.dart';
import '../scope.dart';
import '../theme.dart';
import '../widgets/common.dart';
import 'account_gate.dart';
import 'import_sheet.dart';
import 'settings.dart';
import 'slip_detail.dart';

enum _Shown {
  open('Offen'),
  won('Gewonnen'),
  lost('Verloren'),
  voided('Storniert');

  const _Shown(this.label);

  final String label;

  bool matches(Slip slip) => switch (this) {
    open => !slip.status.settled,
    won => slip.status == TipStatus.won,
    lost => slip.status == TipStatus.lost,
    voided => slip.status == TipStatus.voided,
  };
}

/// "Meine Scheine": totals, filters and the list.
class SlipsTab extends StatefulWidget {
  const SlipsTab({super.key});

  @override
  State<SlipsTab> createState() => _SlipsTabState();
}

class _SlipsTabState extends State<SlipsTab> {
  static const _afterwards = 'Danach siehst du hier live, wie er steht.';

  _Shown _shown = _Shown.open;

  /// Label of a company, null for all.
  String? _bookmaker;

  Future<void> _refresh() async {
    try {
      await AccountScope.read(context).refresh();
    } on ApiException catch (error) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(error.message)));
    }
  }

  @override
  Widget build(BuildContext context) =>
      AccountGate(title: 'Meine Scheine', builder: _buildList);

  Widget _buildList(BuildContext context) {
    final account = AccountScope.of(context);
    final slips = account.slips;
    final open = slips.where(_Shown.open.matches).toList();
    final inTab = slips.where(_shown.matches).toList();
    final counts = <String, int>{};
    for (final slip in inTab) {
      counts.update(bookmakerLabel(slip.bookmaker), (n) => n + 1, ifAbsent: () => 1);
    }
    final bookmaker = counts.containsKey(_bookmaker) ? _bookmaker : null;
    final listed = [
      for (final slip in inTab)
        if (bookmaker == null || bookmakerLabel(slip.bookmaker) == bookmaker) slip,
    ];

    return Scaffold(
      appBar: AppBar(
        title: const Logo(),
        actions: [
          IconButton(
            tooltip: 'Einstellungen',
            icon: const Icon(Icons.settings_outlined),
            onPressed: () => Navigator.push(
              context,
              MaterialPageRoute<void>(builder: (_) => const SettingsScreen()),
            ),
          ),
        ],
      ),
      body: RefreshIndicator(
        onRefresh: _refresh,
        child: CustomScrollView(
          physics: const AlwaysScrollableScrollPhysics(),
          slivers: [
            SliverPadding(
              padding: const EdgeInsets.fromLTRB(16, 14, 16, 0),
              sliver: SliverList.list(
                children: [
                  Row(
                    spacing: 8,
                    children: [
                      _Total('Offen', '${open.length}'),
                      _Total(
                        'Einsatz offen',
                        euros(open.fold(0, (sum, slip) => sum + slip.stakeCents)),
                      ),
                      _Total(
                        'Möglich',
                        euros(open.fold(0, (sum, slip) => sum + slip.payoutCents)),
                        color: Palette.green,
                      ),
                    ],
                  ),
                  const SizedBox(height: 12),
                  if (counts.length > 1) ...[
                    Wrap(
                      spacing: 6,
                      children: [
                        _chip('Alle Anbieter', null, bookmaker),
                        for (final MapEntry(:key, :value) in counts.entries)
                          _chip('$key · $value', key, bookmaker),
                      ],
                    ),
                    const SizedBox(height: 4),
                  ],
                  SingleChildScrollView(
                    scrollDirection: Axis.horizontal,
                    child: Row(
                      children: [
                        for (final shown in _Shown.values)
                          if (shown != _Shown.voided ||
                              shown == _shown ||
                              slips.any(shown.matches))
                            _tab(shown),
                      ],
                    ),
                  ),
                  const SizedBox(height: 10),
                ],
              ),
            ),
            if (listed.isEmpty)
              SliverFillRemaining(
                hasScrollBody: false,
                child: InfoPage(
                  icon: Icons.receipt_long_outlined,
                  title: slips.isEmpty ? 'Noch keine Scheine' : 'Nichts dabei',
                  text: slips.isEmpty
                      ? account.importsFromBookmaker
                            ? 'Importiere deinen Schein aus dem Wettkonto, scanne ihn '
                                  'oder wähl eine Datei. $_afterwards'
                            : 'Scanne deinen Schein, wähl eine Datei oder trag ihn von '
                                  'Hand ein. $_afterwards'
                      : 'In dieser Ansicht gibt es gerade keinen Schein.',
                ),
              )
            else
              SliverPadding(
                padding: const EdgeInsets.symmetric(horizontal: 16),
                sliver: SliverList.separated(
                  itemCount: listed.length,
                  separatorBuilder: (_, _) => const SizedBox(height: 8),
                  itemBuilder: (context, index) => SlipCard(
                    slip: listed[index],
                    onTap: () => openSlip(context, listed[index].id),
                  ),
                ),
              ),
            const SliverPadding(
              padding: EdgeInsets.fromLTRB(16, 8, 16, 8),
              sliver: SliverToBoxAdapter(child: LegalNote()),
            ),
          ],
        ),
      ),
      bottomNavigationBar: SafeArea(
        minimum: const EdgeInsets.fromLTRB(16, 8, 16, 10),
        child: FilledButton(
          onPressed: () => showImportSheet(context),
          child: const Text('+ Schein hinzufügen'),
        ),
      ),
    );
  }

  Widget _chip(String label, String? value, String? selected) => ChoiceChip(
    label: Text(label),
    selected: value == selected,
    showCheckmark: false,
    selectedColor: Palette.ink,
    backgroundColor: Colors.white,
    side: const BorderSide(color: Palette.line),
    shape: const StadiumBorder(),
    labelStyle: TextStyle(
      fontFamily: 'Inter',
      fontSize: 12,
      fontWeight: FontWeight.w600,
      color: value == selected ? Colors.white : Palette.ink,
    ),
    onSelected: (_) => setState(() => _bookmaker = value),
  );

  Widget _tab(_Shown shown) {
    final selected = shown == _shown;
    return Semantics(
      selected: selected,
      button: true,
      child: InkWell(
        onTap: () => setState(() => _shown = shown),
        child: Container(
          margin: const EdgeInsets.only(right: 16),
          padding: const EdgeInsets.symmetric(vertical: 10),
          decoration: BoxDecoration(
            border: Border(
              bottom: BorderSide(
                width: 2,
                color: selected ? Palette.brand : Colors.transparent,
              ),
            ),
          ),
          child: Text(
            shown.label,
            style: TextStyle(
              fontSize: 13,
              fontWeight: FontWeight.w600,
              color: selected ? Palette.ink : Palette.muted,
            ),
          ),
        ),
      ),
    );
  }
}

class _Total extends StatelessWidget {
  const _Total(this.label, this.value, {this.color = Palette.ink});

  final String label;
  final String value;
  final Color color;

  @override
  Widget build(BuildContext context) => Expanded(
    child: Panel(
      padding: const EdgeInsets.all(10),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        spacing: 2,
        children: [
          Text(label, style: const TextStyle(color: Palette.muted, fontSize: 11)),
          FittedBox(
            fit: BoxFit.scaleDown,
            alignment: Alignment.centerLeft,
            child: Text(
              value,
              style: TextStyle(fontSize: 18, fontWeight: FontWeight.w800, color: color),
            ),
          ),
        ],
      ),
    ),
  );
}
