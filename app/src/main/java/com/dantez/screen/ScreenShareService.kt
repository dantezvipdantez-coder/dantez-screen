package com.dantez.screen

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Intent
import android.content.pm.ServiceInfo
import android.media.projection.MediaProjection
import android.os.Build
import android.os.IBinder
import androidx.core.app.NotificationCompat
import org.json.JSONObject
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import org.webrtc.*
import java.util.concurrent.TimeUnit

class ScreenShareService : Service() {
    companion object {
        const val EXTRA_RESULT_CODE = "projection_result_code"
        const val EXTRA_RESULT_DATA = "projection_result_data"
        const val EXTRA_TOKEN = "invitation_token"
        const val EXTRA_SIGNAL_URL = "signal_url"
        private const val CHANNEL_ID = "dantez_screen_share"
        private const val NOTIFICATION_ID = 7001
        private const val ACTION_STOP = "com.dantez.screen.STOP_SHARE"
    }

    private var socket: WebSocket? = null
    private var client: OkHttpClient? = null
    private var factory: PeerConnectionFactory? = null
    private var peer: PeerConnection? = null
    private var capturer: ScreenCapturerAndroid? = null
    private var videoSource: VideoSource? = null
    private var videoTrack: VideoTrack? = null
    private var egl: EglBase? = null
    private var textureHelper: SurfaceTextureHelper? = null
    private var token = ""
    private val queuedIce = mutableListOf<IceCandidate>()
    private val pendingSignals = mutableListOf<Pair<String, JSONObject>>()
    private var remoteDescriptionSet = false

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_STOP) {
            stopSelf()
            return START_NOT_STICKY
        }
        val resultCode = intent?.getIntExtra(EXTRA_RESULT_CODE, 0) ?: 0
        val resultData = if (Build.VERSION.SDK_INT >= 33) {
            intent?.getParcelableExtra(EXTRA_RESULT_DATA, Intent::class.java)
        } else {
            @Suppress("DEPRECATION")
            intent?.getParcelableExtra(EXTRA_RESULT_DATA)
        }
        token = intent?.getStringExtra(EXTRA_TOKEN).orEmpty()
        val signalUrl = intent?.getStringExtra(EXTRA_SIGNAL_URL).orEmpty()

        if (resultCode == 0 || resultData == null ||
            !Regex("^[a-fA-F0-9]{32}$").matches(token) ||
            !signalUrl.startsWith("wss://")) {
            stopSelf()
            return START_NOT_STICKY
        }

        createNotificationChannel()
        val notification = buildNotification()
        if (Build.VERSION.SDK_INT >= 29) {
            startForeground(
                NOTIFICATION_ID,
                notification,
                ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION
            )
        } else {
            startForeground(NOTIFICATION_ID, notification)
        }

        try {
            startWebRtc(resultCode, resultData)
            connectSignal(signalUrl)
        } catch (e: Exception) {
            stopSelf()
        }
        return START_NOT_STICKY
    }

    private fun createNotificationChannel() {
        if (Build.VERSION.SDK_INT >= 26) {
            val channel = NotificationChannel(
                CHANNEL_ID,
                "Демонстрация экрана",
                NotificationManager.IMPORTANCE_LOW
            ).apply { description = "Показывает, когда пользователь передаёт экран" }
            getSystemService(NotificationManager::class.java).createNotificationChannel(channel)
        }
    }

    private fun buildNotification(): Notification {
        val stopIntent = Intent(this, ScreenShareService::class.java).setAction(ACTION_STOP)
        val stopPending = PendingIntent.getService(
            this, 1, stopIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
        return NotificationCompat.Builder(this, CHANNEL_ID)
            .setSmallIcon(android.R.drawable.ic_menu_view)
            .setContentTitle("DANTEZ SCREEN")
            .setContentText("Демонстрация экрана активна — нажмите «Остановить» для завершения")
            .setOngoing(true)
            .addAction(android.R.drawable.ic_media_pause, "Остановить", stopPending)
            .build()
    }

    private fun startWebRtc(resultCode: Int, resultData: Intent) {
        PeerConnectionFactory.initialize(
            PeerConnectionFactory.InitializationOptions.builder(this).createInitializationOptions()
        )
        egl = EglBase.create()
        factory = PeerConnectionFactory.builder()
            .setVideoEncoderFactory(DefaultVideoEncoderFactory(egl!!.eglBaseContext, true, true))
            .setVideoDecoderFactory(DefaultVideoDecoderFactory(egl!!.eglBaseContext))
            .createPeerConnectionFactory()

        videoSource = factory!!.createVideoSource(false)
        capturer = ScreenCapturerAndroid(resultData, object : MediaProjection.Callback() {
            override fun onStop() {
                stopSelf()
            }
        })
        textureHelper = SurfaceTextureHelper.create("DantezScreenCapture", egl!!.eglBaseContext)
        capturer!!.initialize(textureHelper, applicationContext, videoSource!!.capturerObserver)
        capturer!!.startCapture(720, 1280, 15)
        videoTrack = factory!!.createVideoTrack("dantez-screen-track", videoSource)

        val iceServers = listOf(
            PeerConnection.IceServer.builder("stun:stun.l.google.com:19302").createIceServer()
        )
        val config = PeerConnection.RTCConfiguration(iceServers).apply {
            sdpSemantics = PeerConnection.SdpSemantics.UNIFIED_PLAN
        }
        peer = factory!!.createPeerConnection(config, object : PeerConnection.Observer {
            override fun onSignalingChange(state: PeerConnection.SignalingState) {}
            override fun onIceConnectionChange(state: PeerConnection.IceConnectionState) {
                android.util.Log.d("DANTEZ_WEBRTC", "ICE CONNECTION: $state")
                if (state == PeerConnection.IceConnectionState.FAILED ||
                    state == PeerConnection.IceConnectionState.CLOSED) stopSelf()
            }
            override fun onIceConnectionReceivingChange(receiving: Boolean) {}
            override fun onIceGatheringChange(state: PeerConnection.IceGatheringState) {
                android.util.Log.d("DANTEZ_WEBRTC", "ICE GATHERING: $state")
            }
            override fun onIceCandidate(candidate: IceCandidate) {
                android.util.Log.d("DANTEZ_WEBRTC", "ICE CANDIDATE: ${candidate.sdp}")
                val data = JSONObject()
                    .put("sdpMid", candidate.sdpMid)
                    .put("sdpMLineIndex", candidate.sdpMLineIndex)
                    .put("candidate", candidate.sdp)
                sendSignal("ice", data)
            }
            override fun onIceCandidatesRemoved(candidates: Array<IceCandidate>) {}
            override fun onAddStream(stream: MediaStream) {}
            override fun onRemoveStream(stream: MediaStream) {}
            override fun onDataChannel(channel: DataChannel) {}
            override fun onRenegotiationNeeded() {}
            override fun onAddTrack(receiver: RtpReceiver, streams: Array<MediaStream>) {}
            override fun onTrack(transceiver: RtpTransceiver) {}
        }) ?: error("Не удалось создать WebRTC peer connection")

        peer!!.addTrack(videoTrack, listOf("dantez-screen"))
    }

    private fun connectSignal(url: String) {
        client = OkHttpClient.Builder()
            .readTimeout(0, TimeUnit.MILLISECONDS)
            .build()
        val request = Request.Builder().url(url).build()
        socket = client!!.newWebSocket(request, object : WebSocketListener() {
            override fun onOpen(webSocket: WebSocket, response: Response) {
                webSocket.send(JSONObject().put("session", token).put("role", "guest").toString())
                synchronized(pendingSignals) {
                    pendingSignals.forEach { (type, data) ->
                        webSocket.send(JSONObject().put("type", type).put("data", data).toString())
                    }
                    pendingSignals.clear()
                }
            }

            override fun onMessage(webSocket: WebSocket, text: String) {
                try {
                    val message = JSONObject(text)
                    when (message.optString("type")) {
                        "offer" -> handleOffer(message.getJSONObject("data"))
                        "ice" -> handleIce(message.getJSONObject("data"))
                        "hangup", "peer_disconnected" -> stopSelf()
                    }
                } catch (_: Exception) {
                    // Ignore malformed signaling messages; the session remains consent-gated.
                }
            }

            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                stopSelf()
            }

            override fun onClosed(webSocket: WebSocket, code: Int, reason: String) {
                stopSelf()
            }
        })
    }

    private fun handleOffer(data: JSONObject) {
        val sdp = data.optString("sdp")
        if (sdp.isBlank()) return
        val description = SessionDescription(SessionDescription.Type.OFFER, sdp)
        peer?.setRemoteDescription(object : SdpObserver {
            override fun onSetSuccess() {
                remoteDescriptionSet = true
                synchronized(queuedIce) {
                    queuedIce.forEach { peer?.addIceCandidate(it) }
                    queuedIce.clear()
                }
                peer?.createAnswer(object : SdpObserver {
                    override fun onCreateSuccess(answer: SessionDescription) {
                        peer?.setLocalDescription(object : SdpObserver {
                            override fun onSetSuccess() {
                                sendSignal(
                                    "answer",
                                    JSONObject().put("type", "answer").put("sdp", answer.description)
                                )
                            }
                            override fun onSetFailure(error: String) { stopSelf() }
                            override fun onCreateSuccess(desc: SessionDescription) {}
                            override fun onCreateFailure(error: String) {}
                        }, answer)
                    }
                    override fun onSetSuccess() {}
                    override fun onCreateFailure(error: String) { stopSelf() }
                    override fun onSetFailure(error: String) {}
                }, MediaConstraints())
            }
            override fun onSetFailure(error: String) { stopSelf() }
            override fun onCreateSuccess(desc: SessionDescription) {}
            override fun onCreateFailure(error: String) {}
        }, description)
    }

    private fun handleIce(data: JSONObject) {
        val candidate = IceCandidate(
            data.optString("sdpMid"),
            data.optInt("sdpMLineIndex"),
            data.optString("candidate")
        )
        if (remoteDescriptionSet) peer?.addIceCandidate(candidate)
        else synchronized(queuedIce) { queuedIce.add(candidate) }
    }

    private fun sendSignal(type: String, data: JSONObject) {
        synchronized(pendingSignals) {
            val ws = socket
            val payload = JSONObject().put("type", type).put("data", data).toString()
            if (ws == null || !ws.send(payload)) pendingSignals.add(type to data)
        }
    }

    override fun onDestroy() {
        try { socket?.close(1000, "User stopped sharing") } catch (_: Exception) {}
        try { capturer?.stopCapture() } catch (_: Exception) {}
        try { capturer?.dispose() } catch (_: Exception) {}
        try { peer?.close(); peer?.dispose() } catch (_: Exception) {}
        try { videoTrack?.dispose(); videoSource?.dispose() } catch (_: Exception) {}
        try { textureHelper?.dispose() } catch (_: Exception) {}
        try { factory?.dispose() } catch (_: Exception) {}
        try { egl?.release() } catch (_: Exception) {}
        client?.dispatcher?.executorService?.shutdown()
        stopForeground(STOP_FOREGROUND_REMOVE)
        super.onDestroy()
    }
}
