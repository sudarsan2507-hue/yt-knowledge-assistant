"""
Optional "visual" analysis: capture on-screen text (slides, code, formulas,
labels) that the audio transcript misses.

Pipeline: download the video -> sample keyframes with ffmpeg -> OCR each frame
with Tesseract -> return de-duplicated, timestamped on-screen text.

Everything here degrades gracefully: if the video can't be downloaded, ffmpeg
is missing, or no OCR engine is installed, it returns [] and the caller simply
proceeds with the audio-only transcript.
"""
import os
import re
import glob
import base64
import shutil
import subprocess
import tempfile
from io import BytesIO

from backend.audio_extract import resolve_yt_dlp, PROJECT_ROOT

# How often to sample a frame (seconds) and an upper bound on frames processed,
# so a long lecture doesn't OCR thousands of images.
FRAME_INTERVAL_SEC = 15
MAX_FRAMES = 150
MIN_TEXT_LEN = 8   # ignore frames whose OCR text is too short to be meaningful
MAX_KEPT = 24      # cap distinct frames returned (keeps the response payload sane)
THUMB_WIDTH = 480  # downscale width for the embedded preview image


def _get_ffmpeg():
    """Return an ffmpeg executable path, or None if unavailable."""
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return shutil.which("ffmpeg")


def _get_tesseract():
    """
    Configure and return pytesseract if an engine is available, else None.
    Honors the TESSERACT_CMD env var, then the default Windows install path,
    then PATH.
    """
    try:
        import pytesseract
    except ImportError:
        return None

    candidates = [
        os.environ.get("TESSERACT_CMD"),
        r"C:\Program Files\Tesseract-OCR\tesseract.exe",
        shutil.which("tesseract"),
    ]
    for cmd in candidates:
        if cmd and os.path.exists(cmd):
            pytesseract.pytesseract.tesseract_cmd = cmd
            break
    # If none matched, pytesseract will try 'tesseract' on PATH.
    try:
        pytesseract.get_tesseract_version()
        return pytesseract
    except Exception:
        return None


def _download_video(url, out_dir):
    """Download a modest-resolution video (<=720p) for frame extraction."""
    yt_dlp_cmd = resolve_yt_dlp()
    template = os.path.join(out_dir, "video.%(ext)s")
    cmd = [
        *yt_dlp_cmd,
        "-f", "bv*[height<=720]/b[height<=720]/b",
        "--no-playlist",
        "--force-overwrites",
        "--no-check-certificate",
        "-o", template,
    ]

    cookie_file = os.path.join(PROJECT_ROOT, "cookies.txt")
    if os.path.exists(cookie_file):
        cmd.extend(["--cookies", cookie_file])

    cmd.append(url)
    subprocess.run(cmd, capture_output=True, text=True, timeout=300, check=False)

    files = [f for f in glob.glob(os.path.join(out_dir, "video.*"))]
    return files[0] if files else None


def _extract_frames(ffmpeg, video_path, out_dir):
    """Sample one frame every FRAME_INTERVAL_SEC seconds."""
    pattern = os.path.join(out_dir, "frame_%05d.png")
    cmd = [
        ffmpeg, "-i", video_path,
        "-vf", f"fps=1/{FRAME_INTERVAL_SEC}",
        "-q:v", "3",
        pattern,
        "-hide_banner", "-loglevel", "error",
    ]
    subprocess.run(cmd, capture_output=True, text=True, timeout=300, check=False)
    frames = sorted(glob.glob(os.path.join(out_dir, "frame_*.png")))

    # Cap total frames by evenly sampling if the video is very long.
    if len(frames) > MAX_FRAMES:
        step = len(frames) / MAX_FRAMES
        frames = [frames[int(i * step)] for i in range(MAX_FRAMES)]
    return frames


def _frame_index(path):
    m = re.search(r"frame_(\d+)\.png$", path)
    return int(m.group(1)) if m else 0


def _format_time(seconds):
    seconds = int(seconds)
    return f"[{seconds // 60:02d}:{seconds % 60:02d}]"


def _normalize(text):
    return re.sub(r"\s+", " ", text).strip().lower()


