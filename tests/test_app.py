"""Run with:  python -m unittest discover tests   (no internet or API key needed)"""
import io
import math
import os
import struct
import subprocess
import sys
import tempfile
import time
import unittest
import wave

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import app  # noqa: E402


def make_wav(seconds, rate=16000):
    """A tone with a one second pause every seven seconds."""
    tone = struct.pack(f"<{rate}h", *[int(8000 * math.sin(i / 6)) for i in range(rate)])
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setparams((1, 2, rate, 0, "NONE", ""))
        w.writeframes(b"".join(bytes(rate * 2) if s % 7 == 6 else tone for s in range(seconds)))
    return buf.getvalue()


class Planning(unittest.TestCase):
    def test_pieces_cover_the_whole_file_within_the_limit(self):
        for duration in (10, 28, 28.01, 56.5, 3600.3):
            pieces = app.plan_chunks(duration, [], 28)
            self.assertEqual(pieces[0][0], 0)
            self.assertEqual(pieces[-1][1], duration)
            for (_, end), (start, _) in zip(pieces, pieces[1:]):
                self.assertEqual(end, start)
            for start, end in pieces:
                self.assertLessEqual(end - start, 28.001)
                self.assertGreaterEqual(end - start, min(duration, 1.0) - 0.001)


class Jobs(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        app.WORK_DIR = self.tmp.name
        os.makedirs(os.path.join(app.WORK_DIR, "uploads"))
        os.makedirs(os.path.join(app.WORK_DIR, "jobs"))
        app.JOBS.clear()
        self.client = app.app.test_client()
        self.reply = lambda wav, opts: "नमस्कार"
        app.PROVIDERS["fake"] = lambda wav, opts: self.reply(wav, opts)

    def tearDown(self):
        app.PROVIDERS.pop("fake")
        self.tmp.cleanup()

    def start(self, data=None, **form):
        form = {"provider": "fake", "api_key": "k", "chunk_seconds": "10", **form}
        form["file"] = (io.BytesIO(data or make_wav(45)), "बैठक.wav")
        return self.client.post("/api/jobs", data=form)

    def wait(self, job_id):
        for _ in range(300):
            job = self.client.get(f"/api/jobs/{job_id}").get_json()
            if job["phase"] in ("done", "error", "cancelled"):
                return job
            time.sleep(0.1)
        self.fail("job did not finish")

    def text(self, job_id):
        return self.client.get(f"/api/jobs/{job_id}/download").get_data(as_text=True)

    def test_transcribes_whole_file_and_removes_working_audio(self):
        job_id = self.start().get_json()["id"]
        job = self.wait(job_id)
        self.assertEqual((job["phase"], job["done"]), ("done", job["total"]))
        self.assertAlmostEqual(job["chunks"][-1]["end"], 45, places=2)
        self.assertIn("नमस्कार", self.text(job_id))
        self.assertFalse(os.path.exists(app.wav_path(app.JOBS[job_id])))

    def test_bad_key_stops_and_new_key_finishes(self):
        def reply(wav, opts):
            if opts["api_key"] == "bad":
                raise app.ProviderError("HTTP 403: no", False, 403)
            return "ok"

        self.reply = reply
        job_id = self.start(api_key="bad").get_json()["id"]
        job = self.wait(job_id)
        self.assertEqual((job["phase"], job["failed"]), ("error", 0))
        self.client.post(f"/api/jobs/{job_id}/resume", data={"api_key": "good"})
        self.assertEqual(self.wait(job_id)["phase"], "done")

    def test_out_of_credit_429_does_not_retry_for_hours(self):
        def reply(wav, opts):
            raise app.ProviderError("HTTP 429: insufficient_quota_error", True, 429)

        self.reply = reply
        started = time.time()
        self.assertEqual(self.wait(self.start().get_json()["id"])["phase"], "error")
        self.assertLess(time.time() - started, 10)

    def test_missing_parts_are_marked_in_the_text(self):
        calls = []

        def reply(wav, opts):
            calls.append(1)
            if len(calls) == 2:
                raise app.ProviderError("HTTP 400: nope", False, 400)
            return "ok"

        self.reply = reply
        job_id = self.start(concurrency="1").get_json()["id"]
        self.assertEqual(self.wait(job_id)["failed"], 1)
        self.assertIn("[missing part at 00:00:", self.text(job_id))

    def test_deleted_job_does_not_come_back(self):
        def reply(wav, opts):
            time.sleep(0.5)
            return "ok"

        self.reply = reply
        job_id = self.start().get_json()["id"]
        time.sleep(1)
        self.client.delete(f"/api/jobs/{job_id}")
        time.sleep(1.5)
        self.assertFalse(os.path.exists(app.job_file(job_id)))

    def test_common_audio_and_video_formats(self):
        source = os.path.join(self.tmp.name, "source.wav")
        with open(source, "wb") as f:
            f.write(make_wav(12))
        video = ["-f", "lavfi", "-i", "color=s=64x64:d=12"]
        formats = {
            "a.mp3": [], "a.m4a": [], "a.aac": [], "a.flac": [], "a.aiff": [], "a.wma": [], "a.mka": [],
            "a.ogg": ["-c:a", "libvorbis"], "a.opus": ["-c:a", "libopus"], "a.wav": ["-ar", "8000"],
            "a.amr": None, "a.caf": [], "a.webm": ["-c:a", "libopus"],
            "a.mp4": video, "a.mov": video, "a.mkv": video, "a.3gp": ["-c:a", "aac"],
        }
        for name, extra in formats.items():
            with self.subTest(name):
                out = os.path.join(self.tmp.name, name)
                if extra is None:  # not every ffmpeg can write AMR, so build one: 600 frames of 20 ms
                    with open(out, "wb") as f:
                        f.write(b"#!AMR\n" + (b"\x3c" + bytes(31)) * 600)
                else:
                    pre, post = (extra, []) if extra is video else ([], extra)
                    made = subprocess.run([app.FFMPEG, "-loglevel", "error", "-y", *pre, "-i", source, *post, out],
                                          capture_output=True, text=True)
                    self.assertEqual(made.returncode, 0, made.stderr)
                with open(out, "rb") as f:
                    data = f.read()
                job_id = self.client.post("/api/jobs", data={"provider": "fake", "api_key": "k",
                                                              "file": (io.BytesIO(data), name)}).get_json()["id"]
                job = self.wait(job_id)
                self.assertEqual(job["phase"], "done", job["error"])
                self.assertAlmostEqual(job["duration"], 12, delta=0.5)

    def test_not_an_audio_file(self):
        job = self.wait(self.start(data=b"hello").get_json()["id"])
        self.assertEqual(job["phase"], "error")
        self.assertIn("Could not read", job["error"])

    def test_other_websites_are_blocked(self):
        r = self.client.post("/api/jobs", headers={"Sec-Fetch-Site": "cross-site"})
        self.assertEqual(r.status_code, 403)


if __name__ == "__main__":
    unittest.main()
