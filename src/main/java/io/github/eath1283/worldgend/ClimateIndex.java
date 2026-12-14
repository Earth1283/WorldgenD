package io.github.eath1283.worldgend;

import java.util.Arrays;
import java.util.IdentityHashMap;
import java.util.concurrent.atomic.LongAdder;

/** Preorder traversal of the server's own climate tree. Only the default distance metric uses this path. */
public final class ClimateIndex {
    public static final LongAdder verified = new LongAdder();
    private static final int LIMIT = 100_000_000;
    private final ThreadLocal<Object> previous;
    private final IdentityHashMap<Object, Integer> leaves = new IdentityHashMap<>();
    private int[] next = new int[32];
    private Object[] nodes = new Object[32];
    private Object[] values = new Object[32];
    private int[] limits = new int[32 * 14];
    private int size;
    private boolean supported = true;

    public ClimateIndex(ThreadLocal<Object> previous) {
        this.previous = previous;
    }

    public int begin() {
        if (size == next.length) {
            next = Arrays.copyOf(next, size * 2);
            nodes = Arrays.copyOf(nodes, size * 2);
            values = Arrays.copyOf(values, size * 2);
            limits = Arrays.copyOf(limits, size * 2 * 14);
        }
        return size++;
    }

    private static boolean valid(long x) { return -LIMIT <= x && x <= LIMIT; }

    public void bounds(int row, int axis, long low, long high) {
        if (!valid(low) || !valid(high) || low > high) supported = false;
        int i = 14 * row + 2 * axis;
        limits[i] = (int) low;
        limits[i + 1] = (int) high;
    }

    public void end(int row) { next[row] = size; }

    public void leaf(int row, Object leaf, Object value) {
        leaves.put(leaf, row);
        nodes[row] = leaf;
        values[row] = value;
    }

    private static long squared(int[] r, int i, int x) {
        long diff = Math.max(0, Math.max(r[i] - x, x - r[i+1]));
        return diff * diff;
    }

    private long distance(int row, long limit, int t, int h, int c, int e, int y, int w) {
        int p = row * 14;
        int[] r = limits;
        long partial = squared(r, p + 8, y) + squared(r, p + 10, w) + squared(r, p + 4, c);
        if (partial >= limit) return partial;
        return partial + squared(r, p, t) + squared(r, p + 2, h) + squared(r, p + 6, e) + squared(r, p + 12, 0);
    }

    public int search(long t, long h, long c, long e, long y, long w) {
        if (!supported || !valid(t) || !valid(h) || !valid(c) || !valid(e) || !valid(y) || !valid(w)) return -1;
        if (size == 1) return 0;
        Object old = previous.get();
        int best = -1;
        long min = Long.MAX_VALUE;
        if (old != null) {
            Integer prior = leaves.get(old);
            if (prior == null) return -1;
            best = prior;
            min = distance(best, Long.MAX_VALUE, (int)t, (int)h, (int)c, (int)e, (int)y, (int)w);
            if (min == 0L) return best;
        }
        // Strict improvement preserves the previous leaf and then visitation order on ties.
        for (int i = 1; i < size;) {
            long d = distance(i, min, (int)t, (int)h, (int)c, (int)e, (int)y, (int)w);
            if (d >= min) {
                i = next[i];
            } else {
                if (nodes[i] != null) {
                    best = i;
                    min = d;
                    if (d == 0L) break;
                }
                i++;
            }
        }
        return best;
    }

    public Object select(int i) {
        previous.set(nodes[i]);
        return values[i];
    }

    public void compare(int i) {
        if (previous.get() != nodes[i]) throw new IllegalStateException("Climate leaf mismatch");
        verified.increment();
    }
}
