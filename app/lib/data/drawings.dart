import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/foundation.dart';

/// A line drawn on a paper slip, in the coordinates of the paper.
class Stroke {
  Stroke(this.color, this.points);

  factory Stroke.fromJson(Map<String, dynamic> json) => Stroke(json['c'] as int, [
    for (final value in json['p'] as List) (value as num).toDouble(),
  ]);

  /// Index into the pen colours.
  final int color;

  /// x, y, x, y, ...
  final List<double> points;

  Map<String, dynamic> toJson() => {
    'c': color,
    'p': [for (final value in points) (value * 10).round() / 10],
  };
}

/// The drawings on the slips, one small file per slip. They stay on this phone: the server
/// has no place for them yet (see README.md). A phone that cannot read or write them costs
/// the drawings, nothing else.
class Drawings {
  Drawings(this._directory);

  final Directory _directory;
  final Map<int, List<Stroke>> _slips = {};
  Future<void> _writing = Future.value();

  Future<void> load() async {
    final List<FileSystemEntity> files;
    try {
      await _directory.create(recursive: true);
      files = await _directory.list().toList();
    } on FileSystemException catch (error) {
      debugPrint('The drawings could not be read: $error');
      return;
    }
    for (final file in files) {
      final id = int.tryParse(file.uri.pathSegments.last.replaceFirst('.json', ''));
      if (file is! File || id == null) continue;
      try {
        _slips[id] = [
          for (final stroke in jsonDecode(await file.readAsString()) as List)
            Stroke.fromJson(stroke as Map<String, dynamic>),
        ];
      } on Object {
        // A damaged file costs one drawing, not all of them.
      }
    }
  }

  List<Stroke> operator [](int id) => _slips[id] ?? const [];

  Future<void> save(int id, List<Stroke> strokes) {
    if (strokes.isEmpty) return remove(id);
    _slips[id] = strokes;
    return _queue(() async {
      final file = File('${_directory.path}/$id.json');
      final draft = File('${file.path}.tmp');
      await draft.writeAsString(jsonEncode(strokes), flush: true);
      await draft.rename(file.path);
    });
  }

  Future<void> remove(int id) {
    _slips.remove(id);
    return _queue(() async {
      final file = File('${_directory.path}/$id.json');
      if (await file.exists()) await file.delete();
    });
  }

  Future<void> clear() {
    _slips.clear();
    return _queue(() async {
      if (await _directory.exists()) await _directory.delete(recursive: true);
      await _directory.create(recursive: true);
    });
  }

  /// One write after the other, so that the newest strokes win.
  Future<void> _queue(Future<void> Function() write) {
    return _writing = _writing.then((_) async {
      try {
        await write();
      } on FileSystemException catch (error) {
        debugPrint('The drawings could not be stored: $error');
      }
    });
  }
}
