# Audio to Text

**Turn long recordings in Marathi, Telugu, Kannada, Hindi and other Indian languages into written text.**

Add your recording, pick the language, press one button. Recordings can be hours long.

![Audio to Text showing a finished transcript](docs/screenshot.png)
*A finished transcript (sample text).*

## What you need

1. **A computer**: Windows, or a Mac with an Apple chip (M1 or newer). Linux and older Macs work too.
2. **An internet connection.**
3. **An API key from Sarvam AI.** This is like a password that lets the app use Sarvam's speech recognition.

The app is free. **Sarvam charges for the transcription itself**: about ₹0.49 per minute of audio
(roughly ₹29 per hour), plus GST. New accounts get ₹100 of free credit, enough for about 3 hours.
Prices can change, so check [Sarvam's pricing page](https://docs.sarvam.ai/api/getting-started/pricing).

## Get your API key (once)

1. Open [Sarvam's key page](https://indus.sarvam.ai/key-management) and sign up or log in.
2. Create a new API key and **copy it**.

Keep the key private. Anyone who has it can spend your credit.

## Windows: download and run

1. **[Download AudioToText.exe](https://github.com/wittypen/indic-transcriber/releases/latest/download/AudioToText.exe)**
   (about 50 MB). There is nothing to install.
2. Double-click the file.
   - If Windows says **"Windows protected your PC"**, click **More info**, then **Run anyway**.
     Windows shows this for apps that have not paid for a publisher certificate.
3. A black window opens, and then the app opens in your web browser.
   **Keep the black window open** while you use the app.

## Mac (Apple Silicon: M1 or newer): download and run

Not sure which Mac you have? Click the Apple menu, then **About This Mac**. If the chip starts with
"Apple", use this. If it says "Intel", see the next section.

1. **[Download for Mac](https://github.com/wittypen/indic-transcriber/releases/latest/download/AudioToText-mac-apple-silicon.zip)**
   and double-click the zip file in your Downloads folder to unzip it.
2. Double-click **AudioToText**.
3. The first time, your Mac will say it cannot check the app, because it has not paid for an Apple
   developer certificate. To allow it:
   - Click **Done** (not "Move to Trash").
   - Open **System Settings**, then **Privacy & Security**, scroll down, and click **Open Anyway**.
4. A Terminal window opens, and then the app opens in your web browser.
   **Keep the Terminal window open** while you use the app.

## Intel Macs and Linux

1. Install [Python 3](https://www.python.org/downloads/) if you don't have it.
2. On this page click the green **Code** button, then **Download ZIP**, and unzip it.
3. Open the **Terminal** app, type `cd ` (with a space), drag the unzipped folder onto the window, and press Enter.
4. Type this and press Enter:

```
bash start.sh
```

The app opens in your web browser. Keep the Terminal window open while you use it.

## Using the app

1. **Paste your API key.** You only need to do this once.
2. **Choose the language** spoken in the recording.
3. **Drop in your audio file.** Almost any format works: MP3, WAV, M4A (iPhone voice memos), OGG and OPUS
   (WhatsApp voice notes), AAC, AMR, FLAC, WMA, AIFF, and videos such as MP4, MOV, MKV and WEBM.
   Copy-protected files do not work.
4. Click **Start transcribing**. The text appears bit by bit as it is ready.
5. Click **Download text**. You can also copy it, or download it with times or as subtitles.

## If something goes wrong

| What you see | What to do |
|---|---|
| "The API key was not accepted" | Click **Change**, paste the key again, then **Retry failed parts**. |
| "Out of credit or quota" | Add credit in your Sarvam account, then **Retry failed parts**. |
| Some parts failed | Check your internet, then click **Retry failed parts**. Finished parts are not redone. |
| You closed the app or the computer restarted | Open the app again. It carries on where it stopped. |
| The browser tab was closed | Open the app again to get the page back. |

Always read through the text before you rely on it. Automatic transcription makes mistakes, especially
with background noise, several people talking at once, or names.

## Your privacy

- Your audio **is sent to the speech service** (Sarvam, unless you choose another) to be transcribed.
  Do not upload recordings you are not allowed to share with that service.
- Your recordings and text are otherwise stored only on the computer running the app.
  Copies of audio are deleted after 30 days (when the app next starts); text stays until you delete it.
- Your API key is saved in your web browser, not in any file the app writes.

Data folder: `%LOCALAPPDATA%\IndicTranscriber` on Windows, `~/.indic-transcriber` on Mac and Linux.

---

## For technical users

**Other services.** Under *Advanced settings* you can use OpenAI, Groq (or any OpenAI-compatible server),
or ElevenLabs, and type any model name. Sarvam is the one the app is designed around; the others
have not been tested with real accounts.

**How it works.** ffmpeg (bundled) converts the file, finds pauses and splits it into pieces
(up to 28 seconds for Sarvam). Cuts are made at pauses where there is one; in nonstop or very noisy
audio a cut can fall in the middle of a word. Several pieces are sent at once, temporary errors are
retried, and progress is saved after every piece.

**Run from source**

```
pip install -r requirements.txt
python app.py
python -m unittest discover tests
```

**Hosting for a team.** `python app.py --host 0.0.0.0 --no-browser`. The app has **no login**, so never
expose it directly to the internet: put it behind HTTPS with authentication (for example nginx with
basic auth, or Cloudflare Access).

**Releases.** Every push to `main` runs the tests on Windows and Apple Silicon, builds both apps, checks
that each starts and can split audio, and publishes a release. To build the Windows app by hand, run
`build_windows.bat`.
