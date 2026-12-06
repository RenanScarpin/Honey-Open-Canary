FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64 AS download
COPY fuseki/proof/upstream.lock.json /lock.json
RUN python - <<'PY'
import hashlib, io, json, tarfile, urllib.request
from pathlib import Path
lock = json.loads(Path('/lock.json').read_text())
data = urllib.request.urlopen(lock['url'], timeout=120).read()
assert hashlib.sha512(data).hexdigest() == lock['sha512'], 'Fuseki archive integrity failure'
with tarfile.open(fileobj=io.BytesIO(data), mode='r:gz') as archive:
    for name in ['fuseki-server.jar', 'LICENSE', 'NOTICE']:
        member = archive.extractfile('apache-jena-fuseki-' + lock['version'] + '/' + name)
        Path('/' + name).write_bytes(member.read())
PY

FROM eclipse-temurin:21-jdk-jammy@sha256:d8f38a1b0dd10ea48bfdd161614157d29ef6154ca86371446dcd54cadcda8faf
COPY --from=download /fuseki-server.jar /opt/fuseki/fuseki-server.jar
COPY --from=download /LICENSE /NOTICE /opt/fuseki/
COPY fuseki/publication/SnapshotServer.java /opt/publication/SnapshotServer.java
RUN javac -proc:none -cp /opt/fuseki/fuseki-server.jar /opt/publication/SnapshotServer.java \
    && groupadd --gid 10001 fuseki \
    && useradd --uid 10001 --gid 10001 --create-home fuseki \
    && mkdir -p /data/db && chown -R 10001:10001 /data
USER 10001:10001
WORKDIR /home/fuseki
ENTRYPOINT ["java", "-cp", "/opt/fuseki/fuseki-server.jar:/opt/publication", "SnapshotServer"]
