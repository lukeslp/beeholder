package dev.lukesteuber.freebee.fixture

import android.app.Activity
import android.content.res.Configuration
import android.graphics.Bitmap
import android.graphics.Canvas
import android.os.Bundle
import android.view.ContextThemeWrapper
import android.view.KeyEvent
import android.graphics.Rect
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ScrollView
import android.view.View
import android.widget.TextView
import io.github.pablocollantes.releasethebee.BuildConfig
import io.github.pablocollantes.releasethebee.ui.CollectorStatusCard
import io.github.pablocollantes.releasethebee.ui.Ui
import org.json.JSONArray
import org.json.JSONObject
import java.io.File

/** No production Activity, App, service, storage, credentials or transport is loaded. */
class CollectorFixtureActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        if (intent.getBooleanExtra("shortJourney", false)) { showShortJourney(); return }
        val results = JSONArray()
        var failures = 0
        val states = listOf(
            "Capture state unconfirmed" to "Receiver connected; audio waiting",
            "RTB muted" to "Receiver not connected",
            "RTB recording" to "Receiver connected",
            "Recording a command" to "Receiver connected; review notebook",
            "Connecting to RTB" to "Connecting to the receiver",
            "RTB needs attention" to "Receiver unreachable",
            "Bee disconnected" to "No receiver set",
        )
        val directory = File(filesDir, "compact-ui").apply { mkdirs() }
        for (width in listOf(320, 379, 598)) for (scale in listOf(1f, 2f)) for (night in listOf(false, true)) {
            for ((index, state) in states.withIndex()) {
                val config = Configuration(resources.configuration).apply {
                    densityDpi = 160
                    fontScale = scale
                    uiMode = (uiMode and Configuration.UI_MODE_NIGHT_MASK.inv()) or
                        if (night) Configuration.UI_MODE_NIGHT_YES else Configuration.UI_MODE_NIGHT_NO
                }
                val context = ContextThemeWrapper(createConfigurationContext(config), android.R.style.Theme_DeviceDefault_DayNight)
                val ui = Ui(context)
                var clicks = 0
                val card = CollectorStatusCard(context, ui) { clicks++ }
                card.rtbText.text = state.first
                card.receiverText.text = state.second
                card.rtbSince.text = "since 11:28 PM"
                card.battery.set(100, true)
                card.batteryRow.visibility = View.VISIBLE
                card.batteryText.text = "100% · charging"
                card.statusDetail.text = "Synthetic connection detail. No collector is running."
                card.statusDetail.visibility = View.VISIBLE
                card.updateDescription()
                val root = ui.column(ui.text(12f, value = "SYNTHETIC NATIVE STATUS · ${width}dp / ${scale}×"), card).apply {
                    setPadding(ui.dp(16), ui.dp(16), ui.dp(16), ui.dp(16))
                    setBackgroundColor(ui.background)
                }
                root.measure(View.MeasureSpec.makeMeasureSpec(ui.dp(width), View.MeasureSpec.EXACTLY),
                    View.MeasureSpec.makeMeasureSpec(0, View.MeasureSpec.UNSPECIFIED))
                root.layout(0, 0, root.measuredWidth, root.measuredHeight)
                val hidden = listOf(card.rtbText, card.receiverText, card.rtbSince, card.batteryText, card.statusDetail)
                    .filter { truncated(it) }.map { it.text.toString() }
                val named = card.actionView.contentDescription.toString().contains(state.first) &&
                    card.actionView.contentDescription.toString().contains(state.second)
                val focused = card.actionView.isFocusable
                card.actionView.performClick()
                val safeAction = clicks == 1 && card.actionView.height >= ui.dp(48)
                if (hidden.isNotEmpty() || !named || !focused || !safeAction) failures++
                results.put(JSONObject().put("widthDp", width).put("fontScale", scale).put("dark", night)
                    .put("state", state.first).put("heightPx", root.height)
                    .put("named", named).put("focusableAction", focused).put("singleFixtureAction", safeAction).put("clippedText", JSONArray(hidden)))
                if (index == 0 || (index == 6 && width == 598 && scale == 1f && !night)) {
                    val bitmap = Bitmap.createBitmap(root.width, root.height, Bitmap.Config.ARGB_8888)
                    root.draw(Canvas(bitmap))
                    File(directory, "status-${width}-${scale}-${if(night) "dark" else "light"}-$index.png").outputStream().use {
                        bitmap.compress(Bitmap.CompressFormat.PNG, 100, it)
                    }
                    bitmap.recycle()
                }
            }
        }
        val report = JSONObject().put("runId", intent.getStringExtra("fixtureRun"))
            .put("compiledPatchSha256", BuildConfig.PATCH_SHA256).put("kind", "native_framework_component_fixture")
            .put("cases", results.length()).put("failures", failures).put("results", results)
            .put("productionApplicationStarted", false).put("serviceOrPermissionActions", 0)
        File(directory, "result.json").writeText(report.toString(2))
        setContentView(TextView(this).apply { text = "Synthetic status layout: ${results.length()} cases, $failures failures. No collector started." })
    }

    private var writeJourney: (() -> Unit)? = null

    // Home's actual ScrollView/page/card arrangement; no production Home or host is loaded.
    private fun showShortJourney() {
        actionBar?.hide()
        val width = intent.getIntExtra("widthDp", 320).also { require(it == 320 || it == 379) }
        val config = Configuration(resources.configuration).apply { densityDpi = 160; fontScale = 2f }
        val context = ContextThemeWrapper(createConfigurationContext(config), android.R.style.Theme_DeviceDefault_DayNight)
        val ui = Ui(context)
        var clicks = 0
        val card = CollectorStatusCard(context, ui) { clicks++; writeJourney?.invoke() }.apply {
            rtbText.text = "Capture state unconfirmed"
            receiverText.text = "Receiver connected; audio waiting"
            rtbSince.text = "since 11:28 PM"
            battery.set(100, true)
            batteryRow.visibility = View.VISIBLE
            batteryText.text = "100% · charging"
            statusDetail.text = "Synthetic connection detail. No collector is running."
            statusDetail.visibility = View.VISIBLE
            updateDescription()
        }
        val page = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(ui.dp(16), ui.dp(4), ui.dp(16), ui.dp(24))
            addView(card, LinearLayout.LayoutParams(-1, -2))
        }
        val scroll = ScrollView(context).apply {
            clipToPadding = false
            addView(page, FrameLayout.LayoutParams(-1, -2))
        }
        val host = FrameLayout(this).apply {
            setBackgroundColor(ui.background)
            addView(scroll, FrameLayout.LayoutParams(ui.dp(width), ui.dp(240)))
            setOnApplyWindowInsetsListener { view, insets ->
                val bars = insets.getInsets(android.view.WindowInsets.Type.systemBars())
                view.setPadding(bars.left, bars.top, bars.right, bars.bottom)
                insets
            }
        }
        val directory = File(filesDir, "compact-ui").apply { mkdirs() }
        writeJourney = {
            val visible = Rect()
            card.actionView.getGlobalVisibleRect(visible)
            val bounds = Rect()
            scroll.getGlobalVisibleRect(bounds)
            val location = IntArray(2).also { scroll.getLocationOnScreen(it) }
            val report = JSONObject().put("runId", intent.getStringExtra("fixtureRun"))
                .put("compiledPatchSha256", BuildConfig.PATCH_SHA256)
                .put("widthDp", width).put("fontScale", 2).put("viewportWidthPx", scroll.width)
                .put("viewportHeightPx", scroll.height).put("contentHeightPx", page.height)
                .put("scrollY", scroll.scrollY).put("actionFocused", card.actionView.hasFocus())
                .put("clicks", clicks).put("visibleAction", visible.toShortString())
                .put("viewport", bounds.toShortString()).put("viewportLeft", location[0]).put("viewportTop", location[1])
                .put("attached", scroll.isAttachedToWindow).put("shown", scroll.isShown).put("windowFocused", hasWindowFocus())
                .put("hostWidth", host.width).put("hostHeight", host.height)
                .put("productionApplicationStarted", false).put("serviceOrPermissionActions", 0)
            val pending = File(directory, "journey.pending")
            pending.writeText(report.toString(2))
            check(pending.renameTo(File(directory, "journey.json")))
        }
        setContentView(host)
        scroll.viewTreeObserver.addOnGlobalLayoutListener { writeJourney?.invoke() }
        scroll.setOnScrollChangeListener { _, _, _, _, _ -> writeJourney?.invoke() }
        scroll.post { scroll.requestFocus(); writeJourney?.invoke() }
    }

    override fun dispatchKeyEvent(event: KeyEvent): Boolean {
        val handled = super.dispatchKeyEvent(event)
        window.decorView.post { writeJourney?.invoke() }
        return handled
    }

    private fun truncated(view: TextView): Boolean {
        val layout = view.layout ?: return true
        if (view.measuredWidth <= 0 || layout.lineCount == 0) return true
        if ((0 until layout.lineCount).any { layout.getEllipsisCount(it) > 0 }) return true
        if (layout.getLineEnd(layout.lineCount - 1) < view.text.length) return true
        return (0 until layout.lineCount).any { layout.getLineMax(it) > layout.width + 1 }
    }
}
