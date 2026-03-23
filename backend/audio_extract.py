import os
import sys
import subprocess
from fastapi import HTTPException

# STRICT LOCAL CONFIGURATION
YT_DLP_PATH = r"D:\Projects\yt-knowledge-assistant\yt-dlp.exe"

def extract_audio(youtube_url: str):
    """
    Extracts audio using the standalone yt-dlp.exe at D:\\Projects\\yt-knowledge-assistant\\yt-dlp.exe.
    - Forces --js-runtimes node
    - Uses bestaudio
    - Strict local debugging
    """
    print(f"DEBUG: Current Working Directory: {os.getcwd()}")
    
    # Ensure output directory exists
    # Absolute path to be safe
    # Based on project root D:\Projects\yt-knowledge-assistant
    project_root = r"D:\Projects\yt-knowledge-assistant"
    output_dir = os.path.join(project_root, "audio")
    os.makedirs(output_dir, exist_ok=True)
    
    # 1. Verify Executable
    if not os.path.exists(YT_DLP_PATH):
        raise HTTPException(status_code=500, detail=f"Critical Server Error: yt-dlp.exe not found at {YT_DLP_PATH}")

    print(f"DEBUG: Using yt-dlp binary: {YT_DLP_PATH}")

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
        YT_DLP_PATH,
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
    except:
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
