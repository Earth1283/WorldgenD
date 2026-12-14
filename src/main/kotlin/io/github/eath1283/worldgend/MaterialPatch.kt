package io.github.eath1283.worldgend

import javassist.CtClass
import javassist.CtField
import javassist.CtNewMethod
import javassist.Modifier
import javassist.expr.ExprEditor
import javassist.expr.MethodCall

internal object MaterialPatch {
    private const val GEN = "net.minecraft.world.level.levelgen"
    private const val DF = "$GEN.densityfunction"
    private const val MAT = "$GEN.material"
    private const val RULE = "$MAT.rule"
    private const val COND = "$MAT.condition"
    private const val EVAL = "$RULE.RuleEvaluator"
    private const val GETTER = "$MAT.MaterialRules\$DensityGetter"
    private const val STATE = "net.minecraft.world.level.block.state.BlockState"
    private const val PLAN = "io.github.eath1283.worldgend.MaterialPlan"
    const val CONTEXT = "$MAT.MaterialRuleContext"
    const val SYSTEM = "$MAT.MaterialSystem"
    private val verify = java.lang.Boolean.getBoolean("orion.terrain.verify")

    fun patchContext(cc: CtClass) {
        val pool = cc.classPool
        TerrainPatch.addBufferAccess(pool.get("$DF.DensityBuffer"))
        cc.addInterface(pool.get(EVAL))
        cc.addField(CtField.make("private $PLAN orionPlan;", cc))
        cc.addField(CtField.make("private $EVAL orionFallback;", cc))
        cc.addField(CtField.make("private int orionColumn;", cc))
        val get = cc.getDeclaredMethod("getDensitiesInChunk")
        get.addLocalVariable("orionKey", pool.get("$DF.DensityFunction"))
        get.insertBefore("""
            {
                orionKey = $1;
                if (this.orionPlan != null && $2) {
                    $GETTER cached = ($GETTER)this.orionPlan.getters.get($1);
                    if (cached != null) return cached;
                }
            }
        """)
        var count = 0
        get.instrument(object : ExprEditor() {
            override fun edit(m: MethodCall) {
                if (m.className != "$DF.DensityBuffer" || m.methodName != "createUnpooled") return
                count++
                m.replace("""
                    {
                        if (this.orionPlan == null) {
                            ${'$'}_ = ${'$'}proceed(${'$'}${'$'});
                        } else {
                            $DF.ScopedDensityBuffer buffer = this.densitySamplers.get(orionKey)
                                .context().acquireBuffer(this.expectedVolume);
                            this.orionPlan.buffers.put(orionKey, buffer);
                            buffer.fill(0.0f);
                            ${'$'}_ = buffer;
                        }
                    }
                """)
            }
        })
        check(count == 1) { "Expected one density prefill, saw $count" }
        get.insertAfter("{ if (this.orionPlan != null && $2) this.orionPlan.getters.put($1, \$_); }")
        cc.getDeclaredMethod("updateXZ").insertAfter("""
            if (this.orionPlan != null)
                this.orionColumn = this.expectedVolume.indexOfBlock($1, this.expectedVolume.minBlockY(), $2);
        """)
        cc.addMethod(CtNewMethod.make("""
            private Object orionUnwrap(Object node) {
                while (node instanceof $RULE.MaterialRule${'$'}HolderHolder) {
                    node = (($RULE.MaterialRule${'$'}HolderHolder)node).holder().value();
                }
                return node;
            }
        """, cc))
        cc.addMethod(CtNewMethod.make("""
            private boolean orionRules(Object node) {
                Object rule = this.orionUnwrap(node);
                if (rule instanceof $RULE.SequenceRule) {
                    java.util.List list = (($RULE.SequenceRule)rule).sequence();
                    for (int i = list.size() - 1; i >= 0; --i) {
                        if (!this.orionRules(list.get(i))) return false;
                    }
                    return true;
                }
                if (rule instanceof $RULE.OreVeinRule) {
                    Object key = (($RULE.OreVeinRule)rule).density();
                    $DF.DensityBuffer buf = ($DF.DensityBuffer)this.orionPlan.buffers.get(key);
                    if (buf == null || net.minecraft.SharedConstants.DEBUG_ORE_VEINS ||
                        net.minecraft.SharedConstants.DEBUG_DISABLE_ORE_VEINS) return false;
                    this.orionPlan.ore(buf.orionValues());
                    return true;
                }
                if (!(rule instanceof $RULE.ConditionRule)) return false;
                $RULE.ConditionRule branch = ($RULE.ConditionRule)rule;
                Object test = branch.ifTrue();
                if (test instanceof $COND.AbovePreliminarySurfaceCondition) {
                    this.orionPlan.surface = true;
                    return true;
                }
                if (test instanceof $COND.BiomeCondition && this.possibleBiomes != null) {
                    java.util.Iterator biomes = (($COND.BiomeCondition)test).biomes().iterator();
                    while (biomes.hasNext()) {
                        if (this.possibleBiomes.contains(biomes.next())) return false;
                    }
                    return true;
                }
                Object result = this.orionUnwrap(branch.thenRun());
                if (!(test instanceof $COND.VerticalGradientCondition) || !(result instanceof $RULE.BlockRule)) return false;
                $COND.VerticalGradientCondition gradient = ($COND.VerticalGradientCondition)test;
                this.orionPlan.vertical(this.resolveAnchorY(gradient.trueAtAndBelow()),
                    this.resolveAnchorY(gradient.falseAtAndAbove()), (($RULE.BlockRule)result).resultState());
                return true;
            }
        """, cc))
        cc.addMethod(CtNewMethod.make("""
            public $EVAL orionCompile($RULE.MaterialRule source) {
                if (this.expectedVolume.stepBlockY() != 1) return source.compile(this);
                this.orionPlan = new $PLAN(this.expectedVolume.minBlockY(), this.expectedVolume.sizeY());
                this.orionFallback = source.compile(this);
                if (this.orionRules(source)) return this;
                return this.orionFallback;
            }
        """, cc))
        cc.addMethod(CtNewMethod.make("""
            public void orionRelease() {
                if (this.orionPlan != null) this.orionPlan.close();
            }
        """, cc))
        val comparison = if (!verify) "" else """
            if (this.orionFallback.tryApply(x, y, z) != chosen)
                throw new IllegalStateException("Material shortcut mismatch at " + x + "," + y + "," + z);
            $PLAN.verified.increment();
        """
        cc.addMethod(CtNewMethod.make("""
            public $STATE tryApply(int x, int y, int z) {
                if (!this.orionPlan.surface || y < this.getMinSurfaceLevel()) {
                    Object chosen = this.orionPlan.choose(this.orionColumn, y);
                    if (chosen != this.orionPlan) {
                        $comparison
                        return ($STATE)chosen;
                    }
                }
                return this.orionFallback.tryApply(x, y, z);
            }
        """, cc))
    }

