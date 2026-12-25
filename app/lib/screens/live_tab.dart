import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:webview_flutter/webview_flutter.dart';
import 'package:webview_flutter_android/webview_flutter_android.dart';
import 'package:webview_flutter_wkwebview/webview_flutter_wkwebview.dart';

import '../config.dart';
import '../theme.dart';
import '../widgets/common.dart';

/// The live page of the website, with its goal sound.
class LiveTab extends StatefulWidget {
  const LiveTab({super.key});

  @override
  State<LiveTab> createState() => _LiveTabState();
}

class _LiveTabState extends State<LiveTab> {
  static const _retryAfter = Duration(seconds: 15);

  late final WebViewController _web;
  Timer? _retry;
  bool _loading = true;
  bool _offline = false;

  /// The main page of the load that is running has failed.
  bool _failed = false;

  /// How far the user has pulled, 0 to 1.
  double _pull = 0;

  @override
  void initState() {
    super.initState();
    final params = WebViewPlatform.instance is WebKitWebViewPlatform
        ? WebKitWebViewControllerCreationParams(
            allowsInlineMediaPlayback: true,
            mediaTypesRequiringUserAction: const {},
          )
        : const PlatformWebViewControllerCreationParams();
    _web = WebViewController.fromPlatformCreationParams(params)
      ..setJavaScriptMode(JavaScriptMode.unrestricted)
      ..setBackgroundColor(Palette.page)
      ..addJavaScriptChannel('Lg24App', onMessageReceived: _onMessage)
      ..setNavigationDelegate(
        NavigationDelegate(
          onNavigationRequest: _onNavigation,
          onPageStarted: (_) => _failed = false,
          onPageFinished: (_) => _onFinished(),
          onWebResourceError: (error) {
            if (error.isForMainFrame ?? false) _failed = true;
          },
          onHttpError: (error) {
            // Only the page itself: a missing crest is no reason to hide everything.
            final path = error.request?.uri.path;
            if (path == '/' || path == '') _failed = true;
          },
        ),
      );
    if (_web.platform case final AndroidWebViewController android) {
      android.setMediaPlaybackRequiresUserGesture(false);
    }
    _load();
  }

  @override
  void dispose() {
    _retry?.cancel();
    super.dispose();
  }

  void _load() {
    _retry?.cancel();
    setState(() => _loading = true);
    _web.loadRequest(Config.baseUrl);
  }

  NavigationDecision _onNavigation(NavigationRequest request) {
    final target = Uri.parse(request.url);
    if (!request.isMainFrame || target.host == Config.baseUrl.host) {
      return NavigationDecision.navigate;
    }
    if (target.isScheme('https') || target.isScheme('mailto')) openLink(request.url);
    return NavigationDecision.prevent;
  }

  Future<void> _onFinished() async {
    final script = await rootBundle.loadString('assets/js/pull_to_refresh.js');
    if (!_failed) await _web.runJavaScript(script);
    if (!mounted) return;
    setState(() {
      _loading = false;
      _offline = _failed;
      _pull = 0;
    });
    _retry?.cancel();
    if (_failed) _retry = Timer(_retryAfter, _load);
  }

  void _onMessage(JavaScriptMessage message) {
    if (message.message == 'refresh') {
      HapticFeedback.lightImpact();
      _load();
    } else if (message.message.startsWith('pull:')) {
      setState(() => _pull = double.tryParse(message.message.substring(5)) ?? 0);
    }
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    backgroundColor: Colors.white,
    body: SafeArea(
      bottom: false,
      child: Stack(
        children: [
          WebViewWidget(controller: _web),
          if (_offline)
            ColoredBox(
              color: Palette.page,
              child: InfoPage(
                icon: Icons.wifi_off,
                title: 'Keine Verbindung',
                text:
                    'Die Live-Ergebnisse sind gerade nicht erreichbar. '
                    'Lastgoals24 versucht es gleich von selbst noch mal.',
                action: FilledButton(
                  onPressed: _loading ? null : _load,
                  child: const Text('Nochmal versuchen'),
                ),
              ),
            ),
          if (_pull > 0 || _loading)
            Positioned(
              top: _loading ? 16 : 40 * _pull - 20,
              left: 0,
              right: 0,
              child: Center(
                child: Material(
                  elevation: 3,
                  color: Colors.white,
                  shape: const CircleBorder(),
                  child: Padding(
                    padding: const EdgeInsets.all(9),
                    child: SizedBox.square(
                      dimension: 22,
                      child: CircularProgressIndicator(
                        strokeWidth: 2.6,
                        value: _loading ? null : _pull,
                        semanticsLabel: 'Live-Ergebnisse werden geladen',
                      ),
                    ),
                  ),
                ),
              ),
            ),
        ],
      ),
    ),
  );
}
