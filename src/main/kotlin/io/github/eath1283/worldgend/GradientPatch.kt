package io.github.eath1283.worldgend

import javassist.CtClass
import javassist.CtNewMethod
import javassist.expr.ExprEditor
import javassist.expr.MethodCall
import java.util.concurrent.atomic.LongAdder

// The vertical gradient discards a positional source after drawing a single float.
internal object GradientPatch {
    private const val GEN = "net.minecraft.world.level.levelgen"
    private const val OWNER = "io.github.eath1283.worldgend.GradientPatch"
    const val FACTORY = "$GEN.XoroshiroRandomSource\$XoroshiroPositionalRandomFactory"
    const val TARGET = "$GEN.material.condition.VerticalGradientCondition\$1"
    private val verify = java.lang.Boolean.getBoolean("orion.terrain.verify")
    @JvmField val verified = LongAdder()

    fun patchFactory(cc: CtClass) {
        cc.addMethod(CtNewMethod.make("""
            public float orionFirstFloat(int x, int y, int z) {
                long lo = net.minecraft.util.Mth.getSeed(x, y, z) ^ this.seedLo;
                long sample = new $GEN.Xoroshiro128PlusPlus(lo, this.seedHi).nextLong();
                return (float)(sample >>> 40) * 5.9604645E-8f;
            }
        """, cc))
    }

    fun patchCondition(cc: CtClass) {
        patchFactory(cc.classPool.get(FACTORY))
        val compute = cc.getDeclaredMethod("compute")
        compute.addLocalVariable("orionDraw", CtClass.floatType)
        val source = if (verify) "\$proceed(\$\$)" else "null"
        val use = if (!verify) "\$_ = orionDraw;" else """
            ${'$'}_ = ${'$'}proceed($$);
            if (${'$'}_ != orionDraw) throw new IllegalStateException("Vertical gradient draw mismatch");
            $OWNER.verified.increment();
        """
        var factories = 0
        var draws = 0
        compute.instrument(object : ExprEditor() {
            override fun edit(call: MethodCall) {
                if (call.className == "$GEN.PositionalRandomFactory" && call.methodName == "at") {
                    factories++
                    call.replace("""
                        {
                            if ($0.getClass() == $FACTORY.class) {
                                orionDraw = (($FACTORY)$0).orionFirstFloat($1, $2, $3);
                                ${'$'}_ = $source;
                            } else {
                                orionDraw = -1.0f;
                                ${'$'}_ = ${'$'}proceed($$);
                            }
                        }
                    """)
                } else if (call.className == "net.minecraft.util.RandomSource" && call.methodName == "nextFloat") {
                    draws++
                    call.replace("{ if (orionDraw < 0.0f) \$_ = \$proceed(\$\$); else { $use } }")
                }
            }
        })
        check(factories == 1 && draws == 1)
    }
}
