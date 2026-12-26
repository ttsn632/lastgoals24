import 'dart:async';

import 'package:flutter/material.dart';
import 'package:webview_flutter/webview_flutter.dart';
import 'package:webview_flutter_android/webview_flutter_android.dart';
import 'package:webview_flutter_wkwebview/webview_flutter_wkwebview.dart';

import '../config.dart';
import '../data/web_data.dart';
import '../logic/page_error.dart';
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
      ..setNavigationDelegate(
        NavigationDelegate(
          onNavigationRequest: _onNavigation,
          onPageStarted: (_) => _failed = false,
          onPageFinished: (_) => _onFinished(),
          onWebResourceError: (error) {
            if (pageFailed(error)) _onFailed();
          },
          onHttpError: (error) {
            // Only the page itself: a missing crest is no reason to hide everything. iOS
            // reports nothing but pages, and without their address.
            final path = error.request?.uri.path ?? '/';
            if (path == '/' || path == '') _onFailed();
          },
        ),
      );
    if (_web.platform case final AndroidWebViewController android) {
      android.setMediaPlaybackRequiresUserGesture(false);
    }
    WebData.instance.addListener(_load);
    _load();
  }

  @override
  void dispose() {
    WebData.instance.removeListener(_load);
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

  void _onFinished() {
    if (_failed || !mounted) return;
    _retry?.cancel();
    setState(() {
      _loading = false;
      _offline = false;
    });
  }

  void _onFailed() {
    _failed = true;
    if (!mounted) return;
    _retry?.cancel();
    _retry = Timer(_retryAfter, _load);
    setState(() {
      _loading = false;
      _offline = true;
    });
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
          if (_loading)
            const Positioned(
              top: 16,
              left: 0,
              right: 0,
              child: Center(
                child: Material(
                  elevation: 3,
                  color: Colors.white,
                  shape: CircleBorder(),
                  child: Padding(
                    padding: EdgeInsets.all(9),
                    child: SizedBox.square(
                      dimension: 22,
                      child: CircularProgressIndicator(
                        strokeWidth: 2.6,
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
