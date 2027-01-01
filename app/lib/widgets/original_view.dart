import 'dart:typed_data';

import 'package:flutter/material.dart';

import '../theme.dart';
import 'common.dart';

/// The picture a slip was read from. A tap opens it on the full screen.
class OriginalView extends StatelessWidget {
  const OriginalView(this.image, {super.key});

  /// Gives null if there is none on this phone.
  final Future<Uint8List?> image;

  @override
  Widget build(BuildContext context) => FutureBuilder(
    future: image,
    builder: (context, answer) {
      if (answer.connectionState != ConnectionState.done) {
        return const Center(child: CircularProgressIndicator());
      }
      final picture = answer.data;
      if (picture == null) {
        return const InfoPage(
          icon: Icons.image_not_supported_outlined,
          title: 'Kein Originalschein gespeichert',
          text:
              'Das Bild bleibt nur bei neuen Scheinen aus Foto oder Datei erhalten, und '
              'nur auf dem Handy, auf dem du sie hinzufügst.',
        );
      }
      return ZoomableImage(
        picture,
        onTap: () => Navigator.push(
          context,
          MaterialPageRoute<void>(
            fullscreenDialog: true,
            builder: (_) => _FullScreen(picture),
          ),
        ),
      );
    },
  );
}

class _FullScreen extends StatelessWidget {
  const _FullScreen(this.image);

  final Uint8List image;

  @override
  Widget build(BuildContext context) => Scaffold(
    backgroundColor: Colors.black,
    body: Stack(
      fit: StackFit.expand,
      children: [
        ZoomableImage(image),
        SafeArea(
          minimum: const EdgeInsets.all(8),
          child: Align(
            alignment: Alignment.topLeft,
            child: CloseButton(
              style: IconButton.styleFrom(
                foregroundColor: Colors.white,
                backgroundColor: Colors.black54,
              ),
            ),
          ),
        ),
      ],
    ),
  );
}

/// An image to look at closely: with two fingers, or with a double tap.
class ZoomableImage extends StatefulWidget {
  const ZoomableImage(this.image, {super.key, this.onTap});

  final Uint8List image;
  final VoidCallback? onTap;

  @override
  State<ZoomableImage> createState() => _ZoomableImageState();
}

class _ZoomableImageState extends State<ZoomableImage>
    with SingleTickerProviderStateMixin {
  static const _doubleTapScale = 3.0;

  final _view = TransformationController();
  late final _motion = AnimationController(
    vsync: this,
    duration: const Duration(milliseconds: 200),
  );
  Matrix4Tween _path = Matrix4Tween();
  Offset _finger = Offset.zero;

  @override
  void initState() {
    super.initState();
    _motion.addListener(() => _view.value = _path.evaluate(_motion));
  }

  @override
  void dispose() {
    _motion.dispose();
    _view.dispose();
    super.dispose();
  }

  /// Closer to where the finger is, or back to the whole image.
  void _zoom() {
    final closer = _view.value.getMaxScaleOnAxis() <= 1.01;
    final to = Matrix4.identity();
    if (closer) {
      to
        ..translateByDouble(
          _finger.dx * (1 - _doubleTapScale),
          _finger.dy * (1 - _doubleTapScale),
          0,
          1,
        )
        ..scaleByDouble(_doubleTapScale, _doubleTapScale, 1, 1);
    }
    _path = Matrix4Tween(begin: _view.value, end: to);
    _motion.forward(from: 0);
  }

  @override
  Widget build(BuildContext context) => GestureDetector(
    behavior: HitTestBehavior.opaque,
    onTap: widget.onTap,
    onDoubleTapDown: (details) => _finger = details.localPosition,
    onDoubleTap: _zoom,
    child: InteractiveViewer(
      transformationController: _view,
      maxScale: 8, // long screenshots are narrow when shown whole
      onInteractionStart: (_) => _motion.stop(),
      child: SizedBox.expand(
        child: Image.memory(
          widget.image,
          cacheWidth: 2000, // enough to read small print, but not 50 MB for a photo
          fit: BoxFit.contain,
          semanticLabel: 'Dein Originalschein',
          errorBuilder: (_, _, _) => const Center(
            child: Padding(
              padding: EdgeInsets.all(32),
              child: Text(
                'Dieses Bild kann dein Handy nicht anzeigen.',
                textAlign: TextAlign.center,
                style: TextStyle(color: Palette.faint),
              ),
            ),
          ),
        ),
      ),
    ),
  );
}
