from fastapi import FastAPI, Depends, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from pydantic import BaseModel, Field
from motor.motor_asyncio import AsyncIOMotorClient
from datetime import datetime, timedelta, timezone
from passlib.context import CryptContext
from jose import jwt, JWTError
from typing import Optional, List
import os

MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017/flow_care")
JWT_SECRET = os.getenv("JWT_SECRET", "change-me")
JWT_ALG = "HS256"
ACCESS_MIN = 60 * 24 * 7
ALLOWED = os.getenv("ALLOWED_ORIGINS", "http://localhost:5173").split(",")

app = FastAPI(title="Flow Care Backend")
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

db = AsyncIOMotorClient(MONGO_URI).get_default_database()
pwd = CryptContext(schemes=["bcrypt"], deprecated="auto")
oauth2 = OAuth2PasswordBearer(tokenUrl="/auth/token")

class UserCreate(BaseModel):
    email: str
    password: str

class UserPublic(BaseModel):
    id: str
    email: str

class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"

class VitalsIn(BaseModel):
    ts: datetime
    hr: Optional[float] = None
    hrv_rmssd: Optional[float] = None
    skin_temp_c: Optional[float] = None
    accel_mag_g: Optional[float] = None
    source: str

class SymptomLogIn(BaseModel):
    ts: datetime
    pain_vas: int = Field(ge=0, le=10)
    meds: Optional[List[str]] = None
    notes: Optional[str] = None

async def get_user(email: str):
    return await db.users.find_one({ "email": email })

def make_token(email: str) -> str:
    exp = datetime.now(timezone.utc) + timedelta(minutes=ACCESS_MIN)
    return jwt.encode({ "sub": email, "exp": exp }, JWT_SECRET, algorithm=JWT_ALG)

async def current_user(token: str = Depends(oauth2)):
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALG])
        email: str = payload.get("sub")
    except JWTError:
        raise HTTPException(401, "Invalid token")
    user = await get_user(email)
    if not user:
        raise HTTPException(401, "User not found")
    return user

@app.post("/auth/register", response_model=UserPublic)
async def register(u: UserCreate):
    if await get_user(u.email):
        raise HTTPException(400, "Email already registered")
    hashed = pwd.hash(u.password)
    res = await db.users.insert_one({ "email": u.email, "password": hashed, "created_at": datetime.utcnow() })
    return { "id": str(res.inserted_id), "email": u.email }

@app.post("/auth/token", response_model=Token)
async def token(form: OAuth2PasswordRequestForm = Depends()):
    user = await get_user(form.username)
    if not user or not pwd.verify(form.password, user["password"]):
        raise HTTPException(401, "Bad credentials")
    return { "access_token": make_token(user["email"]) }

@app.post("/vitals")
async def post_vitals(v: VitalsIn, user=Depends(current_user)):
    doc = v.model_dump()
    doc["user_id"] = user["_id"]
    await db.vitals.insert_one(doc)
    return { "ok": True }

@app.post("/symptoms")
async def post_symptoms(s: SymptomLogIn, user=Depends(current_user)):
    doc = s.model_dump()
    doc["user_id"] = user["_id"]
    await db.symptoms.insert_one(doc)
    return { "ok": True }

from menstrual_pain_mvp import build_feature_frame, load_model, InferenceConfig, infer
import pandas as pd
MODEL_PATH = os.getenv("MODEL_PATH", "")

_model = None
@app.on_event("startup")
async def _load():
    global _model
    if MODEL_PATH and os.path.exists(MODEL_PATH):
        _model = load_model(MODEL_PATH)["pipeline"]

