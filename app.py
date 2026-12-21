"""
Indic Transcriber - transcribe long audio files (Marathi, Telugu, Kannada, ...) to text.

Runs a small local web server. The browser UI uploads the audio here, ffmpeg cuts it
into short chunks at natural pauses, and each chunk is sent to the speech-to-text
provider the user picked (Sarvam AI by default). Progress is shown live in the browser.

Usage:
    python app.py                 # http://127.0.0.1:8765, opens your browser
    python app.py --host 0.0.0.0  # to host it for your team on a server
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
import webbrowser
from concurrent.futures import ThreadPoolExecutor

import requests
from urllib.parse import quote
from flask import Flask, Response, jsonify, request, send_from_directory

# ---------------------------------------------------------------------------
# Paths / ffmpeg
# ---------------------------------------------------------------------------

BASE_DIR = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
STATIC_DIR = os.path.join(BASE_DIR, "static")


def default_data_dir():
    if os.name == "nt":
        return os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "IndicTranscriber")
    return os.path.join(os.path.expanduser("~"), ".indic-transcriber")


WORK_DIR = os.environ.get("INDIC_TRANSCRIBER_DATA") or default_data_dir()  # may be changed by --data


def find_ffmpeg():
    # 1. next to the exe / script, 2. bundled imageio-ffmpeg, 3. PATH
    exe_dir = os.path.dirname(sys.executable if getattr(sys, "frozen", False) else os.path.abspath(__file__))
    for name in ("ffmpeg.exe", "ffmpeg"):
        p = os.path.join(exe_dir, name)
        if os.path.isfile(p):
            return p
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        pass
    p = shutil.which("ffmpeg")
    if p:
        return p
    raise RuntimeError("ffmpeg not found. Install it, or `pip install imageio-ffmpeg`.")


FFMPEG = find_ffmpeg()
NO_WINDOW = 0x08000000 if os.name == "nt" else 0  # don't flash console windows on Windows

# ---------------------------------------------------------------------------
# Speech-to-text providers
# ---------------------------------------------------------------------------


class ProviderError(Exception):
    def __init__(self, msg, retryable, status=None):
        super().__init__(msg)
        self.retryable = retryable
        self.status = status


def _check(resp):
    if resp.status_code == 200:
        return resp.json()
    retryable = resp.status_code in (408, 409, 425, 429) or resp.status_code >= 500
    body = resp.text[:400]
    raise ProviderError(f"HTTP {resp.status_code}: {body}", retryable, resp.status_code)


def short_lang(code):
    """'mr-IN' -> 'mr'; 'unknown' / '' -> None."""
    if not code or code == "unknown":
        return None
    return code.split("-")[0]


def transcribe_sarvam(wav, opts):
    # No model given -> let Sarvam use its current recommended default.
    data = {"language_code": opts["language"] or "unknown"}
    if opts["model"]:
        data["model"] = opts["model"]
    if opts.get("mode") and not opts["model"].startswith("saarika"):  # legacy saarika has no mode
        data["mode"] = opts["mode"]
    r = requests.post(
        "https://api.sarvam.ai/speech-to-text",
        headers={"api-subscription-key": opts["api_key"]},
        files={"file": ("chunk.wav", wav, "audio/wav")},
        data=data,
        timeout=120,
    )
    return _check(r).get("transcript", "")


def transcribe_openai(wav, opts):
    base = (opts.get("base_url") or "https://api.openai.com/v1").rstrip("/")
    data = {"model": opts["model"] or "whisper-1", "response_format": "json"}
    lang = short_lang(opts["language"])
    if lang:
        data["language"] = lang
    r = requests.post(
        f"{base}/audio/transcriptions",
        headers={"Authorization": f"Bearer {opts['api_key']}"},
        files={"file": ("chunk.wav", wav, "audio/wav")},
        data=data,
        timeout=300,
    )
    return _check(r).get("text", "")


def transcribe_elevenlabs(wav, opts):
    data = {"model_id": opts["model"] or "scribe_v2"}
    lang = short_lang(opts["language"])
    if lang:
        data["language_code"] = lang
    r = requests.post(
        "https://api.elevenlabs.io/v1/speech-to-text",
        headers={"xi-api-key": opts["api_key"]},
        files={"file": ("chunk.wav", wav, "audio/wav")},
        data=data,
        timeout=300,
    )
    return _check(r).get("text", "")


PROVIDERS = {
    "sarvam": transcribe_sarvam,
    "openai": transcribe_openai,  # OpenAI, Groq, or any OpenAI-compatible server
    "elevenlabs": transcribe_elevenlabs,
}

# ---------------------------------------------------------------------------
# Audio analysis & chunking
# ---------------------------------------------------------------------------


def probe_duration(path):
    p = subprocess.run([FFMPEG, "-hide_banner", "-i", path], capture_output=True, text=True,
                       errors="replace", creationflags=NO_WINDOW)
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", p.stderr)
    if not m:
        raise RuntimeError("Could not read this file as audio. Is it an audio/video file?")
    h, mi, s = m.groups()
    return int(h) * 3600 + int(mi) * 60 + float(s)


def detect_silences(job, path, duration):
    """Return list of (start, end) silences. Updates job progress while scanning."""
    log_path = os.path.join(WORK_DIR, "uploads", job["id"] + ".silence.log")
    with open(log_path, "w", encoding="utf-8", errors="replace") as log:
        proc = subprocess.Popen(
            [FFMPEG, "-hide_banner", "-nostats", "-i", path, "-vn", "-ac", "1",
             "-af", "silencedetect=noise=-30dB:d=0.3", "-f", "null", "-",
             "-progress", "pipe:1"],
            stdout=subprocess.PIPE, stderr=log, text=True, creationflags=NO_WINDOW,
        )
        job["_proc"] = proc
        for line in proc.stdout:
            if job["cancel"]:
                proc.kill()
                break
            if line.startswith("out_time_us=") or line.startswith("out_time_ms="):
                try:
                    t = int(line.split("=")[1]) / 1e6
                    job["analyze_progress"] = min(1.0, t / duration) if duration else 0
                except ValueError:
                    pass
        proc.wait()
    with open(log_path, encoding="utf-8", errors="replace") as f:
        text = f.read()
    os.remove(log_path)
    starts = [float(x) for x in re.findall(r"silence_start:\s*(-?[\d.]+)", text)]
    ends = [float(x) for x in re.findall(r"silence_end:\s*([\d.]+)", text)]
    return list(zip(starts, ends))


def plan_chunks(duration, silences, max_len):
    """Cut the audio into pieces <= max_len seconds, preferring to cut in the middle of pauses."""
    min_len = max_len * 0.5
    mids = [((s + e) / 2, e - s) for s, e in silences]
    chunks, start = [], 0.0
    while duration - start > max_len:
        lo, hi = start + min_len, start + max_len
        in_window = [(mid, length) for mid, length in mids if lo <= mid <= hi]
        good = [mid for mid, length in in_window if length >= 0.5]
        if good:  # a clear pause: take the latest one -> fewer, fuller pieces
            cut = max(good)
        elif in_window:  # only short pauses: take the longest
            cut = max(in_window, key=lambda x: x[1])[0]
        else:  # no pause at all: hard cut
            cut = hi
        chunks.append((start, cut))
        start = cut
    if duration - start > 0.05:
        chunks.append((start, duration))
    return chunks


def extract_wav(path, start, end):
    """Return 16 kHz mono 16-bit WAV bytes for [start, end)."""
    p = subprocess.run(
        [FFMPEG, "-hide_banner", "-loglevel", "error", "-ss", f"{start:.3f}", "-i", path,
         "-t", f"{end - start:.3f}", "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le",
         "-f", "wav", "pipe:1"],
        capture_output=True, creationflags=NO_WINDOW,
    )
    if p.returncode != 0 or len(p.stdout) < 100:
        raise ProviderError("ffmpeg failed to cut chunk: " + p.stderr.decode(errors="replace")[:300], False)
    return p.stdout


# ---------------------------------------------------------------------------
# Jobs (saved to disk after every chunk so nothing is lost on a crash/restart)
# ---------------------------------------------------------------------------

JOBS = {}
LOCK = threading.Lock()
SAVED_FIELDS = ("id", "filename", "path", "phase", "error", "duration", "chunks", "created_at",
                "finished_at", "opts")


def job_file(job_id):
    return os.path.join(WORK_DIR, "jobs", job_id + ".json")


def save_job(job):
    """Atomically write job state (without the API key) to disk."""
    data = {k: job[k] for k in SAVED_FIELDS}
    data["opts"] = {k: v for k, v in job["opts"].items() if k != "api_key"}
    path = job_file(job["id"])
    with job["_save_lock"]:
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(tmp, path)


def new_job_runtime(job):
    job.update(cancel=False, analyze_progress=0.0, _save_lock=threading.Lock())
    return job


def load_jobs():
    """On startup: reload saved jobs. Interrupted ones become 'paused' and resume when a browser
    with the API key reconnects (keys are never written to disk)."""
    os.makedirs(os.path.join(WORK_DIR, "jobs"), exist_ok=True)
    for name in os.listdir(os.path.join(WORK_DIR, "jobs")):
        if not name.endswith(".json"):
            continue
        try:
            with open(os.path.join(WORK_DIR, "jobs", name), encoding="utf-8") as f:
                job = new_job_runtime(json.load(f))
        except Exception:  # noqa: BLE001
            continue
        job["opts"]["api_key"] = ""
        for c in job["chunks"]:
            if c["status"] == "working":
                c["status"] = "pending"
        if job["phase"] in ("queued", "analyzing", "transcribing"):
            job["phase"] = "paused"
        JOBS[job["id"]] = job


def public_job(job):
    chunks = job["chunks"]
    return {
        "id": job["id"],
        "filename": job["filename"],
        # queued | analyzing | transcribing | done | error | cancelled | paused
        "phase": job["phase"],
        "error": job["error"],
        "duration": job["duration"],
        "analyze_progress": job["analyze_progress"],
        "total": len(chunks),
        "done": sum(c["status"] == "done" for c in chunks),
        "failed": sum(c["status"] == "failed" for c in chunks),
        "chunks": [{"status": c["status"], "start": c["start"], "end": c["end"],
                    "text": c["text"], "error": c["error"]} for c in chunks],
        "created_at": job["created_at"],
        "elapsed": round((job["finished_at"] or time.time()) - job["created_at"], 1),
        "opts": {k: v for k, v in job["opts"].items() if k != "api_key"},
    }


def transcribe_chunk(job, chunk):
    if job["cancel"]:
        return
    chunk["status"] = "working"
    chunk["error"] = None
    fn = PROVIDERS[job["opts"]["provider"]]
    delay = 3
    attempts = 8
    for attempt in range(attempts):
        if job["cancel"]:
            chunk["status"] = "pending"
            return
        try:
            wav = extract_wav(job["path"], chunk["start"], chunk["end"])
            chunk["text"] = (fn(wav, job["opts"]) or "").strip()
            chunk["status"] = "done"
            save_job(job)
            return
        except ProviderError as e:
            err, retry = str(e), e.retryable
            if e.status in (401, 402, 403):  # wrong key / no credit: stop everything, it won't fix itself
                job["fatal"] = err
                job["cancel"] = True
                chunk["error"] = err
                chunk["status"] = "failed"
                save_job(job)
                return
        except requests.RequestException as e:
            err, retry = f"Network problem: {e}", True
        except Exception as e:  # noqa: BLE001
            err, retry = f"{type(e).__name__}: {e}", False
        chunk["error"] = err
        if not retry or attempt == attempts - 1:
            break
        time.sleep(delay)
        delay = min(delay * 2, 60)  # ~3 min total patience for flaky internet / rate limits
    chunk["status"] = "failed"
    save_job(job)


def run_transcription(job, only_failed=False):
    try:
        wanted = ("failed",) if only_failed else ("pending", "failed")
        todo = [c for c in job["chunks"] if c["status"] in wanted]
        job["phase"] = "transcribing"
        job["finished_at"] = None
        job["error"] = None
        save_job(job)
        with ThreadPoolExecutor(max_workers=job["opts"]["concurrency"]) as pool:
            list(pool.map(lambda c: transcribe_chunk(job, c), todo))
        if job.get("fatal"):
            job["phase"] = "error"
            job["error"] = job.pop("fatal")
            for c in job["chunks"]:  # don't leave half-done chunks marked failed for the wrong reason
                if c["status"] == "failed" and re.match(r"HTTP 40[123]", c["error"] or ""):
                    c["status"], c["error"] = "pending", None
        else:
            job["phase"] = "cancelled" if job["cancel"] else "done"
        # If *every* chunk failed it's almost always a wrong key / model: say so plainly.
        if job["phase"] == "done" and job["chunks"] and all(c["status"] == "failed" for c in job["chunks"]):
            job["phase"] = "error"
            job["error"] = "Every part failed. Check the API key and model. Details: " + (job["chunks"][0]["error"] or "")
    except Exception as e:  # noqa: BLE001
        job["phase"] = "error"
        job["error"] = str(e)
    job["finished_at"] = time.time()
    save_job(job)


def run_job(job):
    try:
        if not job["chunks"]:
            job["duration"] = probe_duration(job["path"])
            job["phase"] = "analyzing"
            save_job(job)
            silences = detect_silences(job, job["path"], job["duration"])
            if job["cancel"]:
                job["phase"] = "cancelled"
                save_job(job)
                return
            plan = plan_chunks(job["duration"], silences, job["opts"]["chunk_seconds"])
            job["chunks"] = [{"start": s, "end": e, "status": "pending", "text": "", "error": None}
                             for s, e in plan]
        run_transcription(job)
    except Exception as e:  # noqa: BLE001
        job["phase"] = "error"
        job["error"] = str(e)
        job["finished_at"] = time.time()
        save_job(job)


def fmt_ts(sec, sep=","):
    ms = int(round(sec * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}{sep}{ms:03d}"


# ---------------------------------------------------------------------------
# Web server
# ---------------------------------------------------------------------------

app = Flask(__name__, static_folder=None)


@app.get("/")
def index():
    return send_from_directory(STATIC_DIR, "index.html")


@app.post("/api/jobs")
def create_job():
    f = request.files.get("file")
    form = request.form
    if not f or not f.filename:
        return jsonify(error="Please choose an audio file."), 400
    provider = form.get("provider", "sarvam")
    if provider not in PROVIDERS:
        return jsonify(error="Unknown provider"), 400
    if not form.get("api_key", "").strip():
        return jsonify(error="Please enter the API key."), 400
    try:
        chunk_seconds = max(5.0, min(1800.0, float(form.get("chunk_seconds") or 28)))
        concurrency = max(1, min(16, int(form.get("concurrency") or 4)))
    except ValueError:
        return jsonify(error="Bad chunk length or parallel requests"), 400

    job_id = uuid.uuid4().hex[:12]
    ext = re.sub(r"[^A-Za-z0-9.]", "", os.path.splitext(f.filename)[1])[:10]
    path = os.path.join(WORK_DIR, "uploads", job_id + ext)
    f.save(path)
    job = new_job_runtime({
        "id": job_id, "filename": os.path.basename(f.filename), "path": path, "phase": "queued",
        "error": None, "duration": None, "chunks": [], "created_at": time.time(), "finished_at": None,
        "opts": {
            "provider": provider, "api_key": form["api_key"].strip(), "model": form.get("model", "").strip(),
            "language": form.get("language", "unknown"), "mode": form.get("mode", "transcribe"),
            "base_url": form.get("base_url", "").strip(), "chunk_seconds": chunk_seconds,
            "concurrency": concurrency,
        },
    })
    with LOCK:
        JOBS[job_id] = job
    save_job(job)
    threading.Thread(target=run_job, args=(job,), daemon=True).start()
    return jsonify(id=job_id)


def get_job_or_404(job_id):
    job = JOBS.get(job_id)
    if not job:
        return None, (jsonify(error="This job no longer exists."), 404)
    return job, None


@app.get("/api/jobs/<job_id>")
def job_status(job_id):
    job, err = get_job_or_404(job_id)
    return err or jsonify(public_job(job))


@app.post("/api/jobs/summary")
def jobs_summary():
    """Light list for the 'Your transcriptions' panel. The browser sends the ids it owns."""
    ids = (request.get_json(silent=True) or {}).get("ids", [])
    out = []
    for i in ids:
        job = JOBS.get(i)
        if job:
            p = public_job(job)
            p.pop("chunks")
            out.append(p)
    return jsonify(out)


@app.post("/api/jobs/<job_id>/cancel")
def cancel_job(job_id):
    job, err = get_job_or_404(job_id)
    if err:
        return err
    job["cancel"] = True
    proc = job.get("_proc")
    if proc and proc.poll() is None:
        proc.kill()
    return jsonify(ok=True)


@app.post("/api/jobs/<job_id>/resume")
def resume_job(job_id):
    """Resume a paused/cancelled job, or retry the failed parts of a finished one."""
    job, err = get_job_or_404(job_id)
    if err:
        return err
    if job["phase"] in ("queued", "analyzing", "transcribing"):
        return jsonify(ok=True, already_running=True)
    key = (request.form.get("api_key") or "").strip()
    if key:
        job["opts"]["api_key"] = key
    if not job["opts"]["api_key"]:
        return jsonify(error="Please enter the API key to continue."), 400
    if not os.path.exists(job["path"]):
        return jsonify(error="The original audio file is gone; please upload it again."), 400
    job["cancel"] = False
    job["phase"] = "transcribing" if job["chunks"] else "queued"
    target = run_transcription if job["chunks"] else run_job
    threading.Thread(target=target, args=(job,), daemon=True).start()
    return jsonify(ok=True)


@app.get("/api/jobs/<job_id>/download")
def download(job_id):
    job, err = get_job_or_404(job_id)
    if err:
        return err
    fmt = request.args.get("fmt", "txt")
    base = os.path.splitext(job["filename"])[0] or "transcript"
    if fmt == "srt":
        parts = []
        for i, c in enumerate([c for c in job["chunks"] if c["text"]], 1):
            parts.append(f"{i}\n{fmt_ts(c['start'])} --> {fmt_ts(c['end'])}\n{c['text']}\n")
        body, name = "\n".join(parts), base + ".srt"
    elif fmt == "timestamped":
        body = "\n\n".join(f"[{fmt_ts(c['start'], '.')[:-4]}] {c['text'] or '(this part failed)'}"
                           for c in job["chunks"])
        name = base + " (with times).txt"
    else:
        body, name = "\n".join(c["text"] for c in job["chunks"] if c["text"]), base + ".txt"
    return Response(
        "\ufeff" + body,  # BOM so Notepad shows Indic scripts correctly
        mimetype="text/plain; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"},
    )


@app.delete("/api/jobs/<job_id>")
def delete_job(job_id):
    job, err = get_job_or_404(job_id)
    if err:
        return err
    job["cancel"] = True
    with LOCK:
        JOBS.pop(job_id, None)
    for p in (job["path"], job_file(job_id)):
        try:
            os.remove(p)
        except OSError:
            pass
    return jsonify(ok=True)


def cleanup_old(days=30):
    """Delete uploaded audio of jobs older than `days` to save disk space (transcripts stay)."""
    cutoff = time.time() - days * 86400
    for job in list(JOBS.values()):
        if job["created_at"] < cutoff and job["phase"] in ("done", "error", "cancelled") \
                and os.path.exists(job["path"]):
            try:
                os.remove(job["path"])
            except OSError:
                pass


def main():
    global WORK_DIR
    ap = argparse.ArgumentParser(description="Indic Transcriber")
    ap.add_argument("--host", default="127.0.0.1", help="use 0.0.0.0 to host it for others")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--data", default=WORK_DIR, help=f"where uploads & progress are kept (default {WORK_DIR})")
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()
    WORK_DIR = os.path.abspath(args.data)
    os.makedirs(os.path.join(WORK_DIR, "uploads"), exist_ok=True)
    load_jobs()
    cleanup_old()

    url = f"http://{'127.0.0.1' if args.host == '0.0.0.0' else args.host}:{args.port}"
    try:  # if the app is already running (double-clicked twice), just open the browser
        requests.get(url + "/", timeout=1)
        print("Already running - opening browser.")
        webbrowser.open(url)
        return
    except requests.RequestException:
        pass

    print(f"\n  Indic Transcriber is running at {url}")
    print("  Keep this window open while transcribing. Close it to stop.\n")
    if not args.no_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    from waitress import serve  # production-grade server, works on Windows

    serve(app, host=args.host, port=args.port, threads=16,
          max_request_body_size=20 * 1024**3, inbuf_overflow=1024**2)


if __name__ == "__main__":
    main()
