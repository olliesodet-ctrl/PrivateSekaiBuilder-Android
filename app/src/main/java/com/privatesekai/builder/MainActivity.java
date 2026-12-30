package com.privatesekai.builder;

import android.app.Activity;
import android.content.Intent;
import android.net.Uri;
import android.os.Bundle;
import android.util.Base64;
import android.view.WindowManager;
import android.webkit.JavascriptInterface;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebView;

import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;

import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** Shows the builder's web page and does the things the page can't: files, downloads and packing. */
public class MainActivity extends Activity {
    private static final int PICK = 1, SAVE = 2;
    private static final int MAX_DOWNLOAD = 150 * 1024 * 1024;

    private final ExecutorService worker = Executors.newSingleThreadExecutor();
    private WebView web;
    private File work;
    private ValueCallback<Uri[]> picked;
    private int saveId;
    private File saveFrom;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        work = new File(getCacheDir(), "work");
        work.mkdirs();
        web = new WebView(this);
        web.getSettings().setJavaScriptEnabled(true);
        web.getSettings().setAllowFileAccess(true);
        web.addJavascriptInterface(new Bridge(), "Native");
        web.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onShowFileChooser(WebView view, ValueCallback<Uri[]> callback, FileChooserParams params) {
                if (picked != null) picked.onReceiveValue(null);
                picked = callback;
                Intent intent = new Intent(Intent.ACTION_GET_CONTENT).addCategory(Intent.CATEGORY_OPENABLE);
                String[] types = params.getAcceptTypes();
                intent.setType(types.length > 0 && types[0].contains("/") ? types[0] : "*/*");
                try {
                    startActivityForResult(intent, PICK);
                } catch (Exception e) {
                    picked = null;
                    return false;
                }
                return true;
            }
        });
        setContentView(web);
        web.loadUrl("file:///android_asset/web/index.html");
    }

    @Override
    protected void onActivityResult(int request, int result, Intent data) {
        Uri uri = result == RESULT_OK && data != null ? data.getData() : null;
        if (request == PICK && picked != null) {
            picked.onReceiveValue(uri == null ? null : new Uri[]{uri});
            picked = null;
        } else if (request == SAVE) {
            final int id = saveId;
            final File from = saveFrom;
            worker.execute(() -> {
                if (uri == null || from == null) {
                    reply(id, true, "Not saved.");
                    return;
                }
                try (InputStream in = new FileInputStream(from);
                     OutputStream out = getContentResolver().openOutputStream(uri)) {
                    copy(in, out, Long.MAX_VALUE);
                    reply(id, true, "Saved.");
                } catch (Exception e) {
                    reply(id, false, "The song couldn't be saved. Try another folder.");
                }
            });
        }
    }

    private void reply(int id, boolean ok, String text) {
        runOnUiThread(() -> web.evaluateJavascript(
                "nativeDone(" + id + "," + ok + "," + JSONObject.quote(text) + ")", null));
    }

    private class Bridge {
        @JavascriptInterface
        public void call(int id, String op, String a, String b, String c) {
            if (op.equals("save")) {
                runOnUiThread(() -> {
                    try {
                        saveId = id;
                        saveFrom = file(a);
                        startActivityForResult(new Intent(Intent.ACTION_CREATE_DOCUMENT)
                                .addCategory(Intent.CATEGORY_OPENABLE)
                                .setType("application/octet-stream")
                                .putExtra(Intent.EXTRA_TITLE, b), SAVE);
                    } catch (Exception e) {
                        reply(id, false, "This phone has no way to save files.");
                    }
                });
                return;
            }
            worker.execute(() -> {
                runOnUiThread(() -> getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON));
                try {
                    reply(id, true, handle(op, a, b, c));
                } catch (OutOfMemoryError e) {
                    reply(id, false, "The phone ran out of memory. Close other apps and try again.");
                } catch (Throwable e) {
                    e.printStackTrace();
                    reply(id, false, e.getMessage() == null ? "Something broke that I didn't expect." : e.getMessage());
                } finally {
                    runOnUiThread(() -> getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON));
                }
            });
        }
    }

    private String handle(String op, String a, String b, String c) throws Exception {
        switch (op) {
            case "write":
                try (OutputStream out = new FileOutputStream(file(a), c.equals("add"))) {
                    out.write(Base64.decode(b, Base64.DEFAULT));
                }
                return "";
            case "read": {
                ByteArrayOutputStream bytes = new ByteArrayOutputStream();
                try (InputStream in = new FileInputStream(file(a))) {
                    copy(in, bytes, MAX_DOWNLOAD);
                }
                return Base64.encodeToString(bytes.toByteArray(), Base64.NO_WRAP);
            }
            case "empty":
                delete(work);
                work.mkdirs();
                return "";
            case "get":
                download(a, file(b));
                return "";
            case "run":
                if (!Python.isStarted()) Python.start(new AndroidPlatform(getApplicationContext()));
                return Python.getInstance().getModule("bridge").callAttr("run", work.getAbsolutePath(), a).toString();
            default:
                throw new IOException("The app doesn't know how to do that.");
        }
    }

    private File file(String name) throws IOException {
        if (!name.matches("[A-Za-z0-9_][A-Za-z0-9_.]*")) throw new IOException("Bad file name.");
        return new File(work, name);
    }

    private static void delete(File f) {
        File[] inside = f.listFiles();
        if (inside != null) for (File child : inside) delete(child);
        f.delete();
    }

    private static void copy(InputStream in, OutputStream out, long limit) throws IOException {
        byte[] buffer = new byte[65536];
        long total = 0;
        for (int n; (n = in.read(buffer)) > 0; ) {
            total += n;
            if (total > limit) throw new IOException("A file is too big.");
            out.write(buffer, 0, n);
        }
    }

    private void download(String address, File to) throws IOException {
        URL url = new URL(address);
        if (!url.getProtocol().equals("https")) throw new IOException("The site gave a strange address, so I stopped.");
        HttpURLConnection http;
        int code;
        try {
            http = (HttpURLConnection) url.openConnection();
            http.setRequestProperty("User-Agent", "SekaiChartBuilder");
            http.setConnectTimeout(30000);
            http.setReadTimeout(30000);
            code = http.getResponseCode();
        } catch (IOException e) {
            throw new IOException("I can't reach the site. Check your internet and try again.");
        }
        if (code == 403 || code == 404 || code == 410) throw new IOException("This chart doesn't exist, or it's private.");
        if (code != 200) throw new IOException("The site has a problem right now (" + code + "). Try again later.");
        try (InputStream in = http.getInputStream(); OutputStream out = new FileOutputStream(to)) {
            copy(in, out, MAX_DOWNLOAD);
        } finally {
            http.disconnect();
        }
    }
}
