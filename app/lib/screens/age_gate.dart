import 'package:flutter/material.dart';

import '../theme.dart';
import '../widgets/common.dart';
import 'settings.dart';

/// First start: only for adults.
class AgeGate extends StatefulWidget {
  const AgeGate({super.key, required this.onConfirmed});

  final VoidCallback onConfirmed;

  @override
  State<AgeGate> createState() => _AgeGateState();
}

class _AgeGateState extends State<AgeGate> {
  bool _refused = false;

  @override
  Widget build(BuildContext context) => Scaffold(
    body: SafeArea(
      child: Center(
        child: SingleChildScrollView(
          padding: const EdgeInsets.all(24),
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 460),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              spacing: 16,
              children: [
                const Center(child: Logo(size: 30)),
                Text(
                  _refused ? 'Lastgoals24 ist erst ab 18' : 'Bist du mindestens 18?',
                  textAlign: TextAlign.center,
                  style: const TextStyle(fontSize: 22, fontWeight: FontWeight.w800),
                ),
                Text(
                  _refused
                      ? 'Komm gern wieder, wenn du 18 bist. Die Live-Ergebnisse findest du '
                            'auch auf lastgoals24.com.'
                      : 'In der App kannst du eigene Wettscheine ablegen und verfolgen. '
                            'Deshalb ist sie nur für Erwachsene. Wetten kann man hier nicht.',
                  textAlign: TextAlign.center,
                  style: const TextStyle(color: Palette.text, height: 1.45),
                ),
                if (_refused)
                  OutlinedButton(
                    onPressed: () => setState(() => _refused = false),
                    child: const Text('Zurück'),
                  )
                else ...[
                  FilledButton(
                    onPressed: widget.onConfirmed,
                    child: const Text('Ja, ich bin 18 oder älter'),
                  ),
                  OutlinedButton(
                    onPressed: () => setState(() => _refused = true),
                    child: const Text('Nein'),
                  ),
                ],
                const HelpPanel(),
              ],
            ),
          ),
        ),
      ),
    ),
  );
}
