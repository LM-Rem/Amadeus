package org.amadeus.pocket

import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.AtomicFile
import org.json.JSONObject
import java.io.File
import java.security.KeyStore
import java.time.LocalDate
import java.util.UUID
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

internal data class AgendaItem(val key:String,val revision:Long,val original:String,val marker:String?,
                               val binding:String?=null)
internal data class AgendaDraft(val source:AgendaItem,val due:String,val id:String,val sent:Boolean=false,
                                val blocked:Boolean=false,val reason:String?=null) {
    init {
        require(reason==null || validReason(reason))
        require(source.marker?.matches(Regex("[0-9a-f]{64}")) == true) }
    fun payload()=JSONObject().put("key",source.key).put("revision",source.revision)
        .put("original",source.original).put("due",due).put("source",source.marker)
        .apply { reason?.let { put("reason",it) } }
    fun probe()=JSONObject().put("revision",source.revision).put("source",source.marker)
        .put("binding",requireNotNull(source.binding)).put("operation",id)
    companion object {
        fun validReason(text:String) = text.isNotBlank() && text==text.trim() &&
            java.text.Normalizer.isNormalized(text,java.text.Normalizer.Form.NFKC) &&
            text.matches(Regex("""[\p{L}\p{N}_ -]{1,60}""")) &&
            !Regex("如果|假如|可能|也许|要是|是不是|不确定|好像|据说").containsMatchIn(text)
        fun new(source:AgendaItem)=AgendaDraft(source,source.original,UUID.randomUUID().toString().replace("-",""))
        fun date(text:String):String? = runCatching {
            text.takeIf { it.matches(Regex("[0-9]{4}-[0-9]{2}-[0-9]{2}")) }
                ?.let { LocalDate.parse(it).toString() }
        }.getOrNull()
    }
}

internal class AgendaDraftStore(dir:File) {
    private val file=AtomicFile(File(dir,"agenda-draft.ama"))
    private val alias="amadeus.pocket.agenda-draft.1"
    private fun key(create:Boolean):SecretKey {
        val keys=KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (keys.getKey(alias,null) as? SecretKey)?.let { return it }
        check(create)
        val generator=KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES,"AndroidKeyStore")
        generator.init(KeyGenParameterSpec.Builder(alias,KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
            .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).build())
        return generator.generateKey()
    }
    fun read():AgendaDraft? {
        if (!file.baseFile.exists() && !File(file.baseFile.path+".bak").exists()) {
            check(!File(file.baseFile.path+".new").exists())
            check(file.baseFile.parentFile?.list()?.none { it==file.baseFile.name || it==file.baseFile.name+".bak" || it==file.baseFile.name+".new" }==true)
            return null
        }
        val data=file.openRead().use { stream ->
            val buffer=ByteArray(4097)
            var used=0
            while(used<buffer.size) {
                val n=stream.read(buffer,used,buffer.size-used)
                if(n<=0) break
                used+=n
            }
            buffer.copyOf(used)
        }
        check(data.size in 29..4096)
        val cipher=Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.DECRYPT_MODE,key(false),GCMParameterSpec(128,data,0,12))
        val row=JSONObject(String(cipher.doFinal(data,12,data.size-12),Charsets.UTF_8))
        val binding=row.optString("binding").takeIf { it.matches(Regex("[0-9a-f]{64}")) }
        return AgendaDraft(AgendaItem(row.getString("key"),row.getLong("revision"),row.getString("original"),row.getString("source"),binding),
            row.getString("due"),row.getString("id"),row.getBoolean("sent"),row.getBoolean("blocked"),
            if(row.has("reason")) row.get("reason") as String else null)
    }
    fun save(draft:AgendaDraft) {
        val cipher=Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE,key(true))
        val data=draft.payload().put("id",draft.id).put("sent",draft.sent).put("blocked",draft.blocked)
        draft.source.binding?.let { data.put("binding",it) }
        val body=cipher.doFinal(data.toString().toByteArray(Charsets.UTF_8))
        check(cipher.iv.size==12 && body.size+12<=4096)
        val out=file.startWrite()
        try {
            out.write(cipher.iv); out.write(body); file.finishWrite(out)
        } catch (e:Exception) { file.failWrite(out); throw e }
    }
    fun clear() {
        file.delete()
        check(read()==null)
        KeyStore.getInstance("AndroidKeyStore").apply { load(null); deleteEntry(alias) }
    }
}
