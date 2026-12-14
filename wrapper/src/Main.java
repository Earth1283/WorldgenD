import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.io.PrintWriter;
import java.lang.management.ManagementFactory;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.nio.file.StandardCopyOption;
import java.security.MessageDigest;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Random;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

public final class Main {
    private static final int MIN_JAVA = 25;
    private static final String ENGINE = "io.github.eath1283.worldgend.HeadlessWorldgenKt";
    private static final String MANIFEST = "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json";
    private static final Pattern PROGRESS = Pattern.compile("WGD_PROGRESS completed=(\\d+) total=(\\d+) elapsedMs=(\\d+)");
    static final List<String> SCHEDULERS = Arrays.asList("mosaic", "orion", "orion2", "orion2.1", "orion2.2",
        "orion3", "orion4", "orion5", "orion5.1", "orion5.2", "orion5.3", "orion5.4",
        "orion5.5", "orion5.6", "orion5.7", "orion5.8", "orion5.9", "orion5.10");
    static final List<String> COLLECTORS = Arrays.asList("parallel", "g1", "zgc");
    static final Map<String, String> ORION_BENCHMARKS = new LinkedHashMap<>();
    static {
        ORION_BENCHMARKS.put("orion59-65k", "orion5.9");
        ORION_BENCHMARKS.put("orion510-65k", "orion5.10");
    }
    static final String PRESETS = String.join("|", ORION_BENCHMARKS.keySet());
    static final List<String> ORION_BENCHMARK_JVM_ARGS = Arrays.asList("-Dorion.maxinflight=32",
        "-Dworldgen.progress=false", "-Xlog:gc:file=gc.log:time,uptime,level,tags");
    private static final List<String> VECTOR_SCHEDULERS = Arrays.asList("orion5.1", "orion5.2",
        "orion5.5", "orion5.6", "orion5.7", "orion5.8", "orion5.9", "orion5.10");

    private String mcVersion = "26.1.1";
    private long seed = 69;
    private int size = 96;
    private String scheduler = "orion5.7";
    private String gc = "parallel";
    private int heapGb = 0;
    private int threads = Runtime.getRuntime().availableProcessors();
    private boolean pretouch = false;
    private boolean save = true;
    private boolean verbose = false;
    private final Path home = Paths.get(System.getProperty("worldgend.home",
        System.getenv("WORLDGEND_HOME") != null ? System.getenv("WORLDGEND_HOME") : "worldgend-data")).toAbsolutePath();

    public static void main(String[] args) throws Exception {
        if (javaMajor() < MIN_JAVA) {
            System.err.println("worldgend needs Java " + MIN_JAVA + "+ (running " + System.getProperty("java.version") + ").");
            System.err.println("Get one at https://adoptium.net/ and run: java -jar worldgend.jar");
            System.exit(1);
        }
        if (System.getProperty("worldgend.worker") != null) {
            runEngine();
            return;
        }
        Main m = new Main();
        if (args.length > 0) {
            System.exit(m.execute(args) ? 0 : 1);
        }
        m.repl();
    }

    private static int javaMajor() {
        String v = System.getProperty("java.specification.version");
        return Integer.parseInt(v.startsWith("1.") ? v.substring(2) : v);
    }

    private static void runEngine() {
        int code = 0;
        try {
            Class.forName(ENGINE).getMethod("main", String[].class).invoke(null, (Object) new String[0]);
        } catch (Throwable t) {
            Throwable c = t.getCause() != null ? t.getCause() : t;
            c.printStackTrace();
            code = 1;
        }
        System.out.flush();
        Runtime.getRuntime().halt(code);
    }

    private void repl() throws IOException {
        System.out.println("worldgend - headless Minecraft chunk generation. Type 'help' for commands.");
        System.out.println("data dir: " + home);
        BufferedReader in = new BufferedReader(new InputStreamReader(System.in));
        while (true) {
            System.out.print("worldgend> ");
            System.out.flush();
            String line = in.readLine();
            if (line == null || !execute(line.trim().split("\\s+"))) {
                if (line == null || isQuit(line.trim())) return;
            }
        }
    }

    private static boolean isQuit(String line) {
        return line.equals("quit") || line.equals("exit") || line.equals("q");
    }

