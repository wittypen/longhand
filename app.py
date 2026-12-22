"""
Longhand - reliable transcription for long audio and video files, in many languages.

Runs a small local web server. The browser UI uploads the audio here, ffmpeg cuts it
into short chunks at natural pauses, and each chunk is sent to the speech-to-text
provider the user picked (Sarvam AI, ElevenLabs, or an OpenAI-compatible service). Progress is shown live in the browser.

Usage:
    python app.py                 # http://127.0.0.1:8765, opens your browser
    python app.py --host 0.0.0.0  # to host it for your team on a server
"""

import argparse
import io
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
import wave
import webbrowser
from concurrent.futures import ThreadPoolExecutor

from urllib.parse import quote

import requests
from flask import Flask, Response, jsonify, request, send_from_directory

# ---------------------------------------------------------------------------
# Paths / ffmpeg
# ---------------------------------------------------------------------------

BASE_DIR = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
STATIC_DIR = os.path.join(BASE_DIR, "static")


def default_data_dir():
    if os.name == "nt":
        return os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "Longhand")
    return os.path.join(os.path.expanduser("~"), ".longhand")


WORK_DIR = os.environ.get("LONGHAND_DATA") or default_data_dir()  # may be changed by --data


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
    code = code.split("-")[0]
    return {"od": "or"}.get(code, code)  # Odia is "or" in ISO 639-1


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


def wav_path(job):
    return os.path.join(WORK_DIR, "uploads", job["id"] + ".16k.wav")


def wav_duration(path):
    with wave.open(path, "rb") as w:
        return w.getnframes() / w.getframerate()


def analyze_audio(job):
    """Decode the upload once into a 16 kHz mono WAV and find the pauses in it.

    Cutting pieces from the decoded WAV is exact. Seeking in the original file is not (VBR MP3s
    even report the wrong length), which could lose or repeat audio.
    Returns (duration_seconds, [(silence_start, silence_end), ...]).
    """
    out = wav_path(job)
    part = out + ".part"
    log_path = os.path.join(WORK_DIR, "uploads", job["id"] + ".silence.log")
    # protocol_whitelist: an uploaded playlist file must not make ffmpeg fetch network addresses
    cmd = [FFMPEG, "-hide_banner", "-nostats", "-y", "-protocol_whitelist", "file,pipe", "-i", job["path"],
           "-vn", "-sn", "-dn", "-af", "silencedetect=noise=-30dB:d=0.3", "-ac", "1", "-ar", "16000",
           "-c:a", "pcm_s16le", "-f", "wav", part, "-progress", "pipe:1"]
    total = None
    with open(log_path, "w", encoding="utf-8", errors="replace") as log:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=log, text=True, errors="replace",
                                creationflags=NO_WINDOW)
        job["_proc"] = proc
        for line in proc.stdout:
            if job["cancel"]:
                proc.kill()
                break
            if total is None:  # the input's length is in the log once progress starts
                with open(log_path, encoding="utf-8", errors="replace") as f:
                    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", f.read(20000))
                total = int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3]) if m else 0
            if total and line.startswith("out_time_us="):
                try:
                    job["analyze_progress"] = min(1.0, int(line.split("=")[1]) / 1e6 / total)
                except ValueError:
                    pass
        proc.wait()
        proc.stdout.close()
    with open(log_path, encoding="utf-8", errors="replace") as f:
        text = f.read()
    os.remove(log_path)
    if job["cancel"]:
        remove_quietly(part)
        return 0, []
    if proc.returncode != 0 or not os.path.exists(part) or wav_duration(part) <= 0:
        remove_quietly(part)
        if "No space left" in text:
            raise RuntimeError("This computer is out of disk space. Free some space and click Continue.")
        raise RuntimeError("Could not read this file as audio. Is it an audio or video file?")
    os.replace(part, out)
    starts = [float(x) for x in re.findall(r"silence_start:\s*(-?[\d.]+)", text)]
    ends = [float(x) for x in re.findall(r"silence_end:\s*([\d.]+)", text)]
    return wav_duration(out), list(zip(starts, ends))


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
        if duration - cut < 1.0:  # never leave a tiny last piece; services reject them
            cut = duration - 1.0
        chunks.append((start, cut))
        start = cut
    if duration - start > 0.05:
        chunks.append((start, duration))
    return chunks


def extract_wav(path, start, end):
    """Return WAV bytes for [start, end) of the decoded 16 kHz mono WAV."""
    with wave.open(path, "rb") as src:
        rate = src.getframerate()
        src.setpos(min(int(round(start * rate)), src.getnframes()))
        frames = src.readframes(int(round(end * rate)) - int(round(start * rate)))
        params = src.getparams()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as dst:
        dst.setparams(params)
        dst.writeframes(frames)
    return buf.getvalue()


