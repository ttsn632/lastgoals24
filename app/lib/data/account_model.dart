import 'dart:async';

import 'package:flutter/foundation.dart';

import 'api.dart';
import 'drawings.dart';
import 'models.dart';
import 'originals.dart';

enum AccountPhase {
  loading,

  /// The server cannot be reached.
  offline,

  /// The server runs without accounts (`ENABLE_ACCOUNTS`).
  disabled,
  loggedOut,
  loggedIn,
}

/// The login and the user's slips, shared by all tabs.
class AccountModel extends ChangeNotifier {
  AccountModel(this.api, this.drawings, this.originals);

  /// The server evaluates the tips from memory every 15 seconds.
  static const refreshInterval = Duration(seconds: 15);

  final Api api;
  final Drawings drawings;
  final Originals originals;

  AccountPhase phase = AccountPhase.loading;
  Account? account;

  /// Newest first.
  List<Slip> slips = const [];

  /// Why the server cannot be reached.
  String problem = '';

  /// Whether the server reads the text of a bookmaker's page, null until it has said so.
  bool? _readsText;
  bool _asking = false;

  final _news = StreamController<String>.broadcast();
  Timer? _timer;

  /// Raised by every change of the slips: an answer from before is out of date.
  int _version = 0;

  /// How many times the slips are being loaded right now.
  int _loads = 0;

  /// Own tips that changed their status, as a sentence.
  Stream<String> get news => _news.stream;

  bool get loggedIn => phase == AccountPhase.loggedIn;

  /// Whether "Aus Wettkonto importieren" is offered.
  bool get importsFromBookmaker =>
      (account?.scan.available ?? false) && (_readsText ?? false);

  Slip? slip(int id) => slips.where((slip) => slip.id == id).firstOrNull;

  /// Load everything, at the start and after "Nochmal versuchen".
  Future<void> load() async {
    if (phase != AccountPhase.loading) {
      phase = AccountPhase.loading;
      notifyListeners();
    }
    await _connect();
  }

  Future<void> _connect() => _enter(() async {
    await api.restoreSession();
    await drawings.load();
    return api.account();
  });

  /// Fails only if the token is refused. Once it is used up the login stands, even if the
  /// slips cannot be loaded yet.
  Future<void> logIn(String token) async {
    final next = await api.logIn(token);
    _reset(AccountPhase.loading);
    await _enter(() async => next);
  }

  Future<void> _enter(Future<Account> Function() find) async {
    final version = ++_version;
    _loads++;
    try {
      final next = await find();
      final loaded = next.email == null ? const <Slip>[] : await api.slips();
      if (version != _version) return; // a newer login is on its way
      account = next;
      slips = loaded;
      phase = next.email == null ? AccountPhase.loggedOut : AccountPhase.loggedIn;
      if (loggedIn) _sweepOriginals();
    } on ApiException catch (error) {
      if (version != _version) return;
      problem = error.message;
      phase = error.status == 404 ? AccountPhase.disabled : AccountPhase.offline;
    } finally {
      _loads--;
    }
    notifyListeners();
    unawaited(_askForTextImport());
  }

  /// Ask once whether the server reads texts, unless it reads no slips at all. Without a
  /// clear answer the next connect or refresh asks again.
  Future<void> _askForTextImport() async {
    if (!loggedIn || !account!.scan.available) return;
    if (_readsText != null || _asking) return;
    _asking = true;
    try {
      _readsText = await request((api) => api.readsText());
    } on ApiException {
      return; // the session is lost, and `request` has dealt with it
    } finally {
      _asking = false;
    }
    if (_readsText != null) notifyListeners();
  }

  Future<void> logOut() async {
    await api.logOut();
    _reset(AccountPhase.loggedOut);
  }

  Future<void> deleteAccount() async {
    final email = account?.email;
    try {
      await api.deleteAccount();
    } on ApiException catch (error) {
      // It may be deleted although the answer got lost.
      if (error.status == 0 && email != null) await originals.clear(email);
      rethrow;
    }
    await Future.wait([drawings.clear(), if (email != null) originals.clear(email)]);
    _reset(AccountPhase.loggedOut);
  }

  /// Forget everything of the login so far.
  void _reset(AccountPhase next) {
    _version++;
    slips = const [];
    account = null;
    _readsText = null;
    phase = next;
    notifyListeners();
  }

  /// Run a request of a logged-in user; a lost session leads back to the login.
  Future<T> request<T>(Future<T> Function(Api api) run) async {
    final session = api.session;
    try {
      return await run(api);
    } on ApiException catch (error) {
      if (error.status == 401 && loggedIn && session == api.session) {
        await api.forgetSession();
        _reset(AccountPhase.loggedOut);
      }
      rethrow;
    }
  }

