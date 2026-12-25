import 'dart:async';

import 'package:flutter/foundation.dart';

import 'api.dart';
import 'drawings.dart';
import 'models.dart';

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
  AccountModel(this.api, this.drawings);

  /// The server evaluates the tips from memory every 15 seconds.
  static const refreshInterval = Duration(seconds: 15);

  final Api api;
  final Drawings drawings;

  AccountPhase phase = AccountPhase.loading;
  Account? account;

  /// Newest first.
  List<Slip> slips = const [];

  /// Why the server cannot be reached.
  String problem = '';

  final _news = StreamController<String>.broadcast();
  Timer? _timer;
  int _refreshes = 0;

  /// Own tips that changed their status, as a sentence.
  Stream<String> get news => _news.stream;

  bool get loggedIn => phase == AccountPhase.loggedIn;

  Slip? slip(int id) => slips.where((slip) => slip.id == id).firstOrNull;

  /// Load everything, at the start and after "Nochmal versuchen".
  Future<void> load() async {
    if (phase != AccountPhase.loading) {
      phase = AccountPhase.loading;
      notifyListeners();
    }
    await _connect();
  }

  Future<void> _connect() async {
    try {
      await api.restoreSession();
      await drawings.load();
      await _enter(await api.account());
    } on ApiException catch (error) {
      problem = error.message;
      phase = error.status == 404 ? AccountPhase.disabled : AccountPhase.offline;
      notifyListeners();
    }
  }

  Future<void> logIn(String token) async => _enter(await api.logIn(token));

  Future<void> _enter(Account next) async {
    final loaded = next.email == null ? const <Slip>[] : await api.slips();
    account = next;
    slips = loaded;
    phase = next.email == null ? AccountPhase.loggedOut : AccountPhase.loggedIn;
    notifyListeners();
  }

  Future<void> logOut() async {
    await api.logOut();
    _leave();
  }

  Future<void> deleteAccount() async {
    await api.deleteAccount();
    await drawings.clear();
    _leave();
  }

  void _leave() {
    _refreshes++; // an answer on its way is for the old login
    slips = const [];
    account = null;
    phase = AccountPhase.loggedOut;
    notifyListeners();
  }

  /// Run a request of a logged-in user; a lost session leads back to the login.
  Future<T> request<T>(Future<T> Function(Api api) run) async {
    try {
      return await run(api);
    } on ApiException catch (error) {
      if (error.status == 401 && loggedIn) {
        await api.forgetSession();
        _leave();
      }
      rethrow;
    }
  }

  /// Load the slips again. `quiet`: the user changed them, so that is no news.
  Future<void> refresh({bool quiet = false}) async {
    if (!loggedIn) return;
    final run = ++_refreshes;
    final next = await request((api) => api.slips());
    if (run != _refreshes || !loggedIn) return; // a newer answer is on its way
    if (!quiet) _tell(slips, next);
    slips = next;
    notifyListeners();
  }

  /// Limits of the day, e.g. after a scan.
  Future<void> refreshLimits() async {
    final next = await request((api) => api.account());
    if (!loggedIn || next.email == null) return;
    account = next;
    notifyListeners();
  }

  Future<Slip> add(DraftSlip draft) async {
    final slip = await request((api) => api.addSlip(draft));
    slips = [slip, ...slips];
    notifyListeners();
    return slip;
  }

  Future<void> delete(int id) async {
    await request((api) => api.deleteSlip(id));
    await drawings.remove(id);
    slips = [
      for (final slip in slips)
        if (slip.id != id) slip,
    ];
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
