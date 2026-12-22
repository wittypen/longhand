# Audio to Text

Turns long recordings in Marathi, Telugu, Kannada and other Indian languages into text.
It uses Sarvam AI by default; OpenAI, Groq or ElevenLabs can be picked under "Advanced settings".

## For your team (Windows)

Download **AudioToText.exe** from the
[latest release](https://github.com/wittypen/indic-transcriber/releases/latest)
(this repository is private, so you need to be signed in to GitHub with access to it).

1. Double-click **AudioToText.exe**. A small black window opens, and so does a browser tab.
   Keep the black window open while transcribing.
2. Paste the API key (needed only once), pick the language, drop in the audio file, and click **Start transcribing**.
3. When it's done, click **Download text**.

If Windows shows "Windows protected your PC", click **More info**, then **Run anyway**
(this happens because the app is not code-signed).

What happens if something goes wrong:
- **Internet drops or the service is busy:** the app waits and retries each piece by itself.
  If a piece still fails, click **Retry failed parts**.
- **The PC or app is closed halfway:** open the app again. The job continues from where it
  stopped, and pieces already done are kept.
- **Wrong API key or no credit:** the app stops right away and says so. Fix the key and click Retry.

## How it works

1. ffmpeg scans the file for pauses and cuts it into pieces of up to 28 seconds
   (Sarvam's live API takes 30 s at most per request). Cuts are made at pauses where there is one;
   in nonstop or very noisy audio a cut can fall in the middle of a word.
2. 4 pieces are sent at a time. Each piece is retried up to 8 times on network errors, HTTP 429 or HTTP 5xx.
3. Progress is saved to disk after every piece. The API key is never written to disk;
   it stays in the browser and is sent again to resume.

Data folder: `%LOCALAPPDATA%\IndicTranscriber` on Windows, `~/.indic-transcriber` elsewhere.
Uploaded audio is deleted automatically after 30 days. Transcripts are kept until you delete them.

## Run from source / host it for the team

```
pip install -r requirements.txt
python app.py                            # local: http://127.0.0.1:8765
python app.py --host 0.0.0.0 --no-browser   # on a server, for the whole team
```
When hosting on a server, put it behind HTTPS with a login (for example nginx with basic auth,
or Cloudflare Access): the app has no login of its own. Each browser only lists the jobs it started.

## Build the Windows .exe

Every push to `main` runs the tests, builds `AudioToText.exe`, checks that it starts and can split audio, and
publishes it as a new release (`v1.0.<build number>`). To build by hand, run `build_windows.bat`
on a Windows PC.
ffmpeg is bundled, so nothing else needs installing.
