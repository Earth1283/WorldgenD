package io.github.eath1283.worldgend;

/** A row of 16 four-bit palette entries fits in one word. The caller checks AIR=0, rock=1. */
public final class VolumeColumn {
    private VolumeColumn() {}

    public static boolean place(long[] words, int x, int z) {
        if (words == null || words.length != 256 || ((x | z) & ~15) != 0) return false;
        int shift = x << 2;
        long occupied = 0;
        for (int y = 1; y <= 15; y++) occupied |= words[(y << 4) | z];
        if ((occupied & (15L << shift)) != 0) return false;
        long rock = 1L << shift;
        for (int y = 1; y <= 15; y++) words[(y << 4) | z] |= rock;
        return true;
    }
}
