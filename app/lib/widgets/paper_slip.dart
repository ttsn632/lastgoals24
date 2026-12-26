import 'dart:math';

import 'package:flutter/material.dart';

import '../data/models.dart';
import '../logic/format.dart';
import '../theme.dart';
import 'pen.dart';

/// Every paper has this width, whatever the screen: what is drawn on it stays in its place.
const paperWidth = 338.0;

const _ink = Color(0xFF2A2A2A);
const _paper = Color(0xFFFBFAF5);
const _mono = TextStyle(
  fontFamily: 'IBMPlexMono',
  fontSize: 11.5,
  height: 1.35,
  color: _ink,
);
const _bold = TextStyle(fontWeight: FontWeight.w600);

/// What someone would scribble under the slip.
String scribble(Slip slip) {
  switch (slip.status) {
    case TipStatus.won:
      return 'Gewonnen!';
    case TipStatus.lost:
      return 'leider verloren';
    case TipStatus.voided:
      return 'Einsatz zurück';
    default:
  }
  if (slip.lastOpenTip != null) return 'nur noch 1 Spiel!';
  for (final tip in slip.tips) {
    final goals = RegExp(r'noch (\d+ Tore?) nötig').firstMatch(tip.note);
    if (tip.status == TipStatus.shaky && goals != null) return 'noch ${goals[1]}!';
  }
  return '';
}

/// A slip as printed on paper, with ticks by hand and the user's own drawing on top.
class PaperSlip extends StatelessWidget {
  const PaperSlip({super.key, required this.slip, required this.pen});

  final Slip slip;
  final PenController pen;

  @override
  Widget build(BuildContext context) => MediaQuery.withNoTextScaling(
    // The paper scales as a whole; the table view follows the text size of the phone.
    child: FittedBox(
      child: SizedBox(
        width: paperWidth,
        child: Transform.rotate(
          angle: -1.2 * pi / 180,
          child: ListenableBuilder(
            listenable: pen,
            builder: (context, child) => Listener(
              behavior: HitTestBehavior.opaque,
              onPointerDown: _drawing((e) => pen.down(e.pointer, e.localPosition)),
              onPointerMove: _drawing((e) => pen.move(e.pointer, e.localPosition)),
              onPointerUp: _drawing((e) => pen.up(e.pointer)),
              onPointerCancel: _drawing((e) => pen.up(e.pointer)),
              child: child,
            ),
            child: CustomPaint(
              foregroundPainter: PenPainter(pen),
              child: PhysicalShape(
                clipper: const _TornEdge(),
                color: _paper,
                elevation: 14,
                child: Padding(
                  padding: const EdgeInsets.fromLTRB(18, 24, 18, 28),
                  child: DefaultTextStyle(style: _mono, child: _print()),
                ),
              ),
            ),
          ),
        ),
      ),
    ),
  );

  void Function(E)? _drawing<E extends PointerEvent>(void Function(E event) run) =>
      pen.tool == PenTool.none ? null : run;

