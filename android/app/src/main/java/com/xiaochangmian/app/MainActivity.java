package com.xiaochangmian.app;

import android.Manifest;
import android.app.Activity;
import android.content.pm.PackageManager;
import android.content.Intent;
import android.net.Uri;
import android.view.WindowInsets;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.webkit.PermissionRequest;
import android.webkit.WebChromeClient;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;

public class MainActivity extends Activity {
    private WebView web;
    private static final int MIC_REQ = 1001;
    private static final String URL = "http://localhost:8765/";
    private final Handler ui = new Handler(Looper.getMainLooper());

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        web = new WebView(this);
        web.setFitsSystemWindows(true);
        setContentView(web);
        web.setOnApplyWindowInsetsListener((v, insets) -> {
            v.setPadding(0, insets.getSystemWindowInsetTop(), 0, insets.getSystemWindowInsetBottom());
            return insets;
        });
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setMediaPlaybackRequiresUserGesture(false);
        s.setAllowFileAccess(false);
        s.setMixedContentMode(WebSettings.MIXED_CONTENT_ALWAYS_ALLOW);
        web.setWebViewClient(new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView view, android.webkit.WebResourceRequest request) {
                Uri u = request.getUrl();
                if (u == null || "127.0.0.1".equals(u.getHost()) || "localhost".equals(u.getHost())) return false;
                try { startActivity(new Intent(Intent.ACTION_VIEW, u)); } catch (Exception ignored) {}
                return true;
            }
            @Override public boolean shouldOverrideUrlLoading(WebView view, String url) {
                Uri u = Uri.parse(url);
                if ("127.0.0.1".equals(u.getHost()) || "localhost".equals(u.getHost())) return false;
                try { startActivity(new Intent(Intent.ACTION_VIEW, u)); } catch (Exception ignored) {}
                return true;
            }
        });
        web.setWebChromeClient(new WebChromeClient() {
            @Override
            public void onPermissionRequest(final PermissionRequest request) {
                android.util.Log.i("XCM", "onPermissionRequest " + java.util.Arrays.toString(request.getResources()));
                runOnUiThread(() -> {
                    try { request.grant(request.getResources()); }
                    catch (Exception e) { android.util.Log.e("XCM", "grant failed", e); }
                });
            }
        });
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO}, MIC_REQ);
        }
        new Thread(() -> {
            try {
                if (!Python.isStarted()) Python.start(new AndroidPlatform(this));
                Python.getInstance().getModule("android_entry")
                    .callAttr("start_server", getFilesDir().getAbsolutePath());
            } catch (Throwable t) {
                android.util.Log.e("XCM", "python server failed", t);
            }
        }, "xcm-python").start();
        waitAndLoad(0);
    }

    private void waitAndLoad(int n) {
        if (n > 80) {
            web.loadData("<h3>小场面服务启动超时</h3><p>请重启 App 后重试。</p>", "text/html", "utf-8");
            return;
        }
        new Thread(() -> {
            boolean ok = false;
            try {
                java.net.HttpURLConnection c = (java.net.HttpURLConnection)
                    new java.net.URL("http://localhost:8765/api/health").openConnection();
                c.setConnectTimeout(500);
                c.setReadTimeout(500);
                ok = c.getResponseCode() == 200;
                c.disconnect();
            } catch (Exception ignored) {}
            final boolean ready = ok;
            ui.post(() -> {
                if (ready) web.loadUrl(URL);
                else ui.postDelayed(() -> waitAndLoad(n + 1), 500);
            });
        }).start();
    }
}

