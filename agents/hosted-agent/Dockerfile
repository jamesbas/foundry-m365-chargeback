# For local runs only (docker run -p 8088:8088 ...). Foundry deploys this agent as source code
# (scripts/20-deploy-hosted-agent.ps1); see agent.yaml for why.
# Adapted from the foundry-samples Python Activity echo sample (see infra/foundry/SOURCE.md).
FROM python:3.13-slim

ENV PYTHONNOUSERSITE=1

WORKDIR /app/user_agent
# Install dependencies before copying the source so code-only edits reuse the cached layer.
COPY requirements.txt ./
RUN pip install --no-input --no-cache-dir -r requirements.txt
COPY src/ ./
EXPOSE 8088

ENV PORT=8088
ENV HOST=0.0.0.0
ENV PYTHONUNBUFFERED=1

# Precompile bytecode so cold starts don't pay for it (from the sample). Dependencies are
# best-effort; application code is compiled strictly so syntax errors fail the build.
RUN PYTHONDONTWRITEBYTECODE= python -m compileall -q $(python -c "import sysconfig as s; print(s.get_paths()['stdlib'], s.get_paths()['purelib'])") || true; \
    PYTHONDONTWRITEBYTECODE= python -m compileall -q .

CMD ["python", "main.py"]