    /** Returns false on quit or error. */
    private boolean execute(String[] p) {
        if (p[0].isEmpty()) return true;
        try {
            switch (p[0]) {
                case "help": case "?": help(); return true;
                case "show": show(); return true;
                case "set":
                    if (p.length < 3) throw new IllegalArgumentException("usage: set <key> <value>");
                    set(p[1], p[2]);
                    return true;
                case "fetch":
                    if (p.length == 2 && p[1].startsWith("version=")) set("version", p[1].substring(8));
                    else if (p.length != 1) throw new IllegalArgumentException("usage: fetch [version=VERSION]");
                    fetchServer();
                    return true;
                case "run": case "generate": return runCommand(p);
                case "quit": case "exit": case "q": return false;
                default: throw new IllegalArgumentException("unknown command '" + p[0] + "' (try 'help')");
            }
        } catch (Exception e) {
            System.out.println("error: " + e.getMessage());
            return false;
        }
    }

    static Map<String, String> benchmarkSettings(String preset) {
        String scheduler = ORION_BENCHMARKS.get(preset);
        if (scheduler == null) throw new IllegalArgumentException("available presets are " + PRESETS);
        Map<String, String> settings = new LinkedHashMap<>();
        settings.put("mc_version", "26.3");
        settings.put("scheduler", scheduler);
        settings.put("size", "256");
        settings.put("seed", "69");
        settings.put("heap", "16");
        settings.put("workers", "7");
        settings.put("gc", "parallel");
        settings.put("pretouch", "true");
        settings.put("save", "false");
        settings.put("verbose", "false");
        return settings;
    }

    private boolean runCommand(String[] command) throws Exception {
        Map<String, String> settings = new LinkedHashMap<>();
        List<String> jvmArgs = new ArrayList<>();
        for (int i = 1; i < command.length; i++) {
            String[] pair = command[i].split("=", 2);
            if (pair.length != 2) throw new IllegalArgumentException("expected key=value, got " + command[i]);
            if (pair[0].equals("jvm-arg")) jvmArgs.add(pair[1]);
            else settings.put(pair[0], pair[1]);
        }
        String preset = settings.remove("preset");
        if (preset != null) {
            benchmarkSettings(preset).forEach(this::set);
            jvmArgs.addAll(0, ORION_BENCHMARK_JVM_ARGS);
        }
        settings.forEach(this::set);
        return run(jvmArgs);
    }

    private void help() {
        System.out.println(
            "  run [key=value ...]   generate a world; repeat jvm-arg=ARG to pass worker JVM flags\n"
          + "  run preset=" + PRESETS + "  benchmark Minecraft 26.3 with Orion 5.9 or 5.10\n"
          + "  show                  print settings\n"
          + "  set <key> <value>     seed (number|random), size (chunks per side, multiple of 16),\n"
          + "                        scheduler (" + String.join("|", SCHEDULERS) + "), heap (GB|auto),\n"
          + "                        workers (count|auto), save (on|off), verbose (on|off), version (Minecraft)\n"
          + "                        gc (parallel|g1|zgc), pretouch (on|off)\n"
          + "  fetch [version=X]     download the Mojang server jar now (otherwise done on first run)\n"
          + "  quit                  exit (Ctrl-C also stops a running job)");
    }

    private void show() {
        System.out.println("  seed      " + seed);
        System.out.println("  size      " + size + "x" + size + " chunks (" + (long) size * size + " chunks)");
        System.out.println("  scheduler " + scheduler);
        System.out.println("  heap      " + (heapGb == 0 ? "auto (" + autoHeapGb() + "g)" : heapGb + "g"));
        System.out.println("  gc        " + gc);
        System.out.println("  pretouch  " + (pretouch ? "on" : "off"));
        System.out.println("  workers   " + threads);
        System.out.println("  save      " + (save ? "on" : "off"));
        System.out.println("  verbose   " + (verbose ? "on" : "off"));
        System.out.println("  version   " + mcVersion);
    }

