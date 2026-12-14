package io.github.eath1283.worldgend

import javassist.CtClass
import javassist.CtNewMethod
import java.util.concurrent.atomic.LongAdder

// Accumulate each structure into the small range it can influence, in the original order.
internal object StructureDensityPatch {
    private const val GEN = "net.minecraft.world.level.levelgen"
    const val TARGET = "$GEN.Beardifier"
    private const val VOLUME = "$GEN.densityfunction.DensityVolume"
    private const val ADJUST = "$GEN.structure.TerrainAdjustment"
    private const val RIGID = "$TARGET\$Rigid"
    private const val JUNCTION = "$GEN.structure.pools.JigsawJunction"
    private const val OWNER = "io.github.eath1283.worldgend.StructureDensityPatch"
    private val verify = java.lang.Boolean.getBoolean("orion.terrain.verify")
    @JvmField val verified = LongAdder()

    fun patch(cc: CtClass) {
        TerrainPatch.addBufferAccess(cc.classPool.get("$GEN.densityfunction.DensityBuffer"))
        cc.addMethod(CtNewMethod.make("""
            private void orionInfluence($VOLUME v, float[] out, $ADJUST kind, int delta,
                                        int x0, int x1, int y0, int y1, int z0, int z1) {
                boolean join = kind == null;
                boolean box = kind == $ADJUST.BEARD_BOX;
                boolean whole = kind == $ADJUST.ENCAPSULATE;
                int ground = y0 + delta;
                // The beard kernel has radius 12. Bury reaches 6 units after scaling.
                int from = Math.max(Math.max(v.minBlockY(), this.affectedBox.minY()), (whole ? y0 : ground) - 12);
                int to = Math.min(Math.min(v.maxBlockY(), this.affectedBox.maxY()), (box || whole ? y1 : ground) + 12);
                int minZ = Math.max(Math.max(v.minBlockZ(), this.affectedBox.minZ()), z0 - 12);
                int maxZ = Math.min(Math.min(v.maxBlockZ(), this.affectedBox.maxZ()), z1 + 12);
                int minX = Math.max(Math.max(v.minBlockX(), this.affectedBox.minX()), x0 - 12);
                int maxX = Math.min(Math.min(v.maxBlockX(), this.affectedBox.maxX()), x1 + 12);
                for (int z = minZ; z <= maxZ; z++) {
                    int dz = join ? z - z0 : Math.max(0, Math.max(z0 - z, z - z1));
                    for (int x = minX; x <= maxX; x++) {
                        int dx = join ? x - x0 : Math.max(0, Math.max(x0 - x, x - x1));
                        int i = v.indexUnchecked(x - v.minBlockX(), from - v.minBlockY(), z - v.minBlockZ());
                        for (int y = from; y <= to; y++) {
                            int h = y - ground;
                            float amount;
                            if (whole) {
                                int dy = Math.max(0, Math.max(y0 - y, y - y1));
                                amount = getBuryContribution(dx * 0.5f, dy * 0.5f, dz * 0.5f) * 0.8f;
                            } else if (kind == $ADJUST.BURY) {
                                amount = getBuryContribution((float)dx, h * 0.5f, (float)dz);
                            } else {
                                int dy = box ? Math.max(0, Math.max(-h, y - y1)) : h;
                                amount = getBeardContribution(dx, dy, dz, h) * (join ? 0.4f : 0.8f);
                            }
                            out[i] += amount;
                            i++;
                        }
                    }
                }
            }
        """, cc))
        cc.addMethod(CtNewMethod.make("""
            private boolean orionAccumulate($VOLUME v, float[] out) {
                java.util.Arrays.fill(out, 0, v.size(), 0.0f);
                for (int i = 0; i < this.pieces.size(); i++) {
                    $RIGID rigid = ($RIGID)this.pieces.get(i);
                    $ADJUST kind = rigid.terrainAdjustment();
                    if (kind == $ADJUST.NONE) continue;
                    if (kind != $ADJUST.BURY && kind != $ADJUST.BEARD_THIN &&
                        kind != $ADJUST.BEARD_BOX && kind != $ADJUST.ENCAPSULATE) return false;
                    $GEN.structure.BoundingBox b = rigid.box();
                    orionInfluence(v, out, kind, rigid.groundLevelDelta(),
                        b.minX(), b.maxX(), b.minY(), b.maxY(), b.minZ(), b.maxZ());
                }
                for (int i = 0; i < this.junctions.size(); i++) {
                    $JUNCTION j = ($JUNCTION)this.junctions.get(i);
                    int x = j.getSourceX();
                    int y = j.getSourceGroundY();
                    int z = j.getSourceZ();
                    orionInfluence(v, out, null, 0, x, x, y, y, z, z);
                }
                return true;
            }
        """, cc))
        val method = cc.getDeclaredMethod("sampleVolume")
        val condition = "${TerrainPatch.plainBuffer("$2")} && this.affectedBox != null && " +
            "\$3.stepBlockX() == 1 && \$3.stepBlockY() == 1 && " +
            "\$3.stepBlockZ() == 1 && \$3.intersects(this.affectedBox)"
        if (verify) {
            method.insertAfter("""
                { if ($condition) {
                    int size = $3.size();
                    float[] sample = new float[size];
                    if (orionAccumulate($3, sample)) {
                        if (!java.util.Arrays.equals(sample, 0, size, $2.orionValues(), 0, size))
                            throw new IllegalStateException("Structure terrain mismatch");
                        $OWNER.verified.add((long)size);
                    }
                } }
            """)
        } else {
            method.insertBefore("{ if ($condition && orionAccumulate(\$3, \$2.orionValues())) return; }")
        }
    }
}
