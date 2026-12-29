package io.github.nanomuse.ping

import android.app.Activity
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.media.Ringtone
import android.media.RingtoneManager
import android.os.Build
import android.os.Bundle
import android.view.Gravity
import android.view.WindowManager
import android.widget.Button
import android.widget.LinearLayout
import android.widget.TextView
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import com.openminis.app.R
import io.github.nanomuse.cloud.NanoMuseCloud
import org.json.JSONObject
import java.util.concurrent.ConcurrentHashMap

/**
 * An audible ping for this account. Delivery is a high-priority notification with the
 * alarm sound, plus a full-screen page with a dismiss control that acknowledges the ping.
 */
object PingAlert {
    private const val CHANNEL = "hearth_ping"
    private const val NOTIFY_ID = 0x4850
    private val showing = ConcurrentHashMap.newKeySet<String>()
    @Volatile private var ring: Ringtone? = null

    fun show(context: Context, ping: JSONObject) {
        val id = ping.optString("id")
        if (id.isBlank() || !showing.add(id)) return
        val title = ping.optString("title").ifBlank { context.getString(R.string.nm_ping_title) }
        val body = ping.optString("message").ifBlank { context.getString(R.string.nm_ping_body) }
        runCatching { post(context, id, title, body) }.onFailure { showing.remove(id) }
    }

    fun acknowledge(context: Context, pingId: String) {
        showing.remove(pingId)
        stopRing()
        NotificationManagerCompat.from(context.applicationContext).cancel(NOTIFY_ID)
        Thread {
            runCatching { NanoMuseCloud.ackPingBlocking(context.applicationContext, pingId) }
        }.start()
    }

    fun heardAck(pingId: String) {
        showing.remove(pingId)
        stopRing()
    }

    fun catchUp(context: Context) {
        val app = context.applicationContext
        Thread {
            val rows = runCatching { NanoMuseCloud.unackedPingsBlocking(app) }.getOrNull() ?: return@Thread
            for (i in 0 until rows.length()) {
                val row = rows.optJSONObject(i) ?: continue
                show(app, row)
            }
        }.start()
    }

    private fun post(context: Context, id: String, title: String, body: String) {
        val app = context.applicationContext
        val nm = app.getSystemService(NotificationManager::class.java)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val channel = NotificationChannel(CHANNEL, app.getString(R.string.nm_ping_channel), NotificationManager.IMPORTANCE_HIGH).apply {
                description = app.getString(R.string.nm_ping_channel_sub)
                setBypassDnd(true)
                enableVibration(true)
                vibrationPattern = longArrayOf(0, 500, 200, 500, 200, 800)
                setSound(
                    RingtoneManager.getDefaultUri(RingtoneManager.TYPE_ALARM),
                    android.media.AudioAttributes.Builder()
                        .setUsage(android.media.AudioAttributes.USAGE_ALARM)
                        .setContentType(android.media.AudioAttributes.CONTENT_TYPE_SONIFICATION)
                        .build(),
                )
            }
            nm.createNotificationChannel(channel)
        }
        val open = Intent(app, PingAlertActivity::class.java)
            .putExtra(PingAlertActivity.EXTRA_ID, id)
            .putExtra(PingAlertActivity.EXTRA_TITLE, title)
            .putExtra(PingAlertActivity.EXTRA_BODY, body)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP)
        val flags = PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        val pending = PendingIntent.getActivity(app, id.hashCode(), open, flags)
        val notification = NotificationCompat.Builder(app, CHANNEL)
            .setSmallIcon(R.drawable.ic_stat_nanomuse)
            .setContentTitle(title)
            .setContentText(body)
            .setStyle(NotificationCompat.BigTextStyle().bigText(body))
            .setCategory(NotificationCompat.CATEGORY_ALARM)
            .setPriority(NotificationCompat.PRIORITY_MAX)
            .setVisibility(NotificationCompat.VISIBILITY_PUBLIC)
            .setSound(RingtoneManager.getDefaultUri(RingtoneManager.TYPE_ALARM))
            .setVibrate(longArrayOf(0, 500, 200, 500, 200, 800))
            .setFullScreenIntent(pending, true)
            .setContentIntent(pending)
            .setAutoCancel(false)
            .setOngoing(true)
            .build()
        NotificationManagerCompat.from(app).notify(NOTIFY_ID, notification)
        playRing(app)
        runCatching { app.startActivity(open) }
    }

    fun playRing(context: Context) {
        stopRing()
        runCatching {
            val next = RingtoneManager.getRingtone(context, RingtoneManager.getDefaultUri(RingtoneManager.TYPE_ALARM))
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) next?.isLooping = true
            next?.play()
            ring = next
        }
    }

    fun stopRing() {
        runCatching { ring?.stop() }
        ring = null
    }
}

/** Full-screen ping: the message, and a button that acknowledges it. */
class PingAlertActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O_MR1) {
            setShowWhenLocked(true)
            setTurnScreenOn(true)
        } else {
            @Suppress("DEPRECATION")
            window.addFlags(
                WindowManager.LayoutParams.FLAG_SHOW_WHEN_LOCKED or
                    WindowManager.LayoutParams.FLAG_TURN_SCREEN_ON or
                    WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON,
            )
        }
        val pingId = intent.getStringExtra(EXTRA_ID).orEmpty()
        val title = intent.getStringExtra(EXTRA_TITLE) ?: getString(R.string.nm_ping_title)
        val body = intent.getStringExtra(EXTRA_BODY) ?: getString(R.string.nm_ping_body)
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            setBackgroundColor(0xFF8C1D18.toInt())
            setPadding(48, 48, 48, 48)
        }
        root.addView(TextView(this).apply {
            text = title
            setTextColor(0xFFFFFFFF.toInt())
            textSize = 28f
            gravity = Gravity.CENTER
        })
        root.addView(TextView(this).apply {
            text = body
            setTextColor(0xFFFFFFFF.toInt())
            textSize = 22f
            gravity = Gravity.CENTER
            setPadding(0, 32, 0, 48)
        })
        root.addView(Button(this).apply {
            text = getString(R.string.nm_ping_dismiss)
            setOnClickListener {
                PingAlert.acknowledge(this@PingAlertActivity, pingId)
                finish()
            }
        })
        setContentView(root)
        PingAlert.playRing(this)
    }

    override fun onDestroy() {
        PingAlert.stopRing()
        super.onDestroy()
    }

    companion object {
        const val EXTRA_ID = "id"
        const val EXTRA_TITLE = "title"
        const val EXTRA_BODY = "body"
    }
}
