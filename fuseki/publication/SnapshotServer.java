import java.io.*;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.security.MessageDigest;
import java.util.*;
import java.util.concurrent.Executors;
import com.google.gson.*;
import com.sun.net.httpserver.*;
import org.apache.jena.fuseki.main.FusekiServer;
import org.apache.jena.fuseki.server.Operation;
import org.apache.jena.query.*;
import org.apache.jena.rdf.model.*;
import org.apache.jena.reasoner.ReasonerRegistry;
import org.apache.jena.riot.*;
import org.apache.jena.riot.system.ErrorHandlerFactory;
import org.apache.jena.sparql.core.*;
import org.apache.jena.system.Txn;
import org.apache.jena.tdb2.TDB2Factory;

/** Query-only Fuseki plus a separate authenticated snapshot transaction API. */
public class SnapshotServer {
    static final String STATE_GRAPH = "urn:honey:private:publication-state";
    static final Resource STATE = ResourceFactory.createResource("urn:honey:private:accepted");
    static final Property JSON = ResourceFactory.createProperty("urn:honey:private:state-json");
    static final Gson GSON = new Gson();
    static Dataset database;
    static Model schema;
    static String schemaHash, token;
    static boolean faults;

    static String hash(String value) throws Exception {
        return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(value.getBytes(StandardCharsets.UTF_8)));
    }
    static JsonObject state() {
        Statement value = database.getNamedModel(STATE_GRAPH).getProperty(STATE, JSON);
        if (value != null) return JsonParser.parseString(value.getString()).getAsJsonObject();
        JsonObject empty = new JsonObject(); empty.addProperty("revision", 0);
        return empty;
    }
    static JsonObject readState() {
        return Txn.calculateRead(database, () -> state().deepCopy());
    }
    static void reply(HttpExchange exchange, int code, JsonObject body) throws IOException {
        byte[] data = GSON.toJson(body).getBytes(StandardCharsets.UTF_8);
        exchange.getResponseHeaders().set("Content-Type", "application/json");
        exchange.sendResponseHeaders(code, data.length);
        try (OutputStream stream = exchange.getResponseBody()) { stream.write(data); }
    }
    static JsonObject error(String message) {
        JsonObject value = new JsonObject(); value.addProperty("error", message); return value;
    }
    static class Rejected extends RuntimeException {
        final int code;
        Rejected(int code, String message) { super(message); this.code = code; }
    }
    static void continuity(JsonObject previous, JsonObject next) {
        if (next.get("index_version").getAsInt() != 1 || !next.get("streams").isJsonObject())
            throw new Rejected(400, "invalid integrity index");
        if (!previous.has("integrity")) return;
        JsonObject old = previous.getAsJsonObject("integrity");
        if (!old.get("binding").equals(next.get("binding"))) throw new Rejected(409, "publication binding changed");
        for (var item : old.getAsJsonObject("streams").entrySet()) {
            JsonObject prior = item.getValue().getAsJsonObject();
            JsonObject current = next.getAsJsonObject("streams").getAsJsonObject(item.getKey());
            if (current == null || !prior.get("expected_node_id").equals(current.get("expected_node_id")))
                throw new Rejected(409, "accepted stream missing or changed");
            JsonArray before = prior.getAsJsonArray("line_sha256"), after = current.getAsJsonArray("line_sha256");
            if (after.size() < before.size()) throw new Rejected(409, "accepted stream truncated");
            for (int i = 0; i < before.size(); i++)
                if (!before.get(i).equals(after.get(i))) throw new Rejected(409, "accepted bytes changed");
        }
    }
    static void handle(HttpExchange exchange) throws IOException {
        try {
            String supplied = exchange.getRequestHeaders().getFirst("Authorization");
            if (supplied == null || !MessageDigest.isEqual(("Bearer " + token).getBytes(StandardCharsets.UTF_8), supplied.getBytes(StandardCharsets.UTF_8))) {
                reply(exchange, 401, error("authentication required")); return;
            }
            String path = exchange.getRequestURI().getPath();
            if (path.equals("/state") && exchange.getRequestMethod().equals("GET")) {
                JsonObject result = readState(); result.addProperty("active_schema_sha256", schemaHash);
                reply(exchange, 200, result); return;
            }
            if (!path.equals("/publish") || !exchange.getRequestMethod().equals("POST")) {
                reply(exchange, 404, error("unknown control operation")); return;
            }
            byte[] bytes = exchange.getRequestBody().readNBytes(64 * 1024 * 1024 + 1);
            if (bytes.length > 64 * 1024 * 1024) throw new Rejected(413, "snapshot request too large");
            JsonObject input = JsonParser.parseString(new String(bytes, StandardCharsets.UTF_8)).getAsJsonObject();
            String assertedText = input.get("asserted_turtle").getAsString();
            String integrityText = input.get("integrity_json").getAsString();
            String inputsText = input.get("inputs_json").getAsString();
            String candidate = hash("snapshot-v1\n" + schemaHash + "\n" + assertedText + "\n" + integrityText + "\n" + inputsText);
            if (!input.get("schema_sha256").getAsString().equals(schemaHash) || !input.get("candidate_id").getAsString().equals(candidate))
                throw new Rejected(409, "candidate or schema digest mismatch");
            long expected = input.get("expected_revision").getAsLong();
            JsonObject integrity = JsonParser.parseString(integrityText).getAsJsonObject();
            String fault = input.has("test_fault") ? input.get("test_fault").getAsString() : "";
            if (!fault.isEmpty() && !faults) throw new Rejected(400, "test faults disabled");
            JsonObject before = readState();
            if (before.has("candidate_id") && before.get("candidate_id").getAsString().equals(candidate)) {
                reply(exchange, 200, before); return;
            }
            if (before.get("revision").getAsLong() != expected) throw new Rejected(409, "stale publication revision");
            continuity(before, integrity);
            Model asserted = ModelFactory.createDefaultModel();
            Model effective = ModelFactory.createDefaultModel();
            try {
                try {
                    RDFParser.fromString(assertedText, Lang.TURTLE)
                        .errorHandler(ErrorHandlerFactory.errorHandlerStrictNoLogging).parse(asserted);
                } catch (RuntimeException invalidRdf) {
                    throw new Rejected(400, "invalid asserted RDF");
                }
                Model inference = ModelFactory.createInfModel(ReasonerRegistry.getRDFSReasoner(),
                    ModelFactory.createDefaultModel().add(schema).add(asserted));
                effective.add(inference); inference.close();
                JsonObject accepted = new JsonObject();
                accepted.addProperty("revision", expected + 1); accepted.addProperty("candidate_id", candidate);
                accepted.addProperty("schema_sha256", schemaHash); accepted.addProperty("policy", "Jena-RDFS-v1");
                accepted.addProperty("asserted_triples", asserted.size()); accepted.addProperty("effective_triples", effective.size());
                accepted.add("integrity", integrity); accepted.add("inputs_sha256", JsonParser.parseString(inputsText));
                Txn.executeWrite(database, () -> {
                    JsonObject current = state();
                    if (current.get("revision").getAsLong() != expected) throw new Rejected(409, "stale publication revision");
                    continuity(current, integrity);
                    database.getDefaultModel().removeAll(); database.getDefaultModel().add(effective);
                    Model metadata = database.getNamedModel(STATE_GRAPH);
                    metadata.removeAll(); metadata.add(STATE, JSON, GSON.toJson(accepted));
                    if (fault.equals("abort_before_commit")) throw new Rejected(500, "injected transaction abort");
                    if (fault.equals("halt_before_commit")) Runtime.getRuntime().halt(92);
                    if (fault.equals("pause_before_commit")) {
                        try { Thread.sleep(1000); } catch (InterruptedException interrupted) {
                            Thread.currentThread().interrupt(); throw new Rejected(500, "publication interrupted");
                        }
                    }
                });
                if (fault.equals("after_commit")) { reply(exchange, 500, error("injected lost acknowledgement")); return; }
                reply(exchange, 200, accepted);
            } finally { asserted.close(); effective.close(); }
        } catch (Rejected rejected) {
            reply(exchange, rejected.code, error(rejected.getMessage()));
        } catch (Exception invalid) {
            // Parsing errors may include raw literals: never return or log their contents.
            reply(exchange, 500, error("snapshot processing failed; inspect accepted state"));
        } finally { exchange.close(); }
    }
    public static void main(String[] args) throws Exception {
        token = System.getenv("SNAPSHOT_TOKEN");
        if (token == null || token.length() < 32) throw new IllegalArgumentException("SNAPSHOT_TOKEN must have at least 32 characters");
        faults = "1".equals(System.getenv("ALLOW_TEST_FAULTS"));
        if (args.length != 2) throw new IllegalArgumentException("imports.json database-directory");
        JsonObject imports = JsonParser.parseString(Files.readString(Path.of(args[0]))).getAsJsonObject();
        schema = ModelFactory.createDefaultModel();
        List<String> fingerprints = new ArrayList<>();
        for (var item : imports.entrySet()) {
            String path = item.getKey();
            if (!path.startsWith("/ontology/") && !path.startsWith("/cache/")) throw new IllegalArgumentException("nonlocal import path");
            String actual = HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(Files.readAllBytes(Path.of(path))));
            if (!actual.equals(item.getValue().getAsString())) throw new IllegalArgumentException("ontology import integrity failure");
            fingerprints.add(path + "=" + actual); RDFDataMgr.read(schema, path);
        }
        if (fingerprints.isEmpty()) throw new IllegalArgumentException("missing local ontology closure");
        Collections.sort(fingerprints); schemaHash = hash("Jena-6.3.0-RDFS-v1\n" + String.join("\n", fingerprints));
        database = TDB2Factory.connectDataset(args[1]);
        // Jena's view marker prevents query optimization from unwrapping the filter.
        DatasetGraph view = new DatasetGraphFilteredView(database.asDatasetGraph(), Quad::isDefaultGraph, Collections.emptyList());
        FusekiServer server = FusekiServer.create().port(3030).addDataset("/ds", view)
            .addEndpoint("/ds", "sparql", Operation.Query).build();
        HttpServer control = HttpServer.create(new InetSocketAddress("0.0.0.0", 3031), 0);
        control.createContext("/", SnapshotServer::handle);
        control.setExecutor(Executors.newFixedThreadPool(2));
        server.start(); control.start();
        Runtime.getRuntime().addShutdownHook(new Thread(() -> { control.stop(0); server.stop(); database.close(); schema.close(); }));
        System.out.println("Snapshot service ready: query=3030 control=3031 policy=Jena-RDFS-v1");
        server.join();
    }
}