def _thumb_data_uri(img):
    """Downscale a frame and return it as a base64 JPEG data URI for inline display."""
    try:
        w, h = img.size
        if w > THUMB_WIDTH:
            img = img.resize((THUMB_WIDTH, int(h * THUMB_WIDTH / w)))
        img = img.convert("RGB")
        buf = BytesIO()
        img.save(buf, format="JPEG", quality=60)
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        return f"data:image/jpeg;base64,{b64}"
    except Exception:
        return None


def _result(segments, status, message):
    """Uniform return shape so callers always know WHY visuals are/aren't present."""
    return {"segments": segments, "status": status, "message": message}


def extract_visual_text(url):
    """
    Analyze a video's on-screen content and always report the outcome, so the UI
    can tell the user whether this video can show images or not.

    Returns {"segments": [...], "status": <code>, "message": <human text>} where
    status is one of:
      ok            - captured N on-screen frames (segments non-empty)
      no_engine     - OCR/ffmpeg/Pillow not available on the server
      download_failed - the video's frames couldn't be downloaded (blocked/unavailable)
      no_text       - frames downloaded but no readable on-screen text was found
      error         - an unexpected error occurred
    Never raises — visual analysis is best-effort.
    """
    ffmpeg = _get_ffmpeg()
    if not ffmpeg:
        print("[VISUAL] ffmpeg unavailable; skipping visual analysis.")
        return _result([], "no_engine",
                        "On-screen image analysis isn't available on the server (ffmpeg missing).")

    pytesseract = _get_tesseract()
    if not pytesseract:
        print("[VISUAL] No OCR engine (Tesseract) available; skipping visual analysis.")
        return _result([], "no_engine",
                        "On-screen image analysis isn't available on the server (OCR engine not installed).")

    try:
        from PIL import Image
    except ImportError:
        print("[VISUAL] Pillow not installed; skipping visual analysis.")
        return _result([], "no_engine",
                        "On-screen image analysis isn't available on the server (image library missing).")

    work_dir = tempfile.mkdtemp(prefix="visual_", dir=os.path.join(PROJECT_ROOT, "audio"))
    try:
        print("[VISUAL] Downloading video for frame analysis...")
        video_path = _download_video(url, work_dir)
        if not video_path:
            print("[VISUAL] Video download failed; skipping visual analysis.")
            return _result([], "download_failed",
                           "Couldn't download this video's frames (YouTube blocked it or it's unavailable), "
                           "so on-screen images can't be shown.")

        print("[VISUAL] Extracting keyframes...")
        frames = _extract_frames(ffmpeg, video_path, work_dir)
        print(f"[VISUAL] {len(frames)} frames to OCR.")

        results = []
        last_norm = ""
        for frame in frames:
            idx = _frame_index(frame)
            timestamp = (idx - 1) * FRAME_INTERVAL_SEC if idx > 0 else 0
            try:
                img = Image.open(frame)
                text = pytesseract.image_to_string(img).strip()
            except Exception:
                continue

            text = re.sub(r"[ \t]+", " ", text)
            text = re.sub(r"\n{2,}", "\n", text).strip()
            if len(text) < MIN_TEXT_LEN:
                continue

            norm = _normalize(text)
            # Skip if this frame's text is essentially the same slide as the last.
            if norm == last_norm or (last_norm and norm in last_norm) or (last_norm and last_norm in norm):
                continue
            last_norm = norm

            results.append({
                "time": _format_time(timestamp),
                "text": text,
                "image": _thumb_data_uri(img),
            })
            if len(results) >= MAX_KEPT:
                break

        print(f"[VISUAL] Captured {len(results)} distinct on-screen text blocks.")
        if results:
            return _result(results, "ok",
                           f"Captured {len(results)} on-screen moment(s) from this video.")
        return _result([], "no_text",
                       "This video doesn't appear to have readable on-screen text or slides.")
    except Exception as e:
        print(f"[VISUAL] Visual analysis error (ignored): {e}")
        return _result([], "error",
                       "On-screen image analysis ran into an error for this video.")
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)
