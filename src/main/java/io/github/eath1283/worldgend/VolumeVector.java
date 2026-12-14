package io.github.eath1283.worldgend;

import jdk.incubator.vector.FloatVector;
import jdk.incubator.vector.VectorSpecies;

final class VolumeVector {
    private static final VectorSpecies<Float> LANES = FloatVector.SPECIES_PREFERRED;

    static int width() {
        return LANES.length();
    }

    static int add(float[] relative, float[] alpha, float[] out, int base, int start, int end,
                   float ax, float az, float amplitude,
                   float a0, float b0, float c0, float d0, float a1, float b1, float c1, float d1,
                   float ay0, float by0, float cy0, float dy0, float ay1, float by1, float cy1, float dy1) {
        FloatVector x = FloatVector.broadcast(LANES, ax);
        FloatVector z = FloatVector.broadcast(LANES, az);
        int y = start;
        for (int limit = start + LANES.loopBound(end-start); y < limit; y += LANES.length()) {
            FloatVector v = FloatVector.fromArray(LANES, relative, y);
            FloatVector t = FloatVector.fromArray(LANES, alpha, y);
            FloatVector w = v.sub(1f);
            FloatVector pa0 = v.mul(ay0).add(a0);
            FloatVector pb0 = v.mul(by0).add(b0);
            FloatVector pc0 = w.mul(cy0).add(c0);
            FloatVector pd0 = w.mul(dy0).add(d0);
            FloatVector xa0 = pa0.add(x.mul(pb0.sub(pa0)));
            FloatVector xc0 = pc0.add(x.mul(pd0.sub(pc0)));
            FloatVector near = xa0.add(t.mul(xc0.sub(xa0)));
            FloatVector pa1 = v.mul(ay1).add(a1);
            FloatVector pb1 = v.mul(by1).add(b1);
            FloatVector pc1 = w.mul(cy1).add(c1);
            FloatVector pd1 = w.mul(dy1).add(d1);
            FloatVector xa1 = pa1.add(x.mul(pb1.sub(pa1)));
            FloatVector xc1 = pc1.add(x.mul(pd1.sub(pc1)));
            FloatVector far = xa1.add(t.mul(xc1.sub(xa1)));
            FloatVector previous = FloatVector.fromArray(LANES, out, base + y);
            previous.add(near.add(z.mul(far.sub(near))).mul(amplitude)).intoArray(out, base + y);
        }
        return y;
    }
}
