# Demo Scenario and Speaker Notes — HyperShop (14 Steps)

**Data Mode:** `SIMULATED LIVE` (100% synthetic, deterministic, zero production DB coupling).  
**Primary Route:** `/security-demo` (public) or `/org/:orgSlug/security-ops` (org console).

| Step Group | On-Screen Action | Speaker Note (Plain Language) |
|---|---|---|
| **Opening (1 min)** | Start on `/` Landing Page | "LogBridge complements monitoring tools like Sentry, Zabbix, and Prometheus. Instead of replacing agents, it connects scattered alerts into one governed incident workflow—keeping raw secrets inside the organization." |
| **Four Pillars (1 min)** | Scroll to Four Pillars & 9-Stage Traceability | "Notice the honest capability table: Incident lifecycle, sanitization gate, and policy engine are built; the HyperShop console is demo-only; live payments and infra connectors require external integration." |
| **Steps 1–4 (2 min)** | Open `/security-demo`, click **Play Scenario** or jump steps 1–4 | "Seven HyperShop services emit synthetic events across our six canonical modules. Notice the label `SIMULATED LIVE`—nothing here touches a production database." |
| **Steps 5–7 (2 min)** | Open **Event Explorer**, filter by severity, click a row (keyboard Enter/Space supported) | "Correlation groups events by time and dependency path—we explicitly state this is *not* proven causation. Every event links to a single `Incident` record." |
| **Steps 8–10 (2 min)** | Open **Policy & Compliance** tab, switch between `ISO 27001`, `NIST SP 800-61r3`, `GDPR`, and `AFTA (UNVERIFIED)` | "Missing evidence always returns `INSUFFICIENT_DATA`, never `MET`. And notice Iranian AFTA is strictly `UNVERIFIED`—we never invent clauses or claim certifications we don't hold." |
| **Steps 11–12 (2 min)** | Open **Response Governance** tab; click **Test Self-Approval (SoD Check)** and **Verify Tier 5 Block** | "Here we prove separation of duties: the requester cannot approve their own action, and Tier 5 destructive actions are unconditionally blocked even during a critical incident. Approved actions run only in safe `dry_run_completed` mode." |
| **Steps 13–14 (1 min)** | Click **Approve Independently**, **Run Dry-Run Simulation**, **Record Independent Verification**; open **Expert Collaboration** | "A separate verifier closes the loop, the immutable audit log records every step, and the sanitized `EvidenceShare` SHA-256 snapshot preserves the runbook inside the tenant." |
| **Close (30 sec)** | Summarize status | "We are transparent about maturity: the frontend and local checks pass cleanly, while production release remains `BLOCKED` until PostgreSQL 16 migrations, Ruff, GitHub CI, and live backend env vars are verified externally." |
