"""
Worker /musik: terima link YouTube, unduh audio (yt-dlp), rapikan (ffmpeg),
lalu kirim sendiri ke Telegram sebagai audio. Bot tidak perlu menunggu.

Alur: POST /musik -> validasi -> antre (202) -> thread: unduh -> kirim -> hapus file.
"""
import logging
import os
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from collections import deque
from urllib.parse import urlparse

import requests
from flask import Flask, jsonify, request

BOT_TOKEN = os.environ.get("BOT_TOKEN", "").strip()
WORKER_TOKEN = os.environ.get("WORKER_TOKEN", "").strip()
OWNER_CHAT_ID = os.environ.get("OWNER_CHAT_ID", "").strip()

MAX_DURATION = 15 * 60            # 15 menit
MAX_BYTES = 45 * 1024 * 1024      # 45 MB
RATE_LIMIT = 5                    # per jam
ALLOWED_HOSTS = {
    "youtube.com", "www.youtube.com", "m.youtube.com",
    "music.youtube.com", "youtu.be",
}

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("musik")

app = Flask(__name__)
_rate_lock = threading.Lock()
_recent = deque()
_job_lock = threading.Lock()
_jobs = {}


def _allowed_url(url):
    try:
        p = urlparse(url)
    except ValueError:
        return False
    return p.scheme in ("http", "https") and (p.hostname or "") in ALLOWED_HOSTS


def _rate_ok():
    now = time.time()
    with _rate_lock:
        while _recent and now - _recent[0] > 3600:
            _recent.popleft()
        if len(_recent) >= RATE_LIMIT:
            return False
        _recent.append(now)
        return True


def _meta(url):
    out = subprocess.run(
        ["yt-dlp", "--no-playlist", "--dump-single-json", "--skip-download", url],
        capture_output=True, text=True, timeout=90,
    )
    if out.returncode != 0:
        raise RuntimeError((out.stderr or "").strip()[-400:] or "yt-dlp metadata gagal")
    import json
    return json.loads(out.stdout)


def _download(url, workdir):
    out = subprocess.run(
        ["yt-dlp", "--no-playlist", "--no-progress",
         "-f", "bestaudio[ext=m4a]/bestaudio/best",
         "-o", os.path.join(workdir, "%(id)s.%(ext)s"), url],
        capture_output=True, text=True, timeout=900,
    )
    if out.returncode != 0:
        raise RuntimeError((out.stderr or "").strip()[-500:] or "yt-dlp unduh gagal")
    files = [os.path.join(workdir, f) for f in os.listdir(workdir)]
    files = [f for f in files if os.path.isfile(f)]
    if not files:
        raise RuntimeError("berkas hasil unduhan tidak ditemukan")
    path = max(files, key=os.path.getsize)
    if not path.lower().endswith((".m4a", ".mp3")):
        target = os.path.splitext(path)[0] + ".m4a"
        conv = subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-i", path,
             "-vn", "-c:a", "aac", "-b:a", "128k", target],
            capture_output=True, text=True, timeout=900,
        )
        if conv.returncode != 0:
            raise RuntimeError((conv.stderr or "").strip()[-500:] or "ffmpeg gagal")
        os.remove(path)
        path = target
    return path


def _send(path, meta, chat_id):
    title = (meta.get("title") or "audio")[:60]
    performer = (meta.get("uploader") or "")[:60]
    with open(path, "rb") as fh:
        r = requests.post(
            f"https://api.telegram.org/bot{BOT_TOKEN}/sendAudio",
            data={"chat_id": chat_id, "title": title, "performer": performer,
                  "duration": str(int(meta.get("duration") or 0))},
            files={"audio": (os.path.basename(path), fh, "audio/mp4")},
            timeout=300,
        )
    r.raise_for_status()
    return r.json()


