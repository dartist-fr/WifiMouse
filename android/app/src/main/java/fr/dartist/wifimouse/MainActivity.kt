package fr.dartist.wifimouse

import android.os.Bundle
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.background
import androidx.compose.foundation.gestures.detectDragGestures
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import okhttp3.*
import org.json.JSONArray
import org.json.JSONObject
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec
import java.util.concurrent.TimeUnit

private object TokenVault {
    private const val alias = "wifimouse_token_key"
    private const val prefsName = "wifimouse_secure"
    private const val tokenKey = "encrypted_token"

    private fun key(): SecretKey {
        val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (store.getKey(alias, null) as? SecretKey)?.let { return it }
        val generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore")
        generator.init(KeyGenParameterSpec.Builder(alias,
            KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
            .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
            .setRandomizedEncryptionRequired(true).build())
        return generator.generateKey()
    }

    fun read(activity: ComponentActivity): String {
        val stored = activity.getSharedPreferences(prefsName, 0).getString(tokenKey, null) ?: return ""
        return runCatching {
            val raw = Base64.decode(stored, Base64.NO_WRAP)
            val iv = raw.copyOfRange(0, 12)
            val encrypted = raw.copyOfRange(12, raw.size)
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, iv))
            String(cipher.doFinal(encrypted), Charsets.UTF_8)
        }.getOrDefault("")
    }

    fun write(activity: ComponentActivity, token: String) {
        runCatching {
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(Cipher.ENCRYPT_MODE, key())
            val packed = cipher.iv + cipher.doFinal(token.toByteArray(Charsets.UTF_8))
            val encoded = Base64.encodeToString(packed, Base64.NO_WRAP)
            activity.getSharedPreferences(prefsName, 0).edit().putString(tokenKey, encoded).apply()
        }
    }
}

private data class RemoteApp(val name: String, val icon: String)

