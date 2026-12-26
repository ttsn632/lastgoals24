import 'package:flutter/material.dart';
import 'package:url_launcher/url_launcher.dart';

import '../data/api.dart';
import '../data/models.dart';
import '../logic/bookmakers.dart';
import '../logic/format.dart';
import '../theme.dart';

/// "lastgoals24"
class Logo extends StatelessWidget {
  const Logo({super.key, this.size = 19, this.color = Palette.ink});

  final double size;
  final Color color;

  @override
  Widget build(BuildContext context) => Text.rich(
    TextSpan(
      text: 'lastgoals',
      children: [
        TextSpan(
          text: '24',
          style: TextStyle(
            color: color == Palette.ink ? Palette.brand : const Color(0xFFFB4D6D),
          ),
        ),
      ],
    ),
    semanticsLabel: 'Lastgoals24',
    style: TextStyle(
      fontSize: size,
      fontWeight: FontWeight.w800,
      letterSpacing: -0.5,
      color: color,
    ),
  );
}

/// White card with soft shadow.
class Panel extends StatelessWidget {
  const Panel({super.key, required this.child, this.padding = const EdgeInsets.all(14)});

  final Widget child;
  final EdgeInsets padding;

  @override
  Widget build(BuildContext context) => Container(
    width: double.infinity,
    padding: padding,
    decoration: BoxDecoration(
      color: Colors.white,
      borderRadius: BorderRadius.circular(14),
      boxShadow: const [
        BoxShadow(color: Color(0x0F000000), blurRadius: 3, offset: Offset(0, 1)),
      ],
    ),
    child: child,
  );
}

/// One bar per tip in the colour of its status.
class TipBars extends StatelessWidget {
  const TipBars(this.tips, {super.key, this.height = 5});

  final List<Tip> tips;
  final double height;

  @override
  Widget build(BuildContext context) => Row(
    spacing: 4,
    children: [
      for (final tip in tips)
        Expanded(
          child: Container(
            height: height,
            decoration: BoxDecoration(
              color: statusColor(tip.status),
              borderRadius: BorderRadius.circular(3),
            ),
          ),
        ),
    ],
  );
}

class BookmakerBadge extends StatelessWidget {
  const BookmakerBadge(this.bookmaker, {super.key});

  final String bookmaker;

  @override
  Widget build(BuildContext context) => Container(
    constraints: const BoxConstraints(maxWidth: 130),
    padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 2),
    decoration: BoxDecoration(
      color: bookmakerColor(bookmaker),
      borderRadius: BorderRadius.circular(6),
    ),
    child: Text(
      bookmakerLabel(bookmaker),
      maxLines: 1,
      overflow: TextOverflow.ellipsis,
      style: const TextStyle(
        color: Colors.white,
        fontSize: 11,
        fontWeight: FontWeight.w800,
      ),
    ),
  );
}

/// A slip in lists and in the chat.
class SlipCard extends StatelessWidget {
  const SlipCard({super.key, required this.slip, required this.onTap});

  final Slip slip;
  final VoidCallback onTap;

  /// "aus Wettkonto · Ticket 48213-77"

  /// The first kickoff, as long as nothing has started.
  String get _info {
    final starts = [
      if (slip.status == TipStatus.open)
        for (final tip in slip.tips) ?tip.kickoff,
    ]..sort();
    return [slip.summary, if (starts.isNotEmpty) 'ab ${when(starts.first)}'].join(' · ');
  }

  @override
  Widget build(BuildContext context) => Material(
    color: Colors.white,
    elevation: 1,
    shadowColor: const Color(0x33000000),
    borderRadius: BorderRadius.circular(14),
    clipBehavior: Clip.antiAlias,
    child: InkWell(
      onTap: onTap,
      child: Container(
        decoration: BoxDecoration(
          border: Border(left: BorderSide(color: statusColor(slip.status), width: 6)),
        ),
        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          spacing: 6,
          children: [
            Row(
              spacing: 8,
              children: [
                BookmakerBadge(slip.bookmaker),
                Expanded(
                  child: Text(
                    slip.via,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: const TextStyle(color: Palette.muted, fontSize: 11),
                  ),
                ),
                Text(
                  euros(slip.payout),
                  style: const TextStyle(fontWeight: FontWeight.w800),
                ),
              ],
            ),
            Text(slip.name, style: const TextStyle(fontWeight: FontWeight.w700)),
            TipBars(slip.tips),
            Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              spacing: 8,
              children: [
                Expanded(child: Text(_info, style: _small)),
                Text('Einsatz ${euros(slip.stakeCents)}', style: _small),
              ],
            ),
          ],
        ),
      ),
    ),
  );

  static const _small = TextStyle(color: Palette.text, fontSize: 12);
}

