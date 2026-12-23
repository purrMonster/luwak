# luwak: one process, one container, state only in /data.
# Claude Code is fetched as its published linux-x64 package, so the image needs no Node.
FROM python:3.13-slim-trixie@sha256:608ead88b4be5e5f73e861b3fc7cc07076c9565a907051140a252e4d7be36534 AS claude
ARG CLAUDE_CODE_VERSION=2.1.357
ARG CLAUDE_CODE_SHA512=J15D4dJr5UXTR8/wfz6nZYPaxizPnRlVGAeWnGrAhjxUjOzpt8tLeK41AXpTbH5XkxzvdhqcpxskewfLPh9kwg==
RUN python - <<'PY'
import base64, hashlib, io, os, tarfile, urllib.request
v = os.environ["CLAUDE_CODE_VERSION"]
data = urllib.request.urlopen(f"https://registry.npmjs.org/@anthropic-ai/claude-code-linux-x64/-/claude-code-linux-x64-{v}.tgz").read()
assert base64.b64encode(hashlib.sha512(data).digest()).decode() == os.environ["CLAUDE_CODE_SHA512"], "checksum mismatch"
tarfile.open(fileobj=io.BytesIO(data)).extractall("/tmp/claude", filter="data")
PY
RUN install -m 755 /tmp/claude/package/claude /claude && /claude --version

FROM python:3.13-slim-trixie@sha256:608ead88b4be5e5f73e861b3fc7cc07076c9565a907051140a252e4d7be36534
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates \
    && rm -rf /var/lib/apt/lists/* && useradd --uid 10001 --create-home luwak \
    && mkdir /data /config && chown luwak /data
WORKDIR /app
COPY pyproject.toml ./
COPY luwak ./luwak
RUN pip install --no-cache-dir .
COPY --from=claude /claude /usr/local/bin/claude
USER luwak
VOLUME /data
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=4)"]
CMD ["uvicorn", "luwak.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
