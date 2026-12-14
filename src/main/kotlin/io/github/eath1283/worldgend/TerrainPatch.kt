package io.github.eath1283.worldgend

import javassist.ClassPool
import javassist.CtClass
import javassist.CtField
import javassist.CtNewMethod
import javassist.LoaderClassPath
import javassist.Modifier
import java.lang.instrument.ClassFileTransformer
import java.lang.instrument.Instrumentation
import java.security.ProtectionDomain
import java.util.concurrent.ConcurrentHashMap

/** Patches specific to the volume-based terrain pipeline in 26.3. */
internal object TerrainPatch : ClassFileTransformer {
    private const val LEVELGEN = "net.minecraft.world.level.levelgen"
    private const val DENSITY = "$LEVELGEN.densityfunction"
    private const val BUFFER = "$DENSITY.DensityBuffer"
    private const val SYNTH = "$LEVELGEN.synth"
    private const val PERLIN = "$SYNTH.PerlinNoise"
    private const val SMEARED = "$SYNTH.SmearedPerlinNoise"
    private const val KERNEL = "io.github.eath1283.worldgend.VolumeNoise"
    private val installed = ConcurrentHashMap.newKeySet<String>()
    private val errors = ConcurrentHashMap<String, Throwable>()

    private fun enabled(name: String) = System.getProperty("orion.terrain.$name", "true").toBoolean()

    fun supported(loader: ClassLoader?): Boolean =
        loader?.getResource("net/minecraft/world/level/levelgen/densityfunction/DensityVolume.class") != null

    val aquifer = Orion5Profile.current.v510 && enabled("aquifer")

    private val patches = buildMap<String, (CtClass) -> Unit> {
        if (listOf("volume", "material", "structure", "cell").any(::enabled)) put(BUFFER, ::addBufferAccess)
        if (enabled("structure")) put(StructureDensityPatch.TARGET, StructureDensityPatch::patch)
        if (enabled("cell")) put(CellPatch.TARGET, CellPatch::patch)
        if (enabled("gradient")) {
            put(GradientPatch.FACTORY, GradientPatch::patchFactory)
            put(GradientPatch.TARGET, GradientPatch::patchCondition)
        }
        if (enabled("material")) {
            put(MaterialPatch.CONTEXT, MaterialPatch::patchContext)
            put(MaterialPatch.SYSTEM, MaterialPatch::patchSystem)
        }
        if (enabled("layers") && !LightSwapPatch.enabled) {
            put(LightPagesPatch.MAP, LightPagesPatch::patchMap)
            val tops = enabled("tops")
            if (tops) put(SkyColumnsPatch.STORAGE, SkyColumnsPatch::patchStorage)
            put(LightPagesPatch.SKY) {
                LightPagesPatch.patchCopy(it)
                if (tops) SkyColumnsPatch.patchMap(it)
            }
            put(LightPagesPatch.BLOCK, LightPagesPatch::patchCopy)
        }
        if (enabled("pool")) {
            put(DensityPoolPatch.CONTEXT, DensityPoolPatch::patchContext)
            put(DensityPoolPatch.CHUNK, DensityPoolPatch::patchNoiseChunk)
        }
        if (enabled("climate")) {
            put(ClimatePatch.TREE, ClimatePatch::patchTree)
            put(ClimatePatch.LIST, ClimatePatch::patchList)
        }
        val grid = enabled("grid")
        val sky = enabled("sky")
        val rock = enabled("rock")
        if (grid || sky) put(AquiferGridPatch.TARGET) {
            if (grid) AquiferGridPatch.patch(it)
            if (sky) ColumnPatch.patchAquifer(it)
        }
        val lease = enabled("material") && SectionPatch.lease
        if (rock) put(ColumnPatch.CONTAINER, ColumnPatch::patchContainer)
        if (rock || lease) put(ColumnPatch.SECTION) {
            if (rock) ColumnPatch.patchSection(it)
            if (lease) SectionPatch.patchSection(it)
        }
        if (sky || rock) put(ColumnPatch.GENERATOR) { ColumnPatch.patchGenerator(it, sky, rock) }
        if (enabled("volume")) {
            put(PERLIN, ::patchVolume)
            put(SMEARED, ::patchVolume)
        }
    }

    fun targets(name: String) = name in patches

    fun install(instrumentation: Instrumentation) {
        if (Orion5Profile.current.v510 && patches.isNotEmpty()) instrumentation.addTransformer(this)
    }

