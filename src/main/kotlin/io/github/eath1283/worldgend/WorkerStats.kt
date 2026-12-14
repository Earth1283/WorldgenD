package io.github.eath1283.worldgend

import com.sun.management.ThreadMXBean
import java.io.File
import java.lang.ref.Reference
import java.lang.management.ManagementFactory
import javax.management.ObjectName

// Take both endpoint snapshots outside the measured interval. A retired worker has no final reading.
internal class WorkerStats {
    private val bean = ManagementFactory.getThreadMXBean() as ThreadMXBean
    private data class Reading(val cpu: Long, val bytes: Long)

    private fun sample(): Map<Long, Reading> {
        val ids = bean.getThreadInfo(bean.allThreadIds).filterNotNull()
            .filter { it.threadName.startsWith("Worker-Main") }.map { it.threadId }.toLongArray()
        val cpu = bean.getThreadCpuTime(ids)
        val bytes = bean.getThreadAllocatedBytes(ids)
        return ids.indices.filter { cpu[it] >= 0 && bytes[it] >= 0 }
            .associate { ids[it] to Reading(cpu[it], bytes[it]) }
    }

    init {
        check(bean.isThreadAllocatedMemoryEnabled && bean.isThreadCpuTimeEnabled)
    }

    private val before = sample()
    private val allocated = bean.totalThreadAllocatedBytes

    fun report(): String {
        val total = bean.totalThreadAllocatedBytes - allocated
        val after = sample()
        val cpu = after.entries.sumOf { (id, r) -> r.cpu - (before[id]?.cpu ?: 0L) }
        val bytes = after.entries.sumOf { (id, r) -> r.bytes - (before[id]?.bytes ?: 0L) }
        return "workerStats workerCpuNs=$cpu workerBytes=$bytes totalBytes=$total " +
            "workerThreads=${after.size} retiredWorkers=${(before.keys - after.keys).size}\n"
    }

    // GC.class_histogram requests a full GC. Keep the server reachable until the census completes.
    fun histogram(path: String, server: Any) {
        val text = ManagementFactory.getPlatformMBeanServer().invoke(
            ObjectName("com.sun.management:type=DiagnosticCommand"), "gcClassHistogram",
            arrayOf<Any>(emptyArray<String>()), arrayOf("[Ljava.lang.String;"),
        )
        Reference.reachabilityFence(server)
        File(path).writeText(text as String)
    }
}
