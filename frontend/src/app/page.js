import Link from "next/link";

export default function Home() {
  return (
    <>
      <section className="hero">
        <h1>Your laboratory, explained safely.</h1>
        <p>LabGuide AI helps university students understand equipment, working principles, approved
          procedures and lab safety — with explanations grounded in your lab&apos;s approved records,
          in English, Urdu and Roman Urdu.</p>
        <div className="row">
          <Link className="btn" href="/register">Get started free</Link>
          <Link className="btn secondary" href="/login">Log in</Link>
          <Link className="btn secondary" href="/assistant">Ask the assistant</Link>
        </div>
      </section>
      <div className="grid">
        {[
          ["🛡 Safety first, always", "PPE, hazards and supervision rules appear before any operating detail — taken from the approved record, never invented."],
          ["📚 Approved knowledge base", "Equipment and experiments curated by your technicians and instructors, version-controlled. Missing data is disclosed, not guessed."],
          ["🎬 Video Library that reuses", "An existing approved lesson is always served before anything new is generated — saving cost and keeping content consistent."],
          ["🌐 Your language", "Chat and learn in English, Urdu script, or Roman Urdu."],
        ].map(([t, d]) => (
          <div className="card" key={t}><h3>{t}</h3><p>{d}</p></div>
        ))}
      </div>
      <section>
        <h2 className="sec">Demo accounts (pilot seed)</h2>
        <p className="muted">Password for all demo accounts: <code>student1234</code></p>
        <table><tbody>
          <tr><td>Student</td><td>student@labguide.local</td></tr>
          <tr><td>Instructor</td><td>instructor@labguide.local</td></tr>
          <tr><td>Lab technician</td><td>tech@labguide.local</td></tr>
          <tr><td>Admin</td><td>admin@labguide.local</td></tr>
        </tbody></table>
      </section>
    </>
  );
}
