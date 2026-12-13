import React, { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { X, Send, Trash2, LifeBuoy, Bot } from "lucide-react";
import { toast } from "sonner";
import api, { apiError } from "../lib/apiClient";
import { useI18n } from "../i18n";

const newSession = () => Array.from(
  crypto.getRandomValues(new Uint8Array(16)),
  (byte) => byte.toString(16).padStart(2, "0"),
).join("");

function MascotBird({ fluttering, className, testid }) {
  if (fluttering) {
    return <video src="https://cdn.jsdelivr.net/gh/mendystern209-wq/documentation@ec7800967f9ffd069e02b431351ec57e5a2b0249/siblingo-transfer/mascot-flutter.mp4" autoPlay loop muted playsInline aria-hidden="true" className={`rounded-full object-cover ${className}`} data-testid={testid} />;
  }
  return <img src="/mascot-bird.png" alt="" className={`rounded-full object-contain ${className}`} data-testid={testid} />;
}
const AUD = { shopping: "Shopping", contributing: "Contributing", stores: "Stores & brands" };

function Escalate({ onDone, sessionId, hasConversation }) {
  const { t } = useI18n();
  const [f, setF] = useState({ name: "", email: "", message: "" });
  const [includeTranscript, setIncludeTranscript] = useState(false);
  const [busy, setBusy] = useState(false);
  const send = async (e) => {
    e.preventDefault(); setBusy(true);
    try {
      const { data } = await api.post("/help/escalate", {
        session_id: sessionId, ...f, include_transcript: hasConversation && includeTranscript,
      });
      toast.success("Received by the Siblingo team");
      onDone(data.note, data.id);
    }
    catch (err) { toast.error(apiError(err.response?.data?.detail) || "Could not send"); } finally { setBusy(false); }
  };
  return (
    <form onSubmit={send} className="space-y-2 p-3 border-t border-line bg-cream/40" data-testid="help-escalate-form">
      <p className="text-xs font-bold text-ink">{t("Talk to a person")}</p>
      <p className="text-xs text-ink-soft">Describe the issue without passwords, payment details, or your children’s personal information.</p>
      <input required aria-label="Your name" placeholder="Your name" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} className="h-10 w-full rounded-xl border border-line bg-white px-3 text-sm" data-testid="help-escalate-name" />
      <input required type="email" aria-label="Your email" placeholder="Your email" value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} className="h-10 w-full rounded-xl border border-line bg-white px-3 text-sm" data-testid="help-escalate-email" />
      <textarea required aria-label="Your message" placeholder="What do you need help with?" value={f.message} onChange={(e) => setF({ ...f, message: e.target.value })} rows={3} className="w-full rounded-xl border border-line bg-white px-3 py-2 text-sm" data-testid="help-escalate-message" />
      {hasConversation && (
        <label className="flex min-h-11 items-center gap-2 text-sm text-ink">
          <input type="checkbox" checked={includeTranscript} onChange={(e) => setIncludeTranscript(e.target.checked)} />
          Include recent chat messages
        </label>
      )}
      <button disabled={busy} className="h-10 px-4 rounded-full bg-ink text-white text-xs font-bold disabled:opacity-50" data-testid="help-escalate-send">{t("Send to the team")}</button>
    </form>
  );
}

