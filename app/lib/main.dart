import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:path_provider/path_provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'app.dart';
import 'config.dart';
import 'data/account_model.dart';
import 'data/api.dart';
import 'data/drawings.dart';
import 'data/originals.dart';
import 'data/push.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  for (final font in const ['Inter', 'Caveat', 'IBMPlexMono']) {
    LicenseRegistry.addLicense(() async* {
      final text = await rootBundle.loadString('assets/fonts/$font-OFL.txt');
      yield LicenseEntryWithLineBreaks([font], text);
    });
  }
  final prefs = await SharedPreferences.getInstance();
  final support = await getApplicationSupportDirectory();
  final documents = await getApplicationDocumentsDirectory();
  runApp(
    Lastgoals24App(
      account: AccountModel(
        Api(baseUrl: Config.baseUrl, store: SecureSessionStore()),
        Drawings(Directory('${support.path}/drawings')),
        Originals(Directory('${documents.path}/originals')),
      ),
      push: Push(prefs),
      prefs: prefs,
    ),
  );
}
