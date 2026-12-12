# CallToCRM — Sales Ops Intelligence MVP
Turn messy sales call transcripts into human-reviewed CRM updates, trackable follow-up checklists, live deal risk flags, and a pipeline digest.
1. `python -m venv .venv && .\.venv\Scripts\activate` (or `source .venv/bin/activate`)
2. `pip install -r requirements.txt` and copy `.env.example` to `.env` with your `GEMINI_API_KEY`
3. Run `uvicorn main:app --host 0.0.0.0 --port 8000` and open `http://localhost:8000`
