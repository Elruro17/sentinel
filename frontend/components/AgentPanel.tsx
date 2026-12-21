"use client";
import { useState } from "react";
import type {Event} from "./SeismicMap";
export type AgentOption = {
  id: string;
  label: string;
  model: string;
  mode: string;
  enabled: boolean;
  key_configured: boolean;
};
type Report = {
  run_id: string;
  generated_at: string;
  input_digest: string;
  observation_count: number;
  triangle_count: number;
  findings: { code: string; es: string; en: string; evidence: unknown }[];
};
type Commentary = {
  model: string;
  agent: string;
  explanation: {
    summary: string;
    limitations: string[];
    next_checks: string[];
  };
};
type Turn = { role: "user" | "model"; text: string; model?: string };
export default function AgentPanel({
  english,
  days,
  minimum,
  layer,
  depthFrom,
  depthTo,
  agents,
  agentId,
  onAgentSelect,
  selectedEvent,
}: {
  english: boolean;
  days: string;
  minimum: string;
  layer: string;
  depthFrom: string;
  depthTo: string;
  agents: AgentOption[];
  agentId: string;
  onAgentSelect: (id: string) => void;
  selectedEvent: Event | null;
}) {
  const [report, setReport] = useState<Report | null>(null),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [commentary, setCommentary] = useState<Commentary | null>(null),
    [question, setQuestion] = useState(""),
    [turns, setTurns] = useState<Turn[]>([]),
    [chatBusy, setChatBusy] = useState(false);
  const t = (es: string, en: string) => (english ? en : es);
  const agent = agents.find((a) => a.id === agentId) || agents[0];
  async function run() {
    setBusy(true);
    setError("");
    setCommentary(null);
    setTurns([]);
    try {
      const r = await fetch("/api/agent/runs", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          ...(selectedEvent ? {context_event_id:selectedEvent.id,exposure_radius_km:50} : {}),
          days: Number(days),
          min_magnitude: Number(minimum),
          layer,
          min_depth: Number(depthFrom),
          max_depth: Number(depthTo),
        }),
      });
      if (!r.ok)
        throw Error(
          t(
            "No se pudo completar el análisis; revisa filtros y conexión.",
            "Analysis could not complete; check filters and connection.",
          ),
        );
      const evidence = await r.json();
      setReport(evidence);
      if (agent?.mode !== "local") {
        const ai = await fetch("/api/agent/explain", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            run_id: evidence.run_id,
            agent: agent.id,
            language: english ? "English" : "Spanish",
          }),
        });
        if (!ai.ok)
          throw Error(
            t(
              "Gemini no completó la interpretación; el informe local permanece disponible.",
              "Gemini did not complete interpretation; the local evidence report remains available.",
            ),
          );
        setCommentary(await ai.json());
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error");
    } finally {
      setBusy(false);
    }
  }
  async function chat() {
    if (!report || !question.trim()) return;
    setChatBusy(true);
    setError("");
    const text = question.trim();
    try {
      const r = await fetch("/api/agent/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          run_id: report.run_id,
          agent: agentId,
          language: english ? "English" : "Spanish",
          question: text,
          history: turns.slice(-10).map(({ role, text }) => ({ role, text })),
        }),
      });
      if (!r.ok)
        throw Error(
          t(
            "No se recibió respuesta de Gemini; revisa la configuración y conexión.",
            "No Gemini response; check configuration and connection.",
          ),
        );
      const data = await r.json();
      setTurns([
        ...turns,
        { role: "user", text },
        { role: "model", text: data.reply, model: data.model },
      ]);
      setQuestion("");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error");
    } finally {
      setChatBusy(false);
    }
  }
  return (
    <section
      className="agent-panel"
      aria-label={t("Agente Sentinel", "Sentinel agent")}
    >
      <div className="eyebrow">
        SENTINEL / {t("ANÁLISIS Y CONVERSACIÓN", "ANALYSIS AND CONVERSATION")}
      </div>
      <h3>
        {t(
          "Analizar evidencia y explicar el modelado",
          "Analyze evidence and explain modeling",
        )}
      </h3>
      <p>
        {t(
          "El motor numérico revisa cobertura, profundidades repetidas y datos faltantes. El agente seleccionado interpreta el informe si tiene una conexión habilitada. Los filtros globales del catálogo definen este análisis; las exclusiones locales del visor 3D no se incluyen.",
          "The numerical engine reviews coverage, repeated depths and missing inputs. The selected agent interprets the report when its connection is enabled. Global catalog filters define this analysis; local 3D display exclusions are not included.",
        )}
      </p>
      <div className="agent-model-choice">
        {agents.length > 1 ? (
          <label>
            {t("Agente para análisis", "Analysis agent")}{" "}
            <select
              value={agentId}
              onChange={(e) => {
                onAgentSelect(e.target.value);
                setTurns([]);
                setCommentary(null);
              }}
              disabled={busy || chatBusy}
            >
              {agents.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.label} · {a.model}
                </option>
              ))}
            </select>
          </label>
        ) : (
          <span>
            {agent?.label} ·{" "}
            {agent?.mode !== "local"
              ? agent.model
              : t(
                  "Análisis local · configura un LLM en ⚙",
                  "Local analysis · configure an LLM in ⚙",
                )}
          </span>
        )}
      </div>
      {selectedEvent && <p>{t("Incluye contexto poblacional del sismo seleccionado en un radio de 50 km; no es una estimación de daños.", "Includes selected-earthquake population context within 50 km; this is not a damage estimate.")}</p>}
      <button onClick={run} disabled={busy || chatBusy}>
        {busy
          ? t("Analizando…", "Analyzing…")
          : t(
              "Ejecutar análisis y guardar informe",
              "Run analysis and save report",
            )}
      </button>
      <p role="status">{error}</p>
      {report && (
        <div aria-live="polite">
          <p>
            {report.observation_count} {t("eventos", "events")} ·{" "}
            {report.triangle_count} {t("triángulos", "triangles")} ·{" "}
            {new Date(report.generated_at).toLocaleString(
              english ? "en-US" : "es-PA",
            )}
          </p>
          {commentary && (
            <article>
              <b>
                {commentary.model} ·{" "}
                {t(
                  "Interpretación IA sin validación predictiva",
                  "AI interpretation without forecast validation",
                )}
              </b>
              <p>{commentary.explanation.summary}</p>
              <ul>
                {commentary.explanation.limitations.map((v, i) => (
                  <li key={i}>{v}</li>
                ))}
              </ul>
              <p>{t("Comprobaciones propuestas", "Proposed checks")}</p>
              <ul>
                {commentary.explanation.next_checks.map((v, i) => (
                  <li key={i}>{v}</li>
                ))}
              </ul>
            </article>
          )}
          {report.findings.map((f, i) => (
            <article key={i}>
              <p>{english ? f.en : f.es}</p>
              <details>
                <summary>{t("Ver evidencia", "View evidence")}</summary>
                <pre
                  style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}
                >
                  {JSON.stringify(f.evidence, null, 2)}
                </pre>
              </details>
            </article>
          ))}
          <a
            href={`/api/agent/runs/${report.run_id}`}
            target="_blank"
            rel="noopener noreferrer"
          >
            {t(
              "Abrir informe reproducible (JSON)",
              "Open reproducible report (JSON)",
            )}{" "}
            ↗
          </a>
          <small style={{ display: "block", overflowWrap: "anywhere" }}>
            SHA-256 {report.input_digest}
          </small>
        </div>
      )}
      <div className="agent-chat">
        <h3>{t("Conversar con Sentinel", "Chat with Sentinel")}</h3>
        <p>
          {agent?.mode !== "local"
            ? t(
                "La pregunta y la evidencia del informe se envían al proveedor seleccionado con el modelo seleccionado. Ejecuta un análisis para establecer el contexto.",
                "The question and report evidence are sent to the selected provider using the selected model. Run an analysis to establish context.",
              )
            : t(
                "Configura y habilita la API key en Administración para conversar.",
                "Configure and enable an API key in Administration to chat.",
              )}
        </p>
        {turns.map((turn, i) => (
          <div className="chat-turn" key={i}>
            <b>{turn.role === "user" ? t("Tú", "You") : turn.model}</b>
            <p style={{ whiteSpace: "pre-wrap" }}>{turn.text}</p>
          </div>
        ))}
        <form
          onSubmit={(e) => {
            e.preventDefault();
            chat();
          }}
        >
          <label htmlFor="sentinel-question">
            {t("Pregunta sobre el análisis", "Question about the analysis")}
          </label>
          <textarea
            id="sentinel-question"
            rows={3}
            maxLength={2000}
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            disabled={agent?.mode === "local" || !report || chatBusy || busy}
          />
          <button
            disabled={
              agent?.mode === "local" ||
              !report ||
              chatBusy ||
              busy ||
              !question.trim()
            }
          >
            {chatBusy
              ? t("Consultando…", "Asking…")
              : t("Enviar pregunta", "Send question")}
          </button>
        </form>
      </div>
    </section>
  );
}