    private void set(String key, String value) {
        switch (key) {
            case "seed": seed = value.equals("random") ? new Random().nextLong() : Long.parseLong(value); break;
            case "size":
                int s = Integer.parseInt(value);
                if (s < 16 || s % 16 != 0) throw new IllegalArgumentException("size must be a positive multiple of 16");
                size = s;
                break;
            case "scheduler":
                if (!SCHEDULERS.contains(value)) throw new IllegalArgumentException("scheduler must be one of " + SCHEDULERS);
                scheduler = value;
                break;
            case "heap": heapGb = value.equals("auto") ? 0 : Integer.parseInt(value.replaceAll("[gG]$", "")); break;
            case "gc":
                if (!COLLECTORS.contains(value)) throw new IllegalArgumentException("gc must be one of " + COLLECTORS);
                gc = value;
                break;
            case "pretouch": pretouch = flag(value); break;
            case "workers": case "threads":
                int n = Integer.parseInt(value.equals("auto") ? String.valueOf(Runtime.getRuntime().availableProcessors()) : value);
                if (n < 1) throw new IllegalArgumentException("workers must be at least 1");
                threads = n;
                break;
            case "save": save = flag(value); break;
            case "verbose": verbose = flag(value); break;
            case "version": case "mc_version": case "mc-version":
                if (!validVersion(value)) throw new IllegalArgumentException("version: invalid value '" + value + "'");
                mcVersion = value;
                break;
            default: throw new IllegalArgumentException("unknown setting '" + key + "'");
        }
    }

    private static boolean flag(String v) {
        return v.equals("on") || v.equals("true") || v.equals("yes");
    }

    static boolean validVersion(String value) {
        return value.matches("[0-9A-Za-z._-]+");
    }

    private int autoHeapGb() {
        long ramGb = 8;
        try {
            Object os = ManagementFactory.getOperatingSystemMXBean();
            ramGb = ((Number) os.getClass().getMethod("getTotalMemorySize").invoke(os)).longValue() >> 30;
        } catch (Exception ignored) {
        }
        return (int) Math.max(2, Math.min(16, ramGb * 6 / 10));
    }

    private Path serversDir() {
        return home.resolve("servers");
    }

    private Path serverJar() {
        return serversDir().resolve("mojang-" + mcVersion.replace('.', '-') + "-server.jar");
    }

    private void fetchServer() throws Exception {
        Path jar = serverJar();
        if (Files.isRegularFile(jar)) {
            System.out.println("server jar present: " + jar);
            return;
        }
        System.out.println("Downloading Mojang's " + mcVersion + " server jar from Mojang (subject to https://aka.ms/MinecraftEULA)...");
        String manifest = httpText(MANIFEST);
        Matcher m = Pattern.compile("\"id\"\\s*:\\s*\"" + Pattern.quote(mcVersion) + "\"[^}]*?\"url\"\\s*:\\s*\"([^\"]+)\"").matcher(manifest);
        if (!m.find()) throw new IOException("Minecraft version " + mcVersion + " not found in Mojang's manifest");
        String versionJson = httpText(m.group(1));
        int at = versionJson.indexOf("\"server\"");
        int end = at < 0 ? -1 : versionJson.indexOf('}', at);
        if (end < 0) throw new IOException("version " + mcVersion + " has no server download");
        String block = versionJson.substring(at, end);
        String url = grab(block, "url");
        String sha1 = grab(block, "sha1");
        Files.createDirectories(serversDir());
        Path tmp = serversDir().resolve("download.part");
        MessageDigest md = MessageDigest.getInstance("SHA-1");
        HttpURLConnection c = open(url);
        long total = c.getContentLengthLong(), got = 0, shown = -1;
        boolean tty = isTerminal();
        try (InputStream in = c.getInputStream(); OutputStream out = Files.newOutputStream(tmp)) {
            byte[] buf = new byte[1 << 16];
            for (int n; (n = in.read(buf)) > 0; ) {
                out.write(buf, 0, n);
                md.update(buf, 0, n);
                got += n;
                if (tty && total > 0 && got >> 20 != shown) {
                    shown = got >> 20;
                    System.out.print("\r  " + shown + " / " + (total >> 20) + " MiB");
                }
            }
        }
        if (tty) System.out.println();
        StringBuilder hex = new StringBuilder();
        for (byte b : md.digest()) hex.append(String.format("%02x", b));
        if (!hex.toString().equals(sha1)) {
            Files.delete(tmp);
            throw new IOException("sha1 mismatch for downloaded server jar");
        }
        Files.move(tmp, jar, StandardCopyOption.REPLACE_EXISTING);
        System.out.println("saved " + jar);
    }

    private static String grab(String block, String key) throws IOException {
        Matcher m = Pattern.compile("\"" + key + "\"\\s*:\\s*\"([^\"]+)\"").matcher(block);
        if (!m.find()) throw new IOException("missing '" + key + "' in Mojang metadata");
        return m.group(1);
    }

