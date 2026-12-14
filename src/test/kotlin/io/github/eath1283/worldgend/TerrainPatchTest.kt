package io.github.eath1283.worldgend

import org.junit.jupiter.api.Assumptions.assumeTrue
import java.io.File
import java.net.JarURLConnection
import java.net.URLClassLoader
import java.security.CodeSource
import java.util.Random
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue
import kotlin.test.fail

class TerrainPatchTest {
    private val levelgen = "net.minecraft.world.level.levelgen"
    private val density = "$levelgen.densityfunction"

    private inner class Sampler(loader: ClassLoader, smear: Boolean) {
        private val random = loader.loadClass("net.minecraft.util.RandomSource")
        private val perlin = loader.loadClass("$levelgen.synth." + if (smear) "SmearedPerlinNoise" else "PerlinNoise")
        private val buffer = loader.loadClass("$density.DensityBuffer")
        private val volume = loader.loadClass("$density.DensityVolume")
        private val newVolume = volume.constructors.single { it.parameterCount == 9 }
        private val newBuffer = buffer.getMethod("createUnpooled", Int::class.javaPrimitiveType)
        private val values = buffer.getDeclaredField("values").apply { isAccessible = true }
        private val add = perlin.getDeclaredMethod(
            "addToVolume", buffer, volume, Double::class.javaPrimitiveType,
            Double::class.javaPrimitiveType, Float::class.javaPrimitiveType,
        )
        private val constructor = perlin.constructors.single()

        fun octave(seed: Long, fudge: Double): Any {
            val source = random.getMethod("create", Long::class.javaPrimitiveType).invoke(null, seed)
            return if (constructor.parameterCount == 1) constructor.newInstance(source)
            else constructor.newInstance(source, fudge)
        }

        fun sample(octave: Any, shape: IntArray, xz: Double, y: Double, amplitude: Float): FloatArray {
            val v = newVolume.newInstance(*shape.toTypedArray())
            val b = newBuffer.invoke(null, shape[0] * shape[1] * shape[2])
            val result = values.get(b) as FloatArray
            for (i in result.indices) result[i] = if (i % 3 == 0) -0.0f else (i % 7) * 0.125f
            add.invoke(octave, b, v, xz, y, amplitude)
            return result
        }
    }

    private fun checkCacheRelease(loader: ClassLoader) {
        val context = loader.loadClass(DensityPoolPatch.CONTEXT)
        val poolType = loader.loadClass("$density.DensityBufferPool")
        val pool = poolType.getConstructor(Int::class.javaPrimitiveType).newInstance(3)
        val builder = context.getMethod("builder").invoke(null)
        builder.javaClass.getMethod("enableCaches").invoke(builder)
        val owner = builder.javaClass.getMethod("build").invoke(builder)
        val get = context.getDeclaredMethod("getCacheCell", Int::class.javaPrimitiveType).apply { isAccessible = true }
        for (i in listOf(0, 32)) {
            val cell = get.invoke(owner, i)
            val buffer = poolType.getMethod("acquire", Int::class.javaPrimitiveType).invoke(pool, 32)
            cell.javaClass.getDeclaredField("buffer").apply { isAccessible = true }.set(cell, buffer)
        }
        repeat(2) { context.getMethod("orionReleaseCaches").invoke(owner) }
        assertEquals(2, poolType.getDeclaredMethod("size").apply { isAccessible = true }.invoke(pool))
    }

    private fun withServer(test: (ClassLoader, ClassLoader) -> Unit) {
        val jarName = "mojang-26-3-server.jar"
        val jar = listOf(File("servers", jarName), File("../mojang", jarName)).firstOrNull { it.isFile }
        assumeTrue(jar != null, "Requires the official 26.3 server bundle")
        val runtime = ServerRuntime.discover(File("build/test-servers"), jar!!)
        val urls = (runtime.classpath + runtime.jar).map { it.toURI().toURL() }.toTypedArray()
        val patched = object : URLClassLoader(urls, javaClass.classLoader) {
            override fun findClass(name: String): Class<*> {
                val internal = name.replace('.', '/')
                if (!TerrainPatch.targets(name)) return super.findClass(name)
                val file = findResource("$internal.class") ?: return super.findClass(name)
                val entry = file.openConnection() as JarURLConnection
                val bytes = entry.inputStream.use { it.readBytes() }
                val changed = TerrainPatch.transform(this, internal, null, null, bytes)
                    ?: TerrainPatch.errorMissing(name)
                // Preserve the bundle's package signers as instrumentation does on the server.
                val source = CodeSource(entry.jarFileURL, entry.jarEntry.codeSigners)
                return defineClass(name, changed, 0, changed.size, source)
            }
        }
        URLClassLoader(urls, javaClass.classLoader).use { vanilla ->
            patched.use {
                TerrainPatch.requireInstalled(patched)
                test(vanilla, patched)
            }
        }
    }