    override fun transform(
        loader: ClassLoader?, className: String, classBeingRedefined: Class<*>?,
        protectionDomain: ProtectionDomain?, classfileBuffer: ByteArray,
    ): ByteArray? {
        val name = className.replace('/', '.')
        val patch = patches[name] ?: return null
        if (!supported(loader)) return null
        return try {
            val pool = ClassPool(false).apply {
                appendSystemPath()
                appendClassPath(LoaderClassPath(loader))
            }
            val cc = pool.makeClass(classfileBuffer.inputStream())
            try {
                patch(cc)
                cc.toBytecode().also { installed.add(name) }
            } finally {
                cc.detach()
            }
        } catch (t: Throwable) {
            errors[name] = t
            null
        }
    }

    fun requireInstalled(loader: ClassLoader) {
        if (!supported(loader)) return
        for (target in patches.keys) {
            Class.forName(target, false, loader)
            if (target !in installed) errorMissing(target)
        }
    }

    fun errorMissing(name: String): Nothing =
        throw IllegalStateException("Orion 5.10 did not install the 26.3 patch for $name", errors[name])

    fun report(loader: ClassLoader) = if (!supported(loader)) "not_applicable" else
        "aquifer=$aquifer materialVerified=${MaterialPlan.verified.sum()} " +
            "volumeVerified=${VolumeNoise.verified.sum()} layersVerified=${LightPagesPatch.verified.sum()} " +
            "climateVerified=${ClimateIndex.verified.sum()} gridVerified=${AquiferGrid.verified.sum()} " +
            "vectorVerified=${VolumeNoise.vectorVerified.sum()} vectorWidth=${VolumeNoise.WIDTH} " +
            "cellVerified=${VolumeCell.verified.sum()} structureVerified=${StructureDensityPatch.verified.sum()} " +
            "skyVerified=${ColumnPatch.air.sum()} rockVerified=${ColumnPatch.rock.sum()} " +
            "gradientVerified=${GradientPatch.verified.sum()} surfaceWrites=${SectionPatch.writes.sum()} transformed=${installed.map { it.substringAfterLast('.') }.sorted()}"

    fun plainBuffer(arg: String) =
        "($arg.getClass() == $BUFFER.class || $arg.getClass() == $DENSITY.ScopedDensityBuffer.class)"

    fun addBufferAccess(cc: CtClass) {
        cc.addMethod(CtNewMethod.make("public final float[] orionValues() { return this.values; }", cc))
    }

    private fun addKernel(cc: CtClass) {
        cc.addMethod(CtNewMethod.make("""
            private $KERNEL orionKernel() {
                float[] table = new float[257 * 3];
                for (int i = 0; i <= 256; i++) {
                    $SYNTH.GradientNoise${'$'}Gradient g = this.permuteToGrad(i);
                    table[3 * i] = g.x();
                    table[3 * i + 1] = g.y();
                    table[3 * i + 2] = g.z();
                }
                return new $KERNEL(this.perms, table, this.offsetX, this.offsetY, this.offsetZ);
            }
        """, cc))
        cc.addField(CtField.make("protected final $KERNEL orionNoise;", cc), "this.orionKernel()")
    }

    private fun patchVolume(cc: CtClass) {
        val smear = cc.name == SMEARED
        // Javassist resolves against original class files, so mirror the two added members.
        addBufferAccess(cc.classPool.get(BUFFER))
        if (smear) addKernel(cc.classPool.get(PERLIN)) else addKernel(cc)
        val fudge = if (smear) "this.fudgeYScale" else "0.0"
        val method = cc.getDeclaredMethod("addToVolume")
        val verify = java.lang.Boolean.getBoolean("orion.terrain.verify")
        val before = if (verify) {
            val reference = CtNewMethod.copy(method, "orionReference", cc, null)
            reference.modifiers = Modifier.PRIVATE
            cc.addMethod(reference)
            "float[] out = java.util.Arrays.copyOf(\$1.orionValues(), \$2.size());"
        } else "float[] out = \$1.orionValues();"
        val compare = if (verify)
            "this.orionReference(\$\$); $KERNEL.compare(out, \$1.orionValues());" else ""
        method.insertBefore("""
            if (!net.minecraft.SharedConstants.DEBUG_ENABLE_FARLANDS && $2.sizeY() > 1 &&
                ${plainBuffer("$1")}) {
                $before
                this.orionNoise.add(out, $2.sizeX(), $2.sizeY(), $2.sizeZ(),
                    $2.minBlockX(), $2.minBlockY(), $2.minBlockZ(),
                    $2.stepBlockX(), $2.stepBlockY(), $2.stepBlockZ(), $3, $4, $5, $smear, $fudge);
                $compare
                return;
            }
        """)
    }
}
