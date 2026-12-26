import 'dart:async';

import 'package:firebase_core/firebase_core.dart';
import 'package:firebase_messaging/firebase_messaging.dart';
import 'package:flutter/foundation.dart';
import 'package:shared_preferences/shared_preferences.dart';

import '../config.dart';

/// What the user wants to be told about.
enum Notice {
  goal(
    'Tor betrifft Schein',
    'Ein Tor fällt in einem Spiel, das auf deinem Schein steht.',
  ),
  lastGame(
    'Nur noch 1 Spiel offen',
    'Alle anderen Tipps eines Scheins sind entschieden.',
  ),
  settled('Schein entschieden', 'Dein Schein ist gewonnen, verloren oder storniert.');

  const Notice(this.title, this.description);

  final String title;
  final String description;
}

/// Push messages: the choices of the user and the address of this phone.
///
/// Prepared only. Without a Firebase project in the build ([Config.firebase]) Firebase is
/// never started and [available] is false. Sending from the server is a task of its own; it
/// needs [deviceId] and [wanted].
class Push extends ChangeNotifier {
  Push(this._prefs);

  static const _enabledKey = 'push.enabled';
  static const _deviceKey = 'push.device';

  final SharedPreferences _prefs;
  bool _started = false;

  bool get available => Config.firebase != null;
  bool get enabled => available && (_prefs.getBool(_enabledKey) ?? false);

  /// Firebase installation id of this phone, null until push messages are on.
  String? get deviceId => enabled ? _prefs.getString(_deviceKey) : null;

  bool wants(Notice notice) => _prefs.getBool('push.${notice.name}') ?? true;
  Set<Notice> get wanted => enabled ? Notice.values.where(wants).toSet() : {};

  Future<void> setWants(Notice notice, bool value) async {
    await _prefs.setBool('push.${notice.name}', value);
    notifyListeners();
  }

  Future<void> _start(FirebaseConfig config) async {
    if (_started) return;
    await Firebase.initializeApp(
      options: FirebaseOptions(
        apiKey: config.apiKey,
        appId: config.appId,
        messagingSenderId: config.senderId,
        projectId: config.projectId,
      ),
    );
    _started = true;
  }

  /// Ask for permission and register this phone. False if the user or the system refuses.
  Future<bool> enable() async {
    final config = Config.firebase;
    if (config == null) return false;
    try {
      await _start(config);
      final messaging = FirebaseMessaging.instance;
      final permission = await messaging.requestPermission();
      if (permission.authorizationStatus == AuthorizationStatus.denied) return false;
      final registered = messaging.onRegistered.first;
      await messaging.register();
      final id = await registered.timeout(const Duration(seconds: 20));
      await _prefs.setString(_deviceKey, id);
      await _prefs.setBool(_enabledKey, true);
    } on Exception catch (error) {
      debugPrint('Push registration failed: $error');
      return false;
    }
    notifyListeners();
    return true;
  }

  Future<void> disable() async {
    await _prefs.setBool(_enabledKey, false);
    await _prefs.remove(_deviceKey);
    notifyListeners();
    final config = Config.firebase;
    if (config == null) return;
    try {
      await _start(config); // not yet the case after a restart
      await FirebaseMessaging.instance.unregister();
    } on Exception catch (error) {
      debugPrint('Push could not be unregistered: $error');
    }
  }
}
