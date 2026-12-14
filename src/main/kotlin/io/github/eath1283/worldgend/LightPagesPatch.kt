package io.github.eath1283.worldgend

import javassist.CtClass
import javassist.CtField
import javassist.CtNewMethod
import javassist.expr.ExprEditor
import javassist.expr.MethodCall
import java.util.concurrent.atomic.LongAdder

internal object LightPagesPatch {
    private const val LIGHT = "net.minecraft.world.level.lighting"
    const val MAP = "$LIGHT.DataLayerStorageMap"
    const val SKY = "$LIGHT.SkyLightSectionStorage\$SkyDataLayerStorageMap"
    const val BLOCK = "$LIGHT.BlockLightSectionStorage\$BlockDataLayerStorageMap"
    private const val TABLE = "it.unimi.dsi.fastutil.longs.Long2ObjectOpenHashMap"
    private const val OWNER = "io.github.eath1283.worldgend.LightPagesPatch"
    private val verify = java.lang.Boolean.getBoolean("orion.terrain.verify")
    @JvmField val verified = LongAdder()
    private const val PAGES = 512

    // Keep all vertical sections of a chunk on one page. Only a writer detaches a shared page.
    private fun members(cc: CtClass) {
        cc.addField(CtField.make("private $TABLE[] orionPages;", cc))
        cc.addField(CtField.make("private final boolean[] orionOwned;", cc), "new boolean[$PAGES]")
        cc.addMethod(CtNewMethod.make("""
            private int orionPage(long key) {
                return ((int)(key >>> 20) + 73 * (int)(key >>> 42)) & ${PAGES - 1};
            }
        """, cc))
        cc.addMethod(CtNewMethod.make("""
            private $TABLE orionWritable(long key) {
                int i = this.orionPage(key);
                $TABLE page = this.orionPages[i];
                if (!this.orionOwned[i]) {
                    page = page == null ? new $TABLE() : page.clone();
                    this.orionPages[i] = page;
                    this.orionOwned[i] = true;
                }
                return page;
            }
        """, cc))
        val compare = if (!verify) "" else """
            int count = 0;
            for (int i = 0; i < $PAGES; i++) {
                if (out.orionPages[i] != null) count += out.orionPages[i].size();
            }
            if (count != out.map.size()) throw new IllegalStateException("Light map size mismatch");
            it.unimi.dsi.fastutil.longs.LongIterator keys = out.map.keySet().iterator();
            while (keys.hasNext()) {
                long k = keys.nextLong();
                if (out.orionPages[this.orionPage(k)].get(k) != out.map.get(k))
                    throw new IllegalStateException("Light layer mismatch");
            }
            $OWNER.verified.add((long)count);
        """
        cc.addMethod(CtNewMethod.make("""
            public void orionShare($MAP out) {
                if (this.orionPages == null) return;
                if (out.orionPages == null) out.orionPages = new $TABLE[$PAGES];
                System.arraycopy(this.orionPages, 0, out.orionPages, 0, $PAGES);
                java.util.Arrays.fill(this.orionOwned, false);
                $compare
            }
        """, cc))
    }

    fun patchMap(cc: CtClass) {
        members(cc)
        cc.declaredConstructors.single().insertAfter("{ if (this.map.isEmpty()) this.orionPages = new $TABLE[$PAGES]; }")
        val compare = if (!verify) "" else """
            if (${'$'}_ != ${'$'}proceed(${'$'}${'$'})) throw new IllegalStateException("Light page lookup mismatch");
        """
        var sites = 0
        for (m in cc.declaredMethods.filterNot { it.name.startsWith("orion") }) {
            m.instrument(object : ExprEditor() {
                override fun edit(call: MethodCall) {
                    if (call.className != TABLE) return
                    val operation = when (call.methodName) {
                        "get" -> "page == null ? null : page.get(\$1)"
                        "containsKey" -> "page != null && page.containsKey(\$1)"
                        "remove" -> "this.orionWritable(\$1).remove(\$1)"
                        "put" -> "this.orionWritable(\$1).put(\$1, \$2)"
                        else -> error("Unexpected layer map operation: ${call.methodName}")
                    }
                    val read = if (call.methodName in listOf("get", "containsKey"))
                        "$TABLE page = this.orionPages[this.orionPage(\$1)];" else ""
                    call.replace("""
                        {
                            if (this.orionPages == null) ${'$'}_ = ${'$'}proceed(${'$'}${'$'});
                            else { $read ${'$'}_ = $operation; $compare }
                        }
                    """)
                    sites++
                }
            })
        }
        check(sites == 6) { "Unexpected layer map access count $sites" }
    }

    fun patchCopy(cc: CtClass) {
        members(cc.classPool.get(MAP))
        val copy = cc.declaredMethods.single { it.name == "copy" && it.returnType == cc }
        copy.insertAfter("{ this.orionShare(\$_); }")
    }
}
