package io.github.eath1283.worldgend

import java.util.IdentityHashMap
import java.util.concurrent.atomic.LongAdder

// Rules are visited in reverse. Earlier guaranteed outcomes overwrite later ones.
// null means "leave this block alone". The plan itself means "ask vanilla".
internal class MaterialPlan(private val minY: Int, sizeY: Int) : AutoCloseable {
    private val outcomes = arrayOfNulls<Any>(sizeY)
    private val densities = ArrayList<FloatArray>(2)
    @JvmField val buffers = IdentityHashMap<Any, AutoCloseable>()
    @JvmField val getters = IdentityHashMap<Any, Any>()
    @JvmField var surface = false

    fun vertical(below: Int, above: Int, state: Any) {
        for (i in outcomes.indices) {
            val y = minY + i
            if (y <= below) outcomes[i] = state
            else if (y < above) outcomes[i] = this
        }
    }

    fun ore(values: FloatArray) {
        densities.add(values)
    }

    fun choose(column: Int, y: Int): Any? {
        val dy = y - minY
        if (column < 0 || dy !in outcomes.indices) return this
        for (i in densities.indices) {
            // NaN must take the same path as a positive density.
            if (!(densities[i][column + dy] <= 0.0f)) return this
        }
        return outcomes[dy]
    }

    override fun close() {
        buffers.values.forEach { it.close() }
    }

    companion object {
        @JvmField val verified = LongAdder()
    }
}
