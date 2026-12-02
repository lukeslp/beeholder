package com.lukesteuber.beeholder.nativehost

import org.json.JSONArray
import org.json.JSONObject
import java.io.InputStream
import java.nio.ByteBuffer
import java.nio.charset.CodingErrorAction

/** Strict bounded JSON: Android's default parser accepts duplicate/lenient keys. */
internal object NativeHostJson {
    fun read(input:InputStream,limit:Int):JSONObject {
        val bytes=input.readNBytes(limit+1)
        require(bytes.size<=limit) {"Native reader document exceeds its bound"}
        val decoder=Charsets.UTF_8.newDecoder().onMalformedInput(CodingErrorAction.REPORT).onUnmappableCharacter(CodingErrorAction.REPORT)
        return parse(decoder.decode(ByteBuffer.wrap(bytes)).toString())
    }
    fun parse(text:String):JSONObject=Parser(text).document()
    private class Parser(private val text:String) {
        private var at=0
        private fun space(){while(at<text.length && text[at] in " \r\n\t")at++}
        private fun take(c:Char){space();require(at<text.length && text[at++]==c) {"Invalid native reader JSON"}}
        fun document():JSONObject {val result=value(0);space();require(at==text.length && result is JSONObject);return result}
        private fun value(depth:Int):Any {
            require(depth<=16);space();require(at<text.length)
            return when(text[at]) {
                '{' -> {at++;val result=JSONObject();val keys=HashSet<String>();space()
                    if(at<text.length && text[at]=='}'){at++;result} else {
                        while(true) {space();val key=string();require(keys.add(key) && keys.size<=256) {"Duplicate or excessive JSON keys"};take(':');result.put(key,value(depth+1));space();require(at<text.length);if(text[at++]=='}')break;require(text[at-1]==',')}
                        result
                    }}
                '[' -> {at++;val result=JSONArray();space();if(at<text.length && text[at]==']'){at++;result} else {
                    while(true) {require(result.length()<10000);result.put(value(depth+1));space();require(at<text.length);if(text[at++]==']')break;require(text[at-1]==',')};result
                }}
                '"' -> string()
                't' -> {literal("true");true}
                'f' -> {literal("false");false}
                'n' -> {literal("null");JSONObject.NULL}
                else -> number()
            }
        }
        private fun literal(word:String){require(text.startsWith(word,at));at+=word.length}
        private fun number():Number {
            val start=at
            while(at<text.length && text[at] in "-+0123456789.eE")at++
            val raw=text.substring(start,at)
            require(raw.matches(Regex("-?(0|[1-9][0-9]*)(\\.[0-9]+)?([eE][+-]?[0-9]+)?")))
            return if(raw.any {it in ".eE"})raw.toDouble().also {require(it.isFinite())} else raw.toLong()
        }
        private fun string():String {
            require(at<text.length && text[at++]=='"');val out=StringBuilder()
            while(at<text.length) {
                val c=text[at++]
                if(c=='"') {val result=out.toString();var i=0;while(i<result.length) {val v=result[i++];if(v.isHighSurrogate()){require(i<result.length && result[i++].isLowSurrogate())} else require(!v.isLowSurrogate())};return result}
                require(c>=' ')
                if(c!='\\')out.append(c) else {
                    require(at<text.length)
                    when(val e=text[at++]) {
                        '"','\\','/' -> out.append(e)
                        'b' -> out.append('\b');'f' -> out.append('\u000c');'n' -> out.append('\n');'r' -> out.append('\r');'t' -> out.append('\t')
                        'u' -> {require(at+4<=text.length);out.append(text.substring(at,at+4).toInt(16).toChar());at+=4}
                        else -> error("Invalid JSON escape")
                    }
                }
            }
            error("Unterminated JSON string")
        }
    }
}
internal fun JSONObject.text(name:String,max:Int=4096):String=(get(name) as? String ?: error("Invalid $name")).also {require(it.length<=max)}
internal fun JSONObject.optionalText(name:String,max:Int=4096):String?=if(!has(name)||isNull(name))null else text(name,max)
internal fun JSONObject.integer(name:String):Long=(get(name) as? Number ?: error("Invalid $name")).let {n ->val v=n.toLong();require(n.toDouble()==v.toDouble());v}
internal fun JSONObject.flag(name:String):Boolean=get(name) as? Boolean ?: error("Invalid $name")
internal fun JSONObject.optionalFlag(name:String):Boolean?=if(!has(name)||isNull(name))null else flag(name)
internal fun validHash(value:String)=value.matches(Regex("[0-9a-f]{64}"))
