package fr.dartist.wifimouse;

import android.app.Activity;
import android.app.AlertDialog;
import android.app.DownloadManager;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.net.Uri;
import android.net.wifi.WifiManager;
import android.os.Bundle;
import android.os.Environment;
import android.text.InputType;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.webkit.CookieManager;
import android.webkit.DownloadListener;
import android.webkit.URLUtil;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.ArrayAdapter;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ListView;
import android.widget.TextView;
import android.widget.Toast;

import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.net.DatagramPacket;
import java.net.DatagramSocket;
import java.net.HttpURLConnection;
import java.net.InetAddress;
import java.net.InterfaceAddress;
import java.net.NetworkInterface;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * WiFiMouse : à l'ouverture, cherche les PC qui font tourner le serveur
 * WiFiMouse sur le WiFi (broadcast UDP, port 8766), les affiche dans
 * « Appareils disponibles », et ouvre le contrôle du PC choisi.
 * Aucune IP à saisir, aucun PIN.
 */
public class MainActivity extends Activity {

    private static final int DISCOVERY_PORT = 8766;
    private static final int SERVER_PORT = 8765;
    private static final byte[] DISCOVERY_REQUEST =
            "WIFIMOUSE_DISCOVER_V1".getBytes(StandardCharsets.UTF_8);

    private final List<Device> devices = new ArrayList<>();
    private ArrayAdapter<String> adapter;
    private TextView status;
    private WebView webView;
    private ValueCallback<Uri[]> fileCallback;
    private boolean inWebView = false;
    private int scanGeneration = 0;

