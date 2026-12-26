import 'dart:io';

/// Build settings, passed with `--dart-define` (see README.md).
abstract final class Config {
  /// Website and API. For a local server on the Android emulator: http://10.0.2.2:8000
  static final Uri baseUrl = Uri.parse(
    const String.fromEnvironment(
      'LG24_BASE_URL',
      defaultValue: 'https://lastgoals24.com',
    ),
  );

  /// The Firebase project for push messages, or null while there is none.
  static FirebaseConfig? get firebase {
    const sender = String.fromEnvironment('FIREBASE_SENDER_ID');
    const project = String.fromEnvironment('FIREBASE_PROJECT_ID');
    final apiKey = Platform.isIOS
        ? const String.fromEnvironment('FIREBASE_API_KEY_IOS')
        : const String.fromEnvironment('FIREBASE_API_KEY_ANDROID');
    final appId = Platform.isIOS
        ? const String.fromEnvironment('FIREBASE_APP_ID_IOS')
        : const String.fromEnvironment('FIREBASE_APP_ID_ANDROID');
    if ([sender, project, apiKey, appId].any((value) => value.isEmpty)) {
      return null;
    }
    return FirebaseConfig(apiKey, appId, sender, project);
  }
}

class FirebaseConfig {
  const FirebaseConfig(this.apiKey, this.appId, this.senderId, this.projectId);

  final String apiKey;
  final String appId;
  final String senderId;
  final String projectId;
}
