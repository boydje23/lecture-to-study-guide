import { useEffect, useRef, useState } from "react";

const VOICES = [
  { id: "en-US-JennyNeural", label: "Jenny (friendly)" },
  { id: "en-US-GuyNeural", label: "Guy (calm)" },
  { id: "en-US-AriaNeural", label: "Aria (energetic)" },
];

function pickMimeType() {
  // Chrome/Edge record WebM, Safari records MP4. The backend converts both.
  for (const type of ["audio/webm", "audio/mp4"]) {
    if (window.MediaRecorder && MediaRecorder.isTypeSupported(type)) return type;
  }
  return "";
}

function formatTime(s) {
  if (s == null) return "–";
  const m = Math.floor(s / 60);
  const sec = Math.floor(s % 60).toString().padStart(2, "0");
  return `${m}:${sec}`;
}

export default function App() {
  const [audio, setAudio] = useState(null); // { blob, name, url }
  const [recording, setRecording] = useState(false);
  const [recordSeconds, setRecordSeconds] = useState(0);
  const [voice, setVoice] = useState(VOICES[0].id);
  const [course, setCourse] = useState("");
  const [title, setTitle] = useState("");
  const [loading, setLoading] = useState(false);
  const [elapsed, setElapsed] = useState(0);
  const [error, setError] = useState(null);
  const [result, setResult] = useState(null);
  const [me, setMe] = useState(null); // { signed_in, name, ... } from /me
  const [history, setHistory] = useState(null); // list of summaries, null = not loaded
  const [historyError, setHistoryError] = useState(null);
  const [openId, setOpenId] = useState(null); // history item shown in Results

  const recorderRef = useRef(null);
  const chunksRef = useRef([]);
  const lectureAudioRef = useRef(null);

  // Recording timer
  useEffect(() => {
    if (!recording) return;
    const t = setInterval(() => setRecordSeconds((s) => s + 1), 1000);
    return () => clearInterval(t);
  }, [recording]);

  // Processing timer
  useEffect(() => {
    if (!loading) return;
    setElapsed(0);
    const t = setInterval(() => setElapsed((s) => s + 1), 1000);
    return () => clearInterval(t);
  }, [loading]);

  // Who is signed in (App Service built-in auth), then their history
  useEffect(() => {
    fetch("/me")
      .then((r) => r.json())
      .then((m) => {
        setMe(m);
        if (m.signed_in) loadHistory();
      })
      .catch(() => setMe({ signed_in: false }));
  }, []);

  async function loadHistory() {
    setHistoryError(null);
    try {
      const res = await fetch("/history");
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || data.error);
      setHistory(data.items);
    } catch (e) {
      setHistoryError(e.message);
    }
  }

  async function openHistory(id) {
    setError(null);
    try {
      const res = await fetch(`/history/${encodeURIComponent(id)}`);
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || data.error);
      setResult(data);
      setOpenId(id);
      window.scrollTo({ top: document.getElementById("results")?.offsetTop ?? 0, behavior: "smooth" });
    } catch (e) {
      setError({ error: "Could not open this study guide.", detail: e.message });
    }
  }

  async function deleteHistory(id, label) {
    if (!window.confirm(`Delete "${label}" from your history? This cannot be undone.`)) return;
    const res = await fetch(`/history/${encodeURIComponent(id)}`, { method: "DELETE" });
    if (res.ok || res.status === 404) {
      setHistory((h) => h.filter((i) => i.id !== id));
      if (openId === id) {
        setResult(null);
        setOpenId(null);
      }
    } else {
      setHistoryError(`Delete failed (${res.status}).`);
    }
  }

  function setAudioSource(blob, name) {
    if (audio?.url) URL.revokeObjectURL(audio.url);
    setAudio({ blob, name, url: URL.createObjectURL(blob) });
    setResult(null);
    setOpenId(null);
    setError(null);
  }

  async function startRecording() {
    setError(null);
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const mimeType = pickMimeType();
      const recorder = new MediaRecorder(stream, mimeType ? { mimeType } : undefined);
      chunksRef.current = [];
      recorder.ondataavailable = (e) => e.data.size && chunksRef.current.push(e.data);
      recorder.onstop = () => {
        stream.getTracks().forEach((t) => t.stop());
        const type = recorder.mimeType || "audio/webm";
        const ext = type.includes("mp4") ? "m4a" : "webm";
        setAudioSource(new Blob(chunksRef.current, { type }), `recording.${ext}`);
      };
      recorder.start();
      recorderRef.current = recorder;
      setRecordSeconds(0);
      setRecording(true);
    } catch (e) {
      setError({ error: "Microphone unavailable.", detail: e.message });
    }
  }

  function stopRecording() {
    recorderRef.current?.stop();
    setRecording(false);
  }

  function onFile(e) {
    const file = e.target.files?.[0];
    if (file) setAudioSource(file, file.name);
  }

  async function submit() {
    if (!audio) return;
    setLoading(true);
    setError(null);
    setResult(null);
    setOpenId(null);
    const form = new FormData();
    form.append("audio", audio.blob, audio.name);
    form.append("voice", voice);
    if (course) form.append("course", course);
    if (title) form.append("title", title);
    try {
      const res = await fetch("/process", { method: "POST", body: form });
      const data = await res.json().catch(() => ({ error: `Server returned ${res.status}` }));
      if (!res.ok) setError({ status: res.status, ...data });
      else {
        setResult(data);
        setOpenId(data.history_id);
        if (data.history_id) loadHistory();
      }
    } catch (e) {
      setError({ error: "Could not reach the server.", detail: e.message });
    } finally {
      setLoading(false);
    }
  }

  function jumpTo(seconds) {
    const el = lectureAudioRef.current;
    if (!el || seconds == null) return;
    el.currentTime = seconds;
    el.play();
  }

  return (
    <div className="page">
      <header>
        <div className="topbar">
          <h1>Lecture to Study Guide</h1>
          <UserBadge me={me} />
        </div>
        <p className="sub">Record or upload a lecture segment. Get notes, a glossary and a quiz.</p>
      </header>

      {me?.signed_in && (
        <HistoryPanel
          items={history}
          error={historyError}
          openId={openId}
          onOpen={openHistory}
          onDelete={deleteHistory}
        />
      )}

      <section className="card">
        <h2>1. Add a lecture segment</h2>
        <div className="row">
          {recording ? (
            <button className="btn danger" onClick={stopRecording}>
              ■ Stop ({formatTime(recordSeconds)})
            </button>
          ) : (
            <button className="btn" onClick={startRecording} disabled={loading}>
              ● Record
            </button>
          )}
          <span className="or">or</span>
          <label className="btn secondary">
            Upload file
            <input type="file" accept=".wav,.mp3,.m4a,.webm,.ogg,.aiff,audio/*" onChange={onFile} hidden />
          </label>
        </div>

        {audio && (
          <div className="preview">
            <span className="muted">{audio.name}</span>
            <audio ref={lectureAudioRef} src={audio.url} controls />
          </div>
        )}

        <div className="row fields">
          <input placeholder="Course (optional)" value={course} onChange={(e) => setCourse(e.target.value)} />
          <input placeholder="Title (optional)" value={title} onChange={(e) => setTitle(e.target.value)} />
          <select value={voice} onChange={(e) => setVoice(e.target.value)}>
            {VOICES.map((v) => (
              <option key={v.id} value={v.id}>Recap voice: {v.label}</option>
            ))}
          </select>
        </div>

        <button className="btn primary" onClick={submit} disabled={!audio || loading || recording}>
          {loading ? `Processing… ${elapsed}s` : "Submit"}
        </button>
      </section>

      {error && (
        <section className="card error">
          <strong>{error.status ? `Error ${error.status}: ` : ""}{error.error}</strong>
          {error.detail && <p>{error.detail}</p>}
        </section>
      )}

      {result && <Results key={openId || "new"} r={result} onJump={jumpTo} />}
    </div>
  );
}

