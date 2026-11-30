package com.dantez.screen

import android.app.Activity
import android.content.Intent
import android.media.projection.MediaProjectionManager
import android.os.Bundle
import android.view.Gravity
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.TextView
import android.graphics.Color
import android.view.ViewGroup

class MainActivity : Activity() {
    private lateinit var tokenInput: EditText
    private lateinit var signalInput: EditText
    private lateinit var status: TextView
    private val captureRequest = 4107

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(28, 36, 28, 28)
            setBackgroundColor(Color.rgb(3, 8, 5))
        }
        fun label(value: String) = TextView(this).apply {
            text = value
            textSize = 15f
            setTextColor(Color.rgb(210, 255, 205))
            setPadding(0, 16, 0, 8)
        }
        root.addView(label("DANTEZ SCREEN"))
        root.addView(label("Вставьте токен из ссылки приглашения /invite/…"))
        tokenInput = EditText(this).apply {
            hint = "32-значный токен приглашения"
            setSingleLine(true)
            setTextColor(Color.WHITE)
            setHintTextColor(Color.GRAY)
        }
        root.addView(tokenInput, ViewGroup.LayoutParams(-1, -2))
        root.addView(label("Защищённый адрес сигнализации (WSS)"))
        signalInput = EditText(this).apply {
            hint = "wss://ваш-сервер"
            setSingleLine(true)
            setTextColor(Color.WHITE)
            setHintTextColor(Color.GRAY)
        }
        root.addView(signalInput, ViewGroup.LayoutParams(-1, -2))
        root.addView(label("Передача экрана начнётся только после системного разрешения Android. Камера и микрофон не используются."))
        val start = Button(this).apply {
            text = "НАЧАТЬ ТРАНСЛЯЦИЮ"
            setOnClickListener { requestScreenCapture() }
        }
        root.addView(start, ViewGroup.LayoutParams(-1, -2))
        val stop = Button(this).apply {
            text = "ОСТАНОВИТЬ ТРАНСЛЯЦИЮ"
            setOnClickListener {
                stopService(Intent(this@MainActivity, ScreenShareService::class.java))
                status.text = "Трансляция остановлена."
            }
        }
        root.addView(stop, ViewGroup.LayoutParams(-1, -2))
        status = label("Ожидание действия пользователя.")
        root.addView(status)
        setContentView(root)
    }

    private fun requestScreenCapture() {
        val raw = tokenInput.text.toString().trim()
        val token = raw.substringAfterLast("/").substringBefore("?")
        val signal = signalInput.text.toString().trim()
        if (!Regex("^[a-fA-F0-9]{32}$").matches(token)) {
            status.text = "Проверьте токен: нужен 32-значный токен из ссылки приглашения."
            return
        }
        if (!signal.startsWith("wss://")) {
            status.text = "Укажите защищённый адрес WSS."
            return
        }
        val manager = getSystemService(MEDIA_PROJECTION_SERVICE) as MediaProjectionManager
        val intent = manager.createScreenCaptureIntent()
        pendingToken = token
        pendingSignal = signal
        status.text = "Ожидание системного разрешения Android…"
        @Suppress("DEPRECATION")
        startActivityForResult(intent, captureRequest)
    }

    private var pendingToken = ""
    private var pendingSignal = ""

    @Deprecated("Handled for Android MediaProjection consent result")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode != captureRequest) return
        if (resultCode != RESULT_OK || data == null) {
            status.text = "Разрешение не предоставлено. Трансляция не начата."
            return
        }
        val service = Intent(this, ScreenShareService::class.java).apply {
            putExtra(ScreenShareService.EXTRA_RESULT_CODE, resultCode)
            putExtra(ScreenShareService.EXTRA_RESULT_DATA, data)
            putExtra(ScreenShareService.EXTRA_TOKEN, pendingToken)
            putExtra(ScreenShareService.EXTRA_SIGNAL_URL, pendingSignal)
        }
        startForegroundService(service)
        status.text = "Разрешение получено. Запуск защищённой трансляции…"
    }
}
