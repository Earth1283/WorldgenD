package io.github.eath1283.worldgend

import javassist.CtClass
import javassist.expr.ExprEditor
import javassist.expr.MethodCall
import java.util.concurrent.CompletableFuture
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.atomic.AtomicInteger

internal object PoiWrites {
    const val SECTIONS = "net.minecraft.world.level.chunk.storage.SectionStorage"
    private const val REGIONS = "net.minecraft.world.level.chunk.storage.SimpleRegionStorage"
    private const val POI = "net.minecraft.world.entity.ai.village.poi.PoiManager"

    val verify = java.lang.Boolean.getBoolean("worldgen.verifyPoiWrites")
    private val probe = Probe()
    @Volatile private var installed = false

    class Probe {
        private val active = ConcurrentHashMap.newKeySet<CompletableFuture<*>>()
        private val submitted = AtomicInteger()

        fun watch(future: CompletableFuture<*>) {
            submitted.incrementAndGet()
            active.add(future)
            future.whenComplete { _, error ->
                // Retain failures so the verifier sees them regardless of callback order.
                if (error == null) active.remove(future)
            }
        }

        fun pending() = active.count { !it.isDone }

        fun checkComplete(): Int {
            for (write in active) {
                check(write.isDone) { "POI write still pending after synchronization" }
                write.join()
            }
            return submitted.get()
        }
    }

    @JvmStatic
    fun watch(future: CompletableFuture<*>) = probe.watch(future)

    fun patch(cc: CtClass) {
        var sites = 0
        cc.instrument(object : ExprEditor() {
            override fun edit(m: MethodCall) {
                if (m.className != REGIONS || m.methodName != "write") return
                m.replace("""{
                    ${'$'}_ = ${'$'}proceed(${'$'}${'$'});
                    if (this instanceof $POI) io.github.eath1283.worldgend.PoiWrites.watch(${'$'}_);
                }""")
                sites++
            }
        })
        check(sites == 1) { "Expected one POI store, saw $sites" }
        installed = true
    }

    // ChunkMap waits for chunk storage. Its POI manager writes through a separate IOWorker.
    fun synchronize(mc: Mc, server: Any): String {
        val start = System.nanoTime()
        if (verify) check(installed) { "POI write probe not installed" }
        val pending = probe.pending()
        val levels = mc.publicMethod(mc.c("net.minecraft.server.MinecraftServer"), "getAllLevels")
            .call(server) as Iterable<*>
        val getPoi = mc.publicMethod(mc.c("net.minecraft.server.level.ServerLevel"), "getPoiManager")
        val storage = mc.c(SECTIONS).getDeclaredField("simpleRegionStorage").apply { isAccessible = true }
        val sync = mc.publicMethod(mc.c(REGIONS), "synchronize", Boolean::class.javaPrimitiveType!!)
        val barriers = levels.map { level ->
            sync.call(storage.get(getPoi.call(level)), true) as CompletableFuture<*>
        }
        CompletableFuture.allOf(*barriers.toTypedArray()).join()
        val ms = (System.nanoTime() - start) / 1_000_000
        val report = "poiLevels=${barriers.size} poiSyncMs=$ms"
        if (!verify) return report
        return "$report poiWrites=${probe.checkComplete()} poiPendingBefore=$pending poiPendingAfter=0"
    }
}
