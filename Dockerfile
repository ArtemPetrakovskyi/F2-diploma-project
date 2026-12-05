# Headless-образ Compute Engine and CLI для CI/CD (SRS-IF-07, SRS-NFR-SEC-06, 2.4.2 п. 10).
# Запуск: docker run --rm --network none --read-only --tmpfs /tmp --cap-drop ALL \
#           --security-opt no-new-privileges -v "$PWD/examples:/work/examples:ro" \
#           mcunc --access-mode guest run --experiment examples/m2_reference.json --quiet
FROM python:3.13-slim AS build
WORKDIR /src
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir "build==1.6.1" && python -m build --wheel --outdir /dist

FROM python:3.13-slim
RUN apt-get update \
 && apt-get install -y --no-install-recommends fonts-dejavu-core \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --uid 10001 --create-home --shell /usr/sbin/nologin mcunc
COPY requirements.lock /tmp/requirements.lock
RUN pip install --no-cache-dir --require-hashes -r /tmp/requirements.lock && rm /tmp/requirements.lock
COPY --from=build /dist/*.whl /tmp/
RUN pip install --no-cache-dir --no-deps /tmp/*.whl && rm /tmp/*.whl
ENV MCUNC_HOME=/tmp/mcunc \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
USER 10001
WORKDIR /work
ENTRYPOINT ["mcunc"]
CMD ["--help"]
