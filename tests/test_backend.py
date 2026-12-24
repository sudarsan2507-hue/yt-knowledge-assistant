"""Tests for chunking, YouTube link parsing, and storing and searching embeddings."""
import numpy as np
import pytest

from backend import embed_chunks as ec
from backend import search_and_qa as sq
from backend.chunks_text import chunk_text
from backend.transcript_fetch import _estimated_duration_seconds, _format_time, _seg_field, extract_video_id


# ---------- chunking ----------

def test_chunks_overlap_by_the_given_number_of_words():
    words = [f"w{i}" for i in range(12)]
    chunks = chunk_text(" ".join(words), chunk_size=5, overlap=2)
    assert chunks[0] == "w0 w1 w2 w3 w4"
    assert chunks[1].split()[0] == "w3"          # starts 5 - 2 = 3 words later
    assert chunks[-1].split()[-1] == "w11"        # nothing is dropped at the end


def test_short_and_empty_text():
    assert chunk_text("one two", chunk_size=500, overlap=100) == ["one two"]
    assert chunk_text("", chunk_size=500, overlap=100) == []


# ---------- YouTube links ----------

@pytest.mark.parametrize("url", [
    "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
    "https://youtube.com/watch?v=dQw4w9WgXcQ&t=42s",
    "https://youtu.be/dQw4w9WgXcQ?si=abc",
    "https://www.youtube.com/embed/dQw4w9WgXcQ",
    "https://www.youtube.com/shorts/dQw4w9WgXcQ",
    "  dQw4w9WgXcQ  ",
])
def test_video_id_from_common_link_shapes(url):
    assert extract_video_id(url) == "dQw4w9WgXcQ"


@pytest.mark.parametrize("url", ["", None, "https://youtu.be/short", "https://www.youtube.com/watch?v=tooshort"])
def test_bad_links_give_no_id(url):
    assert extract_video_id(url) is None


def test_time_markers():
    assert _format_time(0) == "[00:00]"
    assert _format_time(125.9) == "[02:05]"
    assert _estimated_duration_seconds([{"time": "[00:05]"}, {"time": "[03:20]"}]) == 200
    assert _estimated_duration_seconds([]) == 0
    assert _estimated_duration_seconds([{"time": "bad"}]) == 0


def test_segment_fields_work_for_dicts_and_objects():
    class Seg:
        text = "hello"
    assert _seg_field({"text": "hi"}, "text") == "hi"
    assert _seg_field(Seg(), "text") == "hello"
    assert _seg_field(Seg(), "start") is None


# ---------- embeddings and search ----------

def test_cosine_similarity():
    a = np.array([1.0, 0.0], dtype=np.float32)
    assert sq.cosine_similarity(a, a) == pytest.approx(1.0)
    assert sq.cosine_similarity(a, np.array([0.0, 2.0], dtype=np.float32)) == pytest.approx(0.0)
    assert sq.cosine_similarity(a, np.array([-3.0, 0.0], dtype=np.float32)) == pytest.approx(-1.0)


class _FakeModel:
    """Stands in for FastEmbed: one dimension per vocabulary word."""
    VOCAB = ["python", "snake", "music", "guitar", "football"]

    def embed(self, texts):
        for t in texts:
            words = t.lower().split()
            yield np.array([words.count(v) + 0.01 for v in self.VOCAB], dtype=np.float32)


@pytest.fixture
def store(tmp_path, monkeypatch):
    db = str(tmp_path / "emb" / "video_embeddings.sqlite")
    monkeypatch.setattr(ec, "EMBED_DIR", str(tmp_path / "emb"))
    monkeypatch.setattr(ec, "DB_PATH", db)
    monkeypatch.setattr(sq, "DB_PATH", db)
    monkeypatch.setattr(ec, "get_model", lambda: _FakeModel())
    monkeypatch.setattr(sq, "get_model", lambda: _FakeModel())
    ec.embed_chunks([{"chunk_id": 0, "text": "python is a snake"},
                     {"chunk_id": 1, "text": "guitar music all day"}], video_id="vid_a", source_name="A")
    ec.embed_chunks([{"chunk_id": 0, "text": "football football match"}], video_id="vid_b", source_name="B")
    return db


def test_search_ranks_the_matching_chunk_first(store):
    results = sq.search("snake python", video_id="vid_a")
    assert results[0][1] == "python is a snake"
    assert len(results) == 2


def test_search_is_scoped_to_one_video(store):
    texts = [t for _, t in sq.search("football", video_id="vid_a")]
    assert "football football match" not in texts
    assert sq.search("football")[0][1] == "football football match"


def test_reset_video_only_clears_that_video(store):
    ec.reset_video("vid_a")
    assert sq.search("python", video_id="vid_a") == []
    assert len(sq.search("football", video_id="vid_b")) == 1
