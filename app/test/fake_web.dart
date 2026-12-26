import 'package:flutter/widgets.dart';
import 'package:webview_flutter_platform_interface/webview_flutter_platform_interface.dart';

/// Stands in for the web views of the phone. A test reports what happens to the page
/// through the callbacks of [page].
class FakeWeb extends WebViewPlatform {
  /// Every address that was loaded.
  final loads = <Uri>[];

  /// What a script on the page returns; throws while the page cannot be read.
  Object Function() script = () => throw StateError('no page');

  late FakePage page;

  @override
  PlatformWebViewController createPlatformWebViewController(
    PlatformWebViewControllerCreationParams params,
  ) => _Controller(params, this);

  @override
  PlatformNavigationDelegate createPlatformNavigationDelegate(
    PlatformNavigationDelegateCreationParams params,
  ) => page = FakePage(params);

  @override
  PlatformWebViewWidget createPlatformWebViewWidget(
    PlatformWebViewWidgetCreationParams params,
  ) => _Widget(params);
}

class FakePage extends PlatformNavigationDelegate {
  FakePage(super.params) : super.implementation();

  late PageEventCallback started;
  late PageEventCallback finished;
  late WebResourceErrorCallback failed;

  @override
  Future<void> setOnNavigationRequest(
    NavigationRequestCallback onNavigationRequest,
  ) async {}

  @override
  Future<void> setOnPageStarted(PageEventCallback onPageStarted) async =>
      started = onPageStarted;

  @override
  Future<void> setOnPageFinished(PageEventCallback onPageFinished) async =>
      finished = onPageFinished;

  @override
  Future<void> setOnHttpError(HttpResponseErrorCallback onHttpError) async {}

  @override
  Future<void> setOnWebResourceError(WebResourceErrorCallback onWebResourceError) async =>
      failed = onWebResourceError;

  @override
  Future<void> setOnUrlChange(UrlChangeCallback onUrlChange) async {}
}

class _Controller extends PlatformWebViewController {
  _Controller(super.params, this._web) : super.implementation();

  final FakeWeb _web;

  @override
  Future<void> setJavaScriptMode(JavaScriptMode javaScriptMode) async {}

  @override
  Future<void> setBackgroundColor(Color color) async {}

  @override
  Future<void> setPlatformNavigationDelegate(PlatformNavigationDelegate handler) async {}

  @override
  Future<void> loadRequest(LoadRequestParams params) async => _web.loads.add(params.uri);

  @override
  Future<bool> canGoBack() =>
      Future.delayed(const Duration(milliseconds: 20), () => false);

  @override
  Future<Object> runJavaScriptReturningResult(String javaScript) async => _web.script();
}

class _Widget extends PlatformWebViewWidget {
  _Widget(super.params) : super.implementation();

  @override
  Widget build(BuildContext context) => const SizedBox.expand();
}
