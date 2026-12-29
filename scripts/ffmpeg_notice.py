"""Print which ffmpeg is bundled in this build, for the release's license notices."""
import re
import subprocess

import imageio_ffmpeg

exe = imageio_ffmpeg.get_ffmpeg_exe()
info = subprocess.run([exe, "-version"], capture_output=True, text=True, check=True).stdout
version = re.match(r"ffmpeg version n?(\d+\.\d+(?:\.\d+)?)", info)

print("FFmpeg bundled with this Longhand release (GNU GPL v3, unmodified)")
print(f"Packaged by imageio-ffmpeg {imageio_ffmpeg.__version__}: https://github.com/imageio/imageio-ffmpeg")
if version:
    print(f"Source: https://ffmpeg.org/releases/ffmpeg-{version[1]}.tar.xz")
else:
    print("Source: https://git.ffmpeg.org/ffmpeg.git (see the version below)")
print()
print(info)
