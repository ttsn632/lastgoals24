import 'package:webview_flutter/webview_flutter.dart';

/// WebKit reports a load that another one replaced (NSURLErrorCancelled) or that became
/// something else than a page (frame load interrupted). Android has no such codes.
const _replaced = {-999, 102};

/// Whether the page itself could not be loaded, not just a part of it.
///
/// iOS reports nothing else then; Android also reports the page as finished.
bool pageFailed(WebResourceError error) =>
    (error.isForMainFrame ?? false) && !_replaced.contains(error.errorCode);