/// A button that runs something and shows its error below.
class ActionButton extends StatefulWidget {
  const ActionButton({
    super.key,
    required this.label,
    required this.onPressed,
    this.icon,
    this.filled = true,
    this.danger = false,
    this.enabled = true,
  });

  final String label;
  final Future<void> Function() onPressed;
  final IconData? icon;
  final bool filled;
  final bool danger;
  final bool enabled;

  @override
  State<ActionButton> createState() => _ActionButtonState();
}

class _ActionButtonState extends State<ActionButton> {
  bool _busy = false;
  String _error = '';

  Future<void> _run() async {
    if (_busy) return; // a second tap before the next frame
    setState(() {
      _busy = true;
      _error = '';
    });
    try {
      await widget.onPressed();
    } on ApiException catch (error) {
      if (mounted) setState(() => _error = error.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final onPressed = _busy || !widget.enabled ? null : _run;
    final child = Row(
      mainAxisAlignment: MainAxisAlignment.center,
      spacing: 8,
      children: [
        if (_busy)
          const SizedBox.square(
            dimension: 18,
            child: CircularProgressIndicator(strokeWidth: 2.4),
          )
        else if (widget.icon != null)
          Icon(widget.icon, size: 20),
        Flexible(child: Text(widget.label, textAlign: TextAlign.center)),
      ],
    );
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        if (widget.filled)
          FilledButton(onPressed: onPressed, child: child)
        else
          OutlinedButton(
            style: widget.danger
                ? OutlinedButton.styleFrom(foregroundColor: Palette.red)
                : null,
            onPressed: onPressed,
            child: child,
          ),
        ErrorText(_error),
      ],
    );
  }
}

class ErrorText extends StatelessWidget {
  const ErrorText(this.message, {super.key});

  final String message;

  @override
  Widget build(BuildContext context) => message.isEmpty
      ? const SizedBox.shrink()
      : Padding(
          padding: const EdgeInsets.only(top: 8),
          child: Semantics(
            liveRegion: true,
            child: Text(
              message,
              style: const TextStyle(color: Palette.red, fontWeight: FontWeight.w600),
            ),
          ),
        );
}

/// A centred message with an optional action, for empty and failed states.
class InfoPage extends StatelessWidget {
  const InfoPage({
    super.key,
    required this.title,
    required this.text,
    this.action,
    this.icon,
  });

  final String title;
  final String text;
  final IconData? icon;
  final Widget? action;

  @override
  Widget build(BuildContext context) => Center(
    child: SingleChildScrollView(
      padding: const EdgeInsets.all(32),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        spacing: 12,
        children: [
          if (icon != null) Icon(icon, size: 44, color: Palette.faint),
          Text(
            title,
            textAlign: TextAlign.center,
            style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w800),
          ),
          Text(
            text,
            textAlign: TextAlign.center,
            style: const TextStyle(color: Palette.text, height: 1.45),
          ),
          ?action,
        ],
      ),
    ),
  );
}

/// Shown wherever slips are.
class LegalNote extends StatelessWidget {
  const LegalNote({super.key});

  @override
  Widget build(BuildContext context) => Semantics(
    link: true,
    child: InkWell(
      onTap: () => openLink('https://www.buwei.de'),
      child: const Padding(
        padding: EdgeInsets.symmetric(vertical: 12),
        child: Text(
          'Nur ab 18. Lastgoals24 vermittelt keine Wetten. '
          'Spielen kann süchtig machen · Hilfe: buwei.de',
          textAlign: TextAlign.center,
          style: TextStyle(color: Palette.muted, fontSize: 11, height: 1.45),
        ),
      ),
    ),
  );
}

Future<void> openLink(String url) =>
    launchUrl(Uri.parse(url), mode: LaunchMode.externalApplication);

/// Closes the screen of [context] once a request is done. Does nothing if the user has left
/// it by then (`mounted` stays true while it slides out) or opened something on top.
VoidCallback closerOf(BuildContext context) {
  final route = ModalRoute.of(context)!;
  final navigator = Navigator.of(context);
  return () {
    if (route.isCurrent) navigator.pop();
  };
}

/// Ask before something is deleted.
Future<bool> confirm(BuildContext context, String title, String text, String yes) async =>
    await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: Text(title),
        content: Text(text),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context, false),
            child: const Text('Abbrechen'),
          ),
          TextButton(
            style: TextButton.styleFrom(foregroundColor: Palette.red),
            onPressed: () => Navigator.pop(context, true),
            child: Text(yes),
          ),
        ],
      ),
    ) ??
    false;
