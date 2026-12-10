"use client";

import { useEffect, useState } from "react";

const API = process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8000";

type Tab = "planner" | "explorer" | "qa" | "pedagogy";

interface Textbook {
  id: string;
  class_grade: number;
  subject: string;
  book_code: string;
  title: string;
  editions: { id: string; edition_year: string; page_count: number }[];
}

interface Chapter {
  id: string;
  code: string;
  chapter_number: number | null;
  title: string;
  is_prelims: boolean;
}

interface LessonResult {
  id: string;
  status: string;
  model_used: string;
  validation: { passed: boolean; errors: string[]; warnings: string[] };
  plan: {
    metadata: { topic: string; duration_minutes: number; pedagogy_method: string };
    learning_objectives: string[];
    prerequisites: string[];
    anticipated_misconceptions: string[];
    lesson_stages: {
      stage: string;
      duration_minutes: number;
      teacher_actions: string[];
      student_actions: string[];
    }[];
    source_references: { element_id: string; page_number: number; excerpt: string }[];
  };
}

export default function WorkspacePage() {
  const [tab, setTab] = useState<Tab>("planner");
  const [books, setBooks] = useState<Textbook[]>([]);
  const [selectedEdition, setSelectedEdition] = useState("");
  const [chapters, setChapters] = useState<Chapter[]>([]);
  const [selectedChapter, setSelectedChapter] = useState("");
  const [topic, setTopic] = useState("Large Numbers and Lakhs");
  const [duration, setDuration] = useState(50);
  const [loading, setLoading] = useState(false);
  const [lesson, setLesson] = useState<LessonResult | null>(null);

  const [searchQ, setSearchQ] = useState("lakhs thousand");
  const [searchClass, setSearchClass] = useState(5);
  const [searchSubject, setSearchSubject] = useState("Mathematics");
  const [searchHits, setSearchHits] = useState<any[]>([]);

  const [qaPages, setQaPages] = useState<any[]>([]);
  const [pedagogy, setPedagogy] = useState<any | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    fetch(`${API}/api/v1/textbooks`)
      .then((r) => r.json())
      .then((data: Textbook[]) => {
        setBooks(data);
        const math5 = data.find((b) => b.class_grade === 5 && b.book_code === "eemm1") || data[0];
        if (math5?.editions?.[0]) {
          setSelectedEdition(math5.editions[0].id);
        }
      })
      .catch(() => setError("Backend API not reachable at " + API));
  }, []);

  useEffect(() => {
    if (!selectedEdition) return;
    fetch(`${API}/api/v1/editions/${selectedEdition}/chapters`)
      .then((r) => r.json())
      .then((data: Chapter[]) => {
        setChapters(data);
        const ch1 = data.find((c) => !c.is_prelims) || data[0];
        if (ch1) setSelectedChapter(ch1.id);
      })
      .catch(() => {});
  }, [selectedEdition]);

  async function handleGenerate() {
    if (!selectedChapter) return;
    setLoading(true);
    setError(null);
    try {
      const resp = await fetch(`${API}/api/v1/lessons/generate`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          chapter_id: selectedChapter,
          topic,
          duration_minutes: duration,
          use_cache: true,
        }),
      });
      if (!resp.ok) throw new Error(await resp.text());
      setLesson(await resp.json());
    } catch (err: any) {
      setError(err?.message || "Failed to generate lesson plan");
    } finally {
      setLoading(false);
    }
  }

  async function handleSearch() {
    const params = new URLSearchParams({
      q: searchQ,
      class_grade: String(searchClass),
      subject: searchSubject,
      limit: "8",
    });
    const resp = await fetch(`${API}/api/v1/search/hybrid?${params}`);
    if (resp.ok) setSearchHits(await resp.json());
  }

  async function loadQA() {
    const resp = await fetch(`${API}/api/v1/qa/needs-review`);
    if (resp.ok) setQaPages(await resp.json());
  }

  async function loadPedagogy() {
    const resp = await fetch(`${API}/api/v1/pedagogy/active`);
    if (resp.ok) setPedagogy(await resp.json());
  }

  return (
    <div className="min-h-screen bg-slate-50">
      <header className="border-b bg-white px-6 py-4">
        <div className="mx-auto flex max-w-6xl items-center justify-between">
          <div>
            <h1 className="text-xl font-bold text-slate-900">NCERT Teacher Workspace</h1>
            <p className="text-xs text-slate-500">Knowledge Graph + Hybrid RAG + Pedagogy Engine</p>
          </div>
          <nav className="flex gap-2">
            {(["planner", "explorer", "qa", "pedagogy"] as Tab[]).map((t) => (
              <button
                key={t}
                onClick={() => {
                  setTab(t);
                  if (t === "qa") loadQA();
                  if (t === "pedagogy") loadPedagogy();
                }}
                className={`rounded-md px-3 py-1.5 text-sm font-medium capitalize ${
                  tab === t ? "bg-slate-900 text-white" : "bg-slate-100 text-slate-700 hover:bg-slate-200"
                }`}
              >
                {t === "qa" ? "QA Review" : t}
              </button>
            ))}
          </nav>
        </div>
      </header>

      <main className="mx-auto max-w-6xl p-6">
        {error && (
          <div className="mb-4 rounded-md border border-red-200 bg-red-50 px-4 py-2 text-sm text-red-700">
            {error}
          </div>
        )}

        {tab === "planner" && (
          <div className="grid gap-6 md:grid-cols-3">
            <div className="rounded-lg border bg-white p-4 shadow-sm">
              <h2 className="mb-3 font-semibold">Generate Lesson Plan</h2>
              <label className="mb-1 block text-xs font-medium text-slate-600">Textbook</label>
              <select
                className="mb-3 w-full rounded border px-2.5 py-1.5 text-sm"
                value={selectedEdition}
                onChange={(e) => setSelectedEdition(e.target.value)}
              >
                {books.map((b) =>
                  b.editions.map((ed) => (
                    <option key={ed.id} value={ed.id}>
                      Class {b.class_grade} · {b.subject} · {b.title}
                    </option>
                  ))
                )}
              </select>

              <label className="mb-1 block text-xs font-medium text-slate-600">Chapter</label>
              <select
                className="mb-3 w-full rounded border px-2.5 py-1.5 text-sm"
                value={selectedChapter}
                onChange={(e) => setSelectedChapter(e.target.value)}
              >
                {chapters.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.code} — {c.title}
                  </option>
                ))}
              </select>

              <label className="mb-1 block text-xs font-medium text-slate-600">Topic</label>
              <input
                className="mb-3 w-full rounded border px-2.5 py-1.5 text-sm"
                value={topic}
                onChange={(e) => setTopic(e.target.value)}
              />

              <label className="mb-1 block text-xs font-medium text-slate-600">Duration (min)</label>
              <input
                type="number"
                className="mb-4 w-full rounded border px-2.5 py-1.5 text-sm"
                value={duration}
                onChange={(e) => setDuration(Number(e.target.value))}
              />

              <button
                onClick={handleGenerate}
                disabled={loading}
                className="w-full rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-50"
              >
                {loading ? "Generating..." : "Generate Lesson Plan"}
              </button>
            </div>

            <div className="md:col-span-2 rounded-lg border bg-white p-6 shadow-sm">
              {!lesson ? (
                <p className="text-sm text-slate-500">Select a chapter and click Generate Lesson Plan.</p>
              ) : (
                <div className="space-y-4">
                  <div className="flex flex-wrap items-center justify-between gap-2 border-b pb-3">
                    <div>
                      <h2 className="text-lg font-bold">{lesson.plan.metadata.topic}</h2>
                      <p className="text-xs text-slate-500">
                        {lesson.plan.metadata.pedagogy_method} · {lesson.plan.metadata.duration_minutes} min · Model:{" "}
                        {lesson.model_used}
                      </p>
                    </div>
                    <div className="flex gap-2">
                      <a
                        href={`${API}/api/v1/lessons/${lesson.id}/html`}
                        target="_blank"
                        className="rounded border px-2.5 py-1 text-xs font-medium hover:bg-slate-50"
                      >
                        HTML
                      </a>
                      <a
                        href={`${API}/api/v1/lessons/${lesson.id}/pdf`}
                        className="rounded border px-2.5 py-1 text-xs font-medium hover:bg-slate-50"
                      >
                        PDF
                      </a>
                      <a
                        href={`${API}/api/v1/lessons/${lesson.id}/docx`}
                        className="rounded border px-2.5 py-1 text-xs font-medium hover:bg-slate-50"
                      >
                        DOCX
                      </a>
                    </div>
                  </div>

                  <div>
                    <h3 className="text-sm font-semibold">Learning Objectives</h3>
                    <ul className="mt-1 list-disc pl-5 text-sm text-slate-700">
                      {lesson.plan.learning_objectives.map((o, i) => (
                        <li key={i}>{o}</li>
                      ))}
                    </ul>
                  </div>

                  <div>
                    <h3 className="text-sm font-semibold">Lesson Sequence</h3>
                    <div className="mt-2 space-y-2">
                      {lesson.plan.lesson_stages.map((st, i) => (
                        <div key={i} className="rounded border bg-slate-50 p-3">
                          <div className="font-medium text-sm">
                            {st.stage} ({st.duration_minutes} min)
                          </div>
                          <p className="mt-1 text-xs text-slate-600">
                            <strong>Teacher:</strong> {st.teacher_actions.join(" ")}
                          </p>
                          <p className="mt-1 text-xs text-slate-600">
                            <strong>Students:</strong> {st.student_actions.join(" ")}
                          </p>
                        </div>
                      ))}
                    </div>
                  </div>
                </div>
              )}
            </div>
          </div>
        )}

        {tab === "explorer" && (
          <div className="rounded-lg border bg-white p-6 shadow-sm">
            <h2 className="mb-3 font-semibold">Hybrid RAG Textbook Search</h2>
            <div className="mb-4 flex flex-wrap gap-2">
              <input
                className="flex-1 rounded border px-3 py-1.5 text-sm"
                value={searchQ}
                onChange={(e) => setSearchQ(e.target.value)}
                placeholder="Search concepts, examples, formulas..."
              />
              <input
                type="number"
                className="w-24 rounded border px-3 py-1.5 text-sm"
                value={searchClass}
                onChange={(e) => setSearchClass(Number(e.target.value))}
              />
              <input
                className="w-40 rounded border px-3 py-1.5 text-sm"
                value={searchSubject}
                onChange={(e) => setSearchSubject(e.target.value)}
              />
              <button
                onClick={handleSearch}
                className="rounded bg-slate-900 px-4 py-1.5 text-sm font-medium text-white"
              >
                Search
              </button>
            </div>
            <div className="space-y-2">
              {searchHits.map((h, i) => (
                <div key={i} className="rounded border p-3 text-sm">
                  <div className="text-xs font-medium text-slate-500">
                    {h.chapter_code} · Page {h.page_number} · {h.element_type} · RRF {Number(h.rrf_score).toFixed(4)}
                  </div>
                  <p className="mt-1 text-slate-800">{h.content_text}</p>
                </div>
              ))}
            </div>
          </div>
        )}

        {tab === "qa" && (
          <div className="rounded-lg border bg-white p-6 shadow-sm">
            <h2 className="mb-3 font-semibold">Pages Flagged for QA Review ({qaPages.length})</h2>
            <div className="space-y-2">
              {qaPages.map((p) => (
                <div key={p.page_id} className="flex items-center justify-between rounded border p-3 text-sm">
                  <div>
                    <span className="font-medium">{p.chapter_code}</span> · Page {p.page_number} ({p.extraction_path})
                  </div>
                  <span className="rounded bg-amber-100 px-2 py-0.5 text-xs text-amber-800">
                    QA Score: {p.qa_score}
                  </span>
                </div>
              ))}
            </div>
          </div>
        )}

        {tab === "pedagogy" && (
          <div className="rounded-lg border bg-white p-6 shadow-sm">
            <h2 className="mb-3 font-semibold">Active Pedagogy Profile</h2>
            {pedagogy ? (
              <pre className="overflow-auto rounded bg-slate-900 p-4 text-xs text-slate-100">
                {JSON.stringify(pedagogy, null, 2)}
              </pre>
            ) : (
              <p className="text-sm text-slate-500">Loading pedagogy profile...</p>
            )}
          </div>
        )}
      </main>
    </div>
  );
}
