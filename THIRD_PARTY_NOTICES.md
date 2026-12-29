# Third-party software in the Longhand downloads

Longhand's own code is under the [MIT license](LICENSE). The downloadable apps also contain other
software, which stays under its own license.

## FFmpeg (GNU General Public License, version 3)

The apps include an unmodified build of **FFmpeg**, which Longhand runs as a separate program to read
audio and video files. These builds are configured with GPL components and are distributed under the
**GNU GPL, version 3**. The full text is in `GPL-3.0.txt` (in this repository under `licenses/`, and
attached to every release).

The builds come from the [imageio-ffmpeg](https://github.com/imageio/imageio-ffmpeg) package. Longhand
does not compile or change them.

**Exact version and source code.** Every release has a `ffmpeg-build-windows.txt` and a
`ffmpeg-build-mac.txt`, recording the version, build options and source links for that release.

- FFmpeg source: https://ffmpeg.org/releases/ and https://git.ffmpeg.org/ffmpeg.git
- Build providers: https://github.com/imageio/imageio-binaries, https://www.gyan.dev/ffmpeg/builds/ (Windows),
  https://www.osxexperts.net/ and https://evermeet.cx/ffmpeg/ (Mac)
- Sources of bundled libraries such as x264 (https://code.videolan.org/videolan/x264) and
  x265 (https://bitbucket.org/multicoreware/x265_git) are listed by the build providers.

If you cannot get the source for a released build from these links, open an issue at
https://github.com/wittypen/longhand/issues and we will help you get it.

FFmpeg is a trademark of Fabrice Bellard. Longhand is not affiliated with the FFmpeg project.

## Python and Python packages

The apps also bundle the Python runtime (PSF License), Flask and Werkzeug (BSD-3-Clause), Requests
(Apache-2.0), Waitress (ZPL-2.1), imageio-ffmpeg (BSD-2-Clause) and their dependencies, under their
respective licenses. The app is packaged with PyInstaller (GPL with an exception that permits
distributing the packaged app under any license).