    private static HttpURLConnection open(String url) throws IOException {
        HttpURLConnection c = (HttpURLConnection) new URL(url).openConnection();
        c.setConnectTimeout(15000);
        c.setReadTimeout(30000);
        return c;
    }

    private static String httpText(String url) throws IOException {
        try (InputStream in = open(url).getInputStream()) {
            java.io.ByteArrayOutputStream out = new java.io.ByteArrayOutputStream();
            byte[] buf = new byte[1 << 16];
            for (int n; (n = in.read(buf)) > 0; ) out.write(buf, 0, n);
            return new String(out.toByteArray(), StandardCharsets.UTF_8);
        }
    }

    private List<String> workerCommand(Path progress, List<String> jvmArgs) throws Exception {
        String self = Paths.get(Main.class.getProtectionDomain().getCodeSource().getLocation().toURI()).toString();
        int heap = heapGb == 0 ? autoHeapGb() : heapGb;
        List<String> c = new ArrayList<>(Arrays.asList(
            Paths.get(System.getProperty("java.home"), "bin", "java").toString(), "-Xmx" + heap + "g"));
        if (pretouch) c.addAll(Arrays.asList("-Xms" + heap + "g", "-XX:+AlwaysPreTouch"));
        c.add(gc.equals("g1") ? "-XX:+UseG1GC" : gc.equals("zgc") ? "-XX:+UseZGC" : "-XX:+UseParallelGC");
        if (scheduler.equals("orion5.10") && gc.equals("parallel")
            && !jvmArgs.contains("-XX:+UseCompactObjectHeaders") && !jvmArgs.contains("-XX:-UseCompactObjectHeaders")) {
            c.add("-XX:+UseCompactObjectHeaders");
        }
        if (VECTOR_SCHEDULERS.contains(scheduler)) c.add("--add-modules=jdk.incubator.vector");
        c.addAll(Arrays.asList(
            "-Dworldgend.worker=true",
            "-Dworldgen.serverjar=" + serverJar(),
            "-Dscheduler=" + scheduler,
            "-Dmax.bg.threads=" + threads,
            "-Dmosaic.tile=" + size / 16,
            "-Dworldgen.progress=true",
            "-Dworldgen.progressfile=" + progress,
            "-Dsaveworld=" + save));
        if (seed != 69) c.add("-Dworldgen.seed=" + seed);
        boolean v5 = scheduler.startsWith("orion5");
        if (v5 || scheduler.equals("orion3") || scheduler.equals("orion4")) c.add("-Dorion.patchReentrancy=true");
        if (v5 || scheduler.equals("orion4")) c.add("-Dorion.patchStructureGenState=true");
        if (v5) c.add("-Dorion.patchParallelSteps=true");
        c.addAll(jvmArgs);
        c.addAll(Arrays.asList("-jar", self));
        return c;
    }

    private boolean run(List<String> jvmArgs) throws Exception {
        if (!Files.isRegularFile(serverJar())) fetchServer();
        Files.createDirectories(home);
        Path progress = home.resolve("progress.txt");
        Files.deleteIfExists(progress);
        Files.deleteIfExists(home.resolve(resultFile(scheduler)));
        System.out.println("seed " + seed + ", " + size + "x" + size + " chunks, " + scheduler);
        List<String> cmd = workerCommand(progress, jvmArgs);
        Process proc = new ProcessBuilder(cmd).directory(home.toFile()).redirectErrorStream(true).start();
        Thread killer = new Thread(proc::destroyForcibly);
        Runtime.getRuntime().addShutdownHook(killer);
        proc.getOutputStream().close();
        Path logPath = home.resolve("last-run.log");
        Thread drain = new Thread(() -> drain(proc.getInputStream(), logPath));
        drain.start();
        long start = System.nanoTime();
        watchProgress(proc, progress);
        int code = proc.waitFor();
        drain.join();
        try { Runtime.getRuntime().removeShutdownHook(killer); } catch (IllegalStateException ignored) { }
        printResult(code);
        System.out.printf(Locale.ROOT, "%s in %.1fs (log: %s)%n", code == 0 ? "finished" : "FAILED (exit " + code + ")",
            (System.nanoTime() - start) / 1e9, logPath);
        if (code != 0) tailLog(logPath, 15);
        if (code == 0 && save) archiveWorld();
        return code == 0;
    }