    fun patchSystem(cc: CtClass) {
        val pool = cc.classPool
        patchContext(pool.get(CONTEXT))
        // Pass ownership through the wrapper so even a failed compile releases its buffers.
        val body = cc.getDeclaredMethod("buildSurface")
        check(body.parameterTypes.size == 7)
        val wrapper = CtNewMethod.copy(body, cc, null)
        body.name = "orionBuildSurface"
        body.modifiers = Modifier.PRIVATE
        val holder = pool.get("$CONTEXT[]")
        body.addParameter(holder)
        body.addLocalVariable("orionOwner", holder)
        body.insertBefore("{ orionOwner = $8; }")
        var count = 0
        body.instrument(object : ExprEditor() {
            override fun edit(m: MethodCall) {
                if (m.className != "$RULE.MaterialRule" || m.methodName != "compile") return
                count++
                m.replace("{ orionOwner[0] = $1; \$_ = $1.orionCompile($0); }")
            }
        })
        check(count == 1) { "Expected one material program, saw $count" }
        val acquire = if (!SectionPatch.lease) "" else {
            SectionPatch.patchSection(pool.get(ColumnPatch.SECTION))
            """
                net.minecraft.world.level.chunk.LevelChunkSection[] all = $4.getSections();
                int held = 0;
            """
        }
        val begin = if (!SectionPatch.lease) "" else """
            if ($4.getClass() == net.minecraft.world.level.chunk.ProtoChunk.class) {
                while (held < all.length) {
                    all[held].orionAcquireSurface();
                    held++;
                }
            }
        """
        val release = if (!SectionPatch.lease) "" else """
            while (held > 0) {
                held--;
                all[held].orionReleaseSurface();
            }
        """
        wrapper.setBody("""
            {
                $CONTEXT[] owner = new $CONTEXT[1];
                $acquire
                try { $begin this.orionBuildSurface(${'$'}${'$'}, owner); }
                finally {
                    try { if (owner[0] != null) owner[0].orionRelease(); }
                    finally { $release }
                }
            }
        """)
        cc.addMethod(wrapper)
    }
}
