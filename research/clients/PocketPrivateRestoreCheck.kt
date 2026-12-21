package org.amadeus.pocket

/** A host lifecycle fixture calls the same Kotlin functions as PocketActivity.
 *  Its saved-state map is deliberately incapable of holding conversation text. */
fun main() {
    val fresh = PocketPrivateRestore.restore(null)
    var checks=0
    fun expect(note:String,ok:Boolean) { check(ok) { note }; checks++ }
    expect("true launch has current normal default",!fresh)
    expect("legacy Bundle without flag uses normal default",!PocketPrivateRestore.restore { false })
    val normalJournal=listOf("synthetic ordinary turn")
    var calls=0
    fun read():List<String> { calls++; return normalJournal }
    expect("normal reads only assigned journal",PocketPrivateRestore.rows(fresh,::read)==normalJournal && calls==1)

    val privateJournal=mutableListOf("synthetic private reply")
    var privateDraft="synthetic unsent private input"
    val unrelatedSaved=mutableMapOf("unrelated_test_key" to false)
    var writes=0
    PocketPrivateRestore.save(true) { key,value -> writes++; unrelatedSaved[key]=value }
    expect("exactly one boolean saved beside unrelated state",writes==1 && unrelatedSaved.size==2)
    expect("ordinary journal not read if private reader would fail",PocketPrivateRestore.rows<String>(true) { error("no ordinary read") }.isEmpty())

    val before=unrelatedSaved.toMap()
    privateJournal.clear(); privateDraft=""
    val resumed=PocketPrivateRestore.restore { before[it] ?: false }
    expect("activity reconstruction preserves private shell",resumed)
    expect("task reconstruction doesn't expose ordinary journal",PocketPrivateRestore.rows(resumed,::read).isEmpty() && calls==1)
    expect("pause/purge has no saved draft or reply payload",privateDraft.isEmpty() && privateJournal.isEmpty() && before.values.count { it }==1)
    expect("normal view requires explicit mode switch after recreation",PocketPrivateRestore.rows(!resumed,::read)==normalJournal && calls==2)
    expect("mode status while model preparing",PocketPrivateRestore.privateStatus(false,false).startsWith("私密"))
    expect("mode status while generating",PocketPrivateRestore.privateStatus(true,true).startsWith("私密"))
    expect("mode status idle",PocketPrivateRestore.privateStatus(true,false).contains("离开页面即清空"))
    expect("mode status never claims saving",listOf(Pair(false,false),Pair(true,true),Pair(true,false)).all {
        PocketPrivateRestore.privateStatus(it.first,it.second).contains("不写入记录")
    })
    PocketPrivateRestore.save(false) { key,value -> unrelatedSaved[key]=value }
    expect("reused saved state does not leave stale mode",!PocketPrivateRestore.restore { unrelatedSaved[it] ?: false })

    repeat(32) { task ->
        for (picked in listOf(false,true)) {
            val bundle=mutableMapOf("independent_flag" to (task%2==0))
            PocketPrivateRestore.save(picked) { key,value -> bundle[key]=value }
            var diskReads=0
            val restoredPrivate=PocketPrivateRestore.restore { bundle[it] ?: false }
            val rows=PocketPrivateRestore.rows(restoredPrivate) { diskReads++; listOf(task) }
            expect("task $task privacy and read boundary",restoredPrivate==picked &&
                (if(picked) rows.isEmpty() && diskReads==0 else rows==listOf(task) && diskReads==1))
        }
    }
    println("Pocket private restore: $checks checks passed with production policy (64 restoration permutations).")
}
