package io.github.eath1283.worldgend

internal enum class WorldgenDimension(val path: String) {
    OVERWORLD("overworld"),
    NETHER("the_nether"),
    END("the_end");

    fun key(mc: Mc) = mc.staticField(mc.c("net.minecraft.world.level.Level"), name)!!

    companion object {
        fun selected(): WorldgenDimension {
            val path = System.getProperty("worldgen.dimension", "overworld").removePrefix("minecraft:")
            return entries.singleOrNull { it.path == path }
                ?: error("Unknown worldgen.dimension '$path', expected overworld, the_nether or the_end")
        }
    }
}
