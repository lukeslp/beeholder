package com.lukesteuber.beeholder.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp

@Composable
internal fun RetentionSettings(state: RetentionUiState, send: (RetentionAction) -> Unit) {
    var useAge by rememberSaveable { mutableStateOf(false) }
    var hours by rememberSaveable { mutableStateOf("") }
    val entered=hours.toLongOrNull()?.takeIf {it in 1..(Long.MAX_VALUE/3_600_000)}
    LaunchedEffect(Unit) {send(RetentionAction.Load)} // Reads only; never invokes cleanup.
    Panel {
        Heading("Phone audio retention")
        Text(state.policyLabel, Modifier.testTag("retention-current-rule"))
        Text(state.detail)
        if(state.busy)LinearProgressIndicator(Modifier.fillMaxWidth())
        state.notice?.let {Text(it,Modifier.testTag("retention-notice"))}
        state.error?.let {ErrorText(it)}
        RetentionChoice("Keep until I delete", !useAge, "retention-keep", !state.busy) {useAge=false}
        RetentionChoice("Choose an age rule", useAge, "retention-age", !state.busy) {useAge=true}
        if(useAge)OutlinedTextField(hours,{hours=it},label={Text("Hours after your Mac confirms all saved audio")},singleLine=true,
            supportingText={Text("Enter a positive whole number. No lifetime is chosen for you.")},keyboardOptions=KeyboardOptions(keyboardType=KeyboardType.Number),
            modifier=Modifier.fillMaxWidth().testTag("retention-hours"),enabled=!state.busy)
        Action("Review rule…","review-retention-rule",state.canReviewPolicy && !state.busy && (!useAge || entered!=null),onClick={send(RetentionAction.ReviewPolicy(if(useAge)entered else null))})
        Text("Saving a rule does not remove anything. To remove eligible phone copies, prepare and confirm a separate list. Downloaded copies from your Mac use their own Remove downloaded copy action.")
        Action("Preview eligible phone copies…","preview-retention-cleanup",state.canPreviewCleanup && !state.busy,outlined=true,onClick={send(RetentionAction.PreviewCleanup)})
        Action("Refresh retention status","refresh-retention",!state.busy,outlined=true,onClick={send(RetentionAction.Load)})
    }
    state.policyPreview?.let {preview ->
        AlertDialog(onDismissRequest={if(!state.busy)send(RetentionAction.CancelPreview)},title={Heading("Save this phone retention rule?")},text={
            Column(Modifier.verticalScroll(rememberScrollState()),verticalArrangement=Arrangement.spacedBy(12.dp)) {
                Text("Current: ${state.policyLabel}")
                Text("New rule: ${preview.label}")
                Text("No audio is removed by Save. Cleanup still needs a fresh list and your separate confirmation. Pinned, queued and incomplete phone recordings stay protected.")
                Text("This review lasts one minute. If the rule changes, review it again.")
            }
        },confirmButton={Action("Save rule","confirm-retention-policy",!state.busy,onClick={send(RetentionAction.SavePolicy(preview.id))})},
            dismissButton={TextButton({send(RetentionAction.CancelPreview)},enabled=!state.busy,modifier=Modifier.heightIn(min=48.dp).testTag("cancel-retention-review")){Text("Cancel")}})
    }
    state.cleanupPreview?.let {preview ->
        AlertDialog(onDismissRequest={if(!state.busy)send(RetentionAction.CancelPreview)},title={Heading("Review phone copies")},text={
            Column(Modifier.verticalScroll(rememberScrollState()),verticalArrangement=Arrangement.spacedBy(12.dp)) {
                Text(preview.policyLabel)
                Text("${preview.items.size} eligible phone ${if(preview.items.size==1)"copy" else "copies"} · ${preview.bytes} bytes of source audio",Modifier.testTag("retention-cleanup-count"))
                Text("Only the copies listed below can be removed. Pinned, pending-delivery, interrupted and incomplete recordings are excluded. New recordings are never added to this reviewed list.")
                if(preview.items.isEmpty())Text("No phone copies are eligible under the current rule.")
                else LazyColumn(Modifier.fillMaxWidth().heightIn(max=300.dp),verticalArrangement=Arrangement.spacedBy(8.dp)) {
                    items(preview.items,key={it.id}) {copy ->Column {
                        Text("${copy.dateLabel} · ${copy.bytes} bytes")
                        Text("ID ${copy.id}")
                        Text("Your Mac's complete receipt: ${copy.receivedLabel}")
                    }}
                }
                preview.unavailableReason?.let {Warning(it)}
                Text("Removing these phone copies cannot be undone. Your Mac's past receipt does not guarantee it still retains playable audio. This action changes neither your Mac nor downloaded host copies.")
                Text("This list lasts one minute. Changes to the rule, recordings, pins or delivery require a new preview. Nothing is cleaned automatically.")
            }
        },confirmButton={Action("Remove these phone copies","confirm-retention-cleanup",!state.busy && preview.canRemove && preview.items.isNotEmpty(),onClick={send(RetentionAction.ConfirmCleanup(preview.id))})},
            dismissButton={TextButton({send(RetentionAction.CancelPreview)},enabled=!state.busy,modifier=Modifier.heightIn(min=48.dp).testTag("cancel-retention-review")){Text("Cancel")}})
    }
}

@Composable
private fun RetentionChoice(label:String,selected:Boolean,tag:String,enabled:Boolean,choose:()->Unit) {
    Row(Modifier.fillMaxWidth().heightIn(min=48.dp).testTag(tag).selectable(selected=selected,enabled=enabled,role=Role.RadioButton,onClick=choose),verticalAlignment=Alignment.CenterVertically,horizontalArrangement=Arrangement.spacedBy(8.dp)) {
        RadioButton(selected,null,enabled=enabled);Text(label,Modifier.padding(vertical=8.dp))
    }
}
