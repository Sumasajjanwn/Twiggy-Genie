# Submission checklist and deployment

## 1. Run first, before publishing

From VS Code PowerShell, inside project:
```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
python verify.py
python run.py
```
Open http://localhost:8000. Verify fresh demo, signup/login, profile, sample safe preview, yes, tracking, and group links in two incognito windows. Inspect actual browser UI; the execution environment used to assemble the package lacks the Chromium binary, so no browser screenshot or browser-level pass is claimed.

## 2. Model account

- Visit https://console.groq.com/ and create/sign into your account.
- Visit https://console.groq.com/keys and create a private API key.
- Choose an available JSON-capable model from the provider. The Quickstart uses llama-3.3-70b-versatile (check account availability). In .env:
  - LLM_API_KEY: your private key
  - LLM_BASE_URL: https://api.groq.com/openai/v1
  - LLM_MODEL: chosen model
  - LLM_INPUT_COST / LLM_OUTPUT_COST: current rates, USD per million tokens; optional.
- Restart server. Ask a nuanced food question. Trace should indicate llm, not local_fallback. Check rate limits and provider credits. Run `python verify.py --llm` and preserve separate results; update README with the actual online-mode result without overwriting local evidence.
- Never put API keys in chat, screenshots, repository, or README.

## 3. GitHub

Create a fresh **public** repo after 21 Dec, 12 AM IST. Example name twiggy-genie. Do not initialize it with a README if pushing this pre-existing project.

```powershell
git init
git branch -M main
git status
git add .
git diff --cached --stat
git commit -m "Implement Twiggy commerce and authenticated MCP agent"
git remote add origin https://github.com/YOUR-USERNAME/twiggy-genie.git
git push -u origin main
```

Ensure .env, .venv, SQLite database and logs are ignored, and do not add a secret to Git history. Make truthful commits when you actually improve/test different areas. Do not fake commit dates or activity. The challenge requests commits across five days: if you have less time, you cannot honestly manufacture past commits. Update README, ARCHITECTURE.md, AI_USAGE.md and run actual tests before final submission.

## 4. Deploy on Render (recommended)

https://dashboard.render.com

1. New Web Service, connect your GitHub repository, choose Docker runtime using the provided Dockerfile.
2. Choose an appropriate always-on paid plan after reviewing price and billing. Persistent disk requires paid service; free/sleeping service and ephemeral database are risky for evaluation.
3. Attach persistent disk, mount path /var/data. Set environment variables:
   - DB_PATH=/var/data/twiggy.sqlite3
   - LLM_API_KEY=your private key (optional but recommended)
   - LLM_BASE_URL=https://api.groq.com/openai/v1
   - LLM_MODEL=chosen available model
   - LLM_INPUT_COST and LLM_OUTPUT_COST=current rates if known
   - PUBLIC_HOST=the actual domain without https://, **only if** automatic RENDER_EXTERNAL_HOSTNAME is unavailable or a custom domain is used
4. Health check path: /api/health.
5. Use one instance; the app reads PORT from the environment and binds 0.0.0.0. Do not override the Docker start command. You can use the included render.yaml Blueprint instead if desired; review plan/disk and secret prompts before provisioning.
6. Deploy and open the actual onrender.com URL. Confirm /api/health returns 120 restaurants and 3000 dishes.

Railway alternative: create project from public repo, use Dockerfile, attach a volume at /data, set DB_PATH=/data/twiggy.sqlite3, set same LLM variables, generate public domain, use RAILWAY_PUBLIC_DOMAIN or set PUBLIC_HOST manually. Choose a plan/credits that will keep it online until 31 Jan. See https://docs.railway.com for the current dashboard workflow.

## 5. Live verification (do NOT submit until all pass)

- Incognito: home loads and Try demo works, with no login to host itself.
- Sample first intent: safe preview, total <=300, ETA<=30, no peanuts/additional contraindications.
- Test wrong diet and direct allergies, group guest and multi-turn.
- Place after "yes" only; compare order details to preview. Status changes in chat.
- Create a fresh eval token using hosted /api/eval/token and use it at hosted /mcp in MCP Inspector or Cursor. Verify tool schemas and actual operations.
- Run `python evals.py --base-url https://ACTUAL-HOST --output live_eval_results.json`.
- Make real improvements if benchmark results regress. Preserve evidence and actual numbers; do not claim local-only tests prove a public link.
- Check repo public, after unlock, README/ARCHITECTURE present; no secrets; live service stays up till Jan 31; no personal data in repository.

## 6. Submission form

GitHub repo: actual public URL after creation
Live solution: actual https URL after tested deployment

Suggested 3-line description (edit if actual live tests differ):

Twiggy Genie is a safe food ordering concierge using an authenticated Streamable HTTP MCP server, a commerce API seeded with 120 restaurants and 3,000 dishes, and a live chat/cart interface.
Its server-side guardrails enforce diet, allergens, budget, restaurant availability, and user-bound, expiring confirmation IDs; every order requires a fresh preview.
Includes reproducible 40-intent evaluation, real MCP integration tests, streaming tool traces, simulated live tracking, preference memory, and scoped group ordering.

The challenge says the form locks after submission. Review links before submitting; only you should submit the declaration after reading and understanding the code.
