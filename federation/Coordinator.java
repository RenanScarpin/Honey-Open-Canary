import org.apache.jena.fuseki.main.FusekiServer;
import org.apache.jena.fuseki.server.Operation;
import org.apache.jena.query.ARQ;
import org.apache.jena.query.Dataset;
import org.apache.jena.query.DatasetFactory;

/** Empty, query-only dataset: remote source data is accessed only through SERVICE. */
public class Coordinator {
    public static void main(String[] args) throws Exception {
        Dataset empty = DatasetFactory.createTxnMem();
        empty.getContext().set(ARQ.httpServiceAllowed, true);
        FusekiServer server = FusekiServer.create().port(3030)
            .addDataset("/federation", empty.asDatasetGraph())
            .addEndpoint("/federation", "sparql", Operation.Query).build();
        Runtime.getRuntime().addShutdownHook(new Thread(() -> { server.stop(); empty.close(); }));
        server.start();
        System.out.println("Federation coordinator ready; local dataset empty; query-only; SERVICE enabled");
        server.join();
    }
}
