# Test/demo image only. No private keys, no mainnet funds, read-only default.
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates \
    && curl -L https://foundry.paradigm.xyz | bash \
    && /root/.foundry/bin/foundryup || true \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
COPY scripts ./scripts
COPY verify.sh ./
ENV PATH="/root/.foundry/bin:${PATH}" PYTHONUNBUFFERED=1
RUN pip install --no-cache-dir -e .
CMD ["./verify.sh"]
