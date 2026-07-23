import os
import json
import sqlite3
import numpy as np
from backend.shared_model import get_model

CHUNKS_DIR = "chunks"
ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EMBED_DIR = os.path.join(ROOT_DIR, "embeddings")
DB_PATH = os.path.join(EMBED_DIR, "video_embeddings.sqlite")


def init_db():
    os.makedirs(EMBED_DIR, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()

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

    # Migrate older DBs that predate the video_id column.
    cur.execute("PRAGMA table_info(embeddings)")
    cols = {row[1] for row in cur.fetchall()}
    if "video_id" not in cols:
        cur.execute("ALTER TABLE embeddings ADD COLUMN video_id TEXT")

    cur.execute("CREATE INDEX IF NOT EXISTS idx_video_id ON embeddings(video_id)")

    conn.commit()
    return conn

def reset_db():
    """Clear ALL embeddings (every video)."""
    conn = init_db()
    cur = conn.cursor()
    cur.execute("DELETE FROM embeddings")
    conn.commit()
    conn.close()
    print("Database reset: All embeddings cleared.")

def reset_video(video_id):
    """Clear only one video's embeddings (used before re-processing it)."""
    conn = init_db()
    cur = conn.cursor()
    cur.execute("DELETE FROM embeddings WHERE video_id = ?", (video_id,))
    conn.commit()
    conn.close()
    print(f"Cleared existing embeddings for video: {video_id}")

def embed_chunks(chunks_data=None, video_id="unknown", source_name="unknown"):
    conn = init_db()
    cur = conn.cursor()

    model = get_model()

    # FastEmbed takes list of strings
    texts = []
    ids = []

    if chunks_data:
        # Extract texts
        texts = [item["text"] for item in chunks_data]
        ids = [item["chunk_id"] for item in chunks_data]

        # Batch embed
        print(f"Embedding {len(texts)} chunks via FastEmbed...")
        embeddings_generator = model.embed(texts) # Returns generator
        embeddings_list = list(embeddings_generator)

        for i, vector in enumerate(embeddings_list):
            # vector is numpy array
            vector_blob = vector.astype(np.float32).tobytes()
            cur.execute(
                "INSERT INTO embeddings (video_id, source, chunk_id, text, vector) VALUES (?, ?, ?, ?, ?)",
                (video_id, source_name, ids[i], texts[i], vector_blob)
            )

        print(f"Embedded {len(texts)} chunks for {source_name} ({video_id})")
        conn.commit()
        conn.close()
        return

    # Legacy file mode (cleanup if needed, but keeping for compatibility)
    # ... (omitted for brevity as we mainly use the new flow)
    conn.commit()
    conn.close()

if __name__ == "__main__":
    pass
