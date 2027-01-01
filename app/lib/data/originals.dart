import 'dart:async';
import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:uuid/uuid.dart';

/// The pictures that slips were read from, one folder per account with one file per slip.
/// They stay on this phone: the server throws a picture away once it is read (see
/// README.md). A phone that cannot read or write them costs the pictures, nothing else.
class Originals {
  Originals(this._directory);

  final Directory _directory;
  Future<void> _writing = Future.value();

  /// Named after a hash of the address, never the address itself.
  Directory _folder(String email) {
    final name = const Uuid().v5(Namespace.url.value, email.trim().toLowerCase());
    return Directory('${_directory.path}/$name');
  }

  File _file(String email, int id) => File('${_folder(email).path}/$id');

  /// The picture of a slip, null if there is none on this phone.
  Future<Uint8List?> read(String email, int id) async {
    await _writing;
    try {
      return await _file(email, id).readAsBytes();
    } on PathNotFoundException {
      return null;
    } on FileSystemException catch (error) {
      debugPrint('The original could not be read: $error');
      return null;
    }
  }

  Future<void> save(String email, int id, Uint8List image) => _queue(() async {
    final file = _file(email, id);
    await file.parent.create(recursive: true);
    final draft = File('${file.path}.tmp');
    try {
      await draft.writeAsBytes(image, flush: true);
      await draft.rename(file.path);
    } on FileSystemException {
      if (await draft.exists()) await draft.delete(); // e.g. a full phone
      rethrow;
    }
  });

  Future<void> remove(String email, int id) => _queue(() async {
    final file = _file(email, id);
    if (await file.exists()) await file.delete();
  });

  /// Delete the pictures of all other slips of the account.
  Future<void> keepOnly(String email, Set<int> ids) => _queue(() async {
    final folder = _folder(email);
    if (!await folder.exists()) return;
    for (final file in await folder.list().toList()) {
      if (!ids.contains(int.tryParse(file.uri.pathSegments.last))) await file.delete();
    }
  });

  Future<void> clear(String email) => _queue(() async {
    final folder = _folder(email);
    if (await folder.exists()) await folder.delete(recursive: true);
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
