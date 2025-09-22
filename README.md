# Flow Care (Web + FastAPI + MongoDB)

One-command run with Docker Compose: MongoDB, FastAPI backend, and a Vite React dev server.

## Quick start
1) Set environment variables for Compose (JWT secret and OpenAI key):
```bash
export JWT_SECRET="change-me"
export OPENAI_API_KEY="sk-..."
```
2) Build & run all services:
```bash
docker compose up --build
```
- Web (Vite dev): http://localhost:5173
- Backend (FastAPI): http://localhost:8000/docs
- MongoDB: localhost:27017

> Web Bluetooth requires HTTPS in production. For local testing, Chrome allows `http://localhost` as a secure context.

## Backend
- JWT auth (`/auth/register`, `/auth/token`)
- Data ingestion (`/vitals`, `/symptoms`)
- Chat relay (`/chat`) → requires `OPENAI_API_KEY`
- Optional model inference (`/infer`) if you add a trained artifact at `/app/models/menstrual_pain_mvp.joblib`.

## Frontend
- Login page → gets JWT and sets `Authorization: Bearer <token>`
- Chat page → simple ChatGPT-style UI
- Heart Rate page → connects to BLE Heart Rate Service (0x180D) and posts bpm to `/vitals`

## Notes
- Apple Watch/most wrist wearables do not expose temperature over Web Bluetooth; use platform APIs in native apps.
- BLE HR works with chest straps / peripherals implementing the standard Heart Rate Service.

## Dev
- To run services separately: `uvicorn app.main:app` in backend, `npm run dev` in `web`.


## Calendar & Period Logs
- New endpoints: `POST /periods`, `GET /periods`, `GET /periods/stats`.
- Web UI: navigate to **/calendar** to log periods and view a monthly calendar with marked period days and basic predictions.
