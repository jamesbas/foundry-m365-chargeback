# Mock Snowflake MCP server image (BUILD-SPEC 6.9). Synthetic data only.
# Built on the jump box by scripts/15-deploy-mock-tools.ps1 and pushed through the registry's
# private endpoint.
FROM python:3.11-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONNOUSERSITE=1 PORT=8080 \
    OTEL_SERVICE_NAME=mock-snowflake-mcp
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd --create-home --uid 10001 app
COPY data ./data
COPY src ./src

USER app
EXPOSE 8080
WORKDIR /app/src
CMD ["python", "server.py"]
