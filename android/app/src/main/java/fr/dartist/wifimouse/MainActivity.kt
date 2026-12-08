package fr.dartist.wifimouse

import android.annotation.SuppressLint
import android.app.Activity
import android.app.AlertDialog
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.webkit.CookieManager
import android.webkit.DownloadListener
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.Toast
import androidx.activity.ComponentActivity

class MainActivity : ComponentActivity() {
    private lateinit var webView: WebView
    private val prefs by lazy { getSharedPreferences("wifimouse_settings", MODE_PRIVATE) }
    private var fileCallback: ValueCallback<Array<Uri>>? = null
    private val filePickerRequest = 4102

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        webView = WebView(this).apply {
            settings.javaScriptEnabled = true
            settings.domStorageEnabled = true
            settings.databaseEnabled = true
            settings.allowFileAccess = true
            settings.allowContentAccess = true
            settings.loadsImagesAutomatically = true
            settings.useWideViewPort = true
            settings.loadWithOverviewMode = true
            settings.builtInZoomControls = false
            settings.displayZoomControls = false
            settings.mediaPlaybackRequiresUserGesture = false
            CookieManager.getInstance().setAcceptCookie(true)
            CookieManager.getInstance().setAcceptThirdPartyCookies(this, true)

            webViewClient = object : WebViewClient() {
                override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
                    val url = request.url
                    return url.scheme != "http" && url.scheme != "https"
                }
            }

            webChromeClient = object : WebChromeClient() {
                override fun onShowFileChooser(
                    view: WebView,
                    callback: ValueCallback<Array<Uri>>,
                    params: FileChooserParams
                ): Boolean {
                    fileCallback?.onReceiveValue(null)
                    fileCallback = callback
                    val intent = params.createIntent().apply {
                        addCategory(Intent.CATEGORY_OPENABLE)
                    }
                    return try {
                        startActivityForResult(intent, filePickerRequest)
                        true
                    } catch (_: Exception) {
                        fileCallback = null
                        Toast.makeText(this@MainActivity, "Impossible d'ouvrir les fichiers", Toast.LENGTH_SHORT).show()
                        false
                    }
                }
            }

            setDownloadListener(DownloadListener { url, _, contentDisposition, mimeType, _ ->
                if (url.startsWith("blob:")) {
                    Toast.makeText(this@MainActivity, "Ce téléchargement n'est pas pris en charge par Android WebView.", Toast.LENGTH_LONG).show()
                } else {
                    val request = android.app.DownloadManager.Request(Uri.parse(url))
                        .setMimeType(mimeType)
                        .setTitle(android.webkit.URLUtil.guessFileName(url, contentDisposition, mimeType))
                        .setDescription("Téléchargement WiFiMouse")
                        .setNotificationVisibility(android.app.DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED)
                        .setDestinationInExternalPublicDir(android.os.Environment.DIRECTORY_DOWNLOADS,
                            android.webkit.URLUtil.guessFileName(url, contentDisposition, mimeType))
                    val manager = this@MainActivity.getSystemService(DOWNLOAD_SERVICE) as android.app.DownloadManager
                    manager.enqueue(request)
                    Toast.makeText(this@MainActivity, "Téléchargement lancé", Toast.LENGTH_SHORT).show()
                }
            })
        }

        setContentView(webView)
        val savedHost = prefs.getString("host", "").orEmpty()
        if (savedHost.isBlank()) askForHost() else loadServer(savedHost)
    }

    private fun askForHost() {
        val input = EditText(this).apply {
            hint = "Ex. 192.168.1.25"
            setSingleLine(true)
            setText(prefs.getString("host", ""))
        }
        val wrap = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            val pad = (22 * resources.displayMetrics.density).toInt()
            setPadding(pad, pad / 2, pad, 0)
            addView(input)
        }
        AlertDialog.Builder(this)
            .setTitle("Connexion à ton PC")
            .setMessage("Saisis l'adresse IPv4 du PC sur lequel WiFiMouse est lancé.")
            .setView(wrap)
            .setCancelable(false)
            .setPositiveButton("Continuer") { _, _ ->
                val host = input.text.toString().trim()
                    .removePrefix("http://").removePrefix("https://").trimEnd('/')
                if (host.isBlank() || host.contains("/") || host.contains(" ")) {
                    Toast.makeText(this, "Adresse IP invalide", Toast.LENGTH_SHORT).show()
                    askForHost()
                } else {
                    prefs.edit().putString("host", host).apply()
                    loadServer(host)
                }
            }
            .setNegativeButton("Quitter") { _, _ -> finish() }
            .show()
    }

    private fun loadServer(host: String) {
        webView.loadUrl("http://$host:8765/")
    }

    @Deprecated("Deprecated in Android API; retained for WebView file chooser compatibility")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode == filePickerRequest) {
            val result = if (resultCode == Activity.RESULT_OK && data != null) {
                WebChromeClient.FileChooserParams.parseResult(resultCode, data)
            } else null
            fileCallback?.onReceiveValue(result)
            fileCallback = null
        }
    }

    @Deprecated("Deprecated in Android API")
    override fun onBackPressed() {
        AlertDialog.Builder(this)
            .setTitle("WiFiMouse")
            .setItems(arrayOf("Changer l'adresse du PC", "Quitter l'application")) { _, which ->
                if (which == 0) askForHost() else finish()
            }
            .setNegativeButton("Annuler", null)
            .show()
    }

    override fun onDestroy() {
        fileCallback?.onReceiveValue(null)
        webView.stopLoading()
        webView.destroy()
        super.onDestroy()
    }
}
