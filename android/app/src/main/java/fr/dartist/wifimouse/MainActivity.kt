package fr.dartist.wifimouse

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.background
import androidx.compose.foundation.gestures.detectDragGestures
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import okhttp3.*
import org.json.JSONArray
import org.json.JSONObject
import java.util.concurrent.TimeUnit

class MainActivity : ComponentActivity() {
    private val http = OkHttpClient.Builder().pingInterval(20, TimeUnit.SECONDS).build()
    private var socket: WebSocket? = null
    private var connected by mutableStateOf(false)
    private var status by mutableStateOf("Non connecté")
    private val prefs by lazy { getSharedPreferences("wifimouse_private", MODE_PRIVATE) }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent { Screen() }
    }

    private fun connect(address: String, pin: String) {
        val host = address.trim().removePrefix("http://").removePrefix("https://").trimEnd('/')
        if (host.isBlank()) { status = "Entre l'adresse IP du PC"; return }
        prefs.edit().putString("host", host).apply()
        status = "Connexion en cours…"
        socket?.close(1000, "Reconnect")
        val request = Request.Builder().url("ws://$host:8765/ws").build()
        socket = http.newWebSocket(request, object : WebSocketListener() {
            override fun onOpen(webSocket: WebSocket, response: Response) {
                val token = prefs.getString("token", "") ?: ""
                webSocket.send(JSONObject().put("t", "auth").put("token", token).put("pin", pin).toString())
            }
            override fun onMessage(webSocket: WebSocket, text: String) {
                val msg = runCatching { JSONObject(text) }.getOrNull() ?: return
                when (msg.optString("t")) {
                    "ok" -> {
                        msg.optString("token").takeIf { it.isNotBlank() }?.let { prefs.edit().putString("token", it).apply() }
                        connected = true
                        status = "Connecté à " + msg.optString("host", host)
                    }
                    "bad" -> { connected = false; status = if (msg.optBoolean("locked")) "Trop de tentatives : réessaie plus tard" else "PIN incorrect ou appareil non reconnu" }
                }
            }
            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                connected = false
                status = "Connexion impossible : " + (t.message ?: "serveur inaccessible")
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

    @Composable
    private fun Screen() {
        var address by remember { mutableStateOf(prefs.getString("host", "") ?: "") }
        var pin by remember { mutableStateOf("") }
        var typedText by remember { mutableStateOf("") }
        MaterialTheme(colorScheme = darkColorScheme(primary = Color(0xFF80CBC4), background = Color(0xFF101416), surface = Color(0xFF20282B))) {
            Surface(Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) {
                Column(Modifier.fillMaxSize().padding(18.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                    Text("WiFiMouse", fontSize = 30.sp, color = Color.White)
                    Text(status, color = if (connected) Color(0xFF80CBC4) else Color.LightGray)
                    OutlinedTextField(address, { address = it }, modifier = Modifier.fillMaxWidth(), label = { Text("Adresse IP du PC") }, placeholder = { Text("192.168.1.20") }, singleLine = true)
                    OutlinedTextField(pin, { pin = it.filter(Char::isDigit).take(4) }, modifier = Modifier.fillMaxWidth(), label = { Text("PIN (premier appairage)") }, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.NumberPassword), singleLine = true)
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Button(onClick = { connect(address, pin); pin = "" }, modifier = Modifier.weight(1f)) { Text("Connecter") }
                        OutlinedButton(onClick = { socket?.close(1000, "Arrêt demandé"); connected = false }) { Text("Déconnecter") }
                    }
                    Text("TRACKPAD", color = Color(0xFF80CBC4), fontSize = 12.sp)
                    Box(
                        Modifier.fillMaxWidth().weight(1f).background(Color(0xFF202A2E), RoundedCornerShape(22.dp))
                            .pointerInput(connected) {
                                detectDragGestures { change, drag ->
                                    change.consume()
                                    send("move", JSONObject().put("dx", (drag.x * 0.65f).toInt()).put("dy", (drag.y * 0.65f).toInt()))
                                }
                            },
                        contentAlignment = Alignment.Center
                    ) { Text("Glisse ton doigt pour déplacer la souris", color = Color.LightGray) }
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Button(onClick = { send("click", JSONObject().put("b", "left")) }, modifier = Modifier.weight(1f), enabled = connected) { Text("Clic gauche") }
                        Button(onClick = { send("click", JSONObject().put("b", "right")) }, modifier = Modifier.weight(1f), enabled = connected) { Text("Clic droit") }
                    }
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        OutlinedButton(onClick = { send("hotkey", JSONObject().put("keys", JSONArray().put("ctrl").put("c"))) }, modifier = Modifier.weight(1f), enabled = connected) { Text("Copier") }
                        OutlinedButton(onClick = { send("hotkey", JSONObject().put("keys", JSONArray().put("ctrl").put("v"))) }, modifier = Modifier.weight(1f), enabled = connected) { Text("Coller") }
                    }
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        OutlinedButton(onClick = { send("hotkey", JSONObject().put("keys", JSONArray().put("left"))) }, modifier = Modifier.weight(1f), enabled = connected) { Text("←") }
                        OutlinedButton(onClick = { send("hotkey", JSONObject().put("keys", JSONArray().put("space"))) }, modifier = Modifier.weight(1f), enabled = connected) { Text("Lecture / pause") }
                        OutlinedButton(onClick = { send("hotkey", JSONObject().put("keys", JSONArray().put("right"))) }, modifier = Modifier.weight(1f), enabled = connected) { Text("→") }
                    }
                    OutlinedTextField(typedText, { typedText = it }, modifier = Modifier.fillMaxWidth(), label = { Text("Texte à envoyer au PC") })
                    Button(onClick = { send("text", JSONObject().put("s", typedText)); typedText = "" }, enabled = connected && typedText.isNotEmpty(), modifier = Modifier.fillMaxWidth()) { Text("Envoyer le texte") }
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
