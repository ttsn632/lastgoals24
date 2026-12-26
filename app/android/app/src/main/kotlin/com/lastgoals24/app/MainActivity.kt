package com.lastgoals24.app

import android.webkit.CookieManager
import android.webkit.WebStorage
import android.webkit.WebView
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel

class MainActivity : FlutterActivity() {
    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        val messenger = flutterEngine.dartExecutor.binaryMessenger
        MethodChannel(messenger, "com.lastgoals24.app/web-data").setMethodCallHandler { call, result ->
            if (call.method == "clear") clearWebData(result) else result.notImplemented()
        }
    }

    private fun clearWebData(result: MethodChannel.Result) {
        WebStorage.getInstance().deleteAllData()
        // The cache belongs to all web views of the app, but only a web view can clear it.
        WebView(this).run {
            clearCache(true)
            destroy()
        }
        val cookies = CookieManager.getInstance()
        // The callback says whether there were any cookies, not whether it worked.
        cookies.removeAllCookies {
            cookies.flush()
            result.success(null)
        }
    }
}
