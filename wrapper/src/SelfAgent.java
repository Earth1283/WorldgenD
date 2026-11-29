import java.lang.instrument.Instrumentation;

/** Launcher-Agent-Class: runs inside the worker JVM before main, so no -javaagent flag is needed. */
public final class SelfAgent {
    private SelfAgent() {}

    public static void agentmain(String args, Instrumentation inst) throws Exception {
        if (System.getProperty("worldgend.worker") == null
                || !Boolean.parseBoolean(System.getProperty("worldgend.worker.agent", "true"))) return;
        Class.forName("io.github.eath1283.worldgend.OrionPatchAgent")
            .getMethod("premain", String.class, Instrumentation.class)
            .invoke(null, args, inst);
    }
}
