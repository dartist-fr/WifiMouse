package fr.dartist.wifimouse;

import android.app.Activity;
import android.app.AlertDialog;
import android.app.DownloadManager;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ActivityInfo;
import android.content.pm.PackageInstaller;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.net.Uri;
import android.net.wifi.WifiManager;
import android.os.Bundle;
import android.os.Build;
import android.os.Environment;
import android.provider.Settings;
import android.speech.RecognizerIntent;
import android.text.InputType;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.webkit.CookieManager;
import android.webkit.DownloadListener;
import android.webkit.JavascriptInterface;
import android.webkit.JsResult;
import android.webkit.URLUtil;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.BaseAdapter;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ListView;
import android.widget.TextView;
import android.widget.Toast;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.OutputStream;
import java.io.InputStream;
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
 * WiFiMouse : découverte des PC du WiFi (broadcast UDP 8766), liste des
 * appareils avec état et Wake-on-LAN, connexion automatique au dernier PC,
 * contrôle via WebView et pont JavaScript pour la dictée vocale.
 * Aucune IP à saisir, aucun PIN (réseau local de confiance uniquement).
 */
public class MainActivity extends Activity {

    private static final int DISCOVERY_PORT = 8766;
    private static final int SERVER_PORT = 8765;
    private static final int REQ_FILE = 1001;
    private static final int REQ_DICTATION = 1002;
    private static final byte[] DISCOVERY_REQUEST =
            "WIFIMOUSE_DISCOVER_V1".getBytes(StandardCharsets.UTF_8);

    private final List<Device> devices = new ArrayList<>();
    private BaseAdapter adapter;
    private TextView status;
    private WebView webView;
    private ValueCallback<Uri[]> fileCallback;
    private boolean inWebView = false;
    private int scanGeneration = 0;
    private boolean suppressAutoConnect = false;
    private volatile boolean immersive = false;

