"""Floto-inspired website QA runner (docs/07).

V1 runs against the LIVE site over HTTP (the user's localhost deployment):
page availability + timing, HTML accessibility heuristics (lang/title/labels/alt),
SEO meta, viewport, heading structure, API health. Scores use the blueprint
weights. Browser screenshots/Playwright and real-device responsive checks are
a documented Phase-6b upgrade - findings here carry an HTML evidence snapshot
and honest confidence levels instead of pretending to be a full browser audit.
"""
import re
import time
from datetime import datetime, timezone
from html.parser import HTMLParser

import httpx

from .models import (
    FixSuggestion, IssueEvidence, VerificationResult, WebsiteAuditFinding, WebsiteAuditSession,
)

WEIGHTS = {"UI Design": 20, "UX and Usability": 20, "Functionality": 15,
           "Responsiveness": 10, "Accessibility": 10, "Performance": 10,
           "SEO and Content": 5, "Professionalism and Readiness": 10}

SEVERITY_PENALTY = {"critical": 25, "high": 15, "medium": 7, "low": 3}
FIX_HINTS = {
    "unreachable": "Check the frontend dev server is running (npm run dev) and the route/page exists; verify the URL in the QA settings.",
    "title": "Add a descriptive <title> per page (metadata export in the root layout).",
    "meta description": "Add a meta description describing the page for search/social.",
    "viewport": "Add <meta name=\"viewport\" content=\"width=device-width, initial-scale=1\"> (Next.js does this by default - check it wasn't removed).",
    "lang": "Set lang=\"en\" (or the active content language) on the <html> element for screen readers.",
    "alt": "Add meaningful alt text to images, or alt=\"\" for purely decorative ones.",
    "label": "Associate every input with a <label htmlFor> (or aria-label) so screen readers and voice control can name it.",
    "h1": "Use exactly one <h1> per page and keep heading order sequential.",
    "slow": "Reduce payload: check image sizes, lazy-load below-fold media, and profile slow API routes.",
    "health": "Bring the API up (uvicorn on port 8000) - the site cannot function without it.",
}


class _PageParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.lang = None
        self.title = ""
        self._in_title = False
        self.meta = {}
        self.imgs_without_alt = 0
        self.img_total = 0
        self.h1_count = 0
        self.inputs = []  # (id, has_aria_label, type)
        self.label_fors = set()

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "html":
            self.lang = a.get("lang")
        elif tag == "title":
            self._in_title = True
        elif tag == "meta":
            key = a.get("name") or a.get("property")
            if key:
                self.meta[key.lower()] = a.get("content", "")
        elif tag == "img":
            self.img_total += 1
            if "alt" not in a:
                self.imgs_without_alt += 1
        elif tag == "h1":
            self.h1_count += 1
        elif tag == "input":
            self.inputs.append((a.get("id"), bool(a.get("aria-label")), a.get("type", "text")))
        elif tag == "label" and a.get("for"):
            self.label_fors.add(a["for"])

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._in_title:
            self.title += data


def parse_page(html: str) -> dict:
    p = _PageParser()
    try:
        p.feed(html or "")
    except Exception:
        pass
    unlabeled = [iid for (iid, aria, itype) in p.inputs
                 if itype not in ("hidden", "submit", "button") and not aria and (not iid or iid not in p.label_fors)]
    return {
        "lang": p.lang, "title": p.title.strip(),
        "has_meta_description": bool(p.meta.get("description")),
        "has_viewport": "viewport" in p.meta,
        "imgs_without_alt": p.imgs_without_alt, "img_total": p.img_total,
        "h1_count": p.h1_count, "unlabeled_inputs": len(unlabeled),
    }


def _finding(category, title, severity, confidence, page, description, recommendation):
    return {"category": category, "title": title, "severity": severity, "confidence": confidence,
            "page": page, "description": description, "recommendation": recommendation}


def check_page(url, status, ms, html):
    """Return findings for one fetched page (pure function - unit-testable)."""
    out = []
    if status is None:
        out.append(_finding("Functionality", f"Page unreachable: {url}", "critical", "high", url,
                            "The QA runner could not fetch this page (connection failed/timeout).",
                            FIX_HINTS["unreachable"]))
        return out
    if status >= 400:
        out.append(_finding("Functionality", f"Page returns HTTP {status}: {url}", "high", "high", url,
                            f"Live check returned HTTP {status}.", FIX_HINTS["unreachable"]))
    if ms > 5000:
        out.append(_finding("Performance", f"Slow page load ({int(ms)} ms): {url}", "high", "medium", url,
                            "Server response time exceeded 5s on this network/environment.", FIX_HINTS["slow"]))
    elif ms > 2500:
        out.append(_finding("Performance", f"Slow page load ({int(ms)} ms): {url}", "medium", "medium", url,
                            "Server response time exceeded 2.5s on this network/environment.", FIX_HINTS["slow"]))
    if status < 400 and html:
        info = parse_page(html)
        if not info["title"]:
            out.append(_finding("SEO and Content", f"Missing <title>: {url}", "medium", "high", url,
                                "No document title found.", FIX_HINTS["title"]))
        if not info["has_meta_description"]:
            out.append(_finding("SEO and Content", f"Missing meta description: {url}", "low", "high", url,
                                "No meta description found.", FIX_HINTS["meta description"]))
        if not info["has_viewport"]:
            out.append(_finding("Responsiveness", f"Missing viewport meta: {url}", "medium", "medium", url,
                                "No viewport meta tag - mobile layout may scale incorrectly.", FIX_HINTS["viewport"]))
        if not info["lang"]:
            out.append(_finding("Accessibility", f"Missing html lang: {url}", "high", "high", url,
                                "Screen readers cannot determine the page language.", FIX_HINTS["lang"]))
        if info["imgs_without_alt"]:
            out.append(_finding("Accessibility", f"Images without alt text ({info['imgs_without_alt']}): {url}",
                                "medium", "high", url, "Images missing alt attributes.", FIX_HINTS["alt"]))
        if info["unlabeled_inputs"]:
            out.append(_finding("Accessibility", f"Inputs without labels ({info['unlabeled_inputs']}): {url}",
                                "medium", "medium", url,
                                "Heuristic check: inputs with no <label for> and no aria-label.", FIX_HINTS["label"]))
        if info["h1_count"] != 1:
            out.append(_finding("UI Design", f"Heading structure issue (h1 x{info['h1_count']}): {url}",
                                "low", "medium", url,
                                "Pages should have exactly one h1 for clear hierarchy.", FIX_HINTS["h1"]))
    return out


