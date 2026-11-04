import os
import sys
import shutil
import subprocess
from fastapi import HTTPException

# Project root derived from this file's location (backend/ -> project root),
# so the app works on any machine / OS, not just one hardcoded Windows path.
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def resolve_yt_dlp():
    """
    Resolve how to invoke yt-dlp, in priority order:
      1. YT_DLP_PATH env var (explicit override)
      2. A bundled yt-dlp.exe / yt-dlp next to the project root (local dev)
      3. yt-dlp found on PATH (installed binary)
      4. The yt-dlp Python module (`python -m yt_dlp`) from requirements.txt

    Returns a command prefix as a list, e.g. ["yt-dlp"] or
    [sys.executable, "-m", "yt_dlp"].
    """
    # 1. Explicit override
    env_path = os.environ.get("YT_DLP_PATH")
    if env_path and os.path.exists(env_path):
        return [env_path]

    # 2. Bundled binary next to project root (Windows .exe or plain binary)
    for name in ("yt-dlp.exe", "yt-dlp"):
        candidate = os.path.join(PROJECT_ROOT, name)
        if os.path.exists(candidate):
            return [candidate]

    # 3. On PATH
    on_path = shutil.which("yt-dlp")
    if on_path:
        return [on_path]

    # 4. Python module fallback (yt-dlp is in requirements.txt)
    try:
        import yt_dlp  # noqa: F401
        return [sys.executable, "-m", "yt_dlp"]
    except ImportError:
        pass

    raise HTTPException(
        status_code=500,
        detail=(
            "yt-dlp is not available. Install it (`pip install yt-dlp`), put a "
            "yt-dlp binary on PATH, or set the YT_DLP_PATH env var."
        ),
    )


def extract_audio(youtube_url: str):
    """
    Extracts audio from a YouTube URL using yt-dlp (binary or Python module).
    - Uses bestaudio, converts to mp3 via ffmpeg
    - Cross-platform: no hardcoded paths
    """
    print(f"DEBUG: Current Working Directory: {os.getcwd()}")

    project_root = PROJECT_ROOT
    output_dir = os.path.join(project_root, "audio")
    os.makedirs(output_dir, exist_ok=True)

    # 1. Resolve yt-dlp invocation
    yt_dlp_cmd = resolve_yt_dlp()
    print(f"DEBUG: Using yt-dlp command: {yt_dlp_cmd}")

    # 2. Cookie Handling
    cookie_file = os.path.join(project_root, "cookies.txt")
    if os.environ.get("YOUTUBE_COOKIES"):
        print("DEBUG: YOUTUBE_COOKIES env var found. Writing to file...")
        with open(cookie_file, "w") as f:
            f.write(os.environ.get("YOUTUBE_COOKIES"))

    # 3. Construct Command
    # Use generic output template, correct path will be derived
    output_template = os.path.join(output_dir, "%(id)s.%(ext)s")
    
    cmd = [
        *yt_dlp_cmd,
        "-f", "bestaudio/best",        # Best audio
        "-x",                          # Extract audio
        "--audio-format", "mp3",       # MP3
        "--audio-quality", "192K",     # Quality
        "--output", output_template,   # Output
        "--no-playlist",               # Single video
        "--force-overwrites",          # Overwrite
        "--no-check-certificate",      # Skip SSL
        "--verbose",                   # Verbose (logs go to stderr)
    ]

    if os.path.exists(cookie_file):
        print(f"DEBUG: Adding cookies from {cookie_file}")
        cmd.extend(["--cookies", cookie_file])

    # Find FFmpeg if possible (ImageIO or static path)
    try:
        import imageio_ffmpeg
        ffmpeg_bin = imageio_ffmpeg.get_ffmpeg_exe()
        if ffmpeg_bin:
             cmd.extend(["--ffmpeg-location", ffmpeg_bin])
             print(f"DEBUG: Adding ffmpeg: {ffmpeg_bin}")
    except Exception:
        pass

    cmd.append(youtube_url)
    
    command_str = " ".join(cmd)
    print(f"DEBUG: Executing Command: {command_str}")

    try:
        # Run subprocess with timeout and capture_output
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            cwd=project_root, # Run in project root to ensure consistency
            check=False,      # manual check
            timeout=300       # 5 minutes timeout
        )

        print("--- STDOUT ---")
        print(result.stdout)
        print("--- STDERR ---")
        print(result.stderr)
        print("--------------")

        if result.returncode != 0:
            err_msg = result.stderr
            filtered_error = f"yt-dlp failed with code {result.returncode}."
            
            if "Sign in" in err_msg or "confirm you're not a bot" in err_msg:
                 filtered_error = "YouTube requires sign-in. Valid cookies.txt missing or expired."
            elif "Video unavailable" in err_msg:
                 filtered_error = "Video is private, deleted, or unavailable."
            elif "No supported JavaScript runtime" in err_msg:
                 filtered_error = "Node.js not found by yt-dlp. Please ensure Node.js is installed and in PATH."
            
            # Raise HTTP Exception for the Frontend
            print(f"ERROR: {filtered_error}")
            raise HTTPException(status_code=500, detail=f"{filtered_error} Full Log: {err_msg[:500]}")

        # Find the output file
        # yt-dlp writes ALL progress/info to STDERR (not stdout)
        # Scan stderr for 'Destination:' lines
        expected_filename = None
        combined_log = result.stderr + "\n" + result.stdout
        for line in combined_log.splitlines():
            # yt-dlp logs: [ExtractAudio] Destination: path/to/file.mp3
            if "Destination:" in line and ".mp3" in line:
                expected_paths = line.split("Destination:")[1].strip()
                if not os.path.isabs(expected_paths):
                    expected_filename = os.path.join(project_root, expected_paths)
                else:
                    expected_filename = expected_paths
                if os.path.exists(expected_filename):
                    break
            # Also handle 'already been downloaded' messages
            elif "has already been downloaded" in line and ".mp3" in line:
                for part in line.split():
                    if part.endswith(".mp3"):
                        if not os.path.isabs(part):
                            expected_filename = os.path.join(project_root, part)
                        else:
                            expected_filename = part
                        break

        if expected_filename and os.path.exists(expected_filename):
            print(f"CALCULATED OUTPUT: {expected_filename}")
            return expected_filename

        # Reliable fallback: find the newest .mp3 in the audio dir
        # (safe since we do one video at a time)
        import glob
        mp3_files = glob.glob(os.path.join(output_dir, "*.mp3"))
        if mp3_files:
            newest = max(mp3_files, key=os.path.getmtime)
            print(f"FALLBACK OUTPUT (newest mp3): {newest}")
            return newest

        raise HTTPException(status_code=500, detail="Audio extraction finished but output file could not be located. Check logs.")

    except subprocess.TimeoutExpired:
        print("ERROR: yt-dlp timed out after 300 seconds")
        raise HTTPException(status_code=500, detail="Video processing time out (5 minutes limit reached).")
    except HTTPException:
        raise
    except Exception as e:
        print(f"EXCEPTION: {e}")
        raise HTTPException(status_code=500, detail=str(e))

if __name__ == "__main__":
    # Test block
    url = input("Enter URL: ")
    try:
        extract_audio(url)
    except Exception as e:
        print(f"Test Failed: {e}")
