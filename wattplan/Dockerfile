# This image and requirements.lock are pinned, and only updated together.
FROM docker.io/library/python:3.14-slim@sha256:6d1ef73b35eb9aa9e2e268517bc82e2e8ec7a74dbac397b46c70b020331084d0

ENV PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.lock ./
RUN pip install --no-cache-dir --root-user-action=ignore --disable-pip-version-check \
    --require-hashes --only-binary :all: -r requirements.lock
COPY wattplan ./wattplan
RUN python -m compileall -q wattplan

# Starts as root to read /data/options.json, then continues as nobody.
CMD ["python", "-m", "wattplan", "--host", "0.0.0.0"]