class MainActivity : ComponentActivity() {
    private val http = OkHttpClient.Builder().pingInterval(20, TimeUnit.SECONDS).build()
    private var socket: WebSocket? = null
    private var connected by mutableStateOf(false)
    private var status by mutableStateOf("En attente de connexion")
    private var remoteApps by mutableStateOf(listOf<RemoteApp>())
    private var brightness by mutableStateOf<Float?>(null)
    private val prefs by lazy { getSharedPreferences("wifimouse_settings", MODE_PRIVATE) }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent { Screen() }
    }

    private fun connect(address: String, pin: String) {
        val host = address.trim().removePrefix("http://").removePrefix("https://").trimEnd('/')
        if (host.isBlank()) { status = "Saisis l'adresse IP du PC"; return }
        if (pin.isNotEmpty() && pin.length != 4) { status = "Le PIN doit contenir 4 chiffres"; return }
        prefs.edit().putString("host", host).apply()
        status = "Connexion à $host…"
        connected = false
        remoteApps = emptyList()
        socket?.close(1000, "Nouvelle connexion")
        val request = Request.Builder().url("ws://$host:8765/ws").build()
        socket = http.newWebSocket(request, object : WebSocketListener() {
            override fun onOpen(webSocket: WebSocket, response: Response) {
                val token = TokenVault.read(this@MainActivity)
                webSocket.send(JSONObject().put("t", "auth").put("token", token).put("pin", pin).toString())
            }

            override fun onMessage(webSocket: WebSocket, text: String) {
                val msg = runCatching { JSONObject(text) }.getOrNull() ?: return
                when (msg.optString("t")) {
                    "ok" -> {
                        msg.optString("token").takeIf { it.isNotBlank() }?.let { TokenVault.write(this@MainActivity, it) }
                        val list = mutableListOf<RemoteApp>()
                        val array = msg.optJSONArray("apps") ?: JSONArray()
                        for (i in 0 until array.length()) {
                            val item = array.optJSONObject(i) ?: continue
                            list.add(RemoteApp(item.optString("name"), item.optString("icon")))
                        }
                        remoteApps = list
                        brightness = if (msg.isNull("brightness")) null else msg.optDouble("brightness").toFloat()
                        connected = true
                        status = "Connecté à " + msg.optString("host", host)
                    }
                    "bad" -> {
                        connected = false
                        status = if (msg.optBoolean("locked")) "Trop de tentatives : réessaie dans une minute" else "PIN incorrect ou appareil non reconnu"
                    }
                }
            }

            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                connected = false
                status = "Connexion impossible : ${t.message ?: "serveur inaccessible"}"
            }

            override fun onClosed(webSocket: WebSocket, code: Int, reason: String) {
                connected = false
                status = "Déconnecté"
            }
        })
    }

    private fun send(type: String, data: JSONObject = JSONObject()) {
        if (connected) { data.put("t", type); socket?.send(data.toString()) }
    }

    private fun key(vararg keys: String) {
        send("hotkey", JSONObject().put("keys", JSONArray(keys)))
    }

    @Composable
    private fun Section(title: String, content: @Composable ColumnScope.() -> Unit) {
        Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Text(title.uppercase(), color = Color(0xFF80CBC4), fontSize = 12.sp, fontWeight = FontWeight.Bold, letterSpacing = 1.2.sp)
            content()
        }
    }

    @Composable
    private fun Screen() {
        var address by remember { mutableStateOf(prefs.getString("host", "") ?: "") }
        var pin by remember { mutableStateOf("") }
        var typedText by remember { mutableStateOf("") }
        var scrollMode by remember { mutableStateOf(false) }
        val bg = Color(0xFF101719)
        val panel = Color(0xFF1C282B)
        MaterialTheme(colorScheme = darkColorScheme(primary = Color(0xFF80CBC4), background = bg, surface = panel)) {
            Surface(Modifier.fillMaxSize(), color = bg) {
                LazyColumn(
                    Modifier.fillMaxSize().padding(horizontal = 18.dp),
                    contentPadding = PaddingValues(top = 22.dp, bottom = 28.dp),
                    verticalArrangement = Arrangement.spacedBy(18.dp)
                ) {
                    item {
                        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.SpaceBetween, modifier = Modifier.fillMaxWidth()) {
                            Column {
                                Text("WiFiMouse", fontSize = 30.sp, fontWeight = FontWeight.Bold, color = Color.White)
                                Text("Télécommande de ton ordinateur", color = Color.LightGray, fontSize = 13.sp)
                            }
                            Surface(color = if (connected) Color(0xFF174B43) else Color(0xFF3B3030), shape = RoundedCornerShape(50)) {
                                Text(if (connected) "EN LIGNE" else "HORS LIGNE", modifier = Modifier.padding(horizontal = 12.dp, vertical = 7.dp), color = if (connected) Color(0xFF9BE7D9) else Color(0xFFFFB4AB), fontSize = 10.sp, fontWeight = FontWeight.Bold)
                            }
                        }
                    }
                    item {
                        Card(colors = CardDefaults.cardColors(containerColor = panel)) {
                            Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                                Text(status, color = if (connected) Color(0xFF9BE7D9) else Color.LightGray, fontSize = 13.sp)
                                OutlinedTextField(address, { address = it }, modifier = Modifier.fillMaxWidth(), label = { Text("Adresse IP du PC") }, placeholder = { Text("192.168.1.20") }, singleLine = true)
                                OutlinedTextField(pin, { pin = it.filter(Char::isDigit).take(4) }, modifier = Modifier.fillMaxWidth(), label = { Text("PIN (premier appairage)") }, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.NumberPassword), singleLine = true)
                                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                    Button(onClick = { connect(address, pin); pin = "" }, modifier = Modifier.weight(1f)) { Text("Connecter") }
                                    OutlinedButton(onClick = { socket?.close(1000, "Déconnexion"); connected = false; status = "Déconnecté" }) { Text("Arrêter") }
                                }
                                Text("Le téléphone et le PC doivent être sur le même réseau Wi-Fi.", color = Color.Gray, fontSize = 11.sp)
                            }
                        }
                    }
                    item {
                        Section("Pavé tactile") {
                            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.SpaceBetween, modifier = Modifier.fillMaxWidth()) {
                                Text(if (scrollMode) "Mode défilement" else "Mode souris", color = Color.White, fontSize = 13.sp)
                                Switch(checked = scrollMode, onCheckedChange = { scrollMode = it }, enabled = connected)
                            }
                            Box(
                                Modifier.fillMaxWidth().height(230.dp).background(panel, RoundedCornerShape(24.dp))
                                    .pointerInput(connected) {
                                        detectTapGestures(onTap = { send("click", JSONObject().put("b", "left")) },
                                            onLongPress = { send("click", JSONObject().put("b", "right")) })
                                    }
                                    .pointerInput(connected, scrollMode) {
                                        detectDragGestures { change, drag ->
                                            change.consume()
                                            if (scrollMode) send("scroll", JSONObject().put("dy", (-drag.y / 12f).toInt().coerceIn(-12, 12)))
                                            else send("move", JSONObject().put("dx", (drag.x * 0.75f).toInt()).put("dy", (drag.y * 0.75f).toInt()))
                                        }
                                    },
                                contentAlignment = Alignment.Center
                            ) {
                                Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(6.dp)) {
                                    Text("⌖", fontSize = 38.sp, color = Color(0xFF80CBC4))
                                    Text("Glisser : déplacer", color = Color.LightGray, fontSize = 13.sp)
                                    Text("Toucher : clic gauche  •  Appui long : clic droit", color = Color.Gray, fontSize = 11.sp)
                                }
                            }
                            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                OutlinedButton(onClick = { send("click", JSONObject().put("b", "left").put("n", 2)) }, modifier = Modifier.weight(1f), enabled = connected) { Text("Double-clic") }
                                OutlinedButton(onClick = { send("click", JSONObject().put("b", "middle")) }, modifier = Modifier.weight(1f), enabled = connected) { Text("Clic molette") }
                            }
                        }
                    }
                    item {
                        Section("Clavier") {
                            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                OutlinedButton(onClick = { key("ctrl", "c") }, modifier = Modifier.weight(1f), enabled = connected) { Text("Copier") }
                                OutlinedButton(onClick = { key("ctrl", "v") }, modifier = Modifier.weight(1f), enabled = connected) { Text("Coller") }
                                OutlinedButton(onClick = { key("ctrl", "z") }, modifier = Modifier.weight(1f), enabled = connected) { Text("Annuler") }
                            }
                            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                listOf("left" to "←", "up" to "↑", "down" to "↓", "right" to "→").forEach { (k, label) ->
                                    OutlinedButton(onClick = { key(k) }, modifier = Modifier.weight(1f), enabled = connected) { Text(label) }
                                }
                            }
                            OutlinedTextField(typedText, { typedText = it }, modifier = Modifier.fillMaxWidth(), label = { Text("Texte à envoyer au PC") })
                            Button(onClick = { send("text", JSONObject().put("s", typedText)); typedText = "" }, enabled = connected && typedText.isNotEmpty(), modifier = Modifier.fillMaxWidth()) { Text("Envoyer le texte") }
                        }
                    }
                    item {
                        Section("Multimédia et système") {
                            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                OutlinedButton(onClick = { key("prev") }, modifier = Modifier.weight(1f), enabled = connected) { Text("⏮") }
                                Button(onClick = { key("play") }, modifier = Modifier.weight(1f), enabled = connected) { Text("Lecture / pause") }
                                OutlinedButton(onClick = { key("next") }, modifier = Modifier.weight(1f), enabled = connected) { Text("⏭") }
                            }
                            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                OutlinedButton(onClick = { send("volume", JSONObject().put("direction", -1)) }, modifier = Modifier.weight(1f), enabled = connected) { Text("Volume −") }
                                OutlinedButton(onClick = { send("volume", JSONObject().put("direction", 1)) }, modifier = Modifier.weight(1f), enabled = connected) { Text("Volume +") }
                                OutlinedButton(onClick = { key("mute") }, modifier = Modifier.weight(1f), enabled = connected) { Text("Muet") }
                            }
                            brightness?.let { value ->
                                Text("Luminosité du PC : ${value.toInt()} %", color = Color.White, fontSize = 13.sp)
                                var slider by remember(value) { mutableFloatStateOf(value) }
                                Slider(value = slider, onValueChange = { slider = it }, onValueChangeFinished = { send("brightness", JSONObject().put("value", slider.toInt())) }, valueRange = 0f..100f, enabled = connected)
                            }
                            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                OutlinedButton(onClick = { send("power", JSONObject().put("a", "lock")) }, modifier = Modifier.weight(1f), enabled = connected) { Text("Verrouiller") }
                                OutlinedButton(onClick = { send("power", JSONObject().put("a", "sleep")) }, modifier = Modifier.weight(1f), enabled = connected) { Text("Veille") }
                            }
                        }
                    }
                    if (remoteApps.isNotEmpty()) {
                        item { Text("APPLICATIONS DU PC", color = Color(0xFF80CBC4), fontSize = 12.sp, fontWeight = FontWeight.Bold, letterSpacing = 1.2.sp) }
                        items(remoteApps) { app ->
                            Card(colors = CardDefaults.cardColors(containerColor = panel), onClick = { send("app", JSONObject().put("name", app.name)) }) {
                                Row(Modifier.fillMaxWidth().padding(14.dp), verticalAlignment = Alignment.CenterVertically) {
                                    Text(app.icon.ifBlank { "🖥️" }, fontSize = 20.sp)
                                    Spacer(Modifier.width(12.dp))
                                    Text(app.name, color = Color.White, modifier = Modifier.weight(1f))
                                    Text("Ouvrir  ›", color = Color(0xFF80CBC4), fontSize = 12.sp)
                                }
                            }
                        }
                    }
                    item {
                        Text("Connexion locale uniquement : ne redirige pas le port 8765 vers Internet.", color = Color.Gray, fontSize = 11.sp)
                    }
                }
            }
        }
    }

    override fun onDestroy() {
        socket?.close(1000, "Fermeture")
        http.dispatcher.executorService.shutdown()
        super.onDestroy()
    }
}
