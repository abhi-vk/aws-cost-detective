# Stage 1: install dependencies (pip and build leftovers stay in this stage)
FROM python:3.12-slim AS build
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt

# Stage 2: small runtime image, non-root
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app
COPY --from=build /install /usr/local
WORKDIR /app
COPY detective/ detective/
RUN useradd --create-home --uid 10001 detective \
    && mkdir /reports && chown detective /reports
USER detective
WORKDIR /reports
# Credentials come from the environment (AWS_* vars or a mounted ~/.aws), never baked in.
ENTRYPOINT ["python", "-m", "detective"]
CMD ["--output", "/reports/report.md", "--json", "/reports/report.json"]
