"use client";
import { useEffect, useState } from "react";

const VOICE_LANG = { en: "en-US", ur: "ur-PK", "roman-ur": "en-US" };

/** Browser text-to-speech (free, no provider key). Roman Urdu has no native
 * TTS voice, so it is read with an English voice - the label says so honestly. */
export default function SpeakButton({ text, language = "en", label = "🔊 Listen" }) {
  const [speaking, setSpeaking] = useState(false);
  useEffect(() => () => { try { window.speechSynthesis?.cancel(); } catch {} }, []);
  if (typeof window === "undefined" || !("speechSynthesis" in window)) return null;
  function toggle() {
    const synth = window.speechSynthesis;
    if (speaking) { synth.cancel(); setSpeaking(false); return; }
    synth.cancel();
    const u = new SpeechSynthesisUtterance(text);
    u.lang = VOICE_LANG[language] || "en-US";
    u.rate = 0.95;
    u.onend = () => setSpeaking(false);
    u.onerror = () => setSpeaking(false);
    synth.speak(u);
    setSpeaking(true);
  }
  return (
    <button type="button" className="btn secondary" onClick={toggle} aria-pressed={speaking}>
      {speaking ? "⏹ Stop" : label}
      {language === "roman-ur" && !speaking ? <small> (English voice reads Roman Urdu)</small> : null}
    </button>
  );
}
