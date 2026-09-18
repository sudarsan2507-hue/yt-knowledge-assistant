import sqlite3
import numpy as np
import os
from backend.shared_model import get_model

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(ROOT_DIR, "embeddings", "video_embeddings.sqlite")
# 3 chunks was too thin for anything beyond a one-line answer -- 6 gives the
# model enough of the transcript to actually elaborate.
TOP_K = 6


def cosine_similarity(a, b):
    # Ensure standard numpy float 32
    return np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b))


def search(query, video_id=None):
    model = get_model()

    # FastEmbed returns a generator of length 1 for single query
    print(f"Embedding query: {query} (video_id={video_id})")
    query_generator = model.embed([query])
    query_vec = list(query_generator)[0].astype(np.float32)

    # Ensure DB directory exists
    if not os.path.exists(os.path.dirname(DB_PATH)):
        os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)

    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()

    # Safety: Ensure table exists (if new DB created by connect)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS embeddings (
            id INTEGER PRIMARY KEY,
            video_id TEXT,
            source TEXT,
            chunk_id INTEGER,
            text TEXT,
            vector BLOB
        )
    """)

    # Restrict retrieval to the selected video when provided, so Q&A is scoped
    # to the video the user is actually looking at.
    if video_id:
        cur.execute("SELECT text, vector FROM embeddings WHERE video_id = ?", (video_id,))
    else:
        cur.execute("SELECT text, vector FROM embeddings")
    rows = cur.fetchall()

    scored = []
    for text, blob in rows:
        vec = np.frombuffer(blob, dtype=np.float32)
        score = cosine_similarity(query_vec, vec)
        scored.append((score, text))

    conn.close()

    scored.sort(reverse=True, key=lambda x: x[0])
    return scored[:TOP_K]


def get_video_title(video_id):
    """
    Look up the stored title (the 'source' column) for a video. This is
    written on every processed video but was never read back anywhere --
    similarity search alone can easily miss it (e.g. "what show is this?"
    rarely embeds close to a transcript chunk), so callers should include
    it in the LLM context directly rather than relying on retrieval to
    surface it.
    """
    if not video_id or not os.path.exists(DB_PATH):
        return None

    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(
        "SELECT source FROM embeddings WHERE video_id = ? AND source IS NOT NULL LIMIT 1",
        (video_id,),
    )
    row = cur.fetchone()
    conn.close()
    return row[0] if row else None


def main():
    query = input("Ask a question: ").strip()
    results = search(query)

    print("\nMost relevant context:\n")
    for i, (score, text) in enumerate(results, 1):
        print(f"[{i}] {text}\n")


if __name__ == "__main__":
    main()