    private static class Device {
        final String name;
        final String ip;
        Device(String name, String ip) { this.name = name; this.ip = ip; }
    }

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        showDevices();
    }

    // ---------------- Écran « Appareils disponibles » ----------------

    private void showDevices() {
        inWebView = false;
        if (webView != null) {
            webView.destroy();
            webView = null;
        }

        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setBackgroundColor(Color.parseColor("#0B1220"));
        int pad = dp(20);
        root.setPadding(pad, pad, pad, pad);

        TextView title = new TextView(this);
        title.setText("Appareils disponibles");
        title.setTextColor(Color.WHITE);
        title.setTextSize(26);
        root.addView(title);

        status = new TextView(this);
        status.setTextColor(Color.parseColor("#9FB3C8"));
        status.setTextSize(15);
        status.setPadding(0, dp(8), 0, dp(16));
        root.addView(status);

        ListView list = new ListView(this);
        list.setDividerHeight(dp(1));
        adapter = new ArrayAdapter<String>(this, android.R.layout.simple_list_item_2,
                android.R.id.text1, new ArrayList<>()) {
            @Override
            public View getView(int position, View convertView, ViewGroup parent) {
                View v = super.getView(position, convertView, parent);
                TextView t1 = v.findViewById(android.R.id.text1);
                TextView t2 = v.findViewById(android.R.id.text2);
                Device d = devices.get(position);
                String last = prefs().getString("last_ip", "");
                t1.setText(d.name + (d.ip.equals(last) ? "  (dernier utilisé)" : ""));
                t1.setTextColor(Color.WHITE);
                t1.setTextSize(19);
                t2.setText(d.ip);
                t2.setTextColor(Color.parseColor("#9FB3C8"));
                v.setPadding(dp(8), dp(10), dp(8), dp(10));
                return v;
            }
        };
        list.setAdapter(adapter);
        list.setOnItemClickListener((parent, view, position, id) -> {
            Device d = devices.get(position);
            prefs().edit().putString("last_ip", d.ip).putString("last_name", d.name).apply();
            openDevice(d);
        });
        root.addView(list, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f));

        LinearLayout buttons = new LinearLayout(this);
        buttons.setOrientation(LinearLayout.HORIZONTAL);
        buttons.setGravity(Gravity.CENTER);
        Button refresh = new Button(this);
        refresh.setText("Rechercher");
        refresh.setOnClickListener(v -> discover());
        Button manual = new Button(this);
        manual.setText("Adresse manuelle");
        manual.setOnClickListener(v -> askManualIp());
        buttons.addView(refresh);
        buttons.addView(manual);
        root.addView(buttons);

        setContentView(root);
        discover();
    }

    private void discover() {
        final int generation = ++scanGeneration;
        devices.clear();
        adapter.notifyDataSetChanged();
        status.setText("Recherche des PC WiFiMouse sur le WiFi…");

        new Thread(() -> {
            Map<String, Device> found = new LinkedHashMap<>();
            WifiManager.MulticastLock lock = null;
            try {
                WifiManager wifi = (WifiManager) getApplicationContext()
                        .getSystemService(Context.WIFI_SERVICE);
                if (wifi != null) {
                    lock = wifi.createMulticastLock("wifimouse-discovery");
                    lock.setReferenceCounted(false);
                    lock.acquire();
                }
                try (DatagramSocket socket = new DatagramSocket()) {
                    socket.setBroadcast(true);
                    socket.setSoTimeout(400);
                    List<InetAddress> targets = new ArrayList<>();
                    targets.add(InetAddress.getByName("255.255.255.255"));
                    for (NetworkInterface ni : Collections.list(NetworkInterface.getNetworkInterfaces())) {
                        if (!ni.isUp() || ni.isLoopback()) continue;
                        for (InterfaceAddress ia : ni.getInterfaceAddresses()) {
                            if (ia.getBroadcast() != null) targets.add(ia.getBroadcast());
                        }
                    }
                    for (InetAddress target : targets) {
                        try {
                            socket.send(new DatagramPacket(DISCOVERY_REQUEST,
                                    DISCOVERY_REQUEST.length, target, DISCOVERY_PORT));
                        } catch (Exception ignored) { }
                    }
                    long deadline = System.currentTimeMillis() + 3000;
                    byte[] buf = new byte[1024];
                    while (System.currentTimeMillis() < deadline) {
                        try {
                            DatagramPacket packet = new DatagramPacket(buf, buf.length);
                            socket.receive(packet);
                            JSONObject json = new JSONObject(new String(packet.getData(), 0,
                                    packet.getLength(), StandardCharsets.UTF_8));
                            if ("WiFiMouse".equals(json.optString("app"))) {
                                String ip = packet.getAddress().getHostAddress();
                                found.put(ip, new Device(json.optString("name", "PC"), ip));
                                publish(found, generation, false);
                            }
                        } catch (Exception ignored) {
                            // timeout de réception : on continue jusqu'à l'échéance
                        }
                    }
                }
            } catch (Exception ignored) { }
            finally {
                if (lock != null && lock.isHeld()) lock.release();
            }

            // Repli : si le broadcast n'a rien donné (routeur qui le bloque),
            // essayer directement la dernière adresse connue.
            if (found.isEmpty()) {
                String last = prefs().getString("last_ip", "");
                if (!last.isEmpty()) {
                    Device d = probe(last);
                    if (d != null) found.put(d.ip, d);
                }
            }
            publish(found, generation, true);
        }).start();
    }

    private void publish(Map<String, Device> found, int generation, boolean finished) {
        runOnUiThread(() -> {
            if (generation != scanGeneration || inWebView) return;
            devices.clear();
            devices.addAll(found.values());
            adapter.notifyDataSetChanged();
            if (!finished) {
                status.setText(devices.size() + " appareil(s) trouvé(s), recherche en cours…");
            } else if (devices.isEmpty()) {
                status.setText("Aucun PC trouvé. Vérifie que le serveur WiFiMouse tourne "
                        + "sur le PC et que le téléphone est sur le même WiFi, puis Rechercher.");
            } else {
                status.setText("Touche un appareil pour le contrôler.");
            }
        });
    }

    private Device probe(String ip) {
        try {
            HttpURLConnection conn = (HttpURLConnection)
                    new URL("http://" + ip + ":" + SERVER_PORT + "/api/info").openConnection();
            conn.setConnectTimeout(1500);
            conn.setReadTimeout(1500);
            try (BufferedReader reader = new BufferedReader(
                    new InputStreamReader(conn.getInputStream(), StandardCharsets.UTF_8))) {
                StringBuilder sb = new StringBuilder();
                String line;
                while ((line = reader.readLine()) != null) sb.append(line);
                JSONObject json = new JSONObject(sb.toString());
                if ("WiFiMouse".equals(json.optString("app"))) {
                    return new Device(json.optString("name", "PC"), ip);
                }
            }
        } catch (Exception ignored) { }
        return null;
    }

    private void askManualIp() {
        EditText input = new EditText(this);
        input.setInputType(InputType.TYPE_CLASS_TEXT);
        input.setHint("Ex. 192.168.1.25");
        input.setText(prefs().getString("last_ip", ""));
        new AlertDialog.Builder(this)
                .setTitle("Adresse du PC")
                .setMessage("Saisis l'adresse IPv4 du PC sur lequel WiFiMouse est lancé.")
                .setView(input)
                .setPositiveButton("Se connecter", (dialog, which) -> {
                    String ip = input.getText().toString().trim();
                    if (ip.isEmpty()) {
                        Toast.makeText(this, "Adresse IP invalide", Toast.LENGTH_SHORT).show();
                        return;
                    }
                    prefs().edit().putString("last_ip", ip).apply();
                    openDevice(new Device("PC", ip));
                })
                .setNegativeButton("Annuler", null)
                .show();
    }

    // ---------------- Contrôle du PC choisi ----------------

    private void openDevice(Device device) {
        inWebView = true;
        scanGeneration++;
        webView = new WebView(this);
        WebSettings settings = webView.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setMediaPlaybackRequiresUserGesture(false);
        CookieManager.getInstance().setAcceptCookie(true);

        webView.setWebViewClient(new WebViewClient() {
            @Override
            public void onReceivedError(WebView view, WebResourceRequest request,
                                        WebResourceError error) {
                if (request.isForMainFrame()) {
                    Toast.makeText(MainActivity.this,
                            "PC injoignable, retour à la liste des appareils",
                            Toast.LENGTH_LONG).show();
                    showDevices();
                }
            }
        });
        webView.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onShowFileChooser(WebView view, ValueCallback<Uri[]> callback,
                                             FileChooserParams params) {
                fileCallback = callback;
                Intent intent = params.createIntent();
                try {
                    startActivityForResult(intent, 1001);
                } catch (Exception e) {
                    fileCallback = null;
                    Toast.makeText(MainActivity.this,
                            "Impossible d'ouvrir les fichiers", Toast.LENGTH_SHORT).show();
                    return false;
                }
                return true;
            }
        });
        webView.setDownloadListener(new DownloadListener() {
            @Override
            public void onDownloadStart(String url, String userAgent, String contentDisposition,
                                        String mimeType, long contentLength) {
                try {
                    DownloadManager.Request request = new DownloadManager.Request(Uri.parse(url));
                    request.setMimeType(mimeType);
                    request.setTitle(URLUtil.guessFileName(url, contentDisposition, mimeType));
                    request.setNotificationVisibility(
                            DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED);
                    request.setDestinationInExternalPublicDir(Environment.DIRECTORY_DOWNLOADS,
                            URLUtil.guessFileName(url, contentDisposition, mimeType));
                    DownloadManager dm = (DownloadManager) getSystemService(DOWNLOAD_SERVICE);
                    if (dm != null) {
                        dm.enqueue(request);
                        Toast.makeText(MainActivity.this, "Téléchargement lancé",
                                Toast.LENGTH_SHORT).show();
                    }
                } catch (Exception e) {
                    Toast.makeText(MainActivity.this,
                            "Ce téléchargement n'est pas pris en charge par Android WebView.",
                            Toast.LENGTH_LONG).show();
                }
            }
        });

        setContentView(webView);
        webView.loadUrl("http://" + device.ip + ":" + SERVER_PORT + "/");
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode == 1001 && fileCallback != null) {
            fileCallback.onReceiveValue(
                    WebChromeClient.FileChooserParams.parseResult(resultCode, data));
            fileCallback = null;
        }
    }

    @Override
    public void onBackPressed() {
        if (inWebView) {
            showDevices();  // retour à la liste pour choisir un autre appareil
        } else {
            super.onBackPressed();
        }
    }

    private SharedPreferences prefs() {
        return getSharedPreferences("wifimouse_settings", MODE_PRIVATE);
    }

    private int dp(int value) {
        return (int) (value * getResources().getDisplayMetrics().density);
    }
}
