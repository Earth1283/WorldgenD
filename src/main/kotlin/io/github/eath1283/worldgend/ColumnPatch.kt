package io.github.eath1283.worldgend

import javassist.CtClass
import javassist.CtNewMethod
import javassist.expr.ExprEditor
import javassist.expr.MethodCall
import java.util.concurrent.atomic.LongAdder

// The last block always follows the normal path, including the aquifer's fluid update flag.
internal object ColumnPatch {
    private const val GEN = "net.minecraft.world.level.levelgen"
    private const val STATE = "net.minecraft.world.level.block.state.BlockState"
    private const val COLUMN = "io.github.eath1283.worldgend.VolumeColumn"
    private const val OWNER = "io.github.eath1283.worldgend.ColumnPatch"
    const val AQUIFER = "$GEN.Aquifer\$NoiseBasedAquifer"
    private val verify = java.lang.Boolean.getBoolean("orion.terrain.verify")
    @JvmField val air = LongAdder()
    @JvmField val rock = LongAdder()

    private const val LEVEL = "net.minecraft.world.level"
    const val GENERATOR = "$GEN.NoiseBasedChunkGenerator"
    const val CONTAINER = "$LEVEL.chunk.PalettedContainer"
    const val SECTION = "$LEVEL.chunk.LevelChunkSection"

    // Only use the raw four-bit layout after vanilla has assigned AIR=0 and defaultBlock=1.
    fun patchContainer(cc: CtClass) {
        cc.addMethod(CtNewMethod.make("""
            public long[] orionSolidWords(Object air, Object solid) {
                $CONTAINER${'$'}Data d = this.data;
                net.minecraft.util.BitStorage storage = d.storage();
                if (storage.getBits() != 4 || storage.getSize() != 4096 ||
                    !(storage instanceof net.minecraft.util.SimpleBitStorage) ||
                    this.strategy.getIndex(1, 1, 1) != 273 || d.palette().getSize() < 2 ||
                    d.palette().valueFor(0) != air || d.palette().valueFor(1) != solid) return null;
                return storage.getRaw();
            }
        """, cc))
    }

    fun patchAquifer(cc: CtClass) {
        cc.addMethod(CtNewMethod.make("""
            public boolean orionSky(Object picker, int minY) {
                return this.globalFluidPicker == picker && minY > this.skipSamplingAboveY;
            }
        """, cc))
    }

    fun patchSection(cc: CtClass) {
        patchContainer(cc.classPool.get(CONTAINER))
        cc.addMethod(CtNewMethod.make("""
            public boolean orionRock(int x, int z, $STATE air, $STATE rock) {
                if (rock.isAir() || rock.isRandomlyTicking() || !rock.getFluidState().isEmpty() ||
                    !rock.is(net.minecraft.tags.BlockTags.BLOCKS_MOTION_IN_HEIGHTMAP)) return false;
                long[] words = this.getStates().orionSolidWords(air, rock);
                if (!$COLUMN.place(words, x, z)) return false;
                this.nonEmptyBlockCount = (short)(this.nonEmptyBlockCount + 15);
                return true;
            }
        """, cc))
    }

    fun patchGenerator(cc: CtClass, sky: Boolean, solid: Boolean) {
        val pool = cc.classPool
        if (sky) patchAquifer(pool.get(AQUIFER))
        if (solid) patchSection(pool.get(SECTION))
        val checkSky = if (!verify) "" else """
            for (int i = 0; i < 15; i++) {
                if (aquifer.computeSubstance(blockX, top-i, blockZ, (double)densityBuffer.get(index-i)) != AIR ||
                    aquifer.shouldScheduleFluidUpdate()) throw new IllegalStateException("Sky mismatch");
            }
            $OWNER.air.add(15L);
        """
        val checkRock = if (!verify) "" else """
            for (int i = 0; i < 15; i++) {
                if (aquifer.computeSubstance(blockX, top-i, blockZ, (double)densityBuffer.get(index-i)) != null ||
                    aquifer.shouldScheduleFluidUpdate() || target.getBlockState(x,15-i,z) != rock)
                    throw new IllegalStateException("Rock mismatch");
            }
            $OWNER.rock.add(15L);
        """
        val skyPath = if (!sky) "" else """
            if (top - 14 >= this.getSeaLevel() && (($AQUIFER)aquifer).orionSky(this.globalFluidPicker.get(), top - 14)) {
                int n = 0;
                while (n < 15 && densityBuffer.get(index - n) <= 0.0f) n++;
                if (n == 15) {
                    $checkSky
                    skip = true;
                }
            }
        """
        val rockPath = if (!solid) "" else """
            if (!skip && (top & 15) == 15) {
                int p = 0;
                while (p < 15 && densityBuffer.get(index - p) > 0.0f) p++;
                if (p == 15) {
                    $STATE rock = (($GEN.NoiseGeneratorSettings)this.settings.value()).defaultBlock();
                    ${SECTION} target = chunk.getSection(chunk.getSectionIndex(top));
                    if (target.orionRock(x, z, AIR, rock)) {
                        $checkRock
                        oceanFloor.update(x, top, z, rock);
                        worldSurface.update(x, top, z, rock);
                        skip = true;
                    }
                }
            }
        """
        var sites = 0
        cc.getDeclaredMethod("doFill").instrument(object : ExprEditor() {
            override fun edit(m: MethodCall) {
                if (m.className != "$GEN.densityfunction.DensityVolume" || m.methodName != "blockY") return
                sites++
                m.replace("""
                    {
                        int top = ${'$'}proceed($$);
                        if ((y & 15) == 15 && volume.stepBlockY() == 1 && aquifer instanceof $AQUIFER &&
                            !net.minecraft.SharedConstants.DEBUG_AQUIFERS) {
                            int index = volume.indexUnchecked(x, y, z);
                            boolean skip = false;
                            $skyPath
                            $rockPath
                            if (skip) { y -= 15; top -= 15; }
                        }
                        ${'$'}_ = top;
                    }
                """)
            }
        })
        check(sites == 1)
    }
}
