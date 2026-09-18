"""
Fetch official YouTube captions (when available) without downloading audio.

Using the captions endpoint avoids the heavy audio download + Whisper step and
sidesteps most yt-dlp "confirm you're not a bot" blocks, since it does not pull
the media stream. Falls back to Whisper transcription upstream when captions are
missing.
"""
import re
from urllib.parse import urlparse, parse_qs

# Below this density, captions are treated as too sparse to be a usable
# transcript (real spoken dialogue is typically 400-900+ chars/minute;
# this is a conservative floor well under even slow, halting speech).
MIN_CAPTION_DENSITY = 200


def extract_video_id(url: str):
    """
    Extract the 11-char YouTube video id from common URL shapes:
    watch?v=, youtu.be/, /embed/, /shorts/. Returns None if not found.
    """
    if not url:
        return None

    url = url.strip()

    # Bare id already
    if re.fullmatch(r"[0-9A-Za-z_-]{11}", url):
        return url

    try:
        parsed = urlparse(url)
    except Exception:
        return None

    host = (parsed.hostname or "").lower()

    if host in ("youtu.be", "www.youtu.be"):
        vid = parsed.path.lstrip("/").split("/")[0]
        return vid if len(vid) == 11 else None

    if "youtube" in host:
        # /watch?v=ID
        qs = parse_qs(parsed.query)
        if "v" in qs and qs["v"]:
            vid = qs["v"][0]
            return vid if len(vid) == 11 else None
        # /embed/ID, /shorts/ID, /v/ID
        m = re.search(r"/(?:embed|shorts|v)/([0-9A-Za-z_-]{11})", parsed.path)
        if m:
            return m.group(1)

    # Last-ditch regex over the whole string
    m = re.search(r"([0-9A-Za-z_-]{11})", url)
    return m.group(1) if m else None


def _format_time(start_seconds: float) -> str:
    total = int(start_seconds)
    return f"[{total // 60:02d}:{total % 60:02d}]"


def _estimated_duration_seconds(segments):
    """Approximate covered duration from the last segment's '[MM:SS]' marker."""
    if not segments:
        return 0
    m = re.match(r"\[(\d+):(\d+)\]", segments[-1].get("time", ""))
    if not m:
        return 0
    return int(m.group(1)) * 60 + int(m.group(2))


def fetch_official_transcript(video_id: str, language_mode: str = "original"):
    """
    Try to fetch official/auto captions for a video.

    Returns a dict {"full_text": str, "segments": [{"time","text"}, ...]}
    or None if captions are unavailable (caller should fall back to Whisper).
    """
    try:
        from youtube_transcript_api import YouTubeTranscriptApi
    except ImportError:
        print("[CAPTIONS] youtube-transcript-api not installed; skipping.")
        return None

    want_english = language_mode == "english"

    try:
        # Support both the classic classmethod API and newer instance API.
        raw_segments = _list_and_pick(YouTubeTranscriptApi, video_id, want_english)
        if raw_segments is None:
            return None
    except Exception as e:
        print(f"[CAPTIONS] No usable captions for {video_id}: {e}")
        return None

    segments = []
    text_parts = []
    for seg in raw_segments:
        # Segments may be dicts or objects depending on library version.
        text = _seg_field(seg, "text")
        start = _seg_field(seg, "start")
        if text is None:
            continue
        text = str(text).replace("\n", " ").strip()
        if not text:
            continue
        text_parts.append(text)
        segments.append({"time": _format_time(float(start or 0)), "text": text})

    if not segments:
        return None

    full_text = " ".join(text_parts)

    # Some videos (music, reactions, heavy sound effects, cross-talk) have
    # auto-captions that exist but are nearly empty -- a handful of stray
    # words scattered across the whole runtime. Accepting those as "the
    # transcript" produces a badly incomplete result even though captions
    # technically "worked". Detect that and force the Whisper fallback,
    # which actually transcribes the audio instead of trusting sparse
    # auto-captions.
    duration_s = _estimated_duration_seconds(segments)
    if duration_s > 60:
        chars_per_minute = len(full_text) / (duration_s / 60)
        if chars_per_minute < MIN_CAPTION_DENSITY:
            print(
                f"[CAPTIONS] Captions for {video_id} are too sparse "
                f"({len(full_text)} chars over ~{duration_s // 60}m, "
                f"{chars_per_minute:.0f} chars/min) -- falling back to Whisper."
            )
            return None

    print(f"[CAPTIONS] Using official captions for {video_id}: {len(segments)} segments")
    return {"full_text": full_text, "segments": segments}


def _list_and_pick(api, video_id, want_english):
    """Pick the best transcript track, translating to English if requested."""
    # Classic API (youtube-transcript-api < 1.0)
    if hasattr(api, "list_transcripts"):
        transcript_list = api.list_transcripts(video_id)
        transcript = _choose_transcript(transcript_list, want_english)
        if transcript is None:
            return None
        if want_english and getattr(transcript, "language_code", "") != "en":
            if getattr(transcript, "is_translatable", False):
                try:
                    transcript = transcript.translate("en")
                except Exception:
                    pass
        return transcript.fetch()

    # Newer instance API (youtube-transcript-api >= 1.0)
    instance = api() if isinstance(api, type) else api
    if hasattr(instance, "list"):
        transcript_list = instance.list(video_id)
        transcript = _choose_transcript(transcript_list, want_english)
        if transcript is None:
            return None
        if want_english and getattr(transcript, "language_code", "") != "en":
            if getattr(transcript, "is_translatable", False):
                try:
                    transcript = transcript.translate("en")
                except Exception:
                    pass
        fetched = transcript.fetch()
        # v1.x returns a FetchedTranscript that is iterable of snippets
        return fetched

    return None


def _choose_transcript(transcript_list, want_english):
    """Prefer English when requested, else the first available track."""
    try:
        if want_english:
            try:
                return transcript_list.find_transcript(["en", "en-US", "en-GB"])
            except Exception:
                pass
        # First available (manual preferred over generated is handled by the lib order)
        for t in transcript_list:
            return t
    except Exception:
        return None
    return None


def _seg_field(seg, name):
    if isinstance(seg, dict):
        return seg.get(name)
    return getattr(seg, name, None)
