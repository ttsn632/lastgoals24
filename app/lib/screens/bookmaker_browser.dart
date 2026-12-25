import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:webview_flutter/webview_flutter.dart';

import '../data/api.dart';
import '../data/models.dart';
import '../logic/page_error.dart';
import '../logic/slip_text.dart';
import '../theme.dart';
import '../widgets/common.dart';
import 'draft_screen.dart';

/// The bookmaker's own website. The user logs in there and opens a slip; the button below
/// reads the visible text of the page.
///
/// The page gets no JavaScript channel into the app, and the app reads neither cookies nor
/// form fields. Looking for a slip happens on the phone; only the button sends text.
class BookmakerBrowser extends StatefulWidget {
  const BookmakerBrowser({
    super.key,
    required this.name,
    required this.url,
    required this.direct,
  });

  final String name;
  final Uri url;

  /// [url] is already the page with the user's bets.
  final bool direct;

  @override
  State<BookmakerBrowser> createState() => _BookmakerBrowserState();
}

class _BookmakerBrowserState extends State<BookmakerBrowser> {
  static const _lookEvery = Duration(milliseconds: 2500);

  late final WebViewController _web;
  late final Future<String> _script = rootBundle.loadString('assets/js/read_page.js');
  late String _host = widget.url.host;
  Timer? _timer;
  bool _reading = false;
  bool _loading = true;
  bool _failed = false;
  PageText? _page;

  @override
  void initState() {
    super.initState();
    _web = WebViewController()
      ..setJavaScriptMode(JavaScriptMode.unrestricted)
      ..setNavigationDelegate(
        NavigationDelegate(
          // Links into the bookmaker's own app and unencrypted pages stay closed.
          onNavigationRequest: (request) =>
              request.isMainFrame && !request.url.startsWith('https://')
              ? NavigationDecision.prevent
              : NavigationDecision.navigate,
          onPageStarted: (url) => _update(() {
            _loading = true;
            _failed = false;
            _page = null;
            _setHost(url);
          }),
          onUrlChange: (change) => _update(() => _setHost(change.url)),
          onPageFinished: (_) {
            _update(() => _loading = false);
            _look();
          },
          onWebResourceError: (error) {
            if (!pageFailed(error)) return;
            _update(() {
              _failed = true;
              _loading = false;
              _page = null;
            });
          },
        ),
      )
      ..loadRequest(widget.url);
    _timer = Timer.periodic(_lookEvery, (_) => _look());
  }

  @override
  void dispose() {
    _timer?.cancel();
    super.dispose();
  }

  /// The page may still report something while the screen closes.
  void _update(VoidCallback change) {
    if (mounted) setState(change);
  }

  void _setHost(String? url) {
    final host = Uri.tryParse(url ?? '')?.host ?? '';
    if (host.isNotEmpty) _host = host;
  }

  /// Read the page to say whether there is a slip on it.
  Future<PageText?> _look() async {
    if (_reading) return _page;
    _reading = true;
    try {
      final result = await _web.runJavaScriptReturningResult(await _script);
      final page = PageText.fromJavaScript(result);
      _update(() => _page = page);
      return page;
    } on Object {
      return null; // the page is changing right now, the next round looks again
    } finally {
      _reading = false;
    }
  }

  Future<void> _import() async {
    final page = await _look();
    if (!mounted) return;
    if (page == null || !page.mayShowSlip) {
      throw ApiException(
        0,
        'Die Seite lässt sich gerade nicht lesen. Versuch es noch mal.',
      );
    }
    _timer?.cancel();
    await readSlip(
      context,
      read: (api) => api.scanText(page.cleaned),
      bookmaker: widget.name,
      origin: SlipOrigin.account,
    );
    if (mounted) _timer = Timer.periodic(_lookEvery, (_) => _look());
  }

  String get _hint {
    if (_page?.login ?? true) return 'Melde dich an und öffne deinen Schein';
    if (_page!.showsSlip) return 'Schein auf dieser Seite erkannt';
    return widget.direct
        ? 'Öffne den Schein, den du importieren willst'
        : 'Öffne „Meine Wetten“ und dort deinen Schein';
  }

  @override
  Widget build(BuildContext context) {
    final page = _page;
    final found = page?.showsSlip ?? false;
    return PopScope(
      canPop: false,
      onPopInvokedWithResult: (didPop, _) async {
        if (didPop) return;
        final navigator = Navigator.of(context);
        if (await _web.canGoBack()) {
          await _web.goBack();
        } else {
          navigator.pop();
        }
      },
      child: Scaffold(
        appBar: AppBar(
          backgroundColor: Palette.ink,
          foregroundColor: Colors.white,
          leading: IconButton(
            tooltip: 'Schließen',
            icon: const Icon(Icons.close),
            onPressed: () => Navigator.of(context).pop(),
          ),
          titleSpacing: 0,
          title: Container(
            padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 7),
            decoration: BoxDecoration(
              color: const Color(0xFF1F2937),
              borderRadius: BorderRadius.circular(8),
            ),
            child: Row(
              spacing: 6,
              children: [
                const Icon(Icons.lock, size: 13, color: Color(0xFFD1D5DB)),
                Expanded(
                  child: Text(
                    _host,
                    overflow: TextOverflow.ellipsis,
                    style: const TextStyle(
                      fontSize: 12,
                      fontWeight: FontWeight.w500,
                      color: Color(0xFFD1D5DB),
                    ),
                  ),
                ),
              ],
            ),
          ),
          actions: const [
            Padding(
              padding: EdgeInsets.symmetric(horizontal: 14),
              child: Logo(size: 12, color: Colors.white),
            ),
          ],
          bottom: PreferredSize(
            preferredSize: const Size.fromHeight(3),
            child: _loading
                ? const LinearProgressIndicator(minHeight: 3)
                : const SizedBox(height: 3),
          ),
        ),
        body: _failed
            ? InfoPage(
                icon: Icons.wifi_off,
                title: 'Seite nicht erreichbar',
                text: '${widget.name} lässt sich gerade nicht öffnen.',
                action: FilledButton(
                  onPressed: () => _web.loadRequest(widget.url),
                  child: const Text('Nochmal versuchen'),
                ),
              )
            : WebViewWidget(controller: _web),
        bottomNavigationBar: Material(
          color: Colors.white,
          elevation: 12,
          child: SafeArea(
            top: false,
            child: Padding(
              padding: const EdgeInsets.fromLTRB(16, 10, 16, 10),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.stretch,
                spacing: 8,
                children: [
                  Row(
                    spacing: 8,
                    children: [
                      Icon(
                        found ? Icons.check_circle : Icons.info_outline,
                        size: 16,
                        color: found ? const Color(0xFF15803D) : Palette.muted,
                      ),
                      Expanded(
                        child: Text(
                          _hint,
                          style: TextStyle(
                            fontSize: 12,
                            fontWeight: FontWeight.w700,
                            color: found ? const Color(0xFF15803D) : Palette.text,
                          ),
                        ),
                      ),
                    ],
                  ),
                  ActionButton(
                    label: 'Diesen Schein importieren',
                    enabled: page?.mayShowSlip ?? false,
                    onPressed: _import,
                  ),
                  const Text(
                    'Du bist beim Anbieter eingeloggt, nicht bei uns.',
                    textAlign: TextAlign.center,
                    style: TextStyle(color: Palette.muted, fontSize: 11),
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}