export function HelpChat() {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  const [cfg, setCfg] = useState(null);
  const [aud, setAud] = useState("shopping");
  const [msgs, setMsgs] = useState([]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [clearing, setClearing] = useState(false);
  const [esc, setEsc] = useState(false);
  const [sessionId, setSessionId] = useState(newSession);
  const [flutter, setFlutter] = useState(false);
  const flutterTimer = useRef(null);
  const pulse = (ms) => {
    setFlutter(true);
    clearTimeout(flutterTimer.current);
    flutterTimer.current = setTimeout(() => setFlutter(false), ms);
  };
  const listRef = useRef(null);
  const panelRef = useRef(null);
  const btnRef = useRef(null);
  useEffect(() => {
    api.get("/help/config").then(({ data }) => {
      setCfg(data);
      setAud(Object.keys(data.suggested)[0]);
    }).catch(() => setCfg({ suggested: {}, notice: "Help is unavailable right now. You can still use the Contact page." }));
  }, []);
  useEffect(() => { if (open) panelRef.current?.focus(); }, [open]);
  useEffect(() => { if (open) pulse(4000); }, [open]);
  useEffect(() => {
    const last = msgs[msgs.length - 1];
    if (open && !busy && last && last.who === "help") pulse(4500);
  }, [msgs, busy, open]);
  const fluttering = flutter || busy;
  useEffect(() => { if (open) listRef.current?.scrollTo({ top: listRef.current.scrollHeight }); }, [msgs, open]);
  const close = () => {
    setOpen(false);
    btnRef.current?.focus();
  };
  const ask = async (q) => {
    const m = (q || text).trim(); if (!m || busy || clearing) return;
    setText(""); setBusy(true); setMsgs((x) => [...x, { who: "you", text: m }]);
    try { const { data } = await api.post("/help/chat", { session_id: sessionId, message: m }); setMsgs((x) => [...x, { who: "help", ...data }]); }
    catch (err) {
      setText((current) => current || m);
      setMsgs((x) => [...x, { who: "help", answer: err.response?.data?.detail ? apiError(err.response.data.detail) : "Help is unavailable right now. Try again or use the Contact page.", mode: "error", links: [{ path: "/contact", label: "Contact" }] }]);
    }
    finally { setBusy(false); }
  };
  const clear = async () => {
    setClearing(true);
    try {
      await api.delete(`/help/session/${sessionId}`);
      setSessionId(newSession());
      setMsgs([]);
      setText("");
      setEsc(false);
      toast.success("Conversation cleared");
    } catch {
      toast.error("Could not clear the conversation. Please try again.");
    } finally {
      setClearing(false);
    }
  };
  return (
    <>
      <button ref={btnRef} onClick={() => open ? close() : setOpen(true)} aria-expanded={open} aria-controls={open ? "siblingo-help-panel" : undefined} data-testid="help-chat-toggle"
        className="group fixed bottom-3 right-3 z-40 h-12 pl-1.5 pr-3 rounded-full bg-brand text-white font-bold text-xs shadow-lg inline-flex items-center gap-2 hover:bg-ink transition-colors sm:bottom-4 sm:right-4 sm:h-13 sm:pr-4 sm:text-sm">
        {open ? <X size={18} /> : <img src="/mascot-bird.png" alt="" className="h-10 w-10 rounded-full bg-white/90 object-contain p-0.5" data-testid="help-bird-icon" />}<span>{open ? t("Close help") : (cfg?.launcher || t("Can I help?"))}</span>{cfg?.ai_generation && <span className="text-[10px] font-black uppercase rounded-full bg-white/15 px-1.5 py-0.5" data-testid="help-launcher-ai">AI</span>}
      </button>
      {open && (
        <section ref={panelRef} tabIndex={-1} id="siblingo-help-panel" role="dialog" aria-modal="false" aria-label={`Siblingo Help, ${cfg?.badge || "approved help answers"}`} data-testid="help-chat-panel"
          onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); close(); } }}
          className="ph-no-capture fixed z-40 inset-x-2 bottom-20 sm:inset-x-auto sm:right-4 sm:w-[380px] max-h-[calc(100dvh-6rem)] sm:max-h-[75dvh] flex flex-col rounded-3xl border border-line bg-white shadow-2xl overflow-auto">
          <header className="px-4 pt-3 pb-2 border-b border-line">
            <p className="font-heading font-extrabold text-base text-ink inline-flex items-center gap-2"><MascotBird fluttering={fluttering} className="h-8 w-8 bg-blush p-0.5" testid="help-header-bird" /> {cfg?.label || "Siblingo Help"} <span className="text-[10px] font-black uppercase rounded-full bg-blush text-brand px-2 py-0.5" data-testid="help-mode-label">{cfg?.badge || "Approved help answers"}</span></p>
            <p className="text-[11px] text-ink-muted mt-1" data-testid="help-notice">{cfg?.notice || "Loading…"}</p>
          </header>
          <div ref={listRef} className="flex-1 overflow-y-auto px-4 py-3 space-y-3 min-h-24 break-words" aria-live="polite" data-testid="help-messages">
            {msgs.length === 0 && cfg && (
              <div data-testid="help-suggestions">
                <div className="flex gap-1 mb-2" role="tablist" aria-label="Topics">{Object.keys(cfg.suggested).map((a) => <button key={a} role="tab" aria-selected={aud === a} onClick={() => setAud(a)} data-testid={`help-aud-${a}`} className={`h-8 px-3 rounded-full text-xs font-bold border ${aud === a ? "bg-brand text-white border-brand" : "bg-white text-ink-soft border-line"}`}>{AUD[a]}</button>)}</div>
                <ul className="space-y-1.5">{(cfg.suggested[aud] || []).map((q) => <li key={q}><button onClick={() => ask(q)} data-testid="help-suggested-q" className="w-full text-left text-sm rounded-2xl border border-line px-3 py-2 hover:bg-blush/40 transition-colors">{q}</button></li>)}</ul>
              </div>
            )}
            {msgs.map((m, i) => m.who === "you" ? <p key={i} className="ml-8 rounded-2xl bg-ink text-white text-sm px-3 py-2" data-testid="help-msg-you">{m.text}</p> : (
              <div key={i} className="mr-6 rounded-2xl bg-cream/70 border border-line px-3 py-2 text-sm text-ink" data-testid="help-msg-help">
                <p className="whitespace-pre-wrap">{m.answer}</p>
                {m.note && <p className="text-[11px] text-ink-muted mt-1" data-testid="help-msg-note">{m.note}</p>}
                {m.links?.length > 0 && <p className="mt-2 flex flex-wrap gap-1.5">{m.links.map((l, index) => <Link key={`${l.path}-${index}`} to={l.path} onClick={close} className="text-xs font-bold text-brand underline" data-testid="help-link">{l.label}</Link>)}</p>}
                {m.source && <p className="text-[10px] text-ink-muted mt-1">{m.source}</p>}
              </div>
            ))}
            {busy && <div className="flex items-center gap-2 text-xs text-ink-muted" data-testid="help-thinking"><MascotBird fluttering className="h-7 w-7" testid="help-thinking-bird" /><span>Working on it for you…</span></div>}
          </div>
          {esc && <Escalate sessionId={sessionId} hasConversation={msgs.some((m) => m.who === "you")} onDone={(note, id) => {
            setEsc(false);
            setMsgs((x) => [...x, { who: "help", answer: id ? `${note}\nRequest reference ${id}` : note, mode: "escalated" }]);
          }} />}
          <form onSubmit={(e) => { e.preventDefault(); ask(); }} className="border-t border-line p-2 flex shrink-0 items-center gap-2">
            <input value={text} onChange={(e) => setText(e.target.value)} maxLength={600} aria-label="Ask Siblingo Help" placeholder="Ask about outfits, size charts, or stores" className="h-11 min-w-0 flex-1 rounded-full border border-line bg-white px-4 text-base sm:text-sm" data-testid="help-input" />
            <button type="submit" disabled={busy || clearing || !text.trim()} aria-label="Send" className="h-11 w-11 shrink-0 rounded-full bg-brand text-white inline-flex items-center justify-center disabled:opacity-40" data-testid="help-send"><Send size={16} /></button>
          </form>
          <div className="px-3 pb-2 flex items-center justify-between text-[11px]">
            <button onClick={() => setEsc((v) => !v)} disabled={clearing} aria-expanded={esc} className="inline-flex min-h-11 items-center gap-1 font-bold text-ink-soft hover:text-brand" data-testid="help-escalate-toggle"><LifeBuoy size={12} /> {t("Talk to a person")}</button>
            <button onClick={clear} disabled={busy || clearing || esc} className="inline-flex min-h-11 items-center gap-1 font-bold text-ink-soft hover:text-brand disabled:opacity-50" data-testid="help-clear"><Trash2 size={12} /> Clear conversation</button>
          </div>
        </section>
      )}
    </>
  );
}
