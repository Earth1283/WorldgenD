package io.github.eath1283.worldgend

import javassist.CtClass

internal object CellPatch {
    private const val DENSITY = "net.minecraft.world.level.levelgen.densityfunction"
    const val TARGET = "$DENSITY.op.InterpolatedFunction\$Sampler"
    private const val KERNEL = "io.github.eath1283.worldgend.VolumeCell"

    fun patch(cc: CtClass) {
        TerrainPatch.addBufferAccess(cc.classPool.get("$DENSITY.DensityBuffer"))
        val method = cc.getDeclaredMethod("fillCell")
        check(method.parameterTypes.size == 14)
        val verify = java.lang.Boolean.getBoolean("orion.terrain.verify")
        val args = (7..14).joinToString(", ") { "\$$it" }
        val code = """
            {
                if (this.cellSizeXz == 4 && this.cellSizeY == 8 && this.cellSizeXzInv == 0.25f &&
                    this.cellSizeYInv == 0.125f && ${TerrainPatch.plainBuffer("$1")}) {
                    int x = $3.blockX($4) - $2.minBlockX();
                    int y = $3.blockY($5) - $2.minBlockY();
                    int z = $3.blockZ($6) - $2.minBlockZ();
                    if (x >= 0 && x + 4 <= $2.sizeX() && y >= 0 && y + 8 <= $2.sizeY() && z >= 0 && z + 4 <= $2.sizeZ()) {
                        $KERNEL.fill($1.orionValues(), $2.indexUnchecked(x, y, z), $2.sizeY(),
                            $2.sizeX() * $2.sizeY(), $args, $verify);
                        ${if (verify) "" else "return;"}
                    }
                }
            }
        """
        if (verify) method.insertAfter(code) else method.insertBefore(code)
    }
}
