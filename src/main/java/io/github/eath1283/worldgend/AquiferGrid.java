package io.github.eath1283.worldgend;

import java.util.concurrent.atomic.LongAdder;

/** Four nearest aquifer points for a vertical column of a single noise chunk. */
public final class AquiferGrid {
    public static final LongAdder verified = new LongAdder();

    private int columnX, columnZ, cell = -1;
    private final int[] offset = new int[12];
    private final int[] heights = new int[12];
    private final int[] indexes = new int[12];
    public int first, second, third, fourth;

    public int index(int score) {
        return indexes[score & 15];
    }

    private boolean prepare(long[] centers, int start, int width, int depth, int x, int z) {
        cell = -1;
        int n = 11;
        for (int ix = 0; ix < 2; ix++) {
            for (int iy = 0; iy < 3; iy++) {
                for (int iz = 0; iz < 2; iz++) {
                    int index = start + ix + width * (iy * depth + iz);
                    long pos = centers[index];
                    if (pos == Long.MAX_VALUE) return false;
                    int dx = (int) (pos >> 38) - x;
                    int dz = (int) (pos << 26 >> 38) - z;
                    heights[n] = (int) (pos << 52 >> 52);
                    offset[n] = (dx * dx + dz * dz) * 16 + n;
                    indexes[n--] = index;
                }
            }
        }
        cell = start;
        columnX = x;
        columnZ = z;
        return true;
    }

    // The low nibble ranks equal distances. Later points in vanilla's X/Y/Z scan win ties.
    public boolean find(long[] centers, int start, int width, int depth, int x, int y, int z) {
        if ((cell != start || columnX != x || columnZ != z) &&
                !prepare(centers, start, width, depth, x, z)) return false;
        int a = Integer.MAX_VALUE, b = a, c = a, d = a;
        for (int i = 0; i < 12; i++) {
            int dy = heights[i] - y;
            int candidate = offset[i] + dy * dy * 16;
            int afterA = Math.max(a, candidate);
            a = Math.min(a, candidate);
            int afterB = Math.max(b, afterA);
            b = Math.min(b, afterA);
            d = Math.min(d, Math.max(c, afterB));
            c = Math.min(c, afterB);
        }
        first = a;
        second = b;
        third = c;
        fourth = d;
        return true;
    }
}
