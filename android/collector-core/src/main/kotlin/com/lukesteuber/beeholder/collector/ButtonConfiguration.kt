package com.lukesteuber.beeholder.collector

import io.github.pablocollantes.releasethebee.service.Recorder
import java.io.IOException

/** Immutable local assignments. Uses the collector's existing preference keys. */
data class ButtonConfiguration(
    val doublePress: Recorder.Action = Recorder.Action.COMMAND,
    val hold: Recorder.Action = Recorder.Action.COMMAND,
    val commandMaxSeconds: Int = 30,
) {
    init { require(commandMaxSeconds in 5..300) { "Short note limit must be between 5 and 300 seconds" } }

    class PersistenceUncertain : IOException("Button settings could not be saved or restored. Retry saving before connecting Bee.")

    fun preferenceValues(): Map<String, Any> = mapOf(
        "double_press" to doublePress.name, "hold" to hold.name, "command_max_s" to commandMaxSeconds)

    companion object {
        /** SharedPreferences can change its in-memory map even when commit returns false. */
        fun saveWithRollback(desired: ButtonConfiguration, read: () -> ButtonConfiguration,
            commit: (ButtonConfiguration) -> Boolean): Boolean {
            val previous=try { read() } catch (_:Exception) { throw PersistenceUncertain() }
            val saved=try { commit(desired) } catch (_:Exception) { false }
            if(saved)return true
            val restored=try { commit(previous) } catch (_:Exception) { false }
            if(!restored)throw PersistenceUncertain()
            return false
        }

        /** Missing fields retain legacy defaults; malformed action values disable that app action. */
        fun fromPreferences(values: Map<String, *>): ButtonConfiguration {
            fun action(key: String): Recorder.Action = if(!values.containsKey(key)) Recorder.Action.COMMAND else (values[key] as? String)?.let {
                runCatching { Recorder.Action.valueOf(it) }.getOrNull()
            } ?: Recorder.Action.NOTHING
            return ButtonConfiguration(action("double_press"), action("hold"),
                (values["command_max_s"] as? Int)?.takeIf { it in 5..300 } ?: 30)
        }
    }
}
