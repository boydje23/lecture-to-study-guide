import io
import random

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


# ---------- Track 1: sign-in and per-user history ----------

ALICE = {"X-MS-CLIENT-PRINCIPAL-ID": "alice-oid", "X-MS-CLIENT-PRINCIPAL-NAME": "alice@example.edu"}
BOB = {"X-MS-CLIENT-PRINCIPAL-ID": "bob-oid", "X-MS-CLIENT-PRINCIPAL-NAME": "bob@example.edu"}


@pytest.fixture
def history(monkeypatch):
    """A fresh in-memory store, with App Service built-in auth switched on."""
    store = app_module.MemoryHistory()
    monkeypatch.setattr(app_module, "HISTORY", store)
    monkeypatch.setenv("WEBSITE_AUTH_ENABLED", "True")
    return store


@pytest.fixture
def fake_pipeline(monkeypatch):
    monkeypatch.setattr(app_module, "run_stt", lambda f: {
        "transcript": "word " * 60, "language": "en-US",
        "duration_seconds": 30.0, "confidence": 0.9, "words": WORDS})
    monkeypatch.setattr(app_module, "call_language", fake_language)
    monkeypatch.setattr(app_module, "synthesize", lambda ssml, voice: "QUJD")


def run_process(client, headers, title="Week 3"):
    return client.post("/process", headers=headers,
                       data={"audio": (io.BytesIO(b"x"), "lecture.wav"), "title": title},
                       content_type="multipart/form-data")


def test_process_saves_to_signed_in_users_history(client, history, fake_pipeline):
    r = run_process(client, ALICE)
    assert r.status_code == 200
    item_id = r.get_json()["history_id"]
    assert item_id and "history" in r.get_json()["stage_ms"]

    items = client.get("/history", headers=ALICE).get_json()["items"]
    assert [i["id"] for i in items] == [item_id]
    assert items[0]["title"] == "Week 3" and items[0]["glossaryCount"] == 3

    full = client.get(f"/history/{item_id}", headers=ALICE).get_json()
    assert full["glossary"] and full["transcript"]
    assert "userId" not in full and "recap_audio" not in full


def test_other_users_items_are_hidden_and_return_404(client, history, fake_pipeline):
    item_id = run_process(client, ALICE).get_json()["history_id"]
    assert client.get("/history", headers=BOB).get_json()["items"] == []
    assert client.get(f"/history/{item_id}", headers=BOB).status_code == 404
    assert client.delete(f"/history/{item_id}", headers=BOB).status_code == 404
    assert client.get(f"/history/{item_id}", headers=ALICE).status_code == 200  # still there


def test_delete_own_item(client, history, fake_pipeline):
    item_id = run_process(client, ALICE).get_json()["history_id"]
    assert client.delete(f"/history/{item_id}", headers=ALICE).status_code == 204
    assert client.get(f"/history/{item_id}", headers=ALICE).status_code == 404
    assert client.delete(f"/history/{item_id}", headers=ALICE).status_code == 404


def test_history_requires_sign_in(client, history):
    assert client.get("/history").status_code == 401
    me = client.get("/me").get_json()
    assert me["signed_in"] is False and me["login_url"].startswith("/.auth/login/")


def test_no_login_link_without_built_in_auth(client):
    # On localhost /.auth/login does not exist, so the UI must not link to it
    assert client.get("/me").get_json()["login_url"] is None


def test_principal_header_ignored_when_auth_is_off(client, monkeypatch):
    # Without built-in auth nothing strips this header, so a browser could forge it
    monkeypatch.delenv("WEBSITE_AUTH_ENABLED", raising=False)
    assert client.get("/history", headers=ALICE).status_code == 401


def test_dev_user_on_localhost_only(client, monkeypatch):
    monkeypatch.setenv("DEV_USER_ID", "dev-student")
    assert client.get("/me").get_json()["user_id"] == "dev-student"
    monkeypatch.setenv("WEBSITE_SITE_NAME", "lecture-study-guide-jboyd")  # running on App Service
    assert client.get("/me").get_json()["signed_in"] is False


def test_save_failure_still_returns_study_guide(client, history, fake_pipeline, monkeypatch):
    def broken_save(item):
        raise app_module.HistoryError("Cosmos DB save failed: 503")
    monkeypatch.setattr(history, "save", broken_save)
    body = run_process(client, ALICE).get_json()
    assert body["history_id"] is None and "503" in body["history_error"]
    assert body["glossary"]


def test_process_without_user_skips_history(client, history, fake_pipeline):
    body = run_process(client, {}).get_json()
    assert body["history_id"] is None and body["history_error"] is None
    assert history.items == {}


# ---------- Study information from a Foundry model (faked) ----------

FAKE_NOTES = {"notes": [
    {"heading": "Classical conditioning", "points": ["A neutral stimulus is paired with food.", " "]},
    {"heading": "Extinction", "points": ["The response fades without the pairing."]},
    {"heading": "Empty section", "points": []},
]}
USAGE = {"prompt_tokens": 900, "completion_tokens": 300}


@pytest.fixture
def foundry_on(monkeypatch):
    monkeypatch.setattr(app_module, "FOUNDRY_ENDPOINT", "https://example.cognitiveservices.azure.com")
    monkeypatch.setattr(app_module, "FOUNDRY_KEY", "test-key")