def remove_quietly(path):
    try:
        os.remove(path)
    except OSError:
        pass


_awake = threading.local()


def keep_awake(on):
    """Stop the computer from going to sleep while this thread is transcribing."""
    if os.name == "nt":
        import ctypes

        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | (0x00000001 if on else 0))
    elif sys.platform == "darwin":
        proc = getattr(_awake, "proc", None)
        if on and proc is None:  # -w: ends by itself if the app is closed
            _awake.proc = subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())])
        elif not on and proc is not None:
            proc.terminate()
            proc.wait()
            _awake.proc = None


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
        if job["deleted"]:  # a still-running worker must not bring a deleted job back
            return
        tmp = path + ".tmp"
        for attempt in range(5):  # Windows antivirus can briefly lock the file
            try:
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(data, f, ensure_ascii=False)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(tmp, path)
                return
            except OSError as e:
                if attempt == 4:
                    print(f"Warning: could not save progress: {e}")
                time.sleep(0.3)


def new_job_runtime(job):
    job.update(cancel=False, deleted=False, analyze_progress=0.0, run_started=None, run_base=0,
               _stop=threading.Event(), _save_lock=threading.Lock())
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
        # time and pieces of the current run only, so pauses and restarts don't distort the estimate
        "elapsed": round((job["finished_at"] or time.time()) - (job["run_started"] or job["created_at"]), 1),
        "run_base": job["run_base"],
        "stopping": job["cancel"] and job["phase"] in ("queued", "analyzing", "transcribing"),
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
            wav = extract_wav(wav_path(job), chunk["start"], chunk["end"])
            chunk["text"] = (fn(wav, job["opts"]) or "").strip()
            chunk["status"] = "done"
            save_job(job)
            return
        except ProviderError as e:
            err, retry = str(e), e.retryable
            # wrong key / no credit: stop everything, it won't fix itself.
            # (Out of credit can also arrive as a 429 "insufficient_quota" error.)
            if e.status in (401, 402, 403) or (e.status == 429 and "insufficient_quota" in err):
                job["fatal"] = err
                job["cancel"] = True
                job["_stop"].set()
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
        job["_stop"].wait(delay)  # wakes immediately when the user clicks Stop
        delay = min(delay * 2, 60)  # ~3 min total patience for flaky internet / rate limits
    chunk["status"] = "failed"
    save_job(job)


def run_transcription(job):
    try:
        keep_awake(True)
        if not os.path.exists(wav_path(job)):
            job["phase"] = "analyzing"
            analyze_audio(job)
        todo = [c for c in job["chunks"] if c["status"] in ("pending", "failed")] if not job["cancel"] else []
        for c in todo:
            c["status"], c["error"] = "pending", None
        job["run_started"] = time.time()
        job["run_base"] = sum(c["status"] == "done" for c in job["chunks"])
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
                if c["status"] == "failed" and re.match(r"HTTP 40[123]|HTTP 429.*insufficient_quota",
                                                        c["error"] or "", re.S):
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
    finally:
        keep_awake(False)
    job["finished_at"] = time.time()
    if job["phase"] == "done" and all(c["status"] == "done" for c in job["chunks"]):
        remove_quietly(wav_path(job))  # big, and no longer needed
    save_job(job)


def run_job(job):
    try:
        if not job["chunks"]:
            job["phase"] = "analyzing"
            save_job(job)
            keep_awake(True)
            job["duration"], silences = analyze_audio(job)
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


@app.before_request
def block_other_websites():
    """Other web pages open in the same browser must not be able to drive this app."""
    if request.method not in ("GET", "HEAD") and request.headers.get("Sec-Fetch-Site") in ("cross-site", "same-site"):
        return jsonify(error="Blocked: request came from another website."), 403


@app.errorhandler(OSError)
def disk_problem(e):
    print(f"File error: {e}")
    return jsonify(error="Could not save the file. Is the disk full?"), 500


@app.get("/logo.svg")
def logo():
    return send_from_directory(STATIC_DIR, "logo.svg")


