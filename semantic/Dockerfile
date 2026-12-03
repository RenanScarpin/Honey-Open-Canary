FROM python:3.12-slim AS jdbc
RUN python -c "import hashlib, urllib.request; data = urllib.request.urlopen('https://jdbc.postgresql.org/download/postgresql-42.7.15.jar').read(); assert hashlib.sha256(data).hexdigest() == '9776fca62dfc84f312d5c1aff9791f6f3cf56d518a8eca4a3a8dca7a95ef8881'; open('/postgresql.jar', 'wb').write(data)"

FROM eclipse-temurin:11.0.30_7-jre-jammy@sha256:c849e634d4d58bee8f6cbd30847ead1d3122bb6fd7bf440383810f20efd0d355 AS java

FROM ontop/ontop:5.5.0@sha256:d19a2055b02812c8ecc0a00cca1733c1669c4143dfeb728acbfdff92b45e94d7
# The reduced upstream runtime omits java.net.http, required by its JSON-LD writer.
COPY --from=java /opt/java/openjdk /opt/java/openjdk
COPY --from=jdbc /postgresql.jar /opt/ontop/jdbc/postgresql.jar
