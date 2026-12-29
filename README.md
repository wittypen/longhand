<div align="center">

<img src="static/logo.svg" width="112" alt="Longhand logo">

# Longhand

**Reliable transcription for long recordings.**<br>
Drop in hours of audio or video, pick the language, and get the text.

[![Windows](https://img.shields.io/badge/Download-Windows-2f5bea?style=for-the-badge)](../../releases/latest/download/Longhand.exe)
[![Mac](https://img.shields.io/badge/Download-Mac%20(Apple%20Silicon)-1d1d1b?style=for-the-badge&logo=apple)](../../releases/latest/download/Longhand-mac-apple-silicon.zip)

[Website](https://wittypen.github.io/longhand/) · [Get started](#-get-started) · [Using it](#-using-it) · [Help](#-if-something-goes-wrong) · [Privacy](#-your-privacy) · [Developers](#-for-developers)

<img src="docs/screenshot.png" width="640" alt="Longhand showing a finished transcript">

</div>

---

## ✨ Why Longhand

| | |
|---|---|
| ⏱️ **Built for long files** | Recordings are split at natural pauses and put back together in order. |
| 🔁 **Doesn't lose your work** | Progress is saved as it goes. Close the app or lose internet, then carry on. |
| 🌍 **Many languages** | Indian languages with Sarvam AI; many world languages with ElevenLabs or OpenAI. |
| 🎧 **Almost any file** | MP3, WAV, M4A, WhatsApp voice notes, videos and more. |
| 🖱️ **Nothing technical** | Download, double-click, done. |

## 🚀 Get started

### Step 1: Get an API key

Longhand is the app; a **transcription service** does the listening. An *API key* is like a password
that lets Longhand use that service for you. Pick one:

| Service | Choose it for | Get a key |
|---|---|---|
| **Sarvam AI** | Indian languages (Hindi, Marathi, Telugu, Kannada, Tamil and more) | [Sarvam key page](https://indus.sarvam.ai/key-management) |
| **ElevenLabs** | Many world languages | [ElevenLabs key page](https://elevenlabs.io/app/settings/api-keys) |
| **OpenAI** | Many world languages | [OpenAI key page](https://platform.openai.com/api-keys) |

> [!IMPORTANT]
> Longhand is free, but **the service charges for transcription**, so check its price before a big job.
> As a guide, [Sarvam charges](https://docs.sarvam.ai/api/getting-started/pricing) about ₹0.49 per minute
> (roughly ₹29 per hour) plus GST, and gives new accounts ₹100 of free credit.
> Keep your key private: anyone who has it can spend your credit.

### Step 2: Run Longhand

<details open>
<summary><b>🪟 Windows</b></summary>

1. **[Download Longhand.exe](../../releases/latest/download/Longhand.exe)**. There is nothing to install.
2. Double-click it. If Windows says **"Windows protected your PC"**, click **More info**, then **Run anyway**.
   (Windows shows this for apps without a paid publisher certificate.)
3. A black window opens, then Longhand opens in your web browser. **Keep the black window open.**

</details>

<details>
<summary><b>🍎 Mac with Apple Silicon (M1 or newer)</b></summary>

Not sure? Click the Apple menu, then **About This Mac**. The chip name should start with "Apple".

**Easiest way, with no security warning:**

1. Open the **Terminal** app (press `⌘ Space`, type `Terminal`, press Enter).
2. Copy this line, paste it into Terminal and press Enter:

```
curl -fsSL https://raw.githubusercontent.com/wittypen/longhand/main/docs/install.sh | bash
```

3. Longhand is installed and opens in your web browser. **Keep the Terminal window open** while you use it.
   To open it again later, double-click **Longhand** in the `Applications/Longhand` folder inside your
   home folder.

Macs only run their developer check on files downloaded by browsers and similar apps. Longhand has no
paid Apple certificate, so this command skips that check. You can read
[exactly what it does](docs/install.sh) first.

**Or download it in your browser:** get the
**[Mac zip file](../../releases/latest/download/Longhand-mac-apple-silicon.zip)**, unzip it and double-click
**Longhand**. Your Mac will say **"Longhand" Not Opened** and offer to move it to the Bin. Then:

1. Click **Done** (not "Move to Bin" / "Move to Trash").
2. Open **System Settings → Privacy & Security** and scroll down to **Security**.
3. Next to the message about Longhand, click **Open Anyway**, and confirm with your Mac password.

</details>

<details>
<summary><b>💻 Intel Mac or Linux</b></summary>

1. Install [Python 3](https://www.python.org/downloads/) if you don't have it.
2. At the top of this page click the green **Code** button, then **Download ZIP**, and unzip it.
3. Open **Terminal**, type `cd ` (with a space), drag the unzipped folder onto the window, and press Enter.
4. Type this and press Enter:

```
bash start.sh
```

</details>

## 📝 Using it

1. **Choose the service** and paste your API key. You only paste it once.
2. **Choose the language** spoken in the recording, or let it detect the language.
3. **Drop in your file.**
4. Click **Start transcribing**. Text appears as it is ready.
5. **Download** it as text, text with times, or subtitles (`.srt`), or just copy it.

Almost any format works: MP3, WAV, M4A (iPhone voice memos), OGG and OPUS (WhatsApp voice notes), AAC,
AMR, FLAC, WMA, AIFF, and videos such as MP4, MOV, MKV and WEBM. Copy-protected files do not work.

> [!TIP]
> Always read through a transcript before relying on it. Automatic transcription makes mistakes,
> especially with background noise, people talking over each other, or names.

## 🛟 If something goes wrong

| What you see | What to do |
|---|---|
| "The API key was not accepted" | Click **Change**, paste the key again, then **Retry failed parts**. |
| "Out of credit or quota" | Add credit in the service's account, then **Retry failed parts**. |
| Some parts failed | Check your internet, then click **Retry failed parts**. Finished parts are not redone. |
| You closed the app or the computer restarted | Open the app again. It carries on where it stopped. |
| You closed the browser tab | Open the app again to get the page back. |

## 🔒 Your privacy

- Your audio **is sent to the service you choose** to be transcribed. Only upload recordings you are
  allowed to share with that service.
- Otherwise your recordings and text stay on the computer running Longhand. Audio copies are deleted
  after 30 days (when the app next starts); text stays until you delete it.
- Your API key is saved in your web browser, not in any file Longhand writes.
- Data folder: `%LOCALAPPDATA%\Longhand` on Windows, `~/.longhand` on Mac and Linux.

## 🛠 For developers

```
pip install -r requirements.txt
python app.py
python -m unittest discover tests
```

- **How it works:** ffmpeg (bundled) converts the file and finds pauses; pieces are sent in parallel,
  temporary errors are retried, and progress is saved after every piece. Cuts are made at pauses where
  there is one; in nonstop or very noisy audio a cut can fall in the middle of a word.
- **Models:** under *Advanced settings* you can type any model name, or point the OpenAI option at Groq
  or another compatible server.
- **Hosting for a team:** `python app.py --host 0.0.0.0 --no-browser`. There is **no login**, so put it
  behind HTTPS with authentication and never expose it directly to the internet.
- **Website:** `docs/index.html`, served by GitHub Pages.
- **Releases:** every code push to `main` runs the tests on Windows and Apple Silicon, builds both apps,
  checks that each starts and can split audio, and publishes a release.

## 📄 License

[MIT](LICENSE) for Longhand's own code. The downloads also include FFmpeg under the GPL v3: see
[third-party notices](THIRD_PARTY_NOTICES.md).
