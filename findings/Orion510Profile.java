import jdk.jfr.consumer.RecordedEvent;
import jdk.jfr.consumer.RecordedFrame;
import jdk.jfr.consumer.RecordedThread;
import jdk.jfr.consumer.RecordingFile;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Comparator;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;
import java.util.regex.Pattern;

/** Usage: java findings/Orion510Profile.java build/orion510/flight_* > profile.csv */
public final class Orion510Profile {
    private static final Pattern ADDRESS = Pattern.compile("/0x[0-9a-fA-F]+|\\.0x[0-9a-fA-F]+");
    private final Map<String, Map<String, Long>> totals = new TreeMap<>();
    private final Map<Long, long[]> timeline = new TreeMap<>();

    private void add(String kind, String key, long value) {
        totals.computeIfAbsent(kind, k -> new HashMap<>()).merge(key, value, Long::sum);
    }

    private static String method(RecordedFrame frame) {
        var m = frame.getMethod();
        return ADDRESS.matcher(m.getType().getName()).replaceAll("") + "." + m.getName();
    }

    // First relevant frame wins. A noise kernel reached from a material rule counts as noise.
    private static String category(List<RecordedFrame> stack) {
        for (var frame : stack) {
            var name = frame.getMethod().getType().getName();
            if (name.contains(".synth.") || name.contains(".VolumeNoise") || name.endsWith(".VolumeVector"))
                return "noise";
            if (name.contains(".levelgen.material.") || name.endsWith(".MaterialPlan")) return "material";
            if (name.contains(".Aquifer$") || name.endsWith(".MutableDoubleScratch") || name.endsWith(".AquiferGrid"))
                return "aquifer";
            if (name.contains(".levelgen.densityfunction.") || name.contains(".Beardifier") || name.endsWith(".VolumeCell"))
                return "density";
            if (name.contains(".lighting.") || name.endsWith(".LightSnapshot")) return "light";
            if (name.contains(".levelgen.feature.")) return "feature";
            if (name.contains(".biome.") || name.endsWith(".ClimateIndex")) return "biome";
            if (name.endsWith(".NoiseBasedChunkGenerator") || name.endsWith(".LevelChunkSection")
                    || name.endsWith(".PalettedContainer") || name.endsWith(".Heightmap")) return "terrain/block";
            if (name.contains(".c1gc.")) return "c1gc";
        }
        return "other";
    }

    private static String noiseCaller(List<RecordedFrame> stack) {
        boolean kernel = false;
        for (var frame : stack) {
            var type = frame.getMethod().getType().getName();
            String method = frame.getMethod().getName();
            if (type.endsWith(".VolumeNoise") && method.equals("point")) return "scalar/other";
            kernel |= type.contains(".VolumeNoise") || type.endsWith(".VolumeVector");
            if (type.contains(".synth.") && method.equals("addToVolume")) return "volume";
        }
        return kernel ? "volume" : "scalar/other";
    }

    private static String bufferCaller(List<RecordedFrame> stack) {
        for (var frame : stack) {
            var type = frame.getMethod().getType().getName();
            if (type.endsWith(".MaterialRuleContext")) return "material";
            if (type.endsWith(".SamplerContext") && frame.getMethod().getName().equals("sampleVolumeCached"))
                return "sampler cache";
            if (type.contains(".MultiNoiseBiomeSource")) return "biome";
        }
        return "other";
    }

    private static String site(List<RecordedFrame> stack) {
        for (var frame : stack) {
            String type = frame.getMethod().getType().getName();
            if (type.startsWith("net.minecraft.") || type.startsWith("io.github.eath1283.")) return method(frame);
        }
        return method(stack.getFirst());
    }

    private static String randomCaller(List<RecordedFrame> stack) {
        for (var frame : stack) {
            String type = frame.getMethod().getType().getName();
            if (type.startsWith("net.minecraft.") && !type.contains(".Xoroshiro")
                    && !type.endsWith(".PositionalRandomFactory") && !type.endsWith(".RandomSource")) {
                return method(frame);
            }
        }
        return "unknown";
    }

    // First caller outside the utility class. JIT inlining can leave several frames of the same class.
    private static String caller(List<RecordedFrame> stack) {
        var leaf = stack.getFirst();
        String type = leaf.getMethod().getType().getName();
        for (var frame : stack) {
            String name = frame.getMethod().getType().getName();
            if (!name.equals(type) && (name.startsWith("net.minecraft.") || name.startsWith("io.github.eath1283.")))
                return method(leaf) + " from " + method(frame);
        }
        return method(leaf) + " from unknown";
    }

