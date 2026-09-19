from dotenv import load_dotenv
load_dotenv()

import sys
import io

# Force UTF-8 for stdout/stderr to handle emojis on Windows console
# sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
# sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8')

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
import logging
import threading
import time
import uuid

# Setup Logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# import your existing logic
from backend.search_and_qa import search, get_video_title
from backend.llm_answer import generate_answer
from backend.video_processing import process_youtube_video


from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
import os

app = FastAPI()

@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    # Log full detail server-side, but don't leak internals to the client.
    logger.error(f"Global Exception: {exc}", exc_info=True)
    return JSONResponse(
        status_code=500,
        content={"error": "An internal server error occurred. Please try again."}
    )


app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv("ALLOWED_ORIGINS", "http://localhost:3000").split(","),
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.get("/health")
def health_check():
    return {"status": "ok", "message": "Backend is running"}


class AskRequest(BaseModel):
    question: str
    video_id: str | None = None
    # Optional: on-screen text of a specific frame/moment, so the answer can be
    # focused on "what's shown here" rather than the whole video.
    focus: str | None = None


class ProcessRequest(BaseModel):
    url: str
    language_mode: str = "original"
    analyze_visuals: bool = False


# --- Async video processing ---
#
# process_youtube_video() can take anywhere from ~5s (cached captions) to
# several minutes (audio download + Whisper, or visual/OCR analysis). Running
# it synchronously inside a single request holds that HTTP connection open
# the whole time, which is exactly what caused the 504s through the dev
# tunnel: intermediate proxies/tunnels commonly kill connections held open
# past ~60-100s regardless of whether the backend is still working.
#
# Instead, /process_video now starts the work in a background thread and
# returns a job_id immediately (well under a second, always). The frontend
# polls /job_status/{job_id} on a short interval -- each of those requests is
# fast and short-lived, so no single connection ever needs to survive minutes
# of processing, and the tunnel/proxy timeout stops being a factor at all.
#
# JOBS is an in-memory dict -- fine for a single-process personal-use app;
# restarting the server drops in-flight jobs, and there's no cross-process
# sharing (not needed here, since this runs as one uvicorn worker).
JOBS = {}
JOBS_LOCK = threading.Lock()


def _run_job(job_id, url, language_mode, analyze_visuals):
    with JOBS_LOCK:
        JOBS[job_id]["status"] = "processing"
    try:
        result = process_youtube_video(url, language_mode=language_mode, analyze_visuals=analyze_visuals)
        with JOBS_LOCK:
            if "error" in result:
                logger.error(f"Processing failed logic: {result['error']}")
                JOBS[job_id]["status"] = "error"
                JOBS[job_id]["error"] = result["error"]
            else:
                JOBS[job_id]["status"] = "done"
                JOBS[job_id]["result"] = result
    except Exception as e:
        # Catch everything here -- an uncaught exception in a background
        # thread doesn't propagate anywhere and would otherwise leave the
        # job stuck at "processing" forever with no way for the client to
        # find out.
        logger.error(f"Processing Error (job {job_id}): {e}", exc_info=True)
        with JOBS_LOCK:
            JOBS[job_id]["status"] = "error"
            JOBS[job_id]["error"] = "Video processing failed. Please try again with a different video."


@app.post("/process_video")
def process_video_endpoint(data: ProcessRequest):
    logger.info(f"Queuing job for URL: {data.url} | Mode: {data.language_mode} | Visuals: {data.analyze_visuals}")
    job_id = str(uuid.uuid4())
    with JOBS_LOCK:
        JOBS[job_id] = {"status": "queued", "result": None, "error": None, "created_at": time.time()}

    thread = threading.Thread(
        target=_run_job,
        args=(job_id, data.url, data.language_mode, data.analyze_visuals),
        daemon=True,
    )
    thread.start()

    return {"job_id": job_id, "status": "queued"}


@app.get("/job_status/{job_id}")
def job_status(job_id: str):
    with JOBS_LOCK:
        job = JOBS.get(job_id)
        if job is None:
            return JSONResponse(status_code=404, content={"error": "Job not found"})
        # Return a plain copy -- avoid handing out a reference into JOBS that
        # could be mutated concurrently by the background thread mid-read.
        return dict(job)


@app.post("/ask")
def ask(data: AskRequest):
    logger.info(f"Asking: {data.question} (video_id={data.video_id})")
    try:
        # Step 5: retrieve relevant chunks (scoped to the selected video if given)
        results = search(data.question, video_id=data.video_id)

        # extract only text from results
        context = [text for _, text in results]

        # The video's title is stored but similarity search can easily miss it
        # (e.g. "what show is this?" rarely embeds close to a transcript
        # chunk) -- always include it directly instead of hoping retrieval
        # surfaces it.
        video_title = get_video_title(data.video_id)
        if video_title:
            context = [f"Video Title: {video_title}"] + context

        # If the question is about a specific frame, put that frame's on-screen
        # text first so the answer is grounded in what's shown at that moment.
        if data.focus:
            context = [f"On-screen text at this moment:\n{data.focus}"] + context

        # Step 6: generate final answer
        answer = generate_answer(data.question, context)

        return {
            "question": data.question,
            "answer": answer
        }
    except Exception as e:
        logger.error(f"QA Error: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content={"error": "Could not answer the question. Please try again."}
        )

# Mount Frontend Static Files (Last to avoid blocking API)
static_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "frontend")
if os.path.exists(static_dir):
    app.mount("/", StaticFiles(directory=static_dir, html=True), name="static")
else:
    print(f"WARNING: Static dir not found at {static_dir}")

if __name__ == "__main__":
    import uvicorn
    # Use 0.0.0.0 for public access
    uvicorn.run(app, host="0.0.0.0", port=8000)
