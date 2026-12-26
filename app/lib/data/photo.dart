import 'dart:io';
import 'dart:math';
import 'dart:typed_data';
import 'dart:ui' as ui;

import 'package:flutter/foundation.dart';
import 'package:image/image.dart' as img;
import 'package:pdfx/pdfx.dart';

/// Turns what the user picked into an image the server accepts.
///
/// The server takes JPEG, PNG and HEIC up to 8 MB; it shrinks them to 2000 pixels anyway.
abstract final class Photo {
  static const maxBytes = 8 * 1024 * 1024;
  static const _maxEdge = 2600;

  static bool isPdf(Uint8List data) =>
      data.length > 4 && String.fromCharCodes(data.take(5)) == '%PDF-';

  static Future<Uint8List> read(String path) => File(path).readAsBytes();

  /// Large photos are made smaller first. Throws a [FormatException] for other files.
  static Future<Uint8List> fit(Uint8List data) async {
    if (data.length <= maxBytes) return data;
    final ui.Image image;
    try {
      final buffer = await ui.ImmutableBuffer.fromUint8List(data);
      final codec = await ui.instantiateImageCodecWithSize(
        buffer,
        getTargetSize: (width, height) {
          final scale = min(1, _maxEdge / max(width, height));
          return ui.TargetImageSize(
            width: (width * scale).round(),
            height: (height * scale).round(),
          );
        },
      );
      image = (await codec.getNextFrame()).image;
    } on Exception {
      throw const FormatException('not an image');
    }
    final (width, height) = (image.width, image.height);
    final pixels = await image.toByteData(format: ui.ImageByteFormat.rawRgba);
    image.dispose();
    return compute(_encode, (pixels!.buffer, width, height));
  }

  static Uint8List _encode((ByteBuffer, int, int) image) => img.encodeJpg(
    img.Image.fromBytes(
      width: image.$2,
      height: image.$3,
      bytes: image.$1,
      numChannels: 4,
    ),
    quality: 88,
  );

  static Future<int> pdfPages(Uint8List data) async {
    final document = await PdfDocument.openData(data);
    try {
      return document.pagesCount;
    } finally {
      await document.close();
    }
  }

  /// A page of a PDF as an image, `page` counts from 1.
  static Future<Uint8List> pdfPage(Uint8List data, int page) async {
    final document = await PdfDocument.openData(data);
    try {
      final sheet = await document.getPage(page);
      final scale = 2000 / max(sheet.width, sheet.height);
      final image = await sheet.render(
        width: sheet.width * scale,
        height: sheet.height * scale,
        backgroundColor: '#FFFFFF',
        quality: 90,
      );
      await sheet.close();
      if (image == null) throw const FormatException('page cannot be rendered');
      return image.bytes;
    } finally {
      await document.close();
    }
  }
}
