package io.github.eath1283.worldgend

import javassist.CtClass
import javassist.CtField
import javassist.CtNewMethod
import javassist.expr.ExprEditor
import javassist.expr.FieldAccess
import javassist.expr.MethodCall

internal object SkyColumnsPatch {
    const val STORAGE = "net.minecraft.world.level.lighting.SkyLightSectionStorage"
    private const val MAP = LightPagesPatch.SKY
    private const val TABLE = "it.unimi.dsi.fastutil.longs.Long2IntOpenHashMap"
    private const val PAGES = 256
    private val verify = java.lang.Boolean.getBoolean("orion.terrain.verify")

    // The default for a missing column follows currentLowestY. A shared page may predate it.
    private fun members(cc: CtClass) {
        cc.addField(CtField.make("$TABLE[] orionTops;", cc))
        cc.addField(CtField.make("private final boolean[] orionOwnedTops;", cc), "new boolean[$PAGES]")
        cc.addMethod(CtNewMethod.make("""
            private int orionColumnPage(long key) {
                return ((int)(key >>> 20) + 73 * (int)(key >>> 42)) & ${PAGES - 1};
            }
        """, cc))
        cc.addMethod(CtNewMethod.make("""
            public int orionReadTop(long key) {
                if (this.orionTops == null) return this.topSections.get(key);
                $TABLE page = this.orionTops[this.orionColumnPage(key)];
                int absent = this.topSections.defaultReturnValue();
                return page == null ? absent : page.getOrDefault(key, absent);
            }
        """, cc))
        cc.addMethod(CtNewMethod.make("""
            public $TABLE orionWriteTop(long key) {
                if (this.orionTops == null) return this.topSections;
                int i = this.orionColumnPage(key);
                $TABLE page = this.orionTops[i];
                if (!this.orionOwnedTops[i]) {
                    page = page == null ? new $TABLE() : page.clone();
                    this.orionTops[i] = page;
                    this.orionOwnedTops[i] = true;
                }
                page.defaultReturnValue(this.topSections.defaultReturnValue());
                return page;
            }
        """, cc))
    }

    fun patchMap(cc: CtClass) {
        members(cc)
        cc.declaredConstructors.single().insertAfter("""
            if (this.topSections.isEmpty()) this.orionTops = new $TABLE[$PAGES];
        """)
        val copy = cc.declaredMethods.single { it.name == "copy" && it.returnType == cc }
        copy.insertAfter("""
            if (this.orionTops != null) {
                if (${'$'}_.orionTops == null) ${'$'}_.orionTops = new $TABLE[$PAGES];
                System.arraycopy(this.orionTops, 0, ${'$'}_.orionTops, 0, $PAGES);
                java.util.Arrays.fill(this.orionOwnedTops, false);
            }
        """)
    }

    fun patchStorage(cc: CtClass) {
        val sky = cc.classPool.get(MAP)
        members(sky)
        var reads = 0
        val calls = mutableListOf<String>()
        val compare = if (!verify) "" else """
            if (orionSky.orionTops != null && ${'$'}_ != ${'$'}proceed($$))
                throw new IllegalStateException("Top sky section mismatch");
        """
        for (m in cc.declaredMethods) {
            m.addLocalVariable("orionSky", sky)
            m.instrument(object : ExprEditor() {
                override fun edit(field: FieldAccess) {
                    if (field.className != MAP || field.fieldName != "topSections") return
                    check(field.isReader)
                    reads++
                    field.replace("{ orionSky = \$0; \$_ = \$proceed(); }")
                }

                override fun edit(call: MethodCall) {
                    if (call.className != TABLE) return
                    val name = call.methodName
                    calls.add(name)
                    val expression = when (name) {
                        "defaultReturnValue" -> return
                        "get" -> "orionSky.orionReadTop(\$1)"
                        "put", "remove" -> "orionSky.orionWriteTop(\$1).$name(\$\$)"
                        else -> error("Unexpected top section operation $name")
                    }
                    call.replace("{ \$_ = $expression; $compare }")
                }
            })
        }
        check(reads == 10 && calls.groupingBy { it }.eachCount() ==
            mapOf("get" to 6, "put" to 2, "remove" to 1, "defaultReturnValue" to 1))
    }
}
