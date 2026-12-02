package io.github.pablocollantes.releasethebee.store
import org.json.JSONObject
import org.json.JSONArray

/** Removes a recording from migration snapshots as well as the visible cache. */
object CacheRedaction {
    fun remove(text:String,ids:Collection<String>):String {
        val value=JSONObject(text);val entries=value.optJSONArray("entries") ?: JSONArray()
        value.put("entries",JSONArray().apply {for(i in 0 until entries.length()) {val e=entries.getJSONObject(i);if(e.optString("id") !in ids)put(e)}})
        value.optJSONObject("pending")?.let {p -> ids.forEach {p.remove(it)}}
        return value.toString()
    }
}
