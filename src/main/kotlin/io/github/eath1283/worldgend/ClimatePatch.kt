package io.github.eath1283.worldgend

import javassist.CtClass
import javassist.CtField
import javassist.CtNewMethod
import javassist.Modifier

internal object ClimatePatch {
    private const val BASE = "net.minecraft.world.level.biome.Climate"
    private const val INDEX = "io.github.eath1283.worldgend.ClimateIndex"
    const val TREE = "$BASE\$RTree"
    const val LIST = "$BASE\$ParameterList"
    private const val NODE = "$TREE\$Node"
    private const val LEAF = "$TREE\$Leaf"
    private const val SUBTREE = "$TREE\$SubTree"
    private const val TARGET = "$BASE\$TargetPoint"
    private val verify = java.lang.Boolean.getBoolean("orion.terrain.verify")

    private fun addField(cc: CtClass) {
        cc.addField(CtField.make("public final $INDEX orionClimate;", cc))
    }

    fun patchTree(cc: CtClass) {
        addField(cc)
        // Javassist does not know Java nestmate access. Only its lookup copies change.
        cc.classPool.get(LEAF).getDeclaredField("value").modifiers = Modifier.PUBLIC
        cc.classPool.get(SUBTREE).getDeclaredField("children").modifiers = Modifier.PUBLIC
        cc.addMethod(CtNewMethod.make("""
            private void orionVisit($NODE node) {
                $INDEX index = this.orionClimate;
                int row = index.begin();
                for (int axis = 0; axis < 7; axis++) {
                    index.bounds(row, axis, node.parameterSpace[axis].min(), node.parameterSpace[axis].max());
                }
                if (node instanceof $LEAF) index.leaf(row, node, (($LEAF)node).value);
                else {
                    $NODE[] children = (($SUBTREE)node).children;
                    for (int i = 0; i < children.length; i++) this.orionVisit(children[i]);
                }
                index.end(row);
            }
        """, cc))
        cc.declaredConstructors.single().insertAfter("""
            { this.orionClimate = new $INDEX(this.lastResult); this.orionVisit(this.root); }
        """)
    }

    fun patchList(cc: CtClass) {
        addField(cc.classPool.get(TREE))
        val search = cc.getDeclaredMethod("findValueIndex", arrayOf(cc.classPool.get(TARGET)))
        val fallback = CtNewMethod.copy(search, "orionOriginalSearch", cc, null)
        fallback.modifiers = Modifier.PRIVATE
        cc.addMethod(fallback)
        val select = if (verify)
            "Object expected = this.orionOriginalSearch(\$1); idx.compare(i); return expected;"
        else "return idx.select(i);"
        search.setBody("""
            {
                if (this.getClass() != $LIST.class) return this.orionOriginalSearch($1);
                $INDEX idx = this.index.orionClimate;
                int i = idx.search($1.temperature(), $1.humidity(), $1.continentalness(),
                    $1.erosion(), $1.depth(), $1.weirdness());
                if (i < 0) return this.orionOriginalSearch($1);
                $select
            }
        """)
    }
}