@app.get("/api/ping")
def ping():
    return jsonify(app=APP_ID)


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
    api_key = form.get("api_key", "").strip()
    if not api_key:
        return jsonify(error="Please enter the API key."), 400
    if not api_key.isascii():
        return jsonify(error="The API key has unusual characters in it. Copy and paste it again."), 400
    try:
        chunk_seconds = max(5.0, min(1800.0, float(form.get("chunk_seconds") or 28)))
        concurrency = max(1, min(16, int(form.get("concurrency") or 4)))
    except ValueError:
        return jsonify(error="Bad chunk length or parallel requests"), 400
    if provider == "sarvam":
        chunk_seconds = min(chunk_seconds, 29.0)  # Sarvam rejects anything over 30 seconds
    elif provider == "openai":
        chunk_seconds = min(chunk_seconds, 600.0)  # stays under the 25 MB upload limit

    job_id = uuid.uuid4().hex[:12]
    ext = re.sub(r"[^A-Za-z0-9.]", "", os.path.splitext(f.filename)[1])[:10]
    path = os.path.join(WORK_DIR, "uploads", job_id + ext)
    try:
        f.save(path)
    except OSError:
        remove_quietly(path)
        raise
    job = new_job_runtime({
        "id": job_id, "filename": os.path.basename(f.filename), "path": path, "phase": "queued",
        "error": None, "duration": None, "chunks": [], "created_at": time.time(), "finished_at": None,
        "opts": {
            "provider": provider, "api_key": api_key, "model": form.get("model", "").strip(),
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
    job["_stop"].set()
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
    key = (request.form.get("api_key") or "").strip()
    if key and not key.isascii():
        return jsonify(error="The API key has unusual characters in it. Copy and paste it again."), 400
    with LOCK:  # two tabs or a double click must not start the job twice
        if job["phase"] in ("queued", "analyzing", "transcribing"):
            return jsonify(ok=True, already_running=True)
        if key:
            job["opts"]["api_key"] = key
        if not job["opts"]["api_key"]:
            return jsonify(error="Please enter the API key to continue."), 400
        if not os.path.exists(job["path"]) and not os.path.exists(wav_path(job)):
            return jsonify(error="The original audio file is gone; please upload it again."), 400
        job["cancel"] = False
        job["_stop"].clear()
        job["finished_at"] = None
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
        body = "\n\n".join(f"[{fmt_ts(c['start'], '.')[:-4]}] "
                           f"{c['text'] if c['status'] == 'done' else '(this part is missing)'}"
                           for c in job["chunks"])
        name = base + " (with times).txt"
    else:
        # say where text is missing, so an incomplete transcript is never mistaken for a full one
        lines = [c["text"] if c["status"] == "done" else f"[missing part at {fmt_ts(c['start'], '.')[:-4]}]"
                 for c in job["chunks"]]
        body, name = "\n".join(x for x in lines if x), base + ".txt"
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
    job["_stop"].set()
    with LOCK:
        JOBS.pop(job_id, None)
    proc = job.get("_proc")
    if proc and proc.poll() is None:
        proc.kill()
        proc.wait()
    with job["_save_lock"]:
        job["deleted"] = True
    for p in (job["path"], wav_path(job), wav_path(job) + ".part", job_file(job_id)):
        remove_quietly(p)
    return jsonify(ok=True)


def cleanup_old(days=30):
    """Delete uploaded audio of jobs older than `days` to save disk space (transcripts stay)."""
    cutoff = time.time() - days * 86400
    for job in list(JOBS.values()):
        if job["created_at"] < cutoff and job["phase"] in ("done", "error", "cancelled"):
            remove_quietly(job["path"])
            remove_quietly(wav_path(job))


APP_ID = "longhand"


def main():
    global WORK_DIR
    ap = argparse.ArgumentParser(description="Longhand")
    ap.add_argument("--host", default="127.0.0.1", help="use 0.0.0.0 to host it for others")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--data", default=WORK_DIR, help=f"where uploads & progress are kept (default {WORK_DIR})")
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()
    WORK_DIR = os.path.abspath(args.data)

    host = "127.0.0.1" if args.host == "0.0.0.0" else args.host
    url = f"http://{host}:{args.port}"
    local = requests.Session()
    local.trust_env = False  # never send this check through an office proxy
    try:  # if the app is already running (double-clicked twice), just open the browser
        r = local.get(url + "/api/ping", timeout=2)
        if r.ok and APP_ID in r.text:
            print("Already running - opening browser.")
            webbrowser.open(url)
            return
        raise SystemExit(f"Another program is using port {args.port}. Close it, or start with --port 8766.")
    except requests.RequestException:
        pass

    os.makedirs(os.path.join(WORK_DIR, "uploads"), exist_ok=True)
    load_jobs()
    cleanup_old()

    print(f"\n  Longhand is running at {url}")
    print("  Keep this window open while transcribing. Close it to stop.\n")
    if not args.no_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    from waitress import serve  # production-grade server, works on Windows

    serve(app, host=args.host, port=args.port, threads=16,
          max_request_body_size=20 * 1024**3, inbuf_overflow=1024**2)


if __name__ == "__main__":
    try:
        main()
    except (Exception, SystemExit) as e:
        if not getattr(sys, "frozen", False) or e.args == (0,):
            raise
        print(f"\n  Longhand could not start: {e}")
        input("  Press Enter to close this window.")  # otherwise the window vanishes unread