function UserBadge({ me }) {
  if (!me) return null;
  if (!me.signed_in) {
    if (me.login_url) return <a className="btn secondary" href={me.login_url}>Sign in</a>;
    return (
      <span className="muted user" title="Sign-in uses App Service built-in auth, which only exists on Azure">
        Not signed in · locally, start with DEV_USER_ID=yourname
      </span>
    );
  }
  return (
    <div className="user">
      <span className="muted">Signed in as</span> <strong>{me.name || "student"}</strong>
      {/* Built-in auth's own sign-out page; on localhost there is nothing to sign out of */}
      {!String(me.name).endsWith("(local dev)") && (
        <a className="link" href="/.auth/logout?post_logout_redirect_uri=/">Sign out</a>
      )}
    </div>
  );
}

function HistoryPanel({ items, error, openId, onOpen, onDelete }) {
  return (
    <section className="card">
      <h2>Your study guides</h2>
      {error && <p className="history-error">{error}</p>}
      {items == null && !error && <p className="muted">Loading…</p>}
      {items?.length === 0 && <p className="muted">Nothing saved yet. Submit a lecture segment to start.</p>}
      {items?.length > 0 && (
        <ul className="history">
          {items.map((i) => {
            const label = i.title || "Untitled segment";
            return (
              <li key={i.id} className={i.id === openId ? "open" : ""}>
                <button className="link history-open" onClick={() => onOpen(i.id)}>
                  <strong>{label}</strong>
                  {i.course && <span className="muted"> · {i.course}</span>}
                </button>
                <span className="muted history-meta">
                  {new Date(i.createdAt).toLocaleString()} · {formatTime(i.durationSeconds)} ·{" "}
                  {i.glossaryCount} terms
                </span>
                <button className="link danger-link" onClick={() => onDelete(i.id, label)} title="Delete">
                  Delete
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}

function Results({ r, onJump }) {
  const [revealed, setRevealed] = useState({});
  useEffect(() => setRevealed({}), [r]);  // a new result starts with every answer hidden
  const seg = r.segment;

  return (
    <div id="results">
      {(r.title || r.course || r.createdAt) && (
        <section className="card">
          <h2>{r.title || "Untitled segment"}</h2>
          <p className="muted">
            {[r.course, r.createdAt && `Saved ${new Date(r.createdAt).toLocaleString()}`].filter(Boolean).join(" · ")}
          </p>
        </section>
      )}
      {r.history_error && (
        <section className="card error">
          <strong>Not saved to your history.</strong>
          <p>{r.history_error}</p>
        </section>
      )}
      <section className="card stats">
        <Stat label="Duration" value={formatTime(seg.duration_seconds)} />
        <Stat label="STT confidence" value={`${Math.round(seg.confidence * 100)}%`} />
        <Stat label="Key terms / min" value={r.key_terms_per_minute} />
        {r.stage_ms && (
          <Stat
            label="Time per stage"
            value={Object.entries(r.stage_ms).map(([k, v]) => `${k} ${(v / 1000).toFixed(1)}s`).join(" · ")}
          />
        )}
      </section>

      <section className="card">
        <h2>Spoken recap</h2>
        {r.recap_audio ? (
          <audio controls src={`data:audio/mpeg;base64,${r.recap_audio}`} />
        ) : r.createdAt ? (
          <p className="muted">Saved study guides keep the recap text, not the audio.</p>
        ) : (
          <p className="muted">Audio unavailable{r.recap_error ? `: ${r.recap_error}` : "."}</p>
        )}
        <p className="muted">{r.recap_text}</p>
      </section>

      <section className="card">
        <h2>Notes</h2>
        {r.notes?.length ? (
          r.notes.map((n, i) => (
            <div key={i} className="note">
              <h3>{n.heading}</h3>
              <ul>{n.points.map((p, j) => <li key={j}>{p}</li>)}</ul>
            </div>
          ))
        ) : (
          <p className="muted">
            {r.study_info_status === "error"
              ? `Notes could not be generated: ${r.study_info_error}`
              : r.study_info_status === "not_configured"
                ? "Notes are off: the Foundry model is not configured (FOUNDRY_ENDPOINT)."
                : "No notes for this study guide."}
          </p>
        )}
      </section>

      <section className="card">
        <h2>Glossary</h2>
        {r.glossary?.length ? (
          <table>
            <thead>
              <tr><th>Term</th><th>Definition</th><th>Mentions</th><th>First said</th></tr>
            </thead>
            <tbody>
              {r.glossary.map((g) => (
                <tr key={g.term}>
                  <td><strong>{g.term}</strong></td>
                  <td className="muted">{g.definition || "—"}</td>
                  <td>{g.mentions ?? "—"}</td>
                  <td>
                    {g.first_mention_s != null ? (
                      <button className="link" onClick={() => onJump(g.first_mention_s)} title="Replay this moment">
                        ▶ {formatTime(g.first_mention_s)}
                      </button>
                    ) : "—"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <p className="muted">No key terms found.</p>
        )}
        {r.generic_terms_removed?.length > 0 && (
          <p className="muted">Left out as too general: {r.generic_terms_removed.join(", ")}</p>
        )}
      </section>

      <section className="card">
        <h2>Self-check quiz</h2>
        {r.quiz?.length ? (
          r.quiz.map((q, i) => (
            <div key={i} className="quiz">
              <p><strong>{i + 1}. {q.question}</strong></p>
              <ol type="A">
                {q.choices.map((c, j) => (
                  <li key={j} className={revealed[i] && j === q.answer_index ? "correct" : ""}>{c}</li>
                ))}
              </ol>
              <button className="link" onClick={() => setRevealed({ ...revealed, [i]: !revealed[i] })}>
                {revealed[i] ? "Hide answer" : "Show answer"}
              </button>
              {revealed[i] && q.explanation && <p className="muted">{q.explanation}</p>}
            </div>
          ))
        ) : (
          <p className="muted">
            {r.study_info_status === "error"
              ? `The quiz could not be generated: ${r.study_info_error}`
              : r.study_info_status === "not_configured"
                ? "The quiz is off: the Foundry model is not configured (FOUNDRY_ENDPOINT)."
                : "No quiz for this study guide."}
          </p>
        )}
      </section>

      <section className="card">
        <h2>Key phrases</h2>
        <div className="tags">
          {r.key_phrases?.map((p) => <span key={p} className="tag">{p}</span>)}
        </div>
      </section>

      <section className="card">
        <h2>Named entities</h2>
        {r.entities?.length ? (
          <table>
            <thead><tr><th>Text</th><th>Category</th><th>Confidence</th></tr></thead>
            <tbody>
              {r.entities.map((e) => (
                <tr key={e.text + e.category}>
                  <td>{e.text}</td>
                  <td>{e.category}{e.subcategory ? ` · ${e.subcategory}` : ""}</td>
                  <td>{Math.round(e.confidence * 100)}%</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <p className="muted">None found.</p>
        )}
      </section>

      <section className="card">
        <h2>Transcript</h2>
        <p className="transcript">{r.transcript}</p>
      </section>
    </div>
  );
}

function Stat({ label, value }) {
  return (
    <div className="stat">
      <div className="stat-label">{label}</div>
      <div className="stat-value">{value}</div>
    </div>
  );
}
