import os
import re
import json
from groq import Groq
from backend.audio_extract import extract_audio
from backend.transcribe import transcribe_audio
from backend.chunks_text import chunk_text
from backend.embed_chunks import embed_chunks, reset_video
from backend.transcript_fetch import extract_video_id, fetch_official_transcript
from backend.visual_extract import extract_visual_text

client = Groq(
    api_key=os.environ.get("GROQ_API_KEY"),
)

# Text model used for summarization. Overridable via env so a deprecated
# model id doesn't require a code change.
TEXT_MODEL = os.environ.get("GROQ_TEXT_MODEL", "openai/gpt-oss-120b")

def generate_structured_summary(text, language_mode="original"):
    """
    Generates a Topic/Subtopic structure from the transcript using Groq Llama 3.
    """
    
    lang_instruction = ""
    if language_mode == "english":
        lang_instruction = "IMPORTANT: The output MUST be in English, even if the transcript is in another language."

    prompt = f"""
    Analyze the following video transcript and structure it into a clear, nested hierarchy of Topics and Subtopics.
    For each subtopic, provide a brief 1-sentence summary.
    {lang_instruction}
    
    Output JSON format:
    {{
        "title": "Video Title",
        "summary": "Main video summary",
        "topics": [
            {{
                "title": "Topic Name",
                "subtopics": [
                    {{ "name": "Subtopic Name", "summary": "Brief explanation" }}
                ]
            }}
        ]
    }}

    Transcript:
    {text[:20000]}  # Groq has good context, but limit to be safe
    """

    try:
        response = client.chat.completions.create(
            model=TEXT_MODEL,
            messages=[
                {"role": "system", "content": "You are a helpful assistant that summarizes video content into structured JSON. You output ONLY JSON."},
                {"role": "user", "content": prompt}
            ],
            response_format={"type": "json_object"},
            temperature=0.3
        )
        return json.loads(response.choices[0].message.content)
    except Exception as e:
        print(f"Summarization error: {e}")
        return {"title": "Error", "summary": "Could not generate summary.", "topics": []}


def _time_to_seconds(time_str):
    """Parse a '[MM:SS]' marker into seconds for sorting."""
    m = re.match(r"\[(\d+):(\d+)\]", time_str or "")
    if not m:
        return 0
    return int(m.group(1)) * 60 + int(m.group(2))


def process_youtube_video(url, language_mode="original", analyze_visuals=False):
    print(f"--- Starting processing for {url} [Mode: {language_mode} | Visuals: {analyze_visuals}] ---")

    # Identify the video so we can store/query its chunks independently.
    video_id = extract_video_id(url) or url

    transcript_text = None
    transcript_segments = None
    audio_path = None

    # 1. Fast path: use official captions if the video has them.
    #    Avoids the audio download + Whisper cost and dodges most bot blocks.
    print("1a. Trying official captions...")
    captions = fetch_official_transcript(video_id, language_mode=language_mode)
    if captions and captions.get("full_text"):
        transcript_text = captions["full_text"]
        transcript_segments = captions["segments"]
        print(f"   Using captions. Length: {len(transcript_text)} chars")

    # 1b. Fallback: download audio and transcribe with Whisper.
    if transcript_text is None:
        print("1b. No captions. Downloading audio...")
        try:
            audio_path = extract_audio(url)
            print(f"   Audio saved to: {audio_path}")
        except Exception as e:
            import traceback
            traceback.print_exc()
            error_msg = str(e)

            # Sanitize error message for UI
            if "Sign in" in error_msg:
                ui_msg = "This video is age-restricted or requires sign-in."
            elif "Video unavailable" in error_msg:
                ui_msg = "This video is unavailable (private or deleted)."
            elif "Requested format" in error_msg or "ffmpeg" in error_msg.lower():
                ui_msg = "Server Configuration Error: Audio processor (FFmpeg) not found. Please check deployment logs."
            elif "empty" in error_msg.lower():
                ui_msg = "Download failed (Empty file). Try a different video."
            else:
                ui_msg = f"Audio download failed. (Technicals: {error_msg[:50]}...)"

            print(f"   Audio download failed: {error_msg}")
            return {"error": ui_msg}

        # 2. Transcribe
        print("2. Transcribing...")
        try:
            abs_audio_path = os.path.abspath(audio_path)
            attempt_translation = (language_mode == "english")
            transcript_data = transcribe_audio(abs_audio_path, attempt_translation=attempt_translation)
            transcript_text = transcript_data["full_text"]
            transcript_segments = transcript_data["segments"]
            print(f"   Transcription complete. Length: {len(transcript_text)} chars")
        except Exception as e:
            print(f"   Transcription failed: {e}")
            return {"error": "Transcription failed. Please try a different video."}

    # 2c. Optional: capture on-screen text (slides, code, formulas) via OCR.
    #     Best-effort — never blocks processing if it fails.
    visual_segments = []
    visual_status = None    # machine-readable outcome code
    visual_message = None   # human-readable outcome, so the UI can always explain itself
    if analyze_visuals:
        print("2c. Analyzing visuals (OCR on keyframes)...")
        try:
            vis = extract_visual_text(url)
            visual_segments = vis.get("segments", [])
            visual_status = vis.get("status")
            visual_message = vis.get("message")
            print(f"   Visual status: {visual_status} ({len(visual_segments)} blocks)")
        except Exception as e:
            print(f"   Visual analysis skipped: {e}")
            visual_segments = []
            visual_status = "error"
            visual_message = "On-screen image analysis ran into an error for this video."

    # Build the text used for summary + retrieval: spoken transcript plus any
    # on-screen text, so the model can answer questions about slides/diagrams.
    content_text = transcript_text
    if visual_segments:
        visual_block = "\n".join(f"{v['time']} {v['text']}" for v in visual_segments)
        content_text = (
            f"{transcript_text}\n\n"
            f"[ON-SCREEN TEXT captured from the video's slides/visuals]\n{visual_block}"
        )

    # 3. Summarize (Topic/Subtopic)
    print("3. Generating structured summary (Calling Groq Llama 3)...")
    structure = generate_structured_summary(content_text, language_mode=language_mode)
    print("   Summary generated.")

    # 4. Chunk & Embed for Q&A
    print("4. Chunking and Embedding...")
    reset_video(video_id)  # Clear only THIS video's previous chunks (re-processing)
    chunks = chunk_text(content_text, chunk_size=500, overlap=100)

    # Prepare chunks with IDs
    chunks_data = [
        {"chunk_id": i, "text": chunk}
        for i, chunk in enumerate(chunks)
    ]

    # Use video title from summary as source name
    video_title = structure.get("title") or video_id
    embed_chunks(chunks_data, video_id=video_id, source_name=video_title)

    # Attach structured transcript + id to result. Visuals are exposed
    # separately and also folded into the transcript timeline (marked) so the
    # user can see what was on screen at each moment.
    display_transcript = list(transcript_segments)
    if visual_segments:
        for v in visual_segments:
            one_line = " ".join(v["text"].split())
            display_transcript.append({"time": v["time"], "text": f"🖼 On-screen: {one_line}"})
        display_transcript.sort(key=lambda s: _time_to_seconds(s.get("time", "[00:00]")))

    structure["transcript"] = display_transcript
    structure["visual"] = visual_segments
    structure["visual_status"] = visual_status
    structure["visual_message"] = visual_message
    structure["video_id"] = video_id

    # Cleanup: Delete audio file to save space (only if we downloaded one)
    if audio_path and os.path.exists(audio_path):
        os.remove(audio_path)
        print(f"Deleted temporary audio file: {audio_path}")

    return structure
