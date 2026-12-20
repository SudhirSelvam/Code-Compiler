import com.sun.jdi.*;
import com.sun.jdi.connect.*;
import com.sun.jdi.event.*;
import com.sun.jdi.request.*;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;
import java.util.concurrent.TimeUnit;
import java.util.regex.*;

/** Launches a local learner program with JDI and records source-line snapshots. */
public class TraceRunner {
    private static final int MAX_STEPS = 400;
    private static final int MAX_OUTPUT = 16000;

    private static String quote(String text) {
        StringBuilder result = new StringBuilder("\"");
        for (char c : text.toCharArray()) {
            switch (c) {
                case '"': result.append("\\\""); break;
                case '\\': result.append("\\\\"); break;
                case '\n': result.append("\\n"); break;
                case '\r': result.append("\\r"); break;
                case '\t': result.append("\\t"); break;
                default:
                    if (c < 32) result.append(String.format("\\u%04x", (int)c));
                    else result.append(c);
            }
        }
        return result.append('"').toString();
    }

    private static String preview(Value value, int depth) {
        if (value == null) return "null";
        if (value instanceof StringReference) {
            String text = ((StringReference)value).value();
            return quote(text.substring(0, Math.min(160, text.length()))) + (text.length() > 160 ? "…" : "");
        }
        if (depth < 2 && value instanceof ArrayReference) {
            ArrayReference array = (ArrayReference)value;
            List<String> items = new ArrayList<>();
            for (Value item : array.getValues(0, Math.min(8, array.length()))) items.add(preview(item, depth + 1));
            if (array.length() > 8) items.add("…");
            return "[" + String.join(", ", items) + "]";
        }
        if (value instanceof ObjectReference) return "<" + value.type().name() + ">";
        return value.toString();
    }

    private static class Output extends Thread {
        final InputStream source;
        final ByteArrayOutputStream bytes = new ByteArrayOutputStream();
        volatile boolean limited;
        Output(InputStream source) { this.source = source; setDaemon(true); }
        public void run() {
            byte[] buffer = new byte[1024];
            try {
                int count;
                while ((count = source.read(buffer)) != -1) {
                    synchronized (bytes) {
                        int remaining = MAX_OUTPUT - bytes.size();
                        bytes.write(buffer, 0, Math.min(count, remaining));
                        if (count > remaining) limited = true;
                    }
                }
            } catch (IOException ignored) { }
        }
        String text() { synchronized (bytes) { return new String(bytes.toByteArray(), StandardCharsets.UTF_8); } }
    }

    public static void main(String[] args) throws Exception {
        List<String> steps = new ArrayList<>();
        String error = "";
        boolean limited = false;
        VirtualMachine vm = null;
        Process process = null;
        Output stdout = null, stderr = null;
        try {
            LaunchingConnector connector = Bootstrap.virtualMachineManager().defaultConnector();
            Map<String, Connector.Argument> options = connector.defaultArguments();
            options.get("main").setValue("Main");
            options.get("options").setValue("-cp . -Dfile.encoding=UTF-8");
            options.get("suspend").setValue("true");
            vm = connector.launch(options);
            process = vm.process();
            stdout = new Output(process.getInputStream()); stdout.start();
            stderr = new Output(process.getErrorStream()); stderr.start();
            ExceptionRequest exceptions = vm.eventRequestManager().createExceptionRequest(null, false, true);
            exceptions.enable();
            final Process child = process;
            Thread input = new Thread(() -> {
                try (OutputStream stream = child.getOutputStream()) { stream.write(Files.readAllBytes(Paths.get(args[0]))); }
                catch (IOException ignored) { }
            });
            input.setDaemon(true); input.start();
            // Classes declared in the learner's file, including nested classes.
            Matcher classes = Pattern.compile("\\b(?:class|record|enum|interface)\\s+(\\w+)").matcher(Files.readString(Paths.get("Main.java")));
            Set<String> names = new HashSet<>(); names.add("Main");
            while (classes.find()) names.add(classes.group(1));
            for (String name : names) {
                ClassPrepareRequest request = vm.eventRequestManager().createClassPrepareRequest();
                request.addClassFilter(name + "*"); request.enable();
            }
            Set<Location> breakpoints = new HashSet<>();
            long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(4);
            boolean done = false;
            while (!done) {
                if (System.nanoTime() > deadline || stdout.limited || stderr.limited) {
                    limited = true;
                    error = stdout.limited || stderr.limited ? "Output limit reached." : "Dry-run time limit exceeded.";
                    break;
                }
                EventSet events = vm.eventQueue().remove(100);
                if (events == null) continue;
                for (Event event : events) {
                    if (event instanceof ClassPrepareEvent) {
                        ReferenceType type = ((ClassPrepareEvent)event).referenceType();
                        if (type.sourceName().equals("Main.java")) {
                            for (Location location : type.allLineLocations()) {
                                if (breakpoints.add(location)) vm.eventRequestManager().createBreakpointRequest(location).enable();
                            }
                        }
                    } else if (event instanceof BreakpointEvent) {
                        if (steps.size() >= MAX_STEPS) { limited = true; error = "Step limit reached (400 steps)."; done = true; break; }
                        BreakpointEvent hit = (BreakpointEvent)event;
                        StackFrame frame = hit.thread().frame(0);
                        List<String> variables = new ArrayList<>();
                        for (LocalVariable variable : frame.visibleVariables()) {
                            Value value = frame.getValue(variable);
                            variables.add(quote(variable.name()) + ":{\"type\":" + quote(variable.typeName()) + ",\"value\":" + quote(preview(value, 0)) + "}");
                            if (variables.size() == 40) break;
                        }
                        Location location = hit.location();
                        steps.add("{\"line\":" + location.lineNumber() + ",\"event\":\"line\",\"function\":" + quote(location.method().name())
                            + ",\"locals\":{" + String.join(",", variables) + "},\"output\":" + quote(stdout.text()) + "}");
                    } else if (event instanceof ExceptionEvent) {
                        ObjectReference exception = ((ExceptionEvent)event).exception();
                        Field message = exception.referenceType().fieldByName("detailMessage");
                        Value detail = message == null ? null : exception.getValue(message);
                        error = exception.referenceType().name() + (detail instanceof StringReference ? ": " + ((StringReference)detail).value() : "");
                    } else if (event instanceof VMDeathEvent || event instanceof VMDisconnectEvent) done = true;
                }
                try { events.resume(); } catch (VMDisconnectedException ignored) { }
            }
            if (!limited && process.waitFor(1, TimeUnit.SECONDS) && process.exitValue() != 0) {
                stderr.join(300);
                if (!stderr.text().isEmpty()) error = stderr.text();
            }
        } catch (Exception exception) {
            if (error.isEmpty()) error = exception.getClass().getSimpleName() + ": " + exception.getMessage();
        } finally {
            if (process != null && process.isAlive()) { process.destroyForcibly(); process.waitFor(1, TimeUnit.SECONDS); }
            if (vm != null) try { vm.dispose(); } catch (VMDisconnectedException ignored) { }
            if (stdout != null) stdout.join(300);
            if (stderr != null) stderr.join(300);
        }
        String output = stdout == null ? "" : stdout.text();
        String report = "{\"steps\":[" + String.join(",", steps) + "],\"output\":" + quote(output) + ",\"error\":" + quote(error) + ",\"limited\":" + limited + "}";
        Files.writeString(Paths.get(args[1]), report, StandardCharsets.UTF_8);
    }
}
