import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';

/// What websites store on this phone. The live page and the bookmakers share one store.
///
/// The plugin for web views leaves some kinds of storage behind (IndexedDB and service
/// workers on iOS), so the app clears the store itself, see AppDelegate.swift and
/// MainActivity.kt.
class WebData extends ChangeNotifier {
  WebData._();

  static final instance = WebData._();
  static const channel = MethodChannel('com.lastgoals24.app/web-data');

  /// Delete cookies, storage and cache of all websites. Listeners hear of it afterwards:
  /// an open page has to load again, or it would write its old values back.
  Future<void> clear() async {
    await channel.invokeMethod<void>('clear');
    notifyListeners();
  }
}
