package io.github.eath1283.worldgend

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull
import kotlin.test.assertSame

class MaterialPlanTest {
    @Test
    fun orderedVerticalGradients() {
        val plan = MaterialPlan(-4, 8)
        val first = Any()
        val last = Any()
        plan.vertical(0, 3, last)
        plan.vertical(-4, -2, first)
        assertSame(first, plan.choose(0, -4))
        assertSame(plan, plan.choose(0, -3))
        assertSame(last, plan.choose(0, -2))
        assertSame(last, plan.choose(0, 0))
        assertSame(plan, plan.choose(0, 1))
        assertSame(plan, plan.choose(0, 2))
        assertNull(plan.choose(0, 3))
        assertSame(plan, plan.choose(0, 4))
        assertSame(plan, plan.choose(-1, 3))
    }

    @Test
    fun uncertainOreDecisionsGoBackToVanilla() {
        val plan = MaterialPlan(7, 2)
        plan.ore(floatArrayOf(-1f, 0f, -0.0f, Float.MIN_VALUE))
        plan.ore(floatArrayOf(1f, -1f, Float.NaN, -1f))
        assertSame(plan, plan.choose(0, 7))
        assertNull(plan.choose(0, 8))
        assertSame(plan, plan.choose(2, 7))
        assertSame(plan, plan.choose(2, 8))
    }

    @Test
    fun releasesEachBoundBuffer() {
        val plan = MaterialPlan(-64, 128)
        var closed = 0
        plan.buffers[Any()] = AutoCloseable { closed++ }
        plan.buffers[Any()] = AutoCloseable { closed++ }
        plan.close()
        assertEquals(2, closed)
    }
}
