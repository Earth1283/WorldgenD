package io.github.eath1283.worldgend

import java.util.Random
import kotlin.test.assertContentEquals

internal object DensityPatchTest {
    private const val GEN = "net.minecraft.world.level.levelgen"
    private const val DENSITY = "$GEN.densityfunction"

    private class Sampling(loader: ClassLoader) {
        private val bufferType = loader.loadClass("$DENSITY.DensityBuffer")
        private val newBuffer = bufferType.getMethod("createUnpooled", Int::class.java)
        private val values = bufferType.getDeclaredField("values").apply { isAccessible = true }
        private val newVolume = loader.loadClass("$DENSITY.DensityVolume").constructors.single { it.parameterCount == 9 }
        private val rect = loader.loadClass("$GEN.structure.BoundingBox").constructors.single { it.parameterCount == 6 }
        private val adjust = loader.loadClass("$GEN.structure.TerrainAdjustment").enumConstants
        private val beard = loader.loadClass(StructureDensityPatch.TARGET)
        private val junction = loader.loadClass("$GEN.structure.pools.JigsawJunction").constructors.single()
        private val rigid = loader.loadClass("$GEN.Beardifier\$Rigid").constructors.single()
        private val sampler = loader.loadClass(CellPatch.TARGET)
        private val interp = sampler.declaredConstructors.single().apply { isAccessible = true }
        private val fill = sampler.declaredMethods.single { it.name == "fillCell" }.apply { isAccessible = true }

        fun shapes(seed: Long): FloatArray {
            val r = Random(seed)
            fun coord() = r.nextInt(80) - 40
            val pieces = List(11) {
                val x = coord()
                val y = coord()
                val z = coord()
                val box = rect.newInstance(x, y, z, x + r.nextInt(40), y + r.nextInt(28), z + r.nextInt(40))
                rigid.newInstance(box, adjust[it % adjust.size], r.nextInt(20) - 10)
            }
            val joins = List(10) { junction.newInstance(coord(), coord(), coord(), 0, null) }
            val source = beard.constructors.single().newInstance(pieces, joins, rect.newInstance(-25, -24, -23, 28, 32, 24))
            val step = 1 + if (seed % 5 == 0L) 1 else 0
            val size = 18 * 54 * 16
            val vol = newVolume.newInstance(18, 54, 16, coord(), -28, coord(), step, step, step)
            val buffer = newBuffer.invoke(null, size)
            (values.get(buffer) as FloatArray).fill(Float.NaN)
            beard.declaredMethods.single { it.name == "sampleVolume" }.invoke(source, null, buffer, vol)
            return values.get(buffer) as FloatArray
        }

        fun cells(seed: Long): FloatArray {
            val r = Random(seed)
            val buffer = newBuffer.invoke(null, 8 * 36 * 8)
            val volume = newVolume.newInstance(8, 36, 8, -4, -16, -8, 1, 1, 1)
            val cells = newVolume.newInstance(3, 6, 3, -4, -16, -8, 4, 8, 4)
            val source = interp.newInstance(null, 4, 8, .25f, .125f)
            for (z in 0..1) for (x in 0..1) for (y in 0..4) {
                val corners = Array(8) { if (r.nextInt(5) == 0) -0f else (r.nextFloat() - 0.5f) * 1e5f }
                fill.invoke(source, buffer, volume, cells, x, y, z, *corners)
            }
            return values.get(buffer) as FloatArray
        }
    }

    fun compare(vanilla: ClassLoader, patched: ClassLoader) {
        val original = Sampling(vanilla)
        val changed = Sampling(patched)
        for (seed in 0L until 64L) {
            assertContentEquals(original.shapes(seed), changed.shapes(seed), "structures at $seed")
            assertContentEquals(original.cells(seed), changed.cells(seed), "interpolation at $seed")
        }
    }
}