    private static String group(RecordedThread thread) {
        String name = thread == null ? "" : thread.getJavaName();
        if (name == null) return "other";
        if (name.startsWith("Worker-Main")) return "worker";
        if (name.startsWith("orion5-poll")) return "poll";
        if (name.startsWith("IO-Worker") || name.startsWith("c1gc-")) return "io";
        return "other";
    }

    private void process(RecordedEvent event, long millis) {
        String name = event.getEventType().getName();
        boolean cpu = name.equals("jdk.ExecutionSample");
        if (!cpu && !name.equals("jdk.ObjectAllocationSample")) return;
        String group = group(cpu ? event.getThread("sampledThread") : event.getThread());
        long weight = cpu ? 1 : event.getLong("weight");
        add(cpu ? "samples" : "bytes", group, weight);
        long[] bucket = timeline.computeIfAbsent(millis / 1000, k -> new long[5]);
        if (cpu) {
            switch (group) {
                case "worker" -> bucket[0]++;
                case "poll" -> bucket[1]++;
                case "io" -> bucket[2]++;
                default -> bucket[3]++;
            }
        } else {
            bucket[4] += weight;
        }
        if (event.getStackTrace() == null || event.getStackTrace().getFrames().isEmpty()) return;
        List<RecordedFrame> stack = event.getStackTrace().getFrames();
        if (cpu && group.equals("worker")) {
            String category = category(stack);
            add("worker_leaf", method(stack.getFirst()), 1);
            add("worker_caller", caller(stack), 1);
            if (stack.getFirst().getMethod().getType().getName().equals("java.util.BitSet"))
                add("worker_bitset", site(stack), 1);
            add("worker_group", category, 1);
            if (category.equals("noise")) add("worker_noise", noiseCaller(stack), 1);
        } else if (cpu && (group.equals("io") || group.equals("poll"))) {
            add(group + "_leaf", method(stack.getFirst()), 1);
        } else if (!cpu && group.equals("worker")) {
            add("worker_alloc", category(stack), weight);
            String site = site(stack);
            add("worker_site", site, weight);
            var cls = event.getClass("objectClass");
            if (cls != null) {
                String allocated = ADDRESS.matcher(cls.getName()).replaceAll("");
                add("worker_class", allocated, weight);
                add("worker_site_class", site + " -> " + allocated, weight);
            }
            if (site.endsWith(".DensityBuffer.<init>")) add("worker_buffers", bufferCaller(stack), weight);
            if (site.contains(".Xoroshiro")) add("worker_random", randomCaller(stack), weight);
        }
    }

    private void profile(Path folder) throws IOException {
        String[] times = Files.readString(folder.resolve("window.txt")).trim().split(" ");
        long start = Long.parseLong(times[0]), end = Long.parseLong(times[1]);
        try (var jfr = new RecordingFile(folder.resolve("profile.jfr"))) {
            while (jfr.hasMoreEvents()) {
                RecordedEvent event = jfr.readEvent();
                long time = event.getStartTime().toEpochMilli();
                if (time >= start && time <= end) process(event, time - start);
            }
        }
        if (!totals.containsKey("worker_leaf")) throw new IOException("No worker samples in " + folder);
        totals.forEach((kind, values) -> values.entrySet().stream()
            .sorted(Map.Entry.<String, Long>comparingByValue(Comparator.reverseOrder())
                .thenComparing(Map.Entry.comparingByKey()))
            .limit(30)
            .forEach(e -> System.out.printf("%s,%s,%s,%d%n", folder.getFileName(), kind, e.getKey(), e.getValue())));
        try (var out = Files.newBufferedWriter(folder.resolve("seconds.csv"))) {
            out.write("second,worker,poll,io,other,sampled_bytes\n");
            for (var entry : timeline.entrySet()) {
                var b = entry.getValue();
                out.write("%d,%d,%d,%d,%d,%d%n".formatted(entry.getKey(), b[0], b[1], b[2], b[3], b[4]));
            }
        }
    }

    public static void main(String[] args) throws IOException {
        System.out.println("label,kind,key,value");
        for (String path : args) new Orion510Profile().profile(Path.of(path));
    }
}
