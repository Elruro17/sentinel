"use client";
import { useEffect, useState } from "react";
type Config = {
  provider?: string;
  model: string;
  enabled: boolean;
  key_configured: boolean;
  connection_verified_at?: string | null;
};
function Slot({
  slot,
  english,
  token,
  onChange,
}: {
  slot: "primary" | "advanced";
  english: boolean;
  token: string;
  onChange: () => void;
}) {
  const t = (es: string, en: string) => (english ? en : es);
  const [key, setKey] = useState(""),
    [model, setModel] = useState(slot === "primary" ? "gemini-3.8-flash" : ""),
    [provider, setProvider] = useState("anthropic"),
    [enabled, setEnabled] = useState(false),
    [config, setConfig] = useState<Config | null>(null),
    [models, setModels] = useState<{ id: string; name: string }[]>([]),
    [busy, setBusy] = useState(false),
    [message, setMessage] = useState(""),
    [failed, setFailed] = useState(false),
    [loadingConfig, setLoadingConfig] = useState(true);
  const path = slot === "primary" ? "/api/admin/agent/gemini/primary" : "/api/admin/agent/llm";
  useEffect(() => {
    let active = true;
    setLoadingConfig(true);
    fetch(token ? path : "/api/agent/provider", {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
      cache: "no-store",
    })
      .then((r) => {
        if (!r.ok) throw Error();
        return r.json();
      })
      .then((data) => {
        const c = token ? data : data.agents.find((a: {id:string}) => a.id === slot);
        if (active && c) {
          setConfig(c);
          setProvider(c.provider || "anthropic");
          setModel(c.model);
          setEnabled(c.enabled);
        }
      })
      .catch(() => {
        if (active) {
          setFailed(true);
          setMessage(
            t("No se pudo cargar configuración", "Configuration unavailable"),
          );
        }
      }).finally(() => { if (active) setLoadingConfig(false); });
    return () => {
      active = false;
      setKey("");
    };
  }, [token, slot]);
  async function act(action: "save" | "test" | "models") {
    setBusy(true);
    setFailed(false);
    setMessage(action === "save" ? t("Guardando configuración…", "Saving configuration…") : action === "test" ? t("Comprobando conexión…", "Checking connection…") : t("Cargando modelos…", "Loading models…"));
    try {
      const r = await fetch(
        `${path}${action === "test" ? "/test" : action === "models" ? "/models" : ""}`,
        {
          method:
            action === "save" ? "PUT" : action === "test" || (action === "models" && slot === "advanced" && !!key) ? "POST" : "GET",
          headers: {
            "Content-Type": "application/json",
            Authorization: `Bearer ${token}`,
          },
          ...(action === "models" && slot === "advanced" && key ? {body: JSON.stringify({provider,api_key:key})} : action === "save"
            ? {
                body: JSON.stringify({
                  model,
                  enabled,
                  ...(slot === "advanced" ? { provider } : {}),
                  ...(key ? { api_key: key } : {}),
                }),
              }
            : {}),
        },
      );
      const data = await r.json();
      if (!r.ok)
        throw Error(
          r.status === 401 ? t("Sesión Admin vencida. Inicia sesión de nuevo; la clave guardada se conserva.", "Admin session expired. Sign in again; the stored key is preserved.") : typeof data.detail === "string"
            ? data.detail
            : Array.isArray(data.detail) ? data.detail.map((item: {loc?:string[];msg?:string}) => `${item.loc?.slice(1).join(".") || "Campo"}: ${item.msg || "Inválido"}`).join(" · ") : t("Configuración inválida", "Invalid configuration"),
        );
      if (action === "models") setModels(data.models);
      if (action === "save") {
        setConfig(data);
        setKey("");
      }
      if (action === "test") {
        const verified = await fetch(path, {headers: {Authorization: `Bearer ${token}`}, cache: "no-store"});
        if (!verified.ok) throw Error(t("Prueba completada, pero no se pudo actualizar su estado", "Test completed, but its status could not be refreshed"));
        setConfig(await verified.json());
      }
      setMessage(
        action === "test"
          ? t("Conexión verificada", "Connection verified")
          : action === "models"
            ? t("Modelos disponibles cargados", "Available models loaded")
            : !data.key_configured ? t("Configuración guardada · falta introducir una API key.", "Configuration saved · enter an API key.") : t(data.enabled ? "Clave guardada · agente habilitado. Puedes probar la conexión." : "Clave guardada · agente deshabilitado. Actívalo y guarda para usarlo.", data.enabled ? "Key saved · agent enabled. You can test the connection." : "Key saved · agent disabled. Enable and save to use it."),
      );
      onChange();
    } catch (e) {
      setFailed(true);
      setMessage(e instanceof Error ? e.message : "Error");
    } finally {
      setBusy(false);
    }
  }
  return (
    <fieldset className="gemini-settings" disabled={!token || busy}>
      <legend>
        {slot === "primary"
          ? t("Agente principal · Gemini Flash", "Primary agent · Gemini Flash")
          : t(
              "Segundo agente · otro LLM (opcional)",
              "Second agent · independent LLM (optional)",
            )}
      </legend>
      <div className={`provider-state ${config?.key_configured ? "configured" : ""}`} role="status" aria-live="polite">
        <strong>{loadingConfig ? t("Consultando configuración…", "Loading configuration…") : config?.key_configured ? t("✓ API key guardada", "✓ API key saved") : config ? t("API key sin configurar", "API key not configured") : t("Inicia sesión para consultar este agente", "Sign in to inspect this agent")}</strong>
        {config?.key_configured && <>
          <span>{t("Modelo guardado: ", "Saved model: ")}{config.model}</span>
          <span>{config.enabled ? t("✓ Agente habilitado para análisis, conversación y modelado", "✓ Agent enabled for analysis, chat and modeling") : t("Agente deshabilitado · activa la casilla y guarda", "Agent disabled · enable the checkbox and save")}</span>
        </>}
        {!loadingConfig && <span className={`connection-state ${config?.connection_verified_at ? "verified" : "unverified"}`}>
          {config?.connection_verified_at ? t("✓ Conexión comprobada: ", "✓ Connection verified: ") + new Date(config.connection_verified_at).toLocaleString(english ? "en-US" : "es-PA") : t("● Conexión sin comprobar", "● Connection not verified")}
        </span>}
        {!!token && !loadingConfig && (key || (config && (model !== config.model || enabled !== config.enabled || (slot === "advanced" && provider !== config.provider)))) && <span>{t("Cambios pendientes de guardar", "Unsaved changes")}</span>}
      </div>
      {!!message && <p className={`provider-feedback ${failed ? "error" : "success"}`} role={failed ? "alert" : "status"} aria-live="polite">{message}</p>}
      {slot === "advanced" && <label>{t("Proveedor del segundo LLM", "Second LLM provider")}<select value={provider} onChange={e => {setProvider(e.target.value);setKey("");setModel("");setEnabled(false);setConfig(null);setModels([]);setMessage("");setFailed(false);}}><option value="anthropic">Anthropic · Claude</option><option value="openrouter">OpenRouter · modelos de otros proveedores</option></select></label>}
      <label>
        {slot === "primary" ? t("API key de Gemini", "Gemini API key") : t("API key del segundo proveedor", "Second provider API key")}
        <input
          type="password"
          autoComplete="off"
          value={key}
          onChange={(e) => setKey(e.target.value)}
          placeholder={
            config?.key_configured
              ? t(
                  "Clave guardada · escribe solo para reemplazar",
                  "Key stored · enter only to replace",
                )
              : t("Introduce tu API key", "Enter your API key")
          }
        />
      </label>
      <label>
        {t("Modelo", "Model")}
        <input
          list={`gemini-models-${slot}`}
          value={model}
          onChange={(e) => setModel(e.target.value)}
          required
          pattern={slot === "primary" ? "gemini-[a-z0-9.-]+" : undefined}
        />
        <datalist id={`gemini-models-${slot}`}>
          {models.map((m) => (
            <option key={m.id} value={m.id}>
              {m.name}
            </option>
          ))}
        </datalist>
      </label>
      <label className="inline-check">
        <input
          type="checkbox"
          checked={enabled}
          onChange={(e) => setEnabled(e.target.checked)}
        />
        {t(
          "Habilitar para análisis y conversación",
          "Enable for analysis and conversation",
        )}
      </label>
      <div>
        <button onClick={() => act("save")}>{busy ? t("Procesando…", "Processing…") : t("Guardar", "Save")}</button>{" "}
        <button
          onClick={() => act("test")}
          disabled={!config?.key_configured || busy}
        >
          {t("Probar conexión guardada", "Test saved connection")}
        </button>{" "}
        <button
          onClick={() => act("models")}
          disabled={(!config?.key_configured && !key) || busy}
        >
          {t("Cargar modelos disponibles", "Load available models")}
        </button>
      </div>
      {!!message && <p className={`provider-feedback ${failed ? "error" : "success"}`} aria-live="polite">{message}</p>}
    </fieldset>
  );
}
export default function GeminiSettings(props: {
  english: boolean;
  token: string;
  onChange: () => void;
}) {
  return (
    <div>
      <h3>{props.english ? "LLM agents / Sentinel" : "Agentes LLM / Sentinel"}</h3>
      <p>
        {props.english
          ? "Admin access required to store keys and choose models. Each enabled agent uses its configured model for analysis and chat. Keys are encrypted on the backend and never returned to the browser. Requests go to the selected provider when users invoke AI. The second agent supports Anthropic or OpenRouter, independently of Gemini."
          : "Inicia sesión como Admin para guardar claves y elegir modelos. Cada agente habilitado usa su modelo para análisis y conversación. Las claves se cifran en el backend y no se devuelven al navegador. Las consultas se envían al proveedor elegido. El segundo agente permite Anthropic o OpenRouter, independiente de Gemini."}
      </p>
      <Slot {...props} slot="primary" />
      <Slot {...props} slot="advanced" />
    </div>
  );
}
