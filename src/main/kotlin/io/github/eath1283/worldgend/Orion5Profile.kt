package io.github.eath1283.worldgend

// Keep agent and runtime gates in sync. Version suffixes are integers (5.10 follows 5.9).
internal class Orion5Profile(scheduler: String?) {
    private val minor = when (scheduler) {
        "orion5" -> 0
        else -> scheduler?.removePrefix("orion5.")?.toIntOrNull()
            ?.takeIf { it in 1..10 && scheduler == "orion5.$it" } ?: -1
    }
    val enabled = minor >= 0
    val densitySimd = minor == 1 || minor == 2 || minor == 5 || minor == 6
    val improvedNoise = minor == 2 || minor >= 5
    val allocations = minor >= 3
    val c1gc = minor >= 4
    val regionMemo = minor >= 5
    val noiseCell = minor >= 7
    val drainServerTasks = minor >= 8
    val v59 = minor >= 9
    val v510 = minor >= 10
    val maxInFlight = when {
        v59 -> 32
        minor >= 6 -> 16
        else -> 64
    }

    // First sizes with a repeatable benefit at 16 GiB on ParallelGC (#94).
    private fun streamFrom(dimension: WorldgenDimension): Int = when (dimension) {
        WorldgenDimension.OVERWORLD -> 36_864
        WorldgenDimension.NETHER -> 57_600
        WorldgenDimension.END -> 82_944
    }

    fun defaultPressure(chunks: Int, volumeTerrain: Boolean, dimension: WorldgenDimension): Double = when {
        v510 && volumeTerrain && chunks >= streamFrom(dimension) -> 0.0
        minor >= 6 -> 0.3
        minor == 5 -> 0.5
        else -> 0.0
    }

    fun pressure(chunks: Int, volumeTerrain: Boolean, dimension: WorldgenDimension): Double {
        if (minor < 5) return 0.0
        return System.getProperty("orion.c1gc.pressure")?.toDouble()
            ?: defaultPressure(chunks, volumeTerrain, dimension)
    }

    companion object {
        val current = Orion5Profile(System.getProperty("scheduler"))
    }
}
