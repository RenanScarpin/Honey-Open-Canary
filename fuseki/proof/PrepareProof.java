import java.nio.file.Files;
import java.nio.file.Path;
import org.apache.jena.query.Dataset;
import org.apache.jena.rdf.model.Model;
import org.apache.jena.rdf.model.ModelFactory;
import org.apache.jena.reasoner.ReasonerRegistry;
import org.apache.jena.riot.RDFDataMgr;
import org.apache.jena.system.Txn;
import org.apache.jena.tdb2.TDB2Factory;

/** Isolated fixture loader. Reads local files only; never follows owl:imports. */
public class PrepareProof {
    public static void main(String[] args) throws Exception {
        if (args.length != 4) throw new IllegalArgumentException("imports.txt example.ttl probes.ttl database-directory");
        Model asserted = RDFDataMgr.loadModel(args[1]);
        Model probes = RDFDataMgr.loadModel(args[2]);
        Model schema = ModelFactory.createDefaultModel();
        for (String name : Files.readAllLines(Path.of(args[0]))) {
            if (!name.startsWith("/ontology/") && !name.startsWith("/cache/"))
                throw new IllegalArgumentException("Import must be an explicitly resolved local file: " + name);
            RDFDataMgr.read(schema, name);
        }
        Model union = ModelFactory.createUnion(schema, ModelFactory.createUnion(asserted, probes));
        Model inference = ModelFactory.createInfModel(ReasonerRegistry.getRDFSReasoner(), union);
        // Compute the closure before entering the transaction: an inference failure
        // must not erase a previously usable fixture database.
        Model effective = ModelFactory.createDefaultModel().add(inference);
        Dataset database = TDB2Factory.connectDataset(args[3]);
        try {
            Txn.executeWrite(database, () -> {
                database.getDefaultModel().removeAll();
                database.getDefaultModel().add(effective);
            });
        } finally { database.close(); }
        System.out.printf("asserted=%d probes=%d schema=%d effective=%d policy=Jena-RDFS%n",
                          asserted.size(), probes.size(), schema.size(), effective.size());
        effective.close(); inference.close(); asserted.close(); probes.close(); schema.close();
    }
}
