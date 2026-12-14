package com.tshepisokaise.coursevault;

import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageInfo;
import android.graphics.Color;
import android.net.Uri;
import android.os.Bundle;
import android.view.Gravity;
import android.view.View;
import android.webkit.CookieManager;
import android.webkit.MimeTypeMap;
import android.webkit.URLUtil;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;
import android.widget.ImageView;
import android.widget.Toast;

import androidx.core.content.FileProvider;

import com.chaquo.python.Python;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.net.URL;

public class MainActivity extends Activity {
    static final int PORT = 5757, PICK = 7;
    WebView web;
    View splash;
    ValueCallback<Uri[]> chooser;

    @Override protected void onCreate(Bundle b) {
        super.onCreate(b);
        FrameLayout root = new FrameLayout(this);
        root.setBackgroundColor(Color.parseColor("#0F172A"));
        web = new WebView(this);
        web.setVisibility(View.INVISIBLE);
        root.addView(web, -1, -1);
        ImageView logo = new ImageView(this);
        logo.setImageResource(R.mipmap.ic_launcher);
        int px = (int) (120 * getResources().getDisplayMetrics().density);
        root.addView(logo, new FrameLayout.LayoutParams(px, px, Gravity.CENTER));
        splash = logo;
        setContentView(root);
        setupWeb();
        new Thread(this::boot).start();
    }

    void setupWeb() {
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setAllowFileAccess(false);
        web.setBackgroundColor(Color.parseColor("#0F172A"));
        web.setWebViewClient(new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) {
                Uri u = r.getUrl();
                if ("127.0.0.1".equals(u.getHost())) return false;
                try { startActivity(new Intent(Intent.ACTION_VIEW, u)); } catch (Exception ignored) { }
                return true;
            }
        });
        web.setWebChromeClient(new WebChromeClient() {
            @Override public boolean onShowFileChooser(WebView v, ValueCallback<Uri[]> cb, FileChooserParams p) {
                if (chooser != null) chooser.onReceiveValue(null);
                chooser = cb;
                try { startActivityForResult(p.createIntent(), PICK); }
                catch (Exception e) { chooser = null; return false; }
                return true;
            }
        });
        // PDFs and other files: fetch with the login cookie, then open with an installed app.
        web.setDownloadListener((url, ua, cd, mime, len) -> new Thread(() -> {
            try {
                String name = URLUtil.guessFileName(url, cd, mime).replaceAll("[^A-Za-z0-9._ -]", "_");
                File dir = new File(getCacheDir(), "dl");
                dir.mkdirs();
                File out = new File(dir, name);
                HttpURLConnection c = (HttpURLConnection) new URL(url).openConnection();
                String ck = CookieManager.getInstance().getCookie(url);
                if (ck != null) c.setRequestProperty("Cookie", ck);
                try (InputStream in = c.getInputStream(); OutputStream os = new FileOutputStream(out)) { pipe(in, os); }
                String m = mime;
                if (m == null || m.equals("application/octet-stream")) {
                    m = MimeTypeMap.getSingleton().getMimeTypeFromExtension(name.substring(name.lastIndexOf('.') + 1).toLowerCase());
                    if (m == null) m = "*/*";
                }
                final String type = m;
                runOnUiThread(() -> openFile(out, type));
            } catch (Exception e) {
                runOnUiThread(() -> Toast.makeText(this, "Couldn't open the file.", Toast.LENGTH_LONG).show());
            }
        }).start());
    }

    void openFile(File f, String type) {
        Uri u = FileProvider.getUriForFile(this, getPackageName() + ".files", f);
        Intent i = new Intent(Intent.ACTION_VIEW).setDataAndType(u, type).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
        try { startActivity(Intent.createChooser(i, "Open with")); }
        catch (ActivityNotFoundException e) { Toast.makeText(this, "No app on this phone can open that file type.", Toast.LENGTH_LONG).show(); }
    }

    void boot() {
        try {
            File app = new File(getFilesDir(), "app"), data = new File(getFilesDir(), "data");
            PackageInfo pi = getPackageManager().getPackageInfo(getPackageName(), 0);
            SharedPreferences sp = getSharedPreferences("cv", MODE_PRIVATE);
            if (!app.exists() || sp.getLong("t", 0) != pi.lastUpdateTime) {
                rm(app);
                copy("coursevault", app);
                sp.edit().putLong("t", pi.lastUpdateTime).apply();
            }
            new Thread(() -> Python.getInstance().getModule("server")
                    .callAttr("start", app.getAbsolutePath(), data.getAbsolutePath(), PORT)).start();
            for (int i = 0; i < 120; i++) {
                try (Socket s = new Socket()) {
                    s.connect(new InetSocketAddress("127.0.0.1", PORT), 200);
                    break;
                } catch (IOException e) { Thread.sleep(500); }
            }
            runOnUiThread(() -> {
                web.loadUrl("http://127.0.0.1:" + PORT + "/");
                web.setVisibility(View.VISIBLE);
                splash.setVisibility(View.GONE);
            });
        } catch (Exception e) {
            runOnUiThread(() -> Toast.makeText(this, "Couldn't start CourseVault: " + e, Toast.LENGTH_LONG).show());
        }
    }

    void copy(String path, File dest) throws IOException {
        String[] kids = getAssets().list(path);
        if (kids == null || kids.length == 0) {
            dest.getParentFile().mkdirs();
            try (InputStream in = getAssets().open(path); OutputStream os = new FileOutputStream(dest)) { pipe(in, os); }
        } else {
            dest.mkdirs();
            for (String k : kids) copy(path + "/" + k, new File(dest, k));
        }
    }

    static void rm(File f) {
        File[] kids = f.listFiles();
        if (kids != null) for (File k : kids) rm(k);
        f.delete();
    }

    static void pipe(InputStream in, OutputStream out) throws IOException {
        byte[] buf = new byte[65536];
        for (int n; (n = in.read(buf)) > 0; ) out.write(buf, 0, n);
    }

    @Override protected void onActivityResult(int req, int res, Intent data) {
        if (req == PICK && chooser != null) {
            chooser.onReceiveValue(WebChromeClient.FileChooserParams.parseResult(res, data));
            chooser = null;
        }
    }

    @Override protected void onPause() { CookieManager.getInstance().flush(); super.onPause(); }

    @Override public void onBackPressed() {
        if (web.canGoBack()) web.goBack(); else super.onBackPressed();
    }
}
