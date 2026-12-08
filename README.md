# FINDR AI

FINDR is a local-first campus lost-and-found MVP. It compares fictional and user-submitted item reports by category, image cues, description, campus zone, and date. A private ownership clue is checked on the server. Staff must approve the claim, then separately record an in-person handover.

## Run locally

Requirements: Node.js 20+, Python 3.11+, and (for multimodal analysis) Ollama with a vision model already installed.

1. In a terminal, change to projects/findr-ai/backend.
2. Run python3 -m venv .venv and activate that environment.
3. Run pip install -r requirements.txt.
4. Start the API with uvicorn main:app --host 127.0.0.1 --port 8765.
5. In a second terminal, change to projects/findr-ai/frontend.
6. Run npm install and npm run dev.
7. Open http://127.0.0.1:5173.

The default provider is the local Ollama model qwen3.5:9b. Set OLLAMA_VISION_MODEL to a locally installed vision model name if needed. FINDR checks the model's advertised vision capability at startup. If it is unavailable, the app clearly switches to deterministic category, description, date, location, and image-hash matching.

For a local black-box smoke check, leave both servers running and execute python smoke_e2e.py from the backend directory. It uses fictional reports, including one multipart image upload, and appends its run and claim history to the local SQLite database.

## Guided demo

1. Click Run guided demo on the overview.
2. Watch Vision Extractor, SQLite Candidate Lookup, and Matching Agent hand off structured results in the live trace.
3. Review the ranked fictional bottle candidate and its reasons.
4. Click Verify fictional owner. The server supplies the fictional demo proof internally; it is never sent to the browser.
5. Open Staff review, approve the claim, then record the handover as a separate staff action.

The seed reports and item illustrations are fictional. Do not enter real student names, contact details, serial numbers, passwords, or other sensitive identifiers. Uploaded images are kept under backend/media/uploads and are processed by the local model; this configuration does not send images to cloud inference.

## Safety and scope

- The matching score ranks candidates for review; it does not prove ownership.
- Private found-item clues are stored as salted hashes for real reports and are never returned by public endpoints.
- The fictional guided demo proof stays on the server.
- Claim verification never auto-approves or releases an item. Staff approval and recorded handover are separate states.
- Staff controls in this local demo are not authenticated. Production use requires staff identity, role-based access, secure hosting, retention limits, and a review of privacy and campus policy.
- No facial recognition, OCR of personal identifiers, exact GPS, or public owner identities are used.
- Provider retries are capped at two attempts. The fallback is labeled as deterministic analysis, not AI.

## Challenge and code provenance

This build follows the challenge wording and constraints supplied by the participant. A public page with a similar challenge title was found for a different August 2026 event; it was not treated as this event's specification. The official full challenge statement and exact PromptWar rules were not independently verified during this build. Confirm the event's submission window and any additional restrictions with its official organizer before submitting.

The project was authored for this workspace. No application source was copied from a public lost-and-found repository. The implementation uses the React, Vite, FastAPI, Pillow, and Lucide packages; their upstream project/license references are listed in THIRD_PARTY_NOTICES.md.

## Demo boundary

This is a local hackathon MVP, not a deployed campus service. The SQLite database, uploaded photos, and mock staff controls are local. The UI's fictional sample numbers are generated from the local database.
