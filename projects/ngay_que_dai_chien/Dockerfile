# B0b render image for the Ngay Que Dai Chien pilot engine.
# Base matches the movie_life stack (python:3.12-slim, CPU only, no GPU).
# System deps: ffmpeg (mux + loudnorm), libcairo2 (PyCairo runtime),
# fonts-dejavu-core (Cairo toy text for the "TO BE CONTINUED..." card).
# The repo is mounted at /repo by docker-compose (see infra/vps), so no
# COPY is needed — the image only carries the runtime.
FROM python:3.12-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ffmpeg \
        libcairo2 \
        fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir \
        pycairo==1.29.2 \
        Pillow==10.2.0 \
        numpy==1.26.4

WORKDIR /work

ENTRYPOINT ["python3", "/repo/projects/ngay_que_dai_chien/render_pilot.py"]
