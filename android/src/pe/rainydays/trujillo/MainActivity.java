package pe.rainydays.trujillo;

import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.net.Uri;
import android.os.Bundle;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;

public final class MainActivity extends Activity {
    private static final String SITE = "https://jhacc24-max.github.io/rainydays/";
    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        WebView view = new WebView(this);
        view.getSettings().setJavaScriptEnabled(true);
        view.getSettings().setDomStorageEnabled(true);
        view.getSettings().setAllowFileAccess(false);
        view.getSettings().setAllowContentAccess(false);
        view.setWebViewClient(new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView web, String url) {
                if (url.startsWith(SITE + "#")) return false;
                Uri target = Uri.parse(url);
                if ("https".equals(target.getScheme())) {
                    Intent open = new Intent(Intent.ACTION_VIEW, target);
                    try { startActivity(open); } catch (ActivityNotFoundException ignored) { return true; }
                }
                return true;
            }
        });
        setContentView(view);
        try (InputStream input = getAssets().open("dashboard.html");
             ByteArrayOutputStream output = new ByteArrayOutputStream()) {
            byte[] bytes = new byte[8192];
            int count;
            while ((count = input.read(bytes)) != -1) output.write(bytes, 0, count);
            view.loadDataWithBaseURL(SITE, output.toString("UTF-8"), "text/html", "UTF-8", SITE);
        } catch (IOException e) {
            throw new IllegalStateException("No se encontró el panel integrado", e);
        }
    }
}
