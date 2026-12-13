# Worker /musik: yt-dlp + ffmpeg + deno, siap Render Free (512 MB RAM)
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    DENO_INSTALL=/usr/local

# ffmpeg untuk audio, curl+unzip untuk memasang deno, less untuk httpie
RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg ca-certificates curl unzip less \
 && rm -rf /var/lib/apt/lists/*

# deno: runtime JS eksternal yang wajib untuk dukungan YouTube penuh di yt-dlp
# (pengumuman resmi: https://github.com/yt-dlp/yt-dlp/issues/15012)
RUN curl -fsSL https://deno.land/install.sh | sh \
 && /usr/local/bin/deno --version

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Tool tambahan yang diminta user. Dipasang satu per satu supaya kalau ada yang
# gagal, image tetap jadi dan tool lain tetap ada (cek hasilnya di GET /tools).
RUN for pkg in httpie glances thefuck ansible-core; do \
      pip install --no-cache-dir "$pkg" || echo "LEWATI: $pkg gagal dipasang"; \
    done

COPY app.py .

EXPOSE 8080
# 1 worker 4 thread: cukup untuk 0.1 CPU, aman di RAM 512 MB
CMD ["gunicorn", "--bind", "0.0.0.0:8080", "--workers", "1", "--threads", "4", "--timeout", "120", "app:app"]
