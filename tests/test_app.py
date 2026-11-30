import io

import pytest

import app as app_module


@pytest.fixture
def client():
    app_module.app.config["TESTING"] = True
    return app_module.app.test_client()


def fake_language(kind, chunks):
    if kind == "KeyPhraseExtraction":
        return [{"keyPhrases": ["classical conditioning", "Ivan Pavlov",
                                "conditioned stimulus", "extinction"]}]
    return [{"entities": [{"text": "Ivan Pavlov", "category": "Person",
                           "confidenceScore": 0.99}]}]


WORDS = [{"word": w, "offset": i * 0.5, "duration": 0.4, "confidence": 0.9}
         for i, w in enumerate("today we cover classical conditioning with ivan pavlov "
                               "a conditioned stimulus and then extinction".split())]


# ---------- basic endpoints and error handling ----------

def test_health(client):
    assert client.get("/health").get_json() == {"status": "ok"}


def test_transcribe_requires_file(client):
    assert client.post("/transcribe").status_code == 400


def test_transcribe_rejects_unsupported_format(client):
    r = client.post("/transcribe", data={"audio": (io.BytesIO(b"hello"), "notes.txt")},
                    content_type="multipart/form-data")
    assert r.status_code == 415
    assert ".txt" in r.get_json()["detail"]


def test_analyze_requires_text(client):
    assert client.post("/analyze", json={}).status_code == 400


def test_process_rejects_unknown_voice(client):
    r = client.post("/process", data={"audio": (io.BytesIO(b"x"), "a.wav"), "voice": "nope"},
                    content_type="multipart/form-data")
    assert r.status_code == 400


# ---------- language helpers ----------

def test_chunk_text_respects_size_limit():
    text = "This is a sentence about stimuli. " * 400  # ~13,600 chars
    chunks = app_module.chunk_text(text)
    assert len(chunks) > 1
    assert all(len(c) <= app_module.MAX_DOC_CHARS for c in chunks)
    assert " ".join(chunks).split() == text.split()  # nothing lost


def test_first_mention_finds_timestamp():
    assert app_module.first_mention("conditioned stimulus", WORDS) == WORDS[9]["offset"]
    assert app_module.first_mention("operant conditioning", WORDS) is None


def test_glossary_excludes_people(monkeypatch):
    monkeypatch.setattr(app_module, "call_language", fake_language)
    result = app_module.analyze_text("Today we cover classical conditioning with Ivan Pavlov.", WORDS)
    terms = [g["term"] for g in result["glossary_candidates"]]
    assert "Ivan Pavlov" not in terms
    assert "classical conditioning" in terms


def test_recap_escapes_ssml():
    quiz = [{"question": "Is 3 < 4?", "choices": ["no", "yes"], "answer_index": 1}]
    text, ssml = app_module.build_recap([{"term": "A & B"}, {"term": "C"}], [], quiz)
    assert "A &amp; B" in ssml and "3 &lt; 4" in ssml
    assert "A & B" in text


# ---------- full pipeline with Azure faked ----------

def test_process_end_to_end(client, monkeypatch):
    monkeypatch.setattr(app_module, "run_stt", lambda f: {
        "transcript": "word " * 60, "language": "en-US",
        "duration_seconds": 30.0, "confidence": 0.9, "words": WORDS})
    monkeypatch.setattr(app_module, "call_language", fake_language)
    monkeypatch.setattr(app_module, "synthesize", lambda ssml, voice: "QUJD")

    r = client.post("/process", data={"audio": (io.BytesIO(b"x"), "lecture.wav")},
                    content_type="multipart/form-data")
    body = r.get_json()
    assert r.status_code == 200
    # 3 glossary terms (Ivan Pavlov removed) over 0.5 minutes = 6 per minute
    assert body["key_terms_per_minute"] == 6.0
    assert body["recap_audio"] == "QUJD"
    assert set(body["stage_ms"]) == {"stt", "language", "tts"}


def test_process_too_short_returns_422(client, monkeypatch):
    monkeypatch.setattr(app_module, "run_stt", lambda f: {
        "transcript": "too short", "language": "en-US",
        "duration_seconds": 2.0, "confidence": 0.9, "words": []})
    r = client.post("/process", data={"audio": (io.BytesIO(b"x"), "a.wav")},
                    content_type="multipart/form-data")
    assert r.status_code == 422
