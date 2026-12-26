import 'dart:math';

import 'package:flutter/material.dart';

import '../data/drawings.dart';
import '../theme.dart';

const penColors = [Palette.blue, Palette.green, Palette.red];
const penColorNames = ['Blau', 'Grün', 'Rot'];

enum PenTool { none, pen, eraser }

/// The drawing on one paper slip.
class PenController extends ChangeNotifier {
  PenController(List<Stroke> strokes, {required this.onChanged})
    : _strokes = [...strokes];

  static const _reach = 10.0;
  static const _maxUndo = 50;

  /// Called after every finished change, to store it.
  final void Function(List<Stroke> strokes) onChanged;

  List<Stroke> _strokes;
  final List<List<Stroke>> _undo = [];
  List<Stroke>? _before;

  /// The finger that draws; a palm or a second finger does nothing meanwhile.
  int? _pointer;
  PenTool _tool = PenTool.none;
  int _color = 0;

  List<Stroke> get strokes => _strokes;
  PenTool get tool => _tool;
  int get color => _color;
  bool get canUndo => _undo.isNotEmpty || _strokes.isNotEmpty;

  /// Choosing the active tool again puts it down, so that the paper scrolls.
  void toggle(PenTool tool) {
    _finish();
    _tool = _tool == tool ? PenTool.none : tool;
    notifyListeners();
  }

  void pickColor(int color) {
    _finish();
    _color = color;
    _tool = PenTool.pen;
    notifyListeners();
  }

  void down(int pointer, Offset point) {
    if (_pointer != null) return;
    _pointer = pointer;
    _before = [..._strokes];
    if (_tool == PenTool.pen) {
      _strokes = [
        ..._strokes,
        Stroke(_color, [point.dx, point.dy]),
      ];
    }
    move(pointer, point);
  }

  void move(int pointer, Offset point) {
    if (pointer != _pointer) return;
    if (_tool == PenTool.pen) {
      final points = _strokes.last.points;
      final far = (Offset(points[points.length - 2], points.last) - point).distance;
      if (far < 1.2) return;
      points.addAll([point.dx, point.dy]);
    } else {
      _strokes = [
        for (final stroke in _strokes)
          if (!_touches(stroke, point)) stroke,
      ];
    }
    notifyListeners();
  }

  void up(int pointer) {
    if (pointer == _pointer) _finish();
  }

  void _finish() {
    final before = _before;
    _before = null;
    _pointer = null;
    if (before == null || before.length == _strokes.length) return;
    _undo.add(before);
    if (_undo.length > _maxUndo) _undo.removeAt(0);
    _changed();
  }

  /// Takes back the last change; beyond this visit, the last stroke.
  void undo() {
    _finish();
    if (_undo.isNotEmpty) {
      _strokes = _undo.removeLast();
    } else if (_strokes.isNotEmpty) {
      _strokes = _strokes.sublist(0, _strokes.length - 1);
    }
    _changed();
  }

  void _changed() {
    notifyListeners();
    onChanged(_strokes);
  }

  static bool _touches(Stroke stroke, Offset point) {
    final p = stroke.points;
    if (p.length == 2) return (Offset(p[0], p[1]) - point).distance <= _reach;
    for (var i = 0; i + 3 < p.length; i += 2) {
      final from = Offset(p[i], p[i + 1]);
      final line = Offset(p[i + 2], p[i + 3]) - from;
      final length = line.distanceSquared;
      final offset = point - from;
      final at = length == 0
          ? 0.0
          : ((offset.dx * line.dx + offset.dy * line.dy) / length).clamp(0.0, 1.0);
      if ((from + line * at - point).distance <= _reach) return true;
    }
    return false;
  }
}

class PenPainter extends CustomPainter {
  PenPainter(this.pen) : super(repaint: pen);

  final PenController pen;

  @override
  void paint(Canvas canvas, Size size) {
    for (final stroke in pen.strokes) {
      final p = stroke.points;
      final paint = Paint()
        ..color = penColors[min(stroke.color, penColors.length - 1)]
        ..strokeWidth = 2.6
        ..strokeCap = StrokeCap.round
        ..strokeJoin = StrokeJoin.round
        ..style = PaintingStyle.stroke;
      if (p.length == 2) {
        canvas.drawCircle(Offset(p[0], p[1]), 1.6, paint..style = PaintingStyle.fill);
        continue;
      }
      final path = Path()..moveTo(p[0], p[1]);
      for (var i = 2; i + 3 < p.length; i += 2) {
        path.quadraticBezierTo(
          p[i],
          p[i + 1],
          (p[i] + p[i + 2]) / 2,
          (p[i + 1] + p[i + 3]) / 2,
        );
      }
      path.lineTo(p[p.length - 2], p.last);
      canvas.drawPath(path, paint);
    }
  }

  @override
  bool shouldRepaint(PenPainter oldDelegate) => oldDelegate.pen != pen;
}

/// Pen, eraser, undo and the three colours, below the paper.
class PenBar extends StatelessWidget {
  const PenBar(this.pen, {super.key});

  final PenController pen;

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: pen,
    builder: (context, _) => Material(
      color: Colors.white,
      borderRadius: const BorderRadius.vertical(top: Radius.circular(18)),
      child: SafeArea(
        top: false,
        child: Padding(
          padding: const EdgeInsets.fromLTRB(10, 8, 10, 8),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Row(
                mainAxisAlignment: MainAxisAlignment.spaceBetween,
                children: [
                  _tool(PenTool.pen, Icons.edit_outlined, 'Stift', penColors[pen.color]),
                  for (var i = 0; i < penColors.length; i++) _swatch(i),
                  _tool(
                    PenTool.eraser,
                    Icons.cleaning_services_outlined,
                    'Radierer',
                    Palette.ink,
                  ),
                  IconButton(
                    tooltip: 'Rückgängig',
                    icon: const Icon(Icons.undo),
                    onPressed: pen.canUndo ? pen.undo : null,
                  ),
                ],
              ),
              Text(
                pen.tool == PenTool.none
                    ? 'Haken setzt die App automatisch · mit dem Stift kritzelst du selbst dazu'
                    : 'Zum Scrollen das Werkzeug noch mal antippen',
                textAlign: TextAlign.center,
                style: const TextStyle(color: Palette.text, fontSize: 12),
              ),
            ],
          ),
        ),
      ),
    ),
  );

  Widget _tool(PenTool tool, IconData icon, String label, Color color) => IconButton(
    tooltip: label,
    isSelected: pen.tool == tool,
    icon: Icon(icon, color: color),
    style: IconButton.styleFrom(
      minimumSize: const Size.square(46),
      backgroundColor: pen.tool == tool ? color.withValues(alpha: 0.12) : null,
      side: BorderSide(color: pen.tool == tool ? color : Palette.line, width: 2),
    ),
    onPressed: () => pen.toggle(tool),
  );

  Widget _swatch(int index) {
    final selected = pen.tool == PenTool.pen && pen.color == index;
    return IconButton(
      tooltip: penColorNames[index],
      isSelected: selected,
      onPressed: () => pen.pickColor(index),
      icon: Container(
        width: 24,
        height: 24,
        decoration: BoxDecoration(
          color: penColors[index],
          shape: BoxShape.circle,
          border: Border.all(
            color: selected ? Palette.ink : Colors.transparent,
            width: 2,
            strokeAlign: BorderSide.strokeAlignOutside,
          ),
        ),
      ),
    );
  }
}
