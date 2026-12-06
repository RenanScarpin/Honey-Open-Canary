FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64 AS build
ENV PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1
COPY build-requirements.lock requirements.lock /build/
RUN python -m venv /opt/venv \
    && /opt/venv/bin/python -m pip install --require-hashes -r /build/build-requirements.lock \
    && /opt/venv/bin/python -m pip install --no-build-isolation --require-hashes -r /build/requirements.lock \
    && /opt/venv/bin/python -m pip check

FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64
ENV PATH=/opt/venv/bin:$PATH HOME=/home/opencanary PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY --from=build /opt/venv /opt/venv
RUN groupadd --gid 10001 opencanary \
    && useradd --uid 10001 --gid 10001 --create-home opencanary \
    && mkdir -p /etc/opencanaryd /var/lib/opencanary/keys /var/log/opencanary /run/opencanary \
    && chown -R 10001:10001 /var/lib/opencanary /var/log/opencanary /run/opencanary
COPY opencanary.conf /etc/opencanaryd/opencanary.conf
USER 10001:10001
WORKDIR /home/opencanary
# Same upstream application as opencanaryd --dev, with a writable PID-file path.
ENTRYPOINT ["twistd", "-noy", "/opt/venv/bin/opencanary.tac", "--pidfile=/run/opencanary/opencanary.pid"]
