# AI usage log — initial implementation

The challenge explicitly permits any AI tool, but the participant must understand all shipped code. This log records the actual assistance provided during project assembly rather than claiming independent manual development.

| Activity | AI involvement | Verification performed |
|---|---|---|
| Dataset analysis | ChatGPT inspected ZIP, schema, original IDs and all eight injected descriptions | Python counts and raw descriptions inspected |
| Implementation | ChatGPT generated commerce rules, REST API, official MCP schemas/client, constrained chat planner and web UI | Real local HTTP and MCP integration tests |
| Security hardening | ChatGPT added token hashing, per-user isolation, snapshot expiry, anti-replay, high-value challenge, group invite scope | Adversarial integration asserts; see test output |
| Evaluation | ChatGPT generated a reproducible harness for all 40 supplied sample requests; evaluated preview and separate yes | Actual local run; see eval_results.json |
| Engineering docs | ChatGPT generated architecture, deployment guides, feature status and walkthrough | Review before submission |

Participant actions still required: personally run, read, explain and review all source; set own private LLM key; test actual LLM mode; create public GitHub repository after challenge unlock; deploy backend; validate public link and external MCP client; make genuine follow-up commits for actual changes; update this log with actual participant testing, findings and changes. No fabricated commits, screenshots or live verification.

The user must only check competition declaration ("I built this myself and understand every line") after satisfying the competition's conditions and accurately disclosing AI contributions.

## Deployment and Validation - 21 December 2026

- Participant configured Groq and deployed the app to Render.
- Participant published the source repository on GitHub.
- ChatGPT assisted with planner normalization, Windows UTF-8
  compatibility, budget hardening and category routing.
- Participant applied the updates and executed local and remote tests.
- Actual results: 54 local and 47 remote assertions passed.
- Two final live evaluation runs achieved 90% task success
  with zero observed constraint violations.

