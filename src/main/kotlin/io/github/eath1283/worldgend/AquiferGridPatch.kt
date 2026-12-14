package io.github.eath1283.worldgend

import javassist.CtClass
import javassist.CtField
import javassist.bytecode.LocalVariableAttribute
import javassist.bytecode.Opcode
import javassist.compiler.Javac

internal object AquiferGridPatch {
    const val TARGET = "net.minecraft.world.level.levelgen.Aquifer\$NoiseBasedAquifer"
    private const val GRID = "io.github.eath1283.worldgend.AquiferGrid"
    private val verify = java.lang.Boolean.getBoolean("orion.terrain.verify")

    fun patch(cc: CtClass) {
        val method = cc.getDeclaredMethod("computeSubstance")
        val info = method.methodInfo
        val code = info.codeAttribute
        val vars = code.getAttribute(LocalVariableAttribute.tag) as LocalVariableAttribute
        val loop = (0 until vars.tableLength()).single { vars.variableName(it) == "x1" }
        val start = vars.startPc(loop)
        val exit = start + vars.codeLength(loop)
        val ins = code.iterator()
        check(ins.byteAt(start) == Opcode.ILOAD && ins.byteAt(start + 1) == vars.index(loop) &&
            ins.byteAt(start + 2) == Opcode.ICONST_1 && ins.byteAt(start + 3) == Opcode.IF_ICMPGT &&
            start + 3 + ins.s16bitAt(start + 4) == exit) { "Unexpected aquifer search loop" }
        cc.addField(CtField.make("private final $GRID orionGrid;", cc), "new $GRID()")
        val match = """this.orionGrid.find(this.aquiferLocationCache,
            this.getIndex(xAnchor, yAnchor - 1, zAnchor), this.gridSizeX, this.gridSizeZ,
            blockX, blockY, blockZ)"""
        val scores = listOf("first", "second", "third", "fourth").map { "this.orionGrid.$it" }
        val source = if (verify) {
            val checks = scores.mapIndexed { i, s ->
                "distanceSqr${i+1} != ($s >>> 4) || closestIndex${i+1} != this.orionGrid.index($s)"
            }.joinToString(" || ")
            """{ if (!$match || $checks) throw new IllegalStateException("Wrong aquifer neighbors");
                 $GRID.verified.increment(); }"""
        } else {
            val loads = scores.mapIndexed { i, s ->
                "distanceSqr${i+1} = $s >>> 4; closestIndex${i+1} = this.orionGrid.index($s);"
            }.joinToString("\n")
            "{ if ($match) { $loads x1 = 2; } }"
        }
        val javac = Javac(cc)
        javac.recordParams(method.parameterTypes, false)
        javac.recordLocalVariables(code, if (verify) exit else start)
        javac.setMaxLocals(code.maxLocals)
        javac.compileStmnt(source)
        code.maxStack = maxOf(code.maxStack, javac.bytecode.maxStack)
        // Leave the loop intact for cold cells. Back edges must skip the preheader.
        if (verify) ins.insertAt(exit, javac.bytecode.get())
        else ins.insertExAt(start, javac.bytecode.get())
        info.rebuildStackMap(cc.classPool)
    }
}