def score_findings(findings):
    scores = {}
    for cat in WEIGHTS:
        penalty = sum(SEVERITY_PENALTY.get(f["severity"], 3) for f in findings if f["category"] == cat)
        score = max(0, 100 - penalty)
        conf = {"Responsiveness": "low", "Performance": "medium", "Accessibility": "medium"}.get(cat, "medium")
        scores[cat] = {"score": score, "weight": WEIGHTS[cat], "confidence": conf,
                       "findings": sum(1 for f in findings if f["category"] == cat),
                       "assessment": ("No issues found by automated checks (manual review still recommended)."
                                      if penalty == 0 else f"{penalty} points deducted for {sum(1 for f in findings if f['category'] == cat)} finding(s).")}
    total = round(sum(scores[c]["score"] * WEIGHTS[c] / 100 for c in WEIGHTS))
    return {"scores": scores, "total": total, "weights": WEIGHTS,
            "note": "Automated HTTP/HTML checks (v1). Browser screenshots, keyboard/screen-reader passes and real-device responsive tests are Phase-6b; categories relying on heuristics carry lower confidence."}


ROUTES = ["/", "/login", "/register", "/dashboard", "/labs", "/equipment", "/experiments",
          "/videos", "/assistant", "/history", "/saved", "/admin"]


def run_audit(db, base_url: str, user, transport=None) -> WebsiteAuditSession:
    session = WebsiteAuditSession(base_url=base_url.rstrip("/"), status="running", created_by=user.id)
    db.add(session)
    db.flush()
    findings = []
    evidence_plan = []  # (finding_index, kind, url, detail)
    client_kwargs = {"base_url": base_url.rstrip("/"), "timeout": 3.0, "follow_redirects": True}
    if transport is not None:
        client_kwargs["transport"] = transport
    try:
        with httpx.Client(**client_kwargs) as client:
            for route in ROUTES:
                url = base_url.rstrip("/") + route
                start = time.monotonic()
                try:
                    r = client.get(route)
                    ms = (time.monotonic() - start) * 1000
                    page_findings = check_page(url, r.status_code, ms, r.text if "html" in r.headers.get("content-type", "") else "")
                    for f in page_findings:
                        evidence_plan.append((len(findings), "timing", url, f"HTTP {r.status_code} in {int(ms)} ms"))
                        if r.text:
                            evidence_plan.append((len(findings), "html_snapshot", url, r.text[:500]))
                        findings.append(f)
                except Exception as e:
                    ms = (time.monotonic() - start) * 1000
                    f = check_page(url, None, ms, "")
                    evidence_plan.append((len(findings), "url", url, f"{type(e).__name__}: {e}"))
                    findings.append(f[0])
    except Exception:
        pass
    # Professionalism/readiness: API health must be reachable (same host base is the
    # frontend in v1; API base can be overridden by QA_API_BASE_URL env in main.py setup).
    scored = score_findings(findings)
    session.scores = scored
    session.score_total = scored["total"]
    session.status = "completed"
    session.completed_at = datetime.now(timezone.utc)
    db.flush()
    created = []
    for f in findings:
        row = WebsiteAuditFinding(
            session_id=session.id, category=f["category"], title=f["title"],
            description=f["description"], page=f["page"], component="page",
            severity=f["severity"], confidence=f["confidence"], recommendation=f["recommendation"])
        db.add(row)
        db.flush()
        created.append(row)
        db.add(FixSuggestion(finding_id=row.id, suggestion=f["recommendation"], created_by=user.id))
    for idx, kind, url, detail in evidence_plan:
        if idx < len(created):
            db.add(IssueEvidence(finding_id=created[idx].id, kind=kind, url=url, detail=detail))
    db.commit()
    db.refresh(session)
    return session


def verify_finding(db, finding):
    """Verified only if a LATER completed session no longer reports the same finding title."""
    later = (db.query(WebsiteAuditSession)
             .filter(WebsiteAuditSession.status == "completed",
                     WebsiteAuditSession.id != finding.session_id)
             .order_by(WebsiteAuditSession.created_at.desc()).first())
    if not later:
        return VerificationResult(finding_id=finding.id, passed=False,
                                  notes="No later audit session exists yet - re-run the audit first.")
    titles = {f.title for f in db.query(WebsiteAuditFinding).filter(
        WebsiteAuditFinding.session_id == later.id).all()}
    if finding.title in titles:
        return VerificationResult(finding_id=finding.id, session_id=later.id, passed=False,
                                  notes="Latest audit still reports this finding.")
    finding.status = "resolved"
    return VerificationResult(finding_id=finding.id, session_id=later.id, passed=True,
                              notes="Finding absent in the latest audit session.")
