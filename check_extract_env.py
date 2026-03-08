import shutil
import sys


def _try_import(name: str):
    try:
        __import__(name)
        return True, None
    except Exception as e:
        return False, str(e)


def main():
    print("python:", sys.version.replace("\n", " "))

    checks = ["numpy", "cv2", "rosbags", "openpyxl", "imageio_ffmpeg"]
    for name in checks:
        ok, err = _try_import(name)
        if ok:
            print(f"import {name}: OK")
        else:
            print(f"import {name}: FAIL | {err}")

    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg:
        print("ffmpeg:", ffmpeg)
    else:
        try:
            import imageio_ffmpeg

            exe = imageio_ffmpeg.get_ffmpeg_exe()
            print("ffmpeg(imageio-ffmpeg):", exe)
        except Exception as e:
            print("ffmpeg: NOT FOUND |", str(e))


if __name__ == "__main__":
    main()