    private void drain(InputStream in, Path logPath) {
        try (BufferedReader r = new BufferedReader(new InputStreamReader(in, StandardCharsets.UTF_8));
             PrintWriter log = new PrintWriter(Files.newBufferedWriter(logPath))) {
            for (String line; (line = r.readLine()) != null; ) {
                log.println(line);
                if (verbose) System.out.println(line);
            }
        } catch (IOException e) {
            System.out.println("log error: " + e.getMessage());
        }
    }

    private void watchProgress(Process proc, Path file) throws Exception {
        boolean tty = isTerminal();
        long offset = 0;
        int lastDecile = -1;
        boolean inline = false;
        do {
            Thread.sleep(200);
            if (Files.exists(file) && Files.size(file) > offset) {
                byte[] all = Files.readAllBytes(file);
                String chunk = new String(all, (int) offset, all.length - (int) offset, StandardCharsets.UTF_8);
                int complete = chunk.lastIndexOf('\n') + 1;
                offset += chunk.substring(0, complete).getBytes(StandardCharsets.UTF_8).length;
                Matcher m = null, last = null;
                for (String line : chunk.substring(0, complete).split("\n")) {
                    m = PROGRESS.matcher(line);
                    if (m.find()) last = m;
                }
                if (last == null) continue;
                long done = Long.parseLong(last.group(1)), total = Long.parseLong(last.group(2));
                double sec = Long.parseLong(last.group(3)) / 1000.0;
                int decile = (int) (done * 10 / Math.max(1, total));
                if (tty) {
                    System.out.print("\r" + bar(done, total) + String.format(Locale.ROOT, " %d/%d chunks  %.0f/s", done, total, done / Math.max(sec, 0.001)));
                    inline = true;
                } else if (decile != lastDecile) {
                    lastDecile = decile;
                    System.out.println(decile * 10 + "% (" + done + "/" + total + ")");
                }
            }
        } while (proc.isAlive());
        if (inline) System.out.println();
    }

    private void printResult(int code) throws IOException {
        Path res = home.resolve(resultFile(scheduler));
        if (code != 0 || !Files.exists(res)) return;
        List<String> lines = Files.readAllLines(res);
        Matcher m = Pattern.compile("ok=(\\d+) failed=(\\d+) totalMs=(\\d+)").matcher(lines.get(0));
        if (m.find()) {
            double ok = Double.parseDouble(m.group(1)), ms = Double.parseDouble(m.group(3));
            System.out.printf(Locale.ROOT, "%.0f chunks, %s failed, %.1f chunks/s (%.2f ms/chunk effective)%n",
                ok, m.group(2), ok * 1000 / ms, ms / ok);
        }
        for (String l : lines) if (l.startsWith("MSPC")) System.out.println(l);
    }

    static String resultFile(String scheduler) {
        return scheduler.equals("mosaic") ? "mosaic_result.txt" : "orion_result.txt";
    }

    private static void tailLog(Path log, int n) throws IOException {
        List<String> l = Files.readAllLines(log);
        for (String s : l.subList(Math.max(0, l.size() - n), l.size())) System.out.println("  " + s);
    }

    private void archiveWorld() throws IOException {
        Path world = serversDir().resolve(".run").resolve("headless");
        if (!Files.isDirectory(world)) return;
        Path worlds = home.resolve("worlds");
        Files.createDirectories(worlds);
        Path dest = worlds.resolve("seed" + seed + "-" + size + "x" + size);
        if (Files.exists(dest)) dest = worlds.resolve(dest.getFileName() + "-" + System.currentTimeMillis() / 1000);
        Files.move(world, dest);
        System.out.println("world: " + dest);
    }

    private static String bar(long done, long total) {
        int w = 30, fill = (int) (w * done / Math.max(1, total));
        StringBuilder sb = new StringBuilder("[");
        for (int i = 0; i < w; i++) sb.append(i < fill ? '#' : '-');
        return sb.append(String.format(Locale.ROOT, "] %3d%%", 100 * done / Math.max(1, total))).toString();
    }

    private static boolean isTerminal() {
        try {
            java.io.Console c = System.console();
            if (c == null) return false;
            Object t = java.io.Console.class.getMethod("isTerminal").invoke(c);
            return Boolean.TRUE.equals(t);
        } catch (NoSuchMethodException e) {
            return true;
        } catch (Exception e) {
            return false;
        }
    }
}