  Widget _print() {
    final odds = slip.tips.map((tip) => tip.status == TipStatus.voided ? 1.0 : tip.odds);
    final total = odds.contains(null)
        ? null
        : odds.fold(1.0, (product, value) => product * value!);
    final note = scribble(slip);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 9,
      children: [
        Text(
          'WETTSCHEIN · ${slip.tips.length == 1 ? 'EINZEL' : 'KOMBI'}',
          textAlign: TextAlign.center,
          style: _bold.copyWith(letterSpacing: 2),
        ),
        Text(
          [
            if (slip.ticket.isNotEmpty) 'TICKET ${slip.ticket}',
            fullTime(slip.createdAt),
          ].join(' · '),
          textAlign: TextAlign.center,
          maxLines: 1,
          overflow: TextOverflow.ellipsis,
          style: const TextStyle(fontSize: 10, color: Color(0xFF5F5F5F)),
        ),
        const _Dashes(),
        for (final (index, tip) in slip.tips.indexed) _tipRow(tip, index),
        const _Dashes(),
        _sum('EINSATZ', _eur(slip.stakeCents)),
        _sum('GESAMTQUOTE', total == null ? '-' : amount(total)),
        _sum(
          slip.status.settled ? 'AUSZAHLUNG' : 'MÖGL. GEWINN',
          _eur(slip.payout),
          style: _bold,
        ),
        SizedBox(
          height: 34,
          child: note.isEmpty
              ? null
              : CustomPaint(
                  painter: _Underline(_noteColor),
                  child: Text(
                    note,
                    style: TextStyle(
                      fontFamily: 'Caveat',
                      fontSize: 23,
                      height: 1.1,
                      fontWeight: FontWeight.w700,
                      color: _noteColor,
                    ),
                  ),
                ),
        ),
        ExcludeSemantics(
          child: CustomPaint(
            size: const Size(double.infinity, 26),
            painter: _Barcode(slip.id),
          ),
        ),
      ],
    );
  }

  Color get _noteColor => switch (slip.status) {
    TipStatus.won => Palette.green,
    TipStatus.lost => Palette.red,
    _ => Palette.blue,
  };

  static String _eur(int cents) => '${amount(cents / 100)} EUR';

  static Widget _sum(String label, String value, {TextStyle? style}) => Row(
    children: [
      Expanded(child: Text(label, style: style)),
      Text(value, style: style),
    ],
  );

  Widget _tipRow(Tip tip, int index) {
    final fixture = tip.fixture;
    final live = [
      tipClock(tip),
      if (fixture != null && !fixture.upcoming) fixture.score,
    ].join(' ');
    return Semantics(
      label:
          '${tip.match}, Tipp ${tip.label}, ${tipState(tip)}, $live'
          '${tip.odds == null ? '' : ', Quote ${oddsText(tip.odds!)}'}',
      excludeSemantics: true,
      child: SizedBox(
        height: 40,
        child: Row(
          spacing: 6,
          children: [
            CustomPaint(size: const Size(30, 34), painter: _HandMark(tip.status, index)),
            Expanded(
              child: Column(
                mainAxisAlignment: MainAxisAlignment.center,
                children: [
                  _line(
                    '${tip.home} - ${tip.away}',
                    tip.odds == null ? '' : oddsText(tip.odds!),
                    style: _bold,
                    struck: tip.status == TipStatus.lost,
                  ),
                  _line('TIPP ${tip.label}', live),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}

/// Always one line, whatever happens in the match, so drawings stay where they belong.
Widget _line(String left, String right, {TextStyle? style, bool struck = false}) => Row(
  spacing: 8,
  children: [
    Expanded(
      child: Text(
        left.toUpperCase(),
        maxLines: 1,
        overflow: TextOverflow.ellipsis,
        style: (style ?? const TextStyle()).copyWith(
          decoration: struck ? TextDecoration.lineThrough : null,
        ),
      ),
    ),
    Text(right.toUpperCase(), style: style),
  ],
);

/// A tick, wave, cross or dash, each drawn a little differently.
class _HandMark extends CustomPainter {
  const _HandMark(this.status, this.seed);

  final TipStatus status;
  final int seed;

  @override
  void paint(Canvas canvas, Size size) {
    if (status == TipStatus.open) return;
    final random = Random(seed * 7 + status.index);
    double wobble(double value, [double by = 2]) =>
        value + (random.nextDouble() - 0.5) * 2 * by;
    final paint = Paint()
      ..color = statusColor(status)
      ..strokeWidth = 2.8
      ..strokeCap = StrokeCap.round
      ..strokeJoin = StrokeJoin.round
      ..style = PaintingStyle.stroke;
    final path = Path();
    switch (status) {
      case TipStatus.won:
        path
          ..moveTo(wobble(4), wobble(18))
          ..quadraticBezierTo(8, 22, wobble(11), wobble(28, 1))
          ..quadraticBezierTo(wobble(15), 14, wobble(28), wobble(4));
      case TipStatus.lost:
        path
          ..moveTo(wobble(5), wobble(7))
          ..quadraticBezierTo(14, wobble(15), wobble(25), wobble(27))
          ..moveTo(wobble(25), wobble(6))
          ..quadraticBezierTo(16, wobble(15), wobble(5), wobble(28));
      case TipStatus.good || TipStatus.shaky:
        path
          ..moveTo(wobble(3), wobble(19))
          ..cubicTo(8, wobble(8), 13, wobble(12), 16, 17)
          ..cubicTo(19, wobble(23), 23, wobble(23), wobble(28, 1), wobble(13));
      case TipStatus.voided || TipStatus.open:
        path
          ..moveTo(wobble(5), wobble(17))
          ..quadraticBezierTo(15, wobble(16), wobble(26), wobble(17));
    }
    canvas.drawPath(path, paint);
  }

  @override
  bool shouldRepaint(_HandMark old) => old.status != status || old.seed != seed;
}

/// Paper torn off the printer: small bites at the top, a zigzag at the bottom.
class _TornEdge extends CustomClipper<Path> {
  const _TornEdge();

  @override
  Path getClip(Size size) {
    final path = Path()..moveTo(0, 0);
    const bite = 13.0;
    final bites = (size.width / bite).round();
    final width = size.width / bites;
    for (var i = 0; i < bites; i++) {
      final left = i * width;
      path
        ..lineTo(left + width * 0.12, 0)
        ..arcToPoint(
          Offset(left + width * 0.88, 0),
          radius: Radius.circular(width * 0.38),
          clockwise: false,
        )
        ..lineTo(left + width, 0);
    }
    path.lineTo(size.width, size.height);
    for (var i = bites * 2; i > 0; i--) {
      path.lineTo((i - 0.5) * width / 2, size.height - (i.isEven ? 5 : 0));
    }
    return path
      ..lineTo(0, size.height)
      ..close();
  }

  @override
  bool shouldReclip(_TornEdge oldClipper) => false;
}

class _Dashes extends StatelessWidget {
  const _Dashes();

  @override
  Widget build(BuildContext context) =>
      const CustomPaint(size: Size(double.infinity, 1), painter: _DashPainter());
}

class _DashPainter extends CustomPainter {
  const _DashPainter();

  @override
  void paint(Canvas canvas, Size size) {
    final paint = Paint()..color = const Color(0xFF9A9A9A);
    for (var x = 0.0; x < size.width; x += 7) {
      canvas.drawLine(Offset(x, 0), Offset(min(x + 4, size.width), 0), paint);
    }
  }

  @override
  bool shouldRepaint(_DashPainter oldDelegate) => false;
}

/// The swing of the pen next to the scribbled note.
class _Underline extends CustomPainter {
  const _Underline(this.color);

  final Color color;

  @override
  void paint(Canvas canvas, Size size) {
    canvas.drawPath(
      Path()
        ..moveTo(4, 29)
        ..cubicTo(40, 24, 70, 34, 104, 28)
        ..quadraticBezierTo(130, 24, 146, 30),
      Paint()
        ..color = color
        ..strokeWidth = 2.2
        ..strokeCap = StrokeCap.round
        ..style = PaintingStyle.stroke,
    );
  }

  @override
  bool shouldRepaint(_Underline oldDelegate) => oldDelegate.color != color;
}

/// For the looks only; it encodes nothing.
class _Barcode extends CustomPainter {
  const _Barcode(this.seed);

  final int seed;

  @override
  void paint(Canvas canvas, Size size) {
    final random = Random(seed);
    final paint = Paint()..color = _ink.withValues(alpha: 0.85);
    for (var x = 0.0; x < size.width;) {
      final width = 1.0 + random.nextInt(3);
      canvas.drawRect(
        Rect.fromLTWH(x, 0, min(width, size.width - x), size.height),
        paint,
      );
      x += width + 1.5 + random.nextInt(2);
    }
  }

  @override
  bool shouldRepaint(_Barcode oldDelegate) => oldDelegate.seed != seed;
}
