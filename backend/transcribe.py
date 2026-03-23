import os
import json
from groq import Groq

# Configure Groq
client = Groq(
    api_key=os.environ.get("GROQ_API_KEY"),
)

OUTPUT_DIR = "transcripts"

def transcribe_audio(audio_path, attempt_translation=False):
    """
    Transcribes audio using Groq Whisper.
    Uses with_raw_response to get the full verbose_json body including segments,
    since the SDK's cast_to=Transcription only keeps the 'text' field.
    Returns structured data with timestamps.
    """
    os.makedirs(OUTPUT_DIR, exist_ok=True)

    action = "Translating" if attempt_translation else "Transcribing"
    print(f"{action} via Groq API: {audio_path}")

    try:
        with open(audio_path, "rb") as file:
            if attempt_translation:
                # Use raw response to get full JSON (translations endpoint)
                raw = client.audio.translations.with_raw_response.create(
                    file=(os.path.basename(audio_path), file),
                    model="whisper-large-v3",
                    response_format="verbose_json",
                    timestamp_granularities=["segment"],
                )
            else:
                # Use raw response to get full JSON (transcriptions endpoint)
                raw = client.audio.transcriptions.with_raw_response.create(
                    file=(os.path.basename(audio_path), file),
                    model="whisper-large-v3",
                    response_format="verbose_json",
                    timestamp_granularities=["segment"],
                )

        # Parse the raw JSON body — this contains ALL fields including segments
        # raw.json() reads the HTTP response body and parses it as JSON
        response_json = raw.json()
        print(f"[TRANSCRIPT] Raw keys in response: {list(response_json.keys())}")

        full_text = response_json.get("text", "")
        segments_raw = response_json.get("segments", []) or []

        print(f"[TRANSCRIPT] Segments count: {len(segments_raw)}")
        if segments_raw:
            print(f"[TRANSCRIPT] First segment sample: {segments_raw[0]}")

        transcript_data = []
        for segment in segments_raw:
            # segments are plain dicts from JSON
            start_time = float(segment.get("start", 0))
            text = str(segment.get("text", "") or "").strip()

            minutes = int(start_time) // 60
            seconds = int(start_time) % 60
            time_str = f"[{minutes:02d}:{seconds:02d}]"

            if text:
                transcript_data.append({
                    "time": time_str,
                    "text": text
                })

        print(f"Transcription complete. Length: {len(full_text)} chars, Segments parsed: {len(transcript_data)}")

        return {
            "full_text": full_text,
            "segments": transcript_data
        }

    except Exception as e:
        print(f"Groq Transcription failed: {e}")
        raise e

if __name__ == "__main__":
    pass