@app.get("/infer")
async def infer_now(user=Depends(current_user)):
    if _model is None:
        raise HTTPException(400, "Model not loaded")
    vitals = [v async for v in db.vitals.find({ "user_id": user["_id"] }).sort("ts", -1).limit(3000)]
    if not vitals:
        raise HTTPException(400, "No vitals")
    df = pd.DataFrame(vitals).rename(columns={
        "ts": "ts_end",
        "hr": "hr_mean",
        "hrv_rmssd": "hrv_rmssd",
        "skin_temp_c": "skin_temp_mean",
        "accel_mag_g": "accel_mag_mean"
    })
    feats = build_feature_frame(df)
    latest_sym = await db.symptoms.find_one({ "user_id": user["_id"] }, sort=[("ts", -1)])
    latest_entry = { "pain_vas_now": int(latest_sym["pain_vas"]) if latest_sym else None }
    out = infer(_model, feats.drop(columns=["y"], errors="ignore").iloc[-1], latest_entry, InferenceConfig())
    return out

import httpx
class ChatMsg(BaseModel):
    role: str
    content: str

class ChatIn(BaseModel):
    messages: List[ChatMsg]

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")

@app.post("/chat")
async def chat(c: ChatIn, user=Depends(current_user)):
    if not OPENAI_API_KEY:
        raise HTTPException(500, "LLM not configured")
    headers = { "Authorization": f"Bearer {OPENAI_API_KEY}" }
    payload = { "model": "gpt-5.1-mini", "messages": [m.model_dump() for m in c.messages] }
    async with httpx.AsyncClient(timeout=30) as cli:
        r = await cli.post("https://api.openai.com/v1/chat/completions", headers=headers, json=payload)
    r.raise_for_status()
    out = r.json()
    await db.chat.insert_one({ "user_id": user["_id"], "messages": payload["messages"], "reply": out, "ts": datetime.utcnow() })
    return out

# --- period logging ---
class PeriodLogIn(BaseModel):
    start_date: datetime
    end_date: Optional[datetime] = None  # allow start-only until user closes it
    flow: Optional[str] = None           # "light"|"medium"|"heavy"
    notes: Optional[str] = None

def _normalize_day(dt: datetime) -> datetime:
    # store days normalized to midnight UTC for simpler calendar queries
    return datetime(dt.year, dt.month, dt.day)

@app.post("/periods")
async def add_period(log: PeriodLogIn, user=Depends(current_user)):
    doc = log.model_dump()
    doc["user_id"] = user["_id"]
    # normalize
    doc["start_date"] = _normalize_day(doc["start_date"])
    if doc.get("end_date"):
        doc["end_date"] = _normalize_day(doc["end_date"])
    await db.periods.insert_one(doc)
    return {"ok": True}

@app.get("/periods")
async def list_periods(user=Depends(current_user)):
    cur = db.periods.find({"user_id": user["_id"]}).sort("start_date", -1)
    items = [{
        "start_date": p["start_date"].isoformat(),
        "end_date": p.get("end_date").isoformat() if p.get("end_date") else None,
        "flow": p.get("flow"),
        "notes": p.get("notes")
    } async for p in cur]
    return {"items": items}

@app.get("/periods/stats")
async def period_stats(user=Depends(current_user)):
    # compute average cycle length and average period length
    periods = [p async for p in db.periods.find({"user_id": user["_id"]}).sort("start_date", 1)]
    if len(periods) < 2:
        return {"avg_flowcare_days": None, "avg_period_days": None, "predicted_next_start": None}
    from datetime import timedelta
    starts = [p["start_date"] for p in periods]
    diffs = [(starts[i+1]-starts[i]).days for i in range(len(starts)-1) if (starts[i+1]-starts[i]).days>0]
    per_lens = [((p.get("end_date") or p["start_date"])-p["start_date"]).days+1 for p in periods]
    avg_flowcare = round(sum(diffs)/len(diffs), 1) if diffs else None
    avg_len = round(sum(per_lens)/len(per_lens), 1) if per_lens else None
    predicted = None
    if avg_flowcare:
        predicted = (starts[-1] + timedelta(days=int(round(avg_flowcare)))).date().isoformat()
    return {"avg_flowcare_days": avg_flowcare, "avg_period_days": avg_len, "predicted_next_start": predicted}
