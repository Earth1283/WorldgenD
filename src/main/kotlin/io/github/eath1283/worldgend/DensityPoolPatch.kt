package io.github.eath1283.worldgend

import javassist.CtClass
import javassist.CtField
import javassist.CtNewMethod
import javassist.expr.ExprEditor
import javassist.expr.MethodCall

internal object DensityPoolPatch {
    private const val GEN = "net.minecraft.world.level.levelgen"
    const val CHUNK = "$GEN.NoiseChunk"
    const val CONTEXT = "$GEN.densityfunction.SamplerContext"

    fun patchContext(cc: CtClass) {
        // SamplerContext already has nestmate access to this field. Javassist needs a
        // visible declaration in its private class pool when compiling the method.
        cc.classPool.get("$CONTEXT\$CacheCell").getDeclaredField("buffer").modifiers = javassist.Modifier.PUBLIC
        cc.addMethod(CtNewMethod.make("""
            public void orionReleaseCaches() {
                if (this.cacheCells == null) return;
                for (int i = 0; i < this.cacheCells.length; i++) {
                    $CONTEXT${'$'}CacheCell cell = this.cacheCells[i];
                    if (cell.buffer != null) cell.buffer.close();
                }
                this.cacheCells = null;
            }
        """, cc))
    }

    // Only the context constructed by this NoiseChunk belongs to its private buffer pool.
    fun patchNoiseChunk(cc: CtClass) {
        patchContext(cc.classPool.get(CONTEXT))
        cc.addField(CtField.make("private $CONTEXT orionSamplerContext;", cc))
        var contexts = 0
        cc.declaredConstructors.single().instrument(object : ExprEditor() {
            override fun edit(m: MethodCall) {
                if (m.className != "$CONTEXT\$Builder" || m.methodName != "build") return
                contexts++
                m.replace("{ \$_ = \$proceed(\$\$); this.orionSamplerContext = \$_; }")
            }
        })
        check(contexts == 1) { "Expected one chunk sampler context, saw $contexts" }
        cc.getDeclaredMethod("close").insertBefore("{ this.orionSamplerContext.orionReleaseCaches(); }")
    }
}
