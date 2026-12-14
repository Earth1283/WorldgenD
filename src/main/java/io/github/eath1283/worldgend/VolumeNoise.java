package io.github.eath1283.worldgend;

import java.util.concurrent.atomic.LongAdder;

/** 26.3 block volumes are Y-contiguous. Evaluate the shared vertical coordinates once per octave. */
public final class VolumeNoise {
    public static final LongAdder verified = new LongAdder();
    private static final boolean VECTOR = ModuleLayer.boot().findModule("jdk.incubator.vector").isPresent()
            && !"scalar".equals(System.getProperty("orion.simd"))
            && Boolean.parseBoolean(System.getProperty("orion.terrain.vector", "true"));
    public static final int WIDTH = VECTOR ? VolumeVector.width() : 1;
    private static final boolean VERIFY = Boolean.getBoolean("orion.terrain.verify");
    public static final LongAdder vectorVerified = new LongAdder();
    private static final double HALF = Math.nextDown(0x1.0p24);
    private static final ThreadLocal<Rows> ROWS = ThreadLocal.withInitial(Rows::new);

    private final byte[] permutation;
    private final float[] gradients;
    private final double offsetX, offsetY, offsetZ;

    public VolumeNoise(byte[] permutation, float[] gradients, double x, double y, double z) {
        this.permutation = permutation;
        this.gradients = gradients;
        offsetX = x;
        offsetY = y;
        offsetZ = z;
    }

    public static void compare(float[] computed, float[] original) {
        for (int i = 0; i < computed.length; i++) {
            if (Float.floatToRawIntBits(computed[i]) != Float.floatToRawIntBits(original[i]))
                throw new IllegalStateException("Noise value at " + i + ": " + computed[i] + " vs " + original[i]);
        }
        verified.add(computed.length);
    }

    private static double wrap(double value) {
        if (value >= -HALF && value < HALF) return value;
        return value - Math.floor(value / 0x1.0p25 + 0.5) * 0x1.0p25;
    }

    private static float fade(float f) {
        return f * f * f * (f * (f * 6 - 15) + 10);
    }

    private static float mix(float t, float a, float b) {
        return a + t * (b - a);
    }

    private static final class Rows {
        int[] cells = new int[0], ends = new int[0];
        float[] relative = new float[0], alpha = new float[0];
        int count;

        void prepare(int size, int min, int step, double scale, double offset, boolean smear, double fudge) {
            if (cells.length < size) {
                cells = new int[size];
                ends = new int[size];
                relative = new float[size];
                alpha = new float[size];
            }
            count = 0;
            for (int i = 0; i < size; i++) {
                double original = (min + i * step) * scale;
                double y = wrap(original) + offset;
                int cell = (int) Math.floor(y);
                double dy = y - cell;
                if (i == 0 || cells[count - 1] != cell) cells[count++] = cell;
                ends[count - 1] = i + 1;
                alpha[i] = fade((float) dy);
                if (smear) {
                    double limit = original >= 0 && original < dy ? original : dy;
                    dy -= (int) Math.floor(limit / fudge + 1.0e-7f) * fudge;
                }
                relative[i] = (float) dy;
            }
        }
    }

    public void add(float[] out, int nx, int ny, int nz, int minX, int minY, int minZ,
                    int stepX, int stepY, int stepZ, double horizontal, double vertical,
                    float amplitude, boolean smear, double fudge) {
        Rows rows = ROWS.get();
        rows.prepare(ny, minY, stepY, vertical, offsetY, smear, fudge);
        int base = 0;
        for (int iz = 0; iz < nz; iz++) {
            double z = wrap((minZ + iz * stepZ) * horizontal) + offsetZ;
            int cellZ = (int) Math.floor(z);
            float dz = (float) (z - cellZ);
            float az = fade(dz);
            for (int ix = 0; ix < nx; ix++) {
                double x = wrap((minX + ix * stepX) * horizontal) + offsetX;
                int cellX = (int) Math.floor(x);
                float dx = (float) (x - cellX);
                column(rows, out, base, cellX, cellZ, dx, dz, fade(dx), az, amplitude);
                base += ny;
            }
        }
    }

    // The table already includes the final permutation. Entry 256 duplicates entry 0
    // so the adjacent Z corners of each edge are one contiguous pair of triples.
    private void column(Rows rows, float[] out, int base, int cellX, int cellZ,
                        float x, float z, float ax, float az, float amplitude) {
        byte[] p = permutation;
        float[] g = gradients;
        int left = p[cellX & 255], right = p[(cellX + 1) & 255];
        float x1 = x - 1, z1 = z - 1;
        int y = 0;
        for (int r = 0; r < rows.count; r++) {
            int cell = rows.cells[r];
            int a = ((p[(left + cell) & 255] + cellZ) & 255) * 3;
            int b = ((p[(right + cell) & 255] + cellZ) & 255) * 3;
            int c = ((p[(left + cell + 1) & 255] + cellZ) & 255) * 3;
            int d = ((p[(right + cell + 1) & 255] + cellZ) & 255) * 3;
            float a0 = g[a] * x + g[a+2] * z,   a1 = g[a+3] * x + g[a+5] * z1;
            float b0 = g[b] * x1 + g[b+2] * z,  b1 = g[b+3] * x1 + g[b+5] * z1;
            float c0 = g[c] * x + g[c+2] * z,   c1 = g[c+3] * x + g[c+5] * z1;
            float d0 = g[d] * x1 + g[d+2] * z,  d1 = g[d+3] * x1 + g[d+5] * z1;
            float ay0 = g[a+1], by0 = g[b+1], cy0 = g[c+1], dy0 = g[d+1];
            float ay1 = g[a+4], by1 = g[b+4], cy1 = g[c+4], dy1 = g[d+4];
            int end = rows.ends[r];
            if (VECTOR && end - y >= WIDTH) {
                int start = y;
                y = VolumeVector.add(rows.relative, rows.alpha, out, base, start, end, ax, az, amplitude,
                        a0, b0, c0, d0, a1, b1, c1, d1, ay0, by0, cy0, dy0, ay1, by1, cy1, dy1);
                if (VERIFY) vectorVerified.add(y - start);
            }
            for (; y < end; y++) {
                float v = rows.relative[y], w = v - 1, t = rows.alpha[y];
                float near = mix(t, mix(ax, a0 + ay0 * v, b0 + by0 * v), mix(ax, c0 + cy0 * w, d0 + dy0 * w));
                float far = mix(t, mix(ax, a1 + ay1 * v, b1 + by1 * v), mix(ax, c1 + cy1 * w, d1 + dy1 * w));
                out[base + y] += amplitude * mix(az, near, far);
            }
        }
    }
}