    @Test
    fun firstGradientDrawMatchesTheServer() = withServer { _, loader ->
        val factory = loader.loadClass(GradientPatch.FACTORY)
        val ctor = factory.getConstructor(Long::class.javaPrimitiveType, Long::class.javaPrimitiveType)
        val ints = Array(3) { Int::class.javaPrimitiveType }
        val at = factory.getMethod("at", *ints)
        val fast = factory.getMethod("orionFirstFloat", *ints)
        val next = loader.loadClass("net.minecraft.util.RandomSource").getMethod("nextFloat")
        val rng = Random(2497)
        repeat(18) { seed ->
            val instance = if (seed == 0) ctor.newInstance(0L, 0L)
                else ctor.newInstance(rng.nextLong(), rng.nextLong())
            repeat(1024) { i ->
                val x = if (i == 0) 0 else rng.nextInt()
                val z = if (i == 0) 0 else rng.nextInt()
                val y = if (i == 0) 0 else rng.nextInt(4096) - 2048
                val original = next.invoke(at.invoke(instance, x, y, z)) as Float
                val actual = fast.invoke(instance, x, y, z) as Float
                assertEquals(original.toRawBits(), actual.toRawBits())
            }
        }
    }

    @Test
    fun cellAndStructureDensity() = withServer(DensityPatchTest::compare)

    @Test
    fun chunkCloseReleasesDensityCache() = withServer { _, patched -> checkCacheRelease(patched) }

    @Test
    fun skyColumnsKeepTheirOwnDefaultAndDetachOnWrite() = withServer { _, loader ->
        loader.loadClass(SkyColumnsPatch.STORAGE).declaredMethods
        val sky = loader.loadClass(LightPagesPatch.SKY)
        val ctor = sky.constructors.single().apply { isAccessible = true }
        val table = ctor.parameterTypes[1]
        val fallback = sky.getDeclaredField("topSections").apply { isAccessible = true }
        val lowest = sky.getDeclaredField("currentLowestY").apply { isAccessible = true }
        val setDefault = table.getMethod("defaultReturnValue", Int::class.java)
        val put = table.getMethod("put", Long::class.java, Int::class.java)
        val remove = table.getMethod("remove", Long::class.java)
        val read = sky.getMethod("orionReadTop", Long::class.java).apply { isAccessible = true }
        val write = sky.getMethod("orionWriteTop", Long::class.java).apply { isAccessible = true }
        val copy = sky.getMethod("copy").apply { isAccessible = true }
        val rng = Random(95234)
        val keys = LongArray(128) { ((it - 63L) shl 42) or ((it * 73L) shl 20) }
        for (prefilled in listOf(false, true)) {
            val tops = table.getConstructor().newInstance()
            val expected = mutableMapOf<Long, Int>()
            if (prefilled) {
                put.invoke(tops, 0L, 5)
                expected[0L] = 5
            }
            val source = ctor.newInstance(ctor.parameterTypes[0].getConstructor().newInstance(), tops, 0)
            val maps = mutableListOf(source to expected)
            repeat(1500) { n ->
                val (map, values) = maps[rng.nextInt(maps.size)]
                val key = if (n % 5 == 0) 0L else keys[rng.nextInt(keys.size)]
                when (rng.nextInt(6)) {
                    0 -> {
                        if (maps.size >= 8) maps.removeAt(0)
                        maps.add(copy.invoke(map) to values.toMutableMap())
                    }
                    1 -> {
                        val min = rng.nextInt(-100, 0)
                        setDefault.invoke(fallback.get(map), min)
                        lowest.setInt(map, min)
                    }
                    2 -> assertEquals(values.remove(key) ?: lowest.getInt(map),
                        remove.invoke(write.invoke(map, key), key))
                    else -> {
                        val y = rng.nextInt(-4, 21)
                        assertEquals(values.put(key, y) ?: lowest.getInt(map),
                            put.invoke(write.invoke(map, key), key, y))
                    }
                }
                for ((snapshot, reference) in maps)
                    assertEquals(reference[key] ?: lowest.getInt(snapshot), read.invoke(snapshot, key))
            }
            for ((snapshot, reference) in maps) for (key in keys)
                assertEquals(reference[key] ?: lowest.getInt(snapshot), read.invoke(snapshot, key))
        }
    }

