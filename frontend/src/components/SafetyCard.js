export default function SafetyCard({ safety, equipmentCode }) {
  if (!safety) return null;
  const level = safety.safety_level || "low";
  return (
    <section className={`safety ${level === "high" ? "high" : ""}`} aria-label="Safety information">
      <h3>🛡 Safety First {equipmentCode ? <span className="sourcechip">{equipmentCode}</span> : null}{" "}
        <span className={`chip ${level}`}>{level} risk</span></h3>
      {safety.warning && <p className="warn">⚠ {safety.warning}</p>}
      <div><strong>Required PPE:</strong>{" "}
        {safety.ppe && safety.ppe.length ? safety.ppe.join(", ") : <em>Not recorded in the approved database yet — ask your instructor/lab technician.</em>}
      </div>
      {safety.hazards && <p><strong>Hazards:</strong> {safety.hazards}</p>}
      {safety.emergency_notes && <p><strong>Emergency:</strong> {safety.emergency_notes}</p>}
      {(safety.disclosures || []).map((d, i) => <div className="disclose" key={i}>ℹ {d}</div>)}
      <p className="muted">If anything looks unsafe, stop and notify lab staff immediately.</p>
    </section>
  );
}
