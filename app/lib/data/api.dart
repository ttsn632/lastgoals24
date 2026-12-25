import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:http/http.dart' as http;

import 'models.dart';

/// A request that failed. The message is shown to the user.
class ApiException implements Exception {
  const ApiException(this.status, this.message);

  /// HTTP status, 0 without an answer.
  final int status;
  final String message;

  @override
  String toString() => 'ApiException($status): $message';
}

/// Keeps the session token between starts.
abstract interface class SessionStore {
  Future<String?> read();
  Future<void> write(String? token);
}

/// iOS keychain or a key in the Android keystore.
class SecureSessionStore implements SessionStore {
  static const _key = 'session';
  static const _storage = FlutterSecureStorage();

  @override
  Future<String?> read() => _storage.read(key: _key);

  @override
  Future<void> write(String? token) => token == null
      ? _storage.delete(key: _key)
      : _storage.write(key: _key, value: token);
}

/// Talks to the app API of the Lastgoals24 server (`/api/app`).
class Api {
  Api({required this.baseUrl, required SessionStore store, http.Client? client})
    : _store = store,
      _client = client ?? http.Client();

  static const _timeout = Duration(seconds: 20);

  /// Claude reads or answers, the server itself gives up after 90 seconds.
  static const _aiTimeout = Duration(seconds: 100);

  final Uri baseUrl;
  final SessionStore _store;
  final http.Client _client;
  String? _session;

  Future<void> restoreSession() async => _session = await _store.read();

  Future<void> forgetSession() async {
    _session = null;
    await _store.write(null);
  }

  // Account

  Future<Account> account() async =>
      Account.fromJson(await _send('GET', '/api/app/account') as Json);

  Future<void> requestLoginLink(String email) =>
      _send('POST', '/api/app/account/login-link', json: {'email': email.trim()});

  /// Exchange the token of a mail for a session. The app asked for 18+ at its first start.
  Future<Account> logIn(String token) async {
    final answer =
        await _send(
              'POST',
              '/api/app/account/login',
              json: {'token': token, 'adult': true},
            )
            as Json;
    _session = answer['session'] as String;
    await _store.write(_session);
    return Account.fromJson(answer);
  }

  Future<void> logOut() async {
    await _send('POST', '/api/app/account/logout');
    await forgetSession();
  }

  Future<void> deleteAccount() async {
    await _send('DELETE', '/api/app/account');
    await forgetSession();
  }

  // Slips

  Future<List<Slip>> slips() async => [
    for (final slip in await _send('GET', '/api/app/slips') as List)
      Slip.fromJson(slip as Json),
  ];

  Future<Slip> addSlip(DraftSlip slip) async =>
      Slip.fromJson(await _send('POST', '/api/app/slips', json: slip.toJson()) as Json);

  Future<void> deleteSlip(int id) => _send('DELETE', '/api/app/slips/$id');

  /// Read a photo (JPEG, PNG or HEIC).
  Future<DraftSlip> scanPhoto(Uint8List photo) async => DraftSlip.fromJson(
    await _send('POST', '/api/app/slips/scan', bytes: photo, timeout: _aiTimeout) as Json,
  );

  /// Read the text of a bookmaker's page.
  Future<DraftSlip> scanText(String text) async {
    try {
      final draft = await _send(
        'POST',
        '/api/app/slips/scan-text',
        json: {'text': text},
        timeout: _aiTimeout,
      );
      return DraftSlip.fromJson(draft as Json);
    } on ApiException catch (error) {
      if (error.status != 404 && error.status != 405) rethrow;
      throw const ApiException(
        404,
        'Der Import aus dem Wettkonto ist auf dem Server noch nicht '
        'eingeschaltet. Nimm so lange einen Screenshot.',
      );
    }
  }

  /// Assign a match to a tip.
  Future<void> setTipFixture(int tipId, Fixture fixture) => _send(
    'PATCH',
    '/api/app/tips/$tipId',
    json: {
      'fixture_id': fixture.id,
      'kickoff': fixture.kickoff.toUtc().toIso8601String(),
    },
  );

  /// Set a result by hand: won, lost, void, or auto for the automatic evaluation.
  Future<void> setTipResult(int tipId, String result) =>
      _send('PATCH', '/api/app/tips/$tipId', json: {'result': result});

  /// Matches of a day ("2026-12-26").
  Future<List<Fixture>> fixtures(String day, String query) async => [
    for (final fixture
        in await _send('GET', '/api/app/fixtures', query: {'day': day, 'q': query.trim()})
            as List)
      Fixture.fromJson(fixture as Json),
  ];

  // Assistant

  Future<List<ChatMessage>> chat() async => [
    for (final message in await _send('GET', '/api/app/chat') as List)
      ChatMessage.fromJson(message as Json),
  ];

  Future<ChatMessage> ask(String text) async => ChatMessage.fromJson(
    await _send('POST', '/api/app/chat', json: {'text': text}, timeout: _aiTimeout)
        as Json,
  );

  Future<void> clearChat() => _send('DELETE', '/api/app/chat');

  Future<Object?> _send(
    String method,
    String path, {
    Json? json,
    Uint8List? bytes,
    Map<String, String>? query,
    Duration timeout = _timeout,
  }) async {
    final request =
        http.Request(method, baseUrl.replace(path: path, queryParameters: query))
          ..followRedirects =
              false // never carry the session elsewhere
          ..headers['Accept'] = 'application/json'
          ..headers['User-Agent'] = 'Lastgoals24-App';
    if (_session != null) request.headers['Authorization'] = 'Bearer $_session';
    if (json != null) {
      request.headers['Content-Type'] = 'application/json';
      request.body = jsonEncode(json);
    } else if (bytes != null) {
      request.headers['Content-Type'] = 'application/octet-stream';
      request.bodyBytes = bytes;
    }

    final http.Response response;
    try {
      response = await _client
          .send(request)
          .then(http.Response.fromStream)
          .timeout(timeout);
    } on TimeoutException {
      throw const ApiException(0, 'Der Server antwortet nicht. Versuch es noch mal.');
    } on Exception catch (error) {
      if (error is! SocketException &&
          error is! http.ClientException &&
          error is! TlsException) {
        rethrow;
      }
      throw const ApiException(0, 'Keine Verbindung zum Server. Versuch es noch mal.');
    }

    Object? data;
    try {
      data = jsonDecode(utf8.decode(response.bodyBytes));
    } on FormatException {
      data = null; // 204 has no body, a proxy may answer with HTML
    }
    if (response.statusCode >= 200 && response.statusCode < 300) {
      if (data == null && response.statusCode == 200) {
        throw const ApiException(0, 'Unerwartete Antwort vom Server.');
      }
      return data;
    }
    final detail = data is Json ? data['detail'] : null;
    throw ApiException(
      response.statusCode,
      // FastAPI's own errors ("Not Found") are English and lists for invalid input.
      detail is String && detail != 'Not Found' && detail != 'Method Not Allowed'
          ? detail
          : 'Das hat nicht geklappt. Versuch es später noch mal.',
    );
  }
}
