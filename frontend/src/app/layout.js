import "./globals.css";
import Nav from "../components/Nav";

export const metadata = {
  title: "LabGuide AI — Virtual Laboratory Teaching Assistant",
  description: "Browse university lab equipment and experiments, learn with safety-first AI explanations, and watch approved instructional lessons in English, Urdu and Roman Urdu.",
};

export default function RootLayout({ children }) {
  return (
    <html lang="en">
      <body>
        <Nav />
        <main className="container">{children}</main>
        <footer className="footer">
          LabGuide AI · Approved lab database first · Safety first · Confirm operational details with your instructor or lab technician.
        </footer>
      </body>
    </html>
  );
}