    private static class Device {
        String name;
        String ip;
        String mac = "";
        String version = "";
        String broadcast = "";
        int wolPort = 9;
        boolean online;
        Device(String name, String ip) { this(name, ip, false); }
        Device(String name, String ip, boolean online) {
            this.name = name; this.ip = ip; this.online = online;
        }
    }


    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        showDevices();
    }


    @Override
    protected void onPause() {
        super.onPause();
        if (webView != null) webView.onPause();
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (webView != null) webView.onResume();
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
        status.setPadding(0, dp(8), 0, dp(8));
        root.addView(status);


        CheckBox autoBox = new CheckBox(this);
        autoBox.setText("Connexion automatique au dernier PC");
        autoBox.setTextColor(Color.parseColor("#C9D6E8"));
        autoBox.setChecked(prefs().getBoolean("auto_connect", true));
        autoBox.setOnCheckedChangeListener((v, checked) ->
                prefs().edit().putBoolean("auto_connect", checked).apply());
        root.addView(autoBox);

        ListView list = new ListView(this);
        list.setDividerHeight(dp(1));
        adapter = new BaseAdapter() {
            @Override public int getCount() { return devices.size(); }
            @Override public Object getItem(int position) { return devices.get(position); }
            @Override public long getItemId(int position) { return position; }
            @Override
            public View getView(int position, View convertView, ViewGroup parent) {
                Device d = devices.get(position);
                LinearLayout row = new LinearLayout(MainActivity.this);
                row.setOrientation(LinearLayout.HORIZONTAL);
                row.setGravity(Gravity.CENTER_VERTICAL);
                row.setPadding(dp(8), dp(10), dp(8), dp(10));

                LinearLayout texts = new LinearLayout(MainActivity.this);
                texts.setOrientation(LinearLayout.VERTICAL);
                String last = prefs().getString("last_ip", "");
                TextView t1 = new TextView(MainActivity.this);
                t1.setText(d.name + (d.ip.equals(last) ? "  (dernier utilisé)" : ""));
                t1.setTextColor(Color.WHITE);
                t1.setTextSize(19);
                TextView t2 = new TextView(MainActivity.this);
                StringBuilder sb = new StringBuilder();
                sb.append(d.online ? "🟢 En ligne" : "⚪ Hors ligne");
                sb.append("  ·  ").append(d.ip);
                if (!d.version.isEmpty()) sb.append("  ·  v").append(d.version);
                if (!d.mac.isEmpty()) sb.append("  ·  Réveil réseau dispo");
                t2.setText(sb.toString());
                t2.setTextColor(Color.parseColor("#9FB3C8"));
                t2.setTextSize(13);
                texts.addView(t1);
                texts.addView(t2);
                row.addView(texts, new LinearLayout.LayoutParams(
                        0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));

                Button wake = new Button(MainActivity.this);
                wake.setText("Allumer");
                wake.setFocusable(false);
                wake.setEnabled(!d.online);
                wake.setOnClickListener(v -> wakeDevice(d));
                row.addView(wake);
                return row;
            }
        };
        list.setAdapter(adapter);
        list.setOnItemClickListener((parent, view, position, id) -> {
            Device d = devices.get(position);
            prefs().edit().putString("last_ip", d.ip).putString("last_name", d.name).apply();
            if (d.online) {
                openDevice(d);
            } else {
                new AlertDialog.Builder(this)
                        .setTitle(d.name + " est hors ligne")
                        .setMessage("Le serveur WiFiMouse ne répond pas. Tu peux tenter "
                                + "de réveiller le PC (Wake-on-LAN) ou ouvrir quand même.")
                        .setPositiveButton("Allumer", (dlg, w) -> wakeDevice(d))
                        .setNeutralButton("Ouvrir quand même", (dlg, w) -> openDevice(d))
                        .setNegativeButton("Annuler", null)
                        .show();
            }
        });
        list.setOnItemLongClickListener((parent, view, position, id) -> {
            Device d = devices.get(position);
            new AlertDialog.Builder(this)
                    .setTitle("Oublier " + d.name + " ?")
                    .setMessage("L'appareil sera retiré de la liste (adresse MAC incluse).")
                    .setPositiveButton("Oublier", (dlg, w) -> {
                        devices.remove(d);
                        saveKnownDevices();
                        adapter.notifyDataSetChanged();
                    })
                    .setNegativeButton("Annuler", null)
                    .show();
            return true;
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

        Button update = new Button(this);
        update.setText("Mettre à jour l'appli (v" + currentVersion() + ")");
        update.setOnClickListener(v -> checkAppUpdate(true));
        root.addView(update);

        setContentView(root);
        loadKnownDevices();
        adapter.notifyDataSetChanged();
        discover();
        checkAppUpdate(false);
    }

    // ---------------- Mise à jour de l'appli (sans Obtainium) ----------------

    private String currentVersion() {
        try {
            return getPackageManager().getPackageInfo(getPackageName(), 0).versionName;
        } catch (Exception e) {
            return "0";
        }
    }

    private static int compareVersions(String a, String b) {
        String[] pa = a.replaceAll("[^0-9.]", "").split("\\.");
        String[] pb = b.replaceAll("[^0-9.]", "").split("\\.");
        for (int i = 0; i < Math.max(pa.length, pb.length); i++) {
            int va = i < pa.length && !pa[i].isEmpty() ? Integer.parseInt(pa[i]) : 0;
            int vb = i < pb.length && !pb[i].isEmpty() ? Integer.parseInt(pb[i]) : 0;
            if (va != vb) return Integer.compare(va, vb);
        }
        return 0;
    }

    private void checkAppUpdate(boolean manual) {
        // Sans l'API GitHub, limitée à 60 requêtes/heure/IP sans compte :
        // la page /releases/latest redirige vers /releases/tag/vX.Y.Z, et
        // l'APK de la release a un nom prévisible.
        new Thread(() -> {
            try {
                HttpURLConnection conn = (HttpURLConnection) new URL(
                        "https://github.com/dartist-fr/WifiMouse/releases/latest")
                        .openConnection();
                conn.setConnectTimeout(8000);
                conn.setReadTimeout(8000);
                conn.setInstanceFollowRedirects(false);
                conn.setRequestProperty("User-Agent", "WiFiMouse-Android");
                conn.getResponseCode();
                String location = conn.getHeaderField("Location");
                conn.disconnect();
                String version = "";
                if (location != null) {
                    java.util.regex.Matcher m = java.util.regex.Pattern
                            .compile("/releases/tag/v([0-9]+(?:\\.[0-9]+)*)$")
                            .matcher(location);
                    if (m.find()) version = m.group(1);
                }
                final String latest = version;
                final String url = latest.isEmpty() ? ""
                        : "https://github.com/dartist-fr/WifiMouse/releases/download/v"
                                + latest + "/WiFiMouse-v" + latest + ".apk";
                runOnUiThread(() -> {
                    if (!latest.isEmpty()
                            && compareVersions(latest, currentVersion()) > 0) {
                        new AlertDialog.Builder(this)
                                .setTitle("Mise à jour disponible")
                                .setMessage("WiFiMouse v" + latest + " est disponible "
                                        + "(version actuelle : v" + currentVersion() + ").")
                                .setPositiveButton("Installer", (dlg, w) -> downloadAndInstall(url))
                                .setNegativeButton("Plus tard", null)
                                .show();
                    } else if (manual) {
                        Toast.makeText(this, "L'appli est à jour (v" + currentVersion() + ")",
                                Toast.LENGTH_LONG).show();
                    }
                });
            } catch (Exception e) {
                if (manual) {
                    runOnUiThread(() -> Toast.makeText(this,
                            "Impossible de vérifier la mise à jour : " + e.getMessage(),
                            Toast.LENGTH_LONG).show());
                }
            }
        }).start();
    }

    private void downloadAndInstall(String apkUrl) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O
                && !getPackageManager().canRequestPackageInstalls()) {
            new AlertDialog.Builder(this)
                    .setTitle("Autorisation nécessaire")
                    .setMessage("Android demande d'autoriser WiFiMouse à installer "
                            + "des applications. Active l'autorisation, puis réessaie.")
                    .setPositiveButton("Ouvrir les réglages", (dlg, w) -> startActivity(
                            new Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                                    Uri.parse("package:" + getPackageName()))))
                    .setNegativeButton("Annuler", null)
                    .show();
            return;
        }
        Toast.makeText(this, "Téléchargement de la mise à jour…", Toast.LENGTH_LONG).show();
        new Thread(() -> {
            try {
                HttpURLConnection conn = (HttpURLConnection) new URL(apkUrl).openConnection();
                conn.setConnectTimeout(15000);
                conn.setReadTimeout(30000);
                conn.setInstanceFollowRedirects(true);
                long size = conn.getContentLengthLong();
                PackageInstaller installer = getPackageManager().getPackageInstaller();
                PackageInstaller.SessionParams params = new PackageInstaller.SessionParams(
                        PackageInstaller.SessionParams.MODE_FULL_INSTALL);
                params.setAppPackageName(getPackageName());
                int sessionId = installer.createSession(params);
                try (PackageInstaller.Session session = installer.openSession(sessionId)) {
                    // Le flux d'écriture doit être fermé avant commit(),
                    // sinon Android refuse : « Files still open ».
                    try (InputStream in = conn.getInputStream();
                         OutputStream out = session.openWrite("update.apk", 0, size)) {
                        byte[] buffer = new byte[65536];
                        int read;
                        while ((read = in.read(buffer)) > 0) out.write(buffer, 0, read);
                        session.fsync(out);
                    }
                    Intent intent = new Intent(this, MainActivity.class)
                            .setAction("fr.dartist.wifimouse.INSTALL_RESULT");
                    PendingIntent pending = PendingIntent.getActivity(this, sessionId, intent,
                            PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_MUTABLE);
                    session.commit(pending.getIntentSender());
                }
            } catch (Exception e) {
                runOnUiThread(() -> Toast.makeText(this,
                        "Échec de la mise à jour : " + e.getMessage(), Toast.LENGTH_LONG).show());
            }
        }).start();
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        if (intent != null && "fr.dartist.wifimouse.INSTALL_RESULT".equals(intent.getAction())) {
            int statusCode = intent.getIntExtra(PackageInstaller.EXTRA_STATUS, -1);
            if (statusCode == PackageInstaller.STATUS_PENDING_USER_ACTION) {
                Intent confirm = intent.getParcelableExtra(Intent.EXTRA_INTENT);
                if (confirm != null) startActivity(confirm);
            } else if (statusCode == PackageInstaller.STATUS_SUCCESS) {
                Toast.makeText(this, "Mise à jour installée", Toast.LENGTH_LONG).show();
            } else if (statusCode != -1) {
                String message = intent.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE);
                Toast.makeText(this, "Installation refusée"
                        + (message != null ? " : " + message : ""), Toast.LENGTH_LONG).show();
            }
        }
    }

    private void discover() {
        final int generation = ++scanGeneration;
        for (Device d : devices) d.online = false;
        if (adapter != null) adapter.notifyDataSetChanged();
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
                    byte[] buf = new byte[2048];
                    while (System.currentTimeMillis() < deadline) {
                        try {
                            DatagramPacket packet = new DatagramPacket(buf, buf.length);
                            socket.receive(packet);
                            JSONObject json = new JSONObject(new String(packet.getData(), 0,
                                    packet.getLength(), StandardCharsets.UTF_8));
                            if ("WiFiMouse".equals(json.optString("app"))) {
                                String ip = packet.getAddress().getHostAddress();
                                Device d = new Device(json.optString("name", "PC"), ip, true);
                                d.mac = json.optString("mac", "");
                                d.version = json.optString("version", "");
                                found.put(ip, d);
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
            // essayer directement les adresses en mémoire.
            if (found.isEmpty()) {
                for (Device known : loadKnownDevicesCopy()) {
                    Device d = probe(known.ip);
                    if (d != null) { d.online = true; found.put(d.ip, d); }
                }
            }
            publish(found, generation, true);
        }).start();
    }

    private void publish(Map<String, Device> found, int generation, boolean finished) {
        runOnUiThread(() -> {
            if (generation != scanGeneration || inWebView) return;
            boolean anyOnline = false;
            for (Device f : found.values()) {
                anyOnline = true;
                Device existing = null;
                for (Device d : devices) {
                    if ((!f.mac.isEmpty() && f.mac.equalsIgnoreCase(d.mac))
                            || d.name.equals(f.name) || d.ip.equals(f.ip)) { existing = d; break; }
                }
                if (existing != null) {
                    existing.name = f.name;
                    existing.ip = f.ip;
                    existing.online = true;
                    if (!f.mac.isEmpty()) existing.mac = f.mac;
                    if (!f.version.isEmpty()) existing.version = f.version;
                } else {
                    devices.add(f);
                }
            }
            saveKnownDevices();
            adapter.notifyDataSetChanged();
            if (!finished) {
                status.setText("Appareil trouvé, recherche en cours…");
                // Connexion immédiate si c'est le dernier PC utilisé, sans
                // attendre la fin des 3 s de recherche.
                maybeAutoConnect(true);
                return;
            }
            if (anyOnline) {
                status.setText("Touche un appareil pour le contrôler. Appui long : oublier.");
                maybeAutoConnect(false);
            } else if (!devices.isEmpty()) {
                status.setText("Aucun PC en ligne. « Allumer » tente un réveil réseau "
                        + "(Wake-on-LAN) si le PC le permet.");
            } else {
                status.setText("Aucun PC trouvé. Vérifie que le serveur WiFiMouse tourne "
                        + "sur le PC et que le téléphone est sur le même WiFi, puis Rechercher.");
            }
        });
    }

    private void maybeAutoConnect(boolean early) {
        if (suppressAutoConnect || inWebView) return;
        if (!prefs().getBoolean("auto_connect", true)) return;
        List<Device> online = new ArrayList<>();
        for (Device d : devices) if (d.online) online.add(d);
        if (online.isEmpty()) return;
        String last = prefs().getString("last_ip", "");
        Device target = null;
        for (Device d : online) if (d.ip.equals(last)) target = d;
        if (target == null && !early && online.size() == 1) target = online.get(0);
        if (target != null) {
            status.setText("Connexion automatique à " + target.name + "…");
            final Device chosen = target;
            status.postDelayed(() -> {
                if (!inWebView) openDevice(chosen);
            }, 150);
        }
    }

    // ---------------- Wake-on-LAN ----------------

    static byte[] parseMac(String mac) {
        if (mac == null) return null;
        String clean = mac.trim().replace("-", ":");
        String[] parts = clean.split(":");
        if (parts.length != 6) return null;
        byte[] out = new byte[6];
        try {
            for (int i = 0; i < 6; i++) {
                if (parts[i].length() != 2) return null;
                out[i] = (byte) Integer.parseInt(parts[i], 16);
            }
        } catch (NumberFormatException e) {
            return null;
        }
        return out;
    }

    static byte[] magicPacket(byte[] mac) {
        byte[] packet = new byte[102];
        for (int i = 0; i < 6; i++) packet[i] = (byte) 0xFF;
        for (int i = 0; i < 16; i++) System.arraycopy(mac, 0, packet, 6 + i * 6, 6);
        return packet;
    }

    private void wakeDevice(Device device) {
        if (parseMac(device.mac) == null) {
            askWolSettings(device);
            return;
        }
        Toast.makeText(this, "Réveil de " + device.name + "…", Toast.LENGTH_SHORT).show();
        new Thread(() -> {
            byte[] packet = magicPacket(parseMac(device.mac));
            List<String> targets = new ArrayList<>();
            targets.add("255.255.255.255");
            String subnet = subnetBroadcast(device.ip);
            if (subnet != null && !targets.contains(subnet)) targets.add(subnet);
            if (!device.broadcast.isEmpty() && !targets.contains(device.broadcast)) {
                targets.add(device.broadcast);
            }
            try (DatagramSocket socket = new DatagramSocket()) {
                socket.setBroadcast(true);
                for (int attempt = 0; attempt < 3; attempt++) {
                    for (String target : targets) {
                        try {
                            socket.send(new DatagramPacket(packet, packet.length,
                                    InetAddress.getByName(target), device.wolPort));
                        } catch (Exception ignored) { }
                    }
                    Thread.sleep(300);
                }
            } catch (Exception ignored) { }
            // Sondage : ouvrir automatiquement dès que le serveur répond.
            long deadline = System.currentTimeMillis() + 30000;
            while (System.currentTimeMillis() < deadline) {
                Device probed = probe(device.ip);
                if (probed != null) {
                    runOnUiThread(() -> {
                        device.online = true;
                        if (!probed.mac.isEmpty()) device.mac = probed.mac;
                        device.version = probed.version;
                        saveKnownDevices();
                        if (adapter != null) adapter.notifyDataSetChanged();
                        Toast.makeText(this, device.name + " est réveillé",
                                Toast.LENGTH_SHORT).show();
                        if (!inWebView) openDevice(device);
                    });
                    return;
                }
                try { Thread.sleep(3000); } catch (InterruptedException e) { return; }
            }
            runOnUiThread(() -> Toast.makeText(this,
                    "Pas de réponse de " + device.name + ". Vérifie le Wake-on-LAN "
                            + "(BIOS, carte réseau, démarrage rapide Windows).",
                    Toast.LENGTH_LONG).show());
        }).start();
    }

    private String subnetBroadcast(String ip) {
        if (!isValidIpv4(ip)) return null;
        int dot = ip.lastIndexOf('.');
        return ip.substring(0, dot + 1) + "255";
    }

    private void askWolSettings(Device device) {
        LinearLayout form = new LinearLayout(this);
        form.setOrientation(LinearLayout.VERTICAL);
        int pad = dp(16);
        form.setPadding(pad, pad, pad, 0);
        EditText macInput = new EditText(this);
        macInput.setHint("Adresse MAC (ex. AA:BB:CC:DD:EE:FF)");
        macInput.setText(device.mac);
        EditText broadcastInput = new EditText(this);
        broadcastInput.setHint("Diffusion (optionnel, ex. 192.168.1.255)");
        broadcastInput.setText(device.broadcast);
        EditText portInput = new EditText(this);
        portInput.setHint("Port (9 par défaut)");
        portInput.setInputType(InputType.TYPE_CLASS_NUMBER);
        portInput.setText(String.valueOf(device.wolPort));
        form.addView(macInput);
        form.addView(broadcastInput);
        form.addView(portInput);
        new AlertDialog.Builder(this)
                .setTitle("Réveil réseau de " + device.name)
                .setMessage("L'adresse MAC est normalement apprise automatiquement "
                        + "quand le PC est en ligne. Saisis-la ici si besoin "
                        + "(visible dans les réglages réseau de Windows).")
                .setView(form)
                .setPositiveButton("Allumer", (dlg, w) -> {
                    String mac = macInput.getText().toString().trim();
                    if (parseMac(mac) == null) {
                        Toast.makeText(this, "Adresse MAC invalide", Toast.LENGTH_SHORT).show();
                        return;
                    }
                    device.mac = mac.toUpperCase();
                    device.broadcast = broadcastInput.getText().toString().trim();
                    try {
                        int port = Integer.parseInt(portInput.getText().toString().trim());
                        if (port > 0 && port < 65536) device.wolPort = port;
                    } catch (NumberFormatException ignored) { }
                    saveKnownDevices();
                    wakeDevice(device);
                })
                .setNegativeButton("Annuler", null)
                .show();
    }

    // ---------------- Appareils gardés en mémoire ----------------

    private List<Device> loadKnownDevicesCopy() {
        List<Device> known = new ArrayList<>();
        try {
            JSONArray arr = new JSONArray(prefs().getString("known_devices", "[]"));
            for (int i = 0; i < arr.length(); i++) {
                JSONObject o = arr.getJSONObject(i);
                Device d = new Device(o.optString("name", "PC"), o.optString("ip", ""));
                d.mac = o.optString("mac", "");
                d.version = o.optString("version", "");
                d.broadcast = o.optString("broadcast", "");
                d.wolPort = o.optInt("wol_port", 9);
                if (!d.ip.isEmpty()) known.add(d);
            }
        } catch (Exception ignored) { }
        if (known.isEmpty()) {
            String last = prefs().getString("last_ip", "");
            if (!last.isEmpty()) {
                known.add(new Device(prefs().getString("last_name", "PC"), last));
            }
        }
        return known;
    }

    private void loadKnownDevices() {
        devices.clear();
        devices.addAll(loadKnownDevicesCopy());
    }

    private void saveKnownDevices() {
        try {
            JSONArray arr = new JSONArray();
            for (Device d : devices) {
                if (d.ip == null || d.ip.isEmpty()) continue;
                JSONObject o = new JSONObject();
                o.put("name", d.name);
                o.put("ip", d.ip);
                o.put("mac", d.mac);
                o.put("version", d.version);
                o.put("broadcast", d.broadcast);
                o.put("wol_port", d.wolPort);
                arr.put(o);
            }
            prefs().edit().putString("known_devices", arr.toString()).apply();
        } catch (Exception ignored) { }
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
                    Device d = new Device(json.optString("name", "PC"), ip);
                    d.mac = json.optString("mac", "");
                    d.version = json.optString("version", "");
                    return d;
                }
            }
        } catch (Exception ignored) { }
        return null;
    }

    static boolean isValidIpv4(String ip) {
        if (ip == null) return false;
        String[] parts = ip.trim().split("\\.");
        if (parts.length != 4) return false;
        try {
            for (String part : parts) {
                if (part.isEmpty() || part.length() > 3) return false;
                int value = Integer.parseInt(part);
                if (value < 0 || value > 255) return false;
            }
        } catch (NumberFormatException e) {
            return false;
        }
        return true;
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
                    if (!isValidIpv4(ip)) {
                        Toast.makeText(this, "Adresse IP invalide (format 192.168.1.25)",
                                Toast.LENGTH_SHORT).show();
                        return;
                    }
                    prefs().edit().putString("last_ip", ip).apply();
                    Device manual = new Device("PC", ip, true);
                    boolean known = false;
                    for (Device d : devices) if (d.ip.equals(ip)) { known = true; break; }
                    if (!known) devices.add(manual);
                    saveKnownDevices();
                    openDevice(manual);
                })
                .setNegativeButton("Annuler", null)
                .show();
    }

    // ---------------- Pont JavaScript (dictée) ----------------

    public class NativeBridge {
        /** Appelé uniquement sur appui explicite dans l'interface web. */
        @JavascriptInterface
        public void startDictation(String lang) {
            runOnUiThread(() -> launchDictation(lang));
        }

        /** Plein écran bureau à distance : barres système masquées,
         *  paysage verrouillé ; restaure tout à la sortie. */
        @JavascriptInterface
        public void setImmersive(boolean on) {
            runOnUiThread(() -> applyImmersive(on));
        }
    }

    private void applyImmersive(boolean on) {
        immersive = on;
        setRequestedOrientation(on
                ? ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE
                : ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED);
        View decor = getWindow().getDecorView();
        if (Build.VERSION.SDK_INT >= 30) {
            WindowInsetsController controller = decor.getWindowInsetsController();
            if (controller == null) return;
            if (on) {
                controller.setSystemBarsBehavior(
                        WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE);
                controller.hide(WindowInsets.Type.systemBars());
            } else {
                controller.show(WindowInsets.Type.systemBars());
            }
        } else if (on) {
            decor.setSystemUiVisibility(View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
                    | View.SYSTEM_UI_FLAG_FULLSCREEN
                    | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                    | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN
                    | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION
                    | View.SYSTEM_UI_FLAG_LAYOUT_STABLE);
        } else {
            decor.setSystemUiVisibility(View.SYSTEM_UI_FLAG_VISIBLE);
        }
    }

    private void launchDictation(String lang) {
        Intent intent = new Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH);
        intent.putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL,
                RecognizerIntent.LANGUAGE_MODEL_FREE_FORM);
        intent.putExtra(RecognizerIntent.EXTRA_LANGUAGE,
                "en-US".equals(lang) ? "en-US" : "fr-FR");
        intent.putExtra(RecognizerIntent.EXTRA_PROMPT, "Parle, le texte ira sur le PC");
        if (intent.resolveActivity(getPackageManager()) == null) {
            jsCallback("onDictationError",
                    "aucun service de reconnaissance vocale sur ce téléphone");
            return;
        }
        try {
            startActivityForResult(intent, REQ_DICTATION);
        } catch (Exception e) {
            jsCallback("onDictationError", "dictée impossible : " + e.getMessage());
        }
    }

    private void jsCallback(String function, String argument) {
        if (webView == null) return;
        String script = "window." + function + " && window." + function
                + "(" + JSONObject.quote(argument) + ")";
        webView.evaluateJavascript(script, null);
    }

    // ---------------- Contrôle du PC choisi ----------------

    private void openDevice(Device device) {
        inWebView = true;
        scanGeneration++;
        prefs().edit().putString("last_ip", device.ip)
                .putString("last_name", device.name).apply();
        webView = new WebView(this);
        WebSettings settings = webView.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setMediaPlaybackRequiresUserGesture(false);
        settings.setAllowFileAccess(false);
        settings.setAllowContentAccess(false);
        settings.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        CookieManager.getInstance().setAcceptCookie(true);
        webView.addJavascriptInterface(new NativeBridge(), "WiFiMouseNative");

        webView.setWebViewClient(new WebViewClient() {
            @Override
            public void onReceivedError(WebView view, WebResourceRequest request,
                                        WebResourceError error) {
                if (request.isForMainFrame()) {
                    Toast.makeText(MainActivity.this,
                            "PC injoignable, retour à la liste des appareils",
                            Toast.LENGTH_LONG).show();
                    suppressAutoConnect = true;
                    showDevices();
                }
            }
        });
        webView.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onJsConfirm(WebView view, String url, String message,
                                       final JsResult result) {
                new AlertDialog.Builder(MainActivity.this)
                        .setMessage(message)
                        .setPositiveButton("Oui", (dlg, which) -> result.confirm())
                        .setNegativeButton("Non", (dlg, which) -> result.cancel())
                        .setOnCancelListener(dlg -> result.cancel())
                        .show();
                return true;
            }

            @Override
            public boolean onJsAlert(WebView view, String url, String message,
                                     final JsResult result) {
                new AlertDialog.Builder(MainActivity.this)
                        .setMessage(message)
                        .setPositiveButton("OK", (dlg, which) -> result.confirm())
                        .setOnCancelListener(dlg -> result.confirm())
                        .show();
                return true;
            }

            @Override
            public boolean onShowFileChooser(WebView view, ValueCallback<Uri[]> callback,
                                             FileChooserParams params) {
                fileCallback = callback;
                Intent intent = params.createIntent();
                try {
                    startActivityForResult(intent, REQ_FILE);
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
        if (requestCode == REQ_FILE && fileCallback != null) {
            fileCallback.onReceiveValue(
                    WebChromeClient.FileChooserParams.parseResult(resultCode, data));
            fileCallback = null;
        } else if (requestCode == REQ_DICTATION) {
            if (resultCode == RESULT_OK && data != null) {
                ArrayList<String> results =
                        data.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS);
                if (results != null && !results.isEmpty()) {
                    jsCallback("onDictationResult", results.get(0));
                } else {
                    jsCallback("onDictationError", "rien n'a été reconnu");
                }
            } else {
                jsCallback("onDictationError", "dictée annulée");
            }
        }
    }

    @Override
    public void onBackPressed() {
        if (immersive && webView != null) {
            // Premier retour : sortir du plein écran, rester sur le bureau.
            webView.evaluateJavascript(
                    "window.exitScrFullscreen && window.exitScrFullscreen()", null);
            applyImmersive(false);
        } else if (inWebView) {
            suppressAutoConnect = true; // retour volontaire : ne pas reconnecter tout seul
            showDevices();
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
