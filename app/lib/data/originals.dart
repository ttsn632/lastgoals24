import 'dart:async';
import 'dart:io';

import 'package:flutter/foundation.dart';

/// The pictures that slips were read from, one file per slip. They stay on this phone: the
/// server throws a picture away once it is read (see README.md). A phone that cannot read or
/// write them costs the pictures, nothing else.
class Originals {
  Originals(this._directory);

  final Directory _directory;
  Future<void> _writing = Future.value();

  File _file(int id) => File('${_directory.path}/$id');

  /// The picture of a slip, null if there is none on this phone.
  Future<Uint8List?> read(int id) async {
    await _writing;
    try {
      return await _file(id).readAsBytes();
    } on PathNotFoundException {
      return null;
    } on FileSystemException catch (error) {
      debugPrint('The original could not be read: $error');
      return null;
    }
  }

  Future<void> save(int id, Uint8List image) => _queue(() async {
    await _directory.create(recursive: true);
    final draft = File('${_file(id).path}.tmp');
    try {
      await draft.writeAsBytes(image, flush: true);
      await draft.rename(_file(id).path);
    } on FileSystemException {
      if (await draft.exists()) await draft.delete(); // e.g. a full phone
      rethrow;
    }
  });

  Future<void> remove(int id) => _queue(() async {
    final file = _file(id);
    if (await file.exists()) await file.delete();
  });

  Future<void> clear() => _queue(() async {
    if (await _directory.exists()) await _directory.delete(recursive: true);
  });

  /// One change after the other, so that the last one wins.
  Future<void> _queue(Future<void> Function() change) {
    return _writing = _writing.then((_) async {
      try {
        await change();
      } on FileSystemException catch (error) {
        debugPrint('The originals could not be changed: $error');
      }
    });
  }
}