def _run(job_id, url, chat_id):
    workdir = tempfile.mkdtemp(prefix="musik-")
    try:
        meta = _meta(url)
        dur = float(meta.get("duration") or 0)
        if dur and dur > MAX_DURATION:
            raise RuntimeError(f"terlalu panjang: {int(dur)} detik (maks {MAX_DURATION})")
        path = _download(url, workdir)
        size = os.path.getsize(path)
        if size > MAX_BYTES:
            raise RuntimeError(f"berkas terlalu besar: {size} byte (maks {MAX_BYTES})")
        _send(path, meta, chat_id)
        with _job_lock:
            _jobs[job_id] = {"status": "sent", "bytes": size}
        log.info("job %s terkirim (%s byte)", job_id, size)
    except Exception as exc:  # noqa: BLE001
        with _job_lock:
            _jobs[job_id] = {"status": "error", "error": str(exc)[:400]}
        log.warning("job %s gagal: %s", job_id, str(exc)[:400])
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


@app.get("/health")
def health():
    return jsonify(ok=True, queue=len(_jobs))


@app.get("/job/<job_id>")
def job(job_id):
    with _job_lock:
        data = _jobs.get(job_id)
    if not data:
        return jsonify(ok=False, error="job tidak dikenal"), 404
    return jsonify(ok=True, **data)


def _version(cmd):
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
        line = (out.stdout or out.stderr or "").strip().splitlines()
        return line[0][:120] if line else "kosong"
    except Exception as exc:  # noqa: BLE001
        return f"tidak ada ({type(exc).__name__})"


@app.get("/tools")
def tools_version():
    if not WORKER_TOKEN or request.headers.get("X-Worker-Token") != WORKER_TOKEN:
        return jsonify(ok=False, error="token salah"), 401
    return jsonify(
        ok=True,
        yt_dlp=_version(["yt-dlp", "--version"]),
        ffmpeg=_version(["ffmpeg", "-version"]),
        deno=_version(["deno", "--version"]),
        httpie=_version(["http", "--version"]),
        glances=_version(["glances", "--version"]),
        thefuck=_version(["thefuck", "--version"]),
        ansible=_version(["ansible", "--version"]),
    )


@app.post("/test")
def test_download():
    """Uji unduh tanpa mengirim ke Telegram: bukti cepat apakah YouTube mengizinkan."""
    if not WORKER_TOKEN or request.headers.get("X-Worker-Token") != WORKER_TOKEN:
        return jsonify(ok=False, error="token salah"), 401
    body = request.get_json(silent=True) or {}
    url = (body.get("url") or "").strip()
    if not _allowed_url(url):
        return jsonify(ok=False, error="hanya link YouTube"), 400
    t0 = time.time()
    workdir = tempfile.mkdtemp(prefix="musik-test-")
    try:
        meta = _meta(url)
        dur = float(meta.get("duration") or 0)
        path = _download(url, workdir)
        size = os.path.getsize(path)
        return jsonify(ok=True, title=meta.get("title"), duration=int(dur),
                       bytes=size, elapsed=round(time.time() - t0, 1))
    except Exception as exc:  # noqa: BLE001
        return jsonify(ok=False, error=str(exc)[:600],
                       elapsed=round(time.time() - t0, 1)), 502
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


@app.post("/musik")
def musik():
    if not WORKER_TOKEN or request.headers.get("X-Worker-Token") != WORKER_TOKEN:
        return jsonify(ok=False, error="token salah"), 401
    body = request.get_json(silent=True) or {}
    url = (body.get("url") or "").strip()
    chat_id = str(body.get("chat_id") or "").strip()
    if not _allowed_url(url):
        return jsonify(ok=False, error="hanya link YouTube"), 400
    if not chat_id or chat_id != OWNER_CHAT_ID:
        return jsonify(ok=False, error="hanya untuk owner"), 403
    if not _rate_ok():
        return jsonify(ok=False, error="batas 5 unduhan per jam"), 429
    job_id = uuid.uuid4().hex[:12]
    with _job_lock:
        _jobs[job_id] = {"status": "queued"}
    threading.Thread(target=_run, args=(job_id, url, chat_id), daemon=True).start()
    return jsonify(ok=True, job=job_id, status="queued"), 202


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "8080")), threaded=True)