    @Test
    fun skyAndBlockSnapshotsStayIsolated() = withServer { _, patched -> checkLightSnapshots(patched) }

    private fun checkLightSnapshots(loader: ClassLoader) {
        val data = loader.loadClass("net.minecraft.world.level.chunk.DataLayer")
        val base = loader.loadClass(LightPagesPatch.MAP)
        val get = base.getMethod("getLayer", Long::class.java)
        val put = base.getMethod("setLayer", Long::class.java, data)
        val remove = base.getMethod("removeLayer", Long::class.java)
        val copyLayer = base.getMethod("copyDataLayer", Long::class.java)
        val has = base.getMethod("hasLayer", Long::class.java)
        val copy = base.getMethod("copy")
        val disable = base.getMethod("disableCache")
        val keys = LongArray(128) { index ->
            ((index / 16L - 4) shl 42) or (((index % 8L) - 4) and 0xfffffL) or
                ((index / 8L) shl 20)
        }
        for (target in listOf(LightPagesPatch.BLOCK, LightPagesPatch.SKY)) {
            val ctor = loader.loadClass(target).constructors.single().apply { isAccessible = true }
            val original = ctor.newInstance(*ctor.parameterTypes.map {
                if (it == Int::class.java) -4 else it.getConstructor().newInstance()
            }.toTypedArray())
            disable.invoke(original)
            val copies = mutableListOf(original to mutableMapOf<Long, Any>())
            val rng = Random(7281)
            repeat(2500) { step ->
                val (source, expected) = copies[rng.nextInt(copies.size)]
                val key = keys[rng.nextInt(keys.size)]
                when (rng.nextInt(6)) {
                    0 -> {
                        val clone = copy.invoke(source)
                        disable.invoke(clone)
                        if (copies.size == 8) copies.removeAt(rng.nextInt(copies.size))
                        copies += clone to expected.toMutableMap()
                    }
                    1 -> assertEquals(expected.remove(key), remove.invoke(source, key))
                    2 -> if (key in expected) {
                        val layer = copyLayer.invoke(source, key)
                        assertTrue(layer !== expected.put(key, layer))
                    }
                    else -> {
                        val layer = data.getConstructor(Int::class.java).newInstance(step and 15)
                        put.invoke(source, key, layer)
                        expected[key] = layer
                    }
                }
                for ((map, reference) in copies) {
                    assertEquals(key in reference, has.invoke(map, key))
                    assertTrue(get.invoke(map, key) === reference[key])
                }
            }
            for ((map, expected) in copies) for (key in keys) {
                assertTrue(get.invoke(map, key) === expected[key])
            }
        }
    }

    @Test
    fun volumeAdditionMatchesUnmodifiedServer() = withServer { vanilla, patched ->
        val rng = Random(72931)
        var comparisons = 0
        for (smear in listOf(false, true)) {
            val before = Sampler(vanilla, smear)
            val after = Sampler(patched, smear)
            val scales = doubleArrayOf(0.0, -0.125, 0.001, 1.0 / 128, 0.5, 1.0, 53.0, 684.412)
            repeat(8) { seed ->
                val fudge = 0.125 * (seed + 1)
                val a = before.octave(seed.toLong(), fudge)
                val b = after.octave(seed.toLong(), fudge)
                repeat(64) { n ->
                    val x = when (n % 4) {
                        0 -> 1 shl 24
                        1 -> -(1 shl 24)
                        else -> rng.nextInt(60_000_000) - 30_000_000
                    }
                    val sizes = intArrayOf(1, 2, 7, 49, 96, 384, 17, 73)
                    val shape = intArrayOf(1 + rng.nextInt(9), sizes[n % 8], 1 + rng.nextInt(9),
                        x, -64 + rng.nextInt(41), -x, 1 + rng.nextInt(4), 1 + rng.nextInt(8), 1 + rng.nextInt(4))
                    val xz = scales[rng.nextInt(scales.size)]
                    val y = scales[n / 8]
                    val amplitude = (rng.nextFloat() - 0.5f) * 4
                    val expected = before.sample(a, shape, xz, y, amplitude)
                    val actual = after.sample(b, shape, xz, y, amplitude)
                    assertEquals(expected.size, actual.size)
                    for (i in expected.indices) {
                        if (expected[i].toRawBits() != actual[i].toRawBits()) {
                            fail("smear=$smear seed=$seed case=$n index=$i: ${expected[i]} vs ${actual[i]}")
                        }
                    }
                    comparisons += actual.size
                }
            }
        }
        assertTrue(comparisons > 1_000_000)
    }
}
