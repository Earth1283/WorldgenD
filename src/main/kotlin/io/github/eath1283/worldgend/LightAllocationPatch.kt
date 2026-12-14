package io.github.eath1283.worldgend

import com.sun.management.ThreadMXBean
import javassist.CtClass
import javassist.expr.ExprEditor
import javassist.expr.MethodCall
import java.lang.management.ManagementFactory
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.atomic.LongAdder

// Diagnostic only. Bracket the map clones, excluding allocations in the caller and counter updates.
internal object LightAllocationPatch {
    private const val OWNER = "io.github.eath1283.worldgend.LightAllocationPatch"
    private val bean = ManagementFactory.getThreadMXBean() as ThreadMXBean
    private val installed = ConcurrentHashMap.newKeySet<String>()
    @Volatile private var active = false

    private enum class Site(val key: String) {
        SKY("sky"), BLOCK("block"), TOP("top"), PAGE("page"), TOP_PAGE("topPage");

        val bytes = LongAdder()
        val copies = LongAdder()
    }

    @JvmStatic
    fun before(): Long =
        if (active && Thread.currentThread().name.startsWith("Worker-Main")) bean.currentThreadAllocatedBytes else -1

    @JvmStatic
    fun after(site: Int, start: Long) {
        if (start < 0) return
        val size = bean.currentThreadAllocatedBytes - start
        val counter = Site.entries[site]
        counter.bytes.add(size)
        counter.copies.increment()
    }

    fun start(loader: ClassLoader) {
        check(bean.isThreadAllocatedMemoryEnabled)
        for (target in listOf(LightPagesPatch.MAP, LightPagesPatch.SKY, LightPagesPatch.BLOCK)) {
            Class.forName(target, false, loader)
            check(target in installed) { "Missing light allocation probe on $target" }
        }
        for (site in Site.entries) {
            site.copies.reset()
            site.bytes.reset()
        }
        active = true
    }

    fun report(): String {
        active = false
        return Site.entries.joinToString(" ", prefix = "lightAllocation ", postfix = "\n") {
            it.key + "Copies=" + it.copies.sum() + " " + it.key + "Bytes=" + it.bytes.sum()
        }
    }

    // Install after LightPagesPatch so we also see its copies of shared pages.
    fun patch(cc: CtClass) {
        val page = cc.name == LightPagesPatch.MAP
        val method = if (page) cc.declaredMethods.singleOrNull { it.name == "orionWritable" }
            else cc.declaredMethods.single { it.name == "copy" && it.returnType == cc }
        val seen = mutableSetOf<Site>()
        val topPage = cc.declaredMethods.singleOrNull { it.name == "orionWriteTop" }
        for (target in listOfNotNull(method, topPage)) target.instrument(object : ExprEditor() {
            override fun edit(call: MethodCall) {
                if (call.methodName != "clone") return
                val site = when (call.className) {
                    "it.unimi.dsi.fastutil.longs.Long2IntOpenHashMap" -> if (target == topPage) Site.TOP_PAGE else Site.TOP
                    "it.unimi.dsi.fastutil.longs.Long2ObjectOpenHashMap" -> when (cc.name) {
                        LightPagesPatch.SKY -> Site.SKY
                        LightPagesPatch.BLOCK -> Site.BLOCK
                        else -> Site.PAGE
                    }
                    else -> error("Unexpected map type " + call.className)
                }
                check(seen.add(site))
                call.replace("{ long start = $OWNER.before(); \$_ = \$proceed(\$\$); $OWNER.after(${site.ordinal}, start); }")
            }
        })
        val expected = when (cc.name) {
            LightPagesPatch.SKY -> if (topPage != null) setOf(Site.SKY, Site.TOP, Site.TOP_PAGE)
                else setOf(Site.SKY, Site.TOP)
            LightPagesPatch.BLOCK -> setOf(Site.BLOCK)
            else -> if (method == null) emptySet() else setOf(Site.PAGE)
        }
        check(seen == expected) { "Unexpected light map clones in ${cc.name}: $seen" }
        installed.add(cc.name)
    }
}
