package io.github.eath1283.worldgend

import javassist.CtClass
import javassist.CtField
import javassist.CtNewMethod
import java.util.concurrent.atomic.LongAdder

internal object SectionPatch {
    private const val OWNER = "io.github.eath1283.worldgend.SectionPatch"
    val lease = System.getProperty("orion.terrain.lease", "true").toBoolean()
    private val verify = java.lang.Boolean.getBoolean("orion.terrain.verify")
    @JvmField val writes = LongAdder()

    // Only the thread holding the section's existing lock may bypass its per-block check.
    fun patchSection(cc: CtClass) {
        cc.addField(CtField.make("private volatile Thread orionSurfaceWriter;", cc))
        cc.addMethod(CtNewMethod.make("""
            public void orionAcquireSurface() {
                this.acquire();
                this.orionSurfaceWriter = Thread.currentThread();
            }
        """, cc))
        cc.addMethod(CtNewMethod.make("""
            public void orionReleaseSurface() {
                this.orionSurfaceWriter = null;
                this.release();
            }
        """, cc))
        val count = if (verify) "$OWNER.writes.increment();" else ""
        cc.declaredMethods.single { it.name == "setBlockState" && it.parameterTypes.size == 4 }
            .insertBefore("""
                if (this.orionSurfaceWriter == Thread.currentThread()) {
                    $count
                    return this.setBlockState($1, $2, $3, $4, false);
                }
            """)
    }
}