def test_process_returns_notes(client, fake_pipeline, foundry_on, monkeypatch):
    seen = {}

    def fake_call(system, user, schema):
        seen["user"] = user
        return FAKE_NOTES, USAGE

    monkeypatch.setattr(app_module, "call_foundry", fake_call)
    body = client.post("/process", data={"audio": (io.BytesIO(b"x"), "lecture.wav")},
                       content_type="multipart/form-data").get_json()
    assert body["study_info_status"] == "ok"
    # blank points and empty sections are dropped
    assert body["notes"] == [
        {"heading": "Classical conditioning", "points": ["A neutral stimulus is paired with food."]},
        {"heading": "Extinction", "points": ["The response fades without the pairing."]},
    ]
    assert "classical conditioning" in seen["user"]  # glossary terms go to the model
    assert "study_info" in body["stage_ms"]


def test_study_info_failure_still_returns_glossary(client, fake_pipeline, foundry_on, monkeypatch):
    def broken(system, user, schema):
        raise app_module.StudyInfoError("Foundry returned 429: rate limited")

    monkeypatch.setattr(app_module, "call_foundry", broken)
    r = client.post("/process", data={"audio": (io.BytesIO(b"x"), "lecture.wav")},
                    content_type="multipart/form-data")
    body = r.get_json()
    assert r.status_code == 200
    assert body["study_info_status"] == "error"
    assert "429" in body["study_info_error"]
    assert body["notes"] == [] and body["glossary"]


def test_study_info_skipped_when_not_configured(client, fake_pipeline):
    body = client.post("/process", data={"audio": (io.BytesIO(b"x"), "lecture.wav")},
                       content_type="multipart/form-data").get_json()
    assert body["study_info_status"] == "not_configured"
    assert "study_info" not in body["stage_ms"]


def test_long_transcript_is_truncated_for_the_model(monkeypatch):
    seen = {}
    monkeypatch.setattr(app_module, "call_foundry",
                        lambda s, u, schema: (seen.update(user=u) or FAKE_NOTES, USAGE))
    app_module.generate_study_info("word " * 20_000, [])
    assert len(seen["user"]) < app_module.MAX_STUDY_INPUT_CHARS + 200


def test_glossary_gets_definitions_and_generic_terms_are_removed(client, fake_pipeline,
                                                                 foundry_on, monkeypatch):
    reviewed = {**FAKE_NOTES, "glossary": [
        {"term": "Classical Conditioning", "generic": False,  # case differs from Language
         "definition": "Learning in which a neutral stimulus comes to trigger a response."},
        {"term": "conditioned stimulus", "generic": False, "definition": " "},
        {"term": "extinction", "generic": True, "definition": ""},
        {"term": "made-up term", "generic": False, "definition": "Not in the candidates."},
    ]}
    monkeypatch.setattr(app_module, "call_foundry", lambda s, u, schema: (reviewed, USAGE))
    body = client.post("/process", data={"audio": (io.BytesIO(b"x"), "lecture.wav")},
                       content_type="multipart/form-data").get_json()
    terms = {g["term"]: g["definition"] for g in body["glossary"]}
    assert terms == {
        "classical conditioning": "Learning in which a neutral stimulus comes to trigger a response.",
        "conditioned stimulus": None,  # blank definition becomes None
    }
    assert body["generic_terms_removed"] == ["extinction"]
    # domain metric counts only the kept terms: 2 terms / 0.5 min
    assert body["key_terms_per_minute"] == 4.0


def test_model_failure_keeps_unfiltered_glossary(client, fake_pipeline, foundry_on, monkeypatch):
    def broken(system, user, schema):
        raise app_module.StudyInfoError("timeout")

    monkeypatch.setattr(app_module, "call_foundry", broken)
    body = client.post("/process", data={"audio": (io.BytesIO(b"x"), "lecture.wav")},
                       content_type="multipart/form-data").get_json()
    assert len(body["glossary"]) == 3 and body["key_terms_per_minute"] == 6.0


def test_clean_quiz_shuffles_and_tracks_answer():
    raw = [
        {"question": "What weakens a conditioned response?",
         "choices": ["Extinction", "Generalization", "Acquisition", "Discrimination"],
         "explanation": "Presenting the bell without food weakens the response."},
        {"question": "Too few choices?", "choices": ["a", "b", "c"], "explanation": ""},
        {"question": "Duplicate choices?", "choices": ["a", "A", "b", "c"], "explanation": ""},
        {"question": " ", "choices": ["a", "b", "c", "d"], "explanation": ""},
    ]
    for seed in range(5):  # wherever the shuffle puts it, answer_index follows it
        quiz = app_module.clean_quiz(raw, random.Random(seed))
        assert len(quiz) == 1
        q = quiz[0]
        assert q["choices"][q["answer_index"]] == "Extinction"
        assert sorted(q["choices"]) == sorted(raw[0]["choices"])


def test_clean_quiz_keeps_at_most_three():
    q = {"question": "Q?", "choices": ["a", "b", "c", "d"], "explanation": "x"}
    assert len(app_module.clean_quiz([q] * 5)) == app_module.QUIZ_QUESTIONS


def test_process_returns_quiz_and_reads_it_in_the_recap(client, fake_pipeline,
                                                         foundry_on, monkeypatch):
    quiz = [{"question": f"Question number {i}?", "explanation": "Because.",
             "choices": [f"right {i}", f"wrong a{i}", f"wrong b{i}", f"wrong c{i}"]}
            for i in range(3)]
    monkeypatch.setattr(app_module, "call_foundry",
                        lambda s, u, schema: ({**FAKE_NOTES, "quiz": quiz}, USAGE))
    body = client.post("/process", data={"audio": (io.BytesIO(b"x"), "lecture.wav")},
                       content_type="multipart/form-data").get_json()
    assert len(body["quiz"]) == 3
    for i, q in enumerate(body["quiz"]):
        assert q["choices"][q["answer_index"]] == f"right {i}"
    assert "Question number 0?" in body["recap_text"]
    assert "Answer: right 0." in body["recap_text"]
