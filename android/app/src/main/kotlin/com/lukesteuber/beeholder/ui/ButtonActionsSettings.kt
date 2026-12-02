package com.lukesteuber.beeholder.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.lukesteuber.beeholder.collector.ButtonConfiguration
import io.github.pablocollantes.releasethebee.service.Recorder

internal fun buttonDurationOptions(current: Int): List<Int> =
    (listOf(15, 30, 60, 120) + listOfNotNull(current.takeIf { it in 5..300 })).distinct().sorted()

internal fun buttonActionLabel(action: Recorder.Action, held: Boolean): String = when (action) {
    Recorder.Action.SUMMARY -> if (held) "Record while held" else "Record / mute"
    Recorder.Action.COMMAND -> if (held) "Short note while held" else "Short note"
    Recorder.Action.NOTHING -> "No app action"
}

/** Changing a draft or receiving status never sends a device command. */
@Composable
internal fun ButtonActionsSettings(configuration: ButtonConfiguration, enabled: Boolean, send: (BeeholderAction) -> Unit, needsSave: Boolean = false) {
    var doublePress by rememberSaveable(configuration.doublePress, configuration.hold, configuration.commandMaxSeconds) {
        mutableStateOf(configuration.doublePress.name)
    }
    var hold by rememberSaveable(configuration.doublePress, configuration.hold, configuration.commandMaxSeconds) {
        mutableStateOf(configuration.hold.name)
    }
    var seconds by rememberSaveable(configuration.doublePress, configuration.hold, configuration.commandMaxSeconds) {
        mutableIntStateOf(configuration.commandMaxSeconds)
    }
    val changed = doublePress != configuration.doublePress.name || hold != configuration.hold.name || seconds != configuration.commandMaxSeconds
    Panel {
        Text("Bee button actions", style = MaterialTheme.typography.titleMedium,
            fontWeight = FontWeight.SemiBold, modifier = Modifier.semantics { heading() }.testTag("button-actions-heading"))
        Text("Single press: Record / mute. Bee handles this directly.")
        Text("Choose actions for double press and hold. Other click counts are not assigned here.", style = MaterialTheme.typography.bodySmall)
        if (needsSave) Text("Saving is unconfirmed. Save again before connecting Bee.", modifier = Modifier.testTag("button-actions-save-uncertain"))
        if (!enabled) Text("Disconnect Bee to change these actions.", modifier = Modifier.testTag("button-actions-locked"))
        ActionChoices("Double press", "double-press", doublePress, false, enabled) { doublePress = it }
        Text("A double-press short note ends on another double press or at the limit. Record / mute toggles ordinary recording.", style = MaterialTheme.typography.bodySmall)
        ActionChoices("Press and hold", "hold", hold, true, enabled) { hold = it }
        Text("A held recording ends on release. A held short note also ends at the limit.", style = MaterialTheme.typography.bodySmall)
        Text("During ordinary recording, a button short note receives the audio until it ends; then ordinary recording resumes. Short notes shorter than one second are not kept.", style = MaterialTheme.typography.bodySmall)
        Text("Bee may still change its microphone state when held. No app action does not disable Bee's firmware behavior.", style = MaterialTheme.typography.bodySmall)
        Text("Short-note limit", fontWeight = FontWeight.SemiBold)
        Column(Modifier.selectableGroup()) {
            buttonDurationOptions(configuration.commandMaxSeconds).forEach { duration ->
                ChoiceRow("$duration seconds", "short-note-limit-$duration", seconds == duration, enabled) { seconds = duration }
            }
        }
        Text("Short notes save audio. They do not execute external actions.", style = MaterialTheme.typography.bodySmall)
        Action("Save button actions", "save-button-actions", enabled && (changed || needsSave),
            onClick = { send(BeeholderAction.SaveButtonActions(ButtonConfiguration(Recorder.Action.valueOf(doublePress), Recorder.Action.valueOf(hold), seconds))) })
    }
}

@Composable
private fun ActionChoices(title: String, tag: String, selected: String, held: Boolean, enabled: Boolean, change: (String) -> Unit) {
    Text(title, fontWeight = FontWeight.SemiBold)
    Column(Modifier.selectableGroup()) {
        Recorder.Action.entries.forEach { action ->
            ChoiceRow(buttonActionLabel(action, held), "$tag-${action.name.lowercase()}", selected == action.name, enabled,
                "$title: ${buttonActionLabel(action, held)}") { change(action.name) }
        }
    }
}

@Composable
private fun ChoiceRow(label: String, tag: String, selected: Boolean, enabled: Boolean, accessibleLabel: String = label, change: () -> Unit) {
    Row(Modifier.fillMaxWidth().heightIn(min = 48.dp).testTag(tag)
        .selectable(selected = selected, enabled = enabled, role = Role.RadioButton, onClick = change)
        .semantics { contentDescription = accessibleLabel }
        .padding(vertical = 4.dp), verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        RadioButton(selected = selected, onClick = null, enabled = enabled)
        Text(label, style = MaterialTheme.typography.bodyLarge)
    }
}
