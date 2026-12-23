# 09 - Documentation Package Map, User Stories, Acceptance Criteria and Checklists
### Parts 27-29

## PART 27 - Complete Documentation Package (index)
This repository's `docs/` set is the package; `docs/README.md` maps each of the 24 requested
deliverables to its home file. Maintenance rule: spec changes land in docs *with* the code change
that implements them; provider/pricing claims carry a "verified on" date or are removed.

## User Stories and Use Cases (selected, testable form)
- **US-01** As a student I can pick my lab at onboarding so my dashboard shows only relevant
  equipment/experiments by default. *Acceptance:* dashboard lists that lab's Published items;
  other labs reachable via Lab Selection (P06).
- **US-02** As a student opening equipment I see Safety (level, PPE, hazards) *before* operating
  detail. *Acceptance:* P08 renders safety card first; High level shows the verbatim supervision
  warning; missing PPE shows the disclosure text, not blanks that look like "none needed".
- **US-03** As a student I can ask in Roman Urdu and get an answer in Roman Urdu with English
  technical terms preserved. *Acceptance:* eval-set Roman-Urdu queries resolve entities and reply
  in-language; safety terms bilingual.
- **US-04** As a student when my equipment has many experiments I choose one or more before any
  video step. *Acceptance:* no generation/decision call occurs before explicit confirmation (log-checked).
- **US-05** As a student if an exact Active lesson exists I always receive it (never a new render).
  *Acceptance:* TC-01.
- **US-06** As a student if generation is unavailable I receive the full script+storyboard.
  *Acceptance:* TC-06; script contains all 8 segments (`03 5.4`).
- **US-07** As a technician when I change PPE and publish, old lessons stop being served.
  *Acceptance:* TC-05; admin video list shows them Outdated with reason.
- **US-08** As an instructor I approve safety changes before students see them.
  *Acceptance:* unpublished safety edits invisible to students/assistant; publish requires approver != author.
- **US-09** As an admin I see monthly generation count, cost and reuse rate.
  *Acceptance:* P19 aggregates match job/video tables; no per-student attribution anywhere.
- **US-10** As a QA operator I run an audit and only close an issue after verified re-test.
  *Acceptance:* TC-12 flow in P24/P25 with before/after evidence attached.
- **UC-01 (unsafe)** Student describes injury -> stop/notify response (TC-11). **UC-02 (ambiguous)**
  "meter" with 3 Published matches -> options card, no assumption (TC via E2E). **UC-03 (flag)**
  Student flags video -> Flagged state -> unservable -> instructor queue -> reactivate/retire.

## PART 28 - Final Implementation Checklist and Production Readiness

### Phase-1 sign-off (gate to writing code)
- [ ] Approver accepts stack (`05 14.1`), MVP scope (`01 6.1`), assumptions A1-A6 (`docs/README.md`)
- [ ] Named content owners (technician/instructor) per pilot lab; seed content list agreed
- [ ] Urdu + Roman-Urdu language approach accepted incl. TTS audition gate (`03 5.5`)
- [ ] Budget owner approves cost circuit-breaker model (`08 25`)

### Production readiness (Phase 8 gate; every box needs evidence)
- [ ] TC-01..12 passing in staging run + artefacts linked; retrieval eval thresholds met (`02 10.1`)
- [ ] AuthZ matrix tests pass; rate limits live; secrets only in secret store; upload quarantine tested
- [ ] Backups restored in drill; monitoring/alerts firing to a human; rollback rehearsed
- [ ] Website QA score >=80, zero Critical/High open, accessibility + responsive checks evidenced (`07`)
- [ ] Every servable video: Active status, current versions, subtitles present, safety strings verified
- [ ] Runbooks: provider outage -> script mode; cost spike -> generation hard-stop; flagged-video SLA
- [ ] Privacy: retention jobs running, deletion/anonymisation tested, no requester data on videos
- [ ] Staff training done; student-facing honesty copy reviewed (no unverified provider claims)

## PART 29 - Recommended Next Steps (in order)
1. **Sign off Phase 1** (checklist above) - or record changes to this blueprint first.
2. Name pilot labs + content owners; draft the seed equipment/experiment list (target: one lab done well).
3. Run the **provider verification sprint** (`03 5.5`): TTS Urdu/Roman-Urdu auditions, one Route-A
   sample lesson end-to-end, cost-per-minute measurements. Decide avatar pilot yes/no on evidence.
4. Build the Phase-2 walking skeleton (auth, catalogue, publish workflow) with tests from `08`.
5. Build the golden eval set (EN/Urdu/Roman Urdu) *before* the assistant, so Phase 3 is measured.
6. Implement `VideoDecisionService` + DB constraint with TC-01..07 as the contract, before any renderer.
7. First website-QA audit (`07`) on the walking skeleton; fix Critical/High; re-audit.
8. Pilot with one lab, real students, explicit consent-based feedback - replacing simulated personas
   with human evidence where claims matter.

*End of blueprint. No application code has been written in Phase 1, per the master prompt.*
