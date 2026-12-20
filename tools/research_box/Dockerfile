# Research box: DeepSeek Harness (dsh, MIT) plus Python with image and geo libraries.
# The agent works in /work (mount a fresh folder per task); the model endpoint comes from env (see README.md).
FROM node:24-bookworm-slim

ARG DSH_VERSION=0.3.0-rc.4
RUN apt-get update \
 && apt-get install -y --no-install-recommends python3 python3-venv ca-certificates curl \
 && rm -rf /var/lib/apt/lists/*

COPY requirements.txt /opt/py/requirements.txt
RUN python3 -m venv /opt/py \
 && /opt/py/bin/pip install --no-cache-dir -r /opt/py/requirements.txt \
 && npm install -g @deepseek-ai/dsh@${DSH_VERSION} \
 && npm cache clean --force

# Unprivileged user; its home only holds the dsh profile.
RUN useradd -m -u 10001 agent && mkdir /work && chown agent /work
USER agent
ENV DSH_HOME=/home/agent/.dsh PATH=/opt/py/bin:$PATH PYTHONUTF8=1
RUN dsh --profile headless --help >/dev/null
COPY --chown=agent dsh-patch.yml /home/agent/.dsh/profiles/headless/cordis.patch.yml

COPY entry.py /opt/box/entry.py
COPY --chmod=755 websearch /usr/local/bin/websearch

WORKDIR /work
# The task text comes on stdin; run events (NDJSON) go to stdout. Extra arguments go to dsh (e.g. --session-id).
ENTRYPOINT ["python3", "/opt/box/entry.py"]
