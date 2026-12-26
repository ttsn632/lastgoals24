import 'dart:async';

import 'package:flutter/material.dart';

import '../data/api.dart';
import '../data/models.dart';
import '../logic/format.dart';
import '../scope.dart';
import '../theme.dart';

/// Search the matches of a day; null if the user picks none.
Future<Fixture?> pickFixture(BuildContext context, {DateTime? day}) => Navigator.push(
  context,
  MaterialPageRoute<Fixture>(
    fullscreenDialog: true,
    builder: (_) => _FixturePicker(day: day ?? DateTime.now()),
  ),
);

class _FixturePicker extends StatefulWidget {
  const _FixturePicker({required this.day});

  final DateTime day;

  @override
  State<_FixturePicker> createState() => _FixturePickerState();
}

class _FixturePickerState extends State<_FixturePicker> {
  late DateTime _day = widget.day;
  final _search = TextEditingController();
  Timer? _timer;
  int _run = 0;
  List<Fixture>? _found;
  String _error = '';

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _timer?.cancel();
    _search.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    final run = ++_run;
    final account = AccountScope.read(context);
    try {
      final found = await account.request(
        (api) => api.fixtures(isoDay(_day), _search.text),
      );
      if (!mounted || run != _run) return;
      setState(() {
        _found = found;
        _error = '';
      });
    } on ApiException catch (error) {
      if (!mounted || run != _run) return;
      setState(() {
        _found = const [];
        _error = error.message;
      });
    }
  }

  Future<void> _pickDay() async {
    final today = DateTime.now();
    // The server knows matches from 7 days ago up to 30 days ahead.
    final first = today.subtract(const Duration(days: 7));
    final last = today.add(const Duration(days: 30));
    final day = await showDatePicker(
      context: context,
      initialDate: _day.isBefore(first) || _day.isAfter(last) ? today : _day,
      firstDate: first,
      lastDate: last,
    );
    if (day == null) return;
    setState(() {
      _day = day;
      _found = null;
    });
    await _load();
  }

  @override
  Widget build(BuildContext context) {
    final found = _found;
    return Scaffold(
      appBar: AppBar(title: const Text('Spiel wählen')),
      body: Column(
        children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 12, 16, 8),
            child: Row(
              spacing: 8,
              children: [
                OutlinedButton.icon(
                  onPressed: _pickDay,
                  icon: const Icon(Icons.calendar_today, size: 16),
                  label: Text(shortDay(_day)),
                ),
                Expanded(
                  child: TextField(
                    controller: _search,
                    maxLength: 80,
                    decoration: const InputDecoration(
                      labelText: 'Team suchen',
                      counterText: '',
                    ),
                    onChanged: (_) {
                      _timer?.cancel();
                      _timer = Timer(const Duration(milliseconds: 250), _load);
                    },
                  ),
                ),
              ],
            ),
          ),
          Expanded(
            child: found == null
                ? const Center(child: CircularProgressIndicator())
                : found.isEmpty
                ? Padding(
                    padding: const EdgeInsets.all(24),
                    child: Text(
                      _error.isNotEmpty
                          ? _error
                          : 'Kein Spiel gefunden. Möglich sind Spiele von vor 7 Tagen '
                                'bis in 30 Tagen.',
                      style: const TextStyle(color: Palette.text),
                    ),
                  )
                : ListView.builder(
                    itemCount: found.length,
                    itemBuilder: (context, index) => ListTile(
                      tileColor: Colors.white,
                      title: Text(
                        '${found[index].home} – ${found[index].away}',
                        style: const TextStyle(fontWeight: FontWeight.w600),
                      ),
                      leading: Text(clock(found[index].kickoff)),
                      onTap: () => Navigator.pop(context, found[index]),
                    ),
                  ),
          ),
        ],
      ),
    );
  }
}