  /// Load the slips again. `quiet`: the user changed them, so that is no news.
  Future<void> refresh({bool quiet = false}) async {
    if (!loggedIn) return;
    final version = ++_version;
    final List<Slip> next;
    _loads++;
    try {
      next = await request((api) => api.slips());
    } finally {
      _loads--;
    }
    if (version != _version) return;
    if (!quiet) _tell(slips, next);
    slips = next;
    _sweepOriginals();
    notifyListeners();
    unawaited(_askForTextImport());
  }

  /// Delete the pictures of slips that are gone: deleted on another phone, or the answer to
  /// deleting them here got lost.
  void _sweepOriginals() => unawaited(
    originals.keepOnly(account!.email!, {for (final slip in slips) slip.id}),
  );

  /// The picture a slip was read from, null if there is none on this phone.
  Future<Uint8List?> original(int id) => originals.read(account!.email!, id);

  /// What is left of the limits of the day.
  Future<void> refreshLimits() async {
    if (!loggedIn) return;
    final session = api.session;
    final next = await request((api) => api.account());
    if (session != api.session || !loggedIn || next.email == null) return;
    account = next;
    notifyListeners();
  }

  /// Store a slip, and on this phone the picture it was read from.
  Future<Slip> add(DraftSlip draft, {Uint8List? original}) async {
    final session = api.session;
    final Slip slip;
    try {
      slip = await request((api) => api.addSlip(draft));
    } on ApiException catch (error) {
      // It may be stored although the answer got lost (0), or was before (409): show it.
      if (error.status == 0 || error.status == 409) {
        refresh().ignore();
      }
      rethrow;
    }
    if (session != api.session) return slip;
    _change([slip, ..._without(slip.id)]);
    final email = account?.email;
    if (original != null && email != null) {
      await originals.save(email, slip.id, original);
    }
    return slip;
  }

  Future<void> delete(int id) async {
    final session = api.session;
    final email = account?.email;
    try {
      await request((api) => api.deleteSlip(id));
    } on ApiException catch (error) {
      // It may be gone although the answer got lost (0), or was before (404): look again.
      if (error.status == 0 || error.status == 404) refresh().ignore();
      rethrow;
    }
    await Future.wait([
      drawings.remove(id),
      if (email != null) originals.remove(email, id),
    ]);
    if (session == api.session) _change(_without(id));
  }

  List<Slip> _without(int id) => [
    for (final slip in slips)
      if (slip.id != id) slip,
  ];

  void _change(List<Slip> next) {
    _version++;
    slips = next;
    notifyListeners();
  }

  /// Follow running matches while the app is open.
  void setActive(bool active) {
    _timer?.cancel();
    _timer = null;
    if (!active) return;
    _timer = Timer.periodic(refreshInterval, (_) => _poll());
    unawaited(_poll());
  }

  Future<void> _poll() async {
    if (_loads > 0) return; // a slow answer still counts
    if (phase == AccountPhase.offline) return _connect();
    if (!slips.any((slip) => !slip.status.settled)) return;
    try {
      await refresh();
    } on ApiException {
      // The next round tries again; the list keeps the last known state.
    }
  }

  void _tell(List<Slip> before, List<Slip> after) {
    final known = {
      for (final slip in before)
        for (final tip in slip.tips) tip.id: tip.status,
    };
    final changed = [
      for (final slip in after)
        for (final tip in slip.tips)
          if (known[tip.id] != null && known[tip.id] != tip.status) (slip, tip),
    ];
    if (changed.isEmpty) return;
    final (slip, tip) = changed.first;
    final last = slip.lastOpenTip;
    _news.add(
      last != null && tip.status.settled
          ? '${slip.name}: nur noch ein Spiel offen, ${last.match}'
          : '${slip.name}: ${tip.match}, ${tip.label}. ${_words[tip.status]}.'
                '${changed.length > 1 ? ' (+${changed.length - 1} weitere)' : ''}',
    );
  }

  static const _words = {
    TipStatus.open: 'Wieder offen',
    TipStatus.good: 'Läuft gut',
    TipStatus.shaky: 'Wackelt',
    TipStatus.won: 'Gewonnen',
    TipStatus.lost: 'Verloren',
    TipStatus.voided: 'Storniert',
  };

  @override
  void dispose() {
    _timer?.cancel();
    _news.close();
    super.dispose();
  }
}
