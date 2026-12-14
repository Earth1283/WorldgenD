package io.github.eath1283.worldgend;

import java.util.concurrent.atomic.LongAdder;

public final class VolumeCell {
    public static final LongAdder verified = new LongAdder();

    private VolumeCell() {}

    private static float lerp(float a, float b, float t) {
        return a + t * (b - a);
    }

    public static void fill(float[] out, int start, int dx, int dz,
                            float a, float b, float c, float d,
                            float e, float f, float g, float h, boolean check) {
        for (int z = 0; z < 4; z++) {
            float tz = z * .25f;
            float lo0 = lerp(a, e, tz), lo1 = lerp(b, f, tz);
            float hi0 = lerp(c, g, tz), hi1 = lerp(d, h, tz);
            int i = start + z * dz;
            for (int x = 0; x < 4; x++, i += dx) {
                float tx = x * .25f;
                float lo = lerp(lo0, lo1, tx);
                float delta = (lerp(hi0, hi1, tx) - lo) * .125f;
                // Match the first value's sign of zero and all seven rounding steps.
                float v = lo + delta * 0;
                if (check) {
                    for (int j = 0; j < 8; j++, v += delta) {
                        if (Float.floatToRawIntBits(v) != Float.floatToRawIntBits(out[i+j]))
                            throw new IllegalStateException("Interpolation mismatch");
                    }
                } else {
                    out[i] = v;
                    out[i+1] = (v += delta);
                    out[i+2] = (v += delta);
                    out[i+3] = (v += delta);
                    out[i+4] = (v += delta);
                    out[i+5] = (v += delta);
                    out[i+6] = (v += delta);
                    out[i+7] = v + delta;
                }
            }
        }
        if (check) verified.add(128);
    }
}
