from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import time
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.error import URLError
from urllib.request import Request, urlopen

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image, ImageDraw, ImageOps
from pydantic import BaseModel, Field


BASE = Path(__file__).resolve().parent
MEDIA = BASE / "media"
SEEDS = MEDIA / "seeds"
UPLOADS = MEDIA / "uploads"
DB_PATH = BASE / "data" / "findr.sqlite3"
MODEL = os.environ.get("OLLAMA_VISION_MODEL", "qwen3.5:9b")
OLLAMA = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434").rstrip("/")
MAX_IMAGE_BYTES = 6 * 1024 * 1024
MAX_AGENT_ATTEMPTS = 2
ALLOWED_CATEGORIES = {
    "Bottle", "Bag", "Electronics", "Keys", "Notebook", "Clothing",
    "Umbrella", "Sports gear", "Other",
}
LOCATIONS = {
    "Engineering Atrium", "Library Steps", "North Cafeteria", "Sports Hall",
    "Student Commons", "Science Block", "Main Gate",
}


class ExtractedAttributes(BaseModel):
    category: str = Field(description="One short item category")
    item_type: str = Field(description="Plain item name, no brand or person")
    colors: list[str] = Field(default_factory=list)
    visual_features: list[str] = Field(default_factory=list)
    confidence: float = Field(ge=0, le=1)


app = FastAPI(title="FINDR AI", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)
app.mount("/media", StaticFiles(directory=str(MEDIA)), name="media")
AI_AVAILABLE = False
AI_STATUS = "checking"


def connect() -> sqlite3.Connection:
    connection = sqlite3.connect(DB_PATH, timeout=8)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def make_demo_images() -> None:
    SEEDS.mkdir(parents=True, exist_ok=True)
    UPLOADS.mkdir(parents=True, exist_ok=True)
    if (SEEDS / "green-bottle.png").exists():
        return
    items = [
        ("green-bottle.png", (26, 115, 91), "bottle"),
        ("blue-notebook.png", (63, 105, 181), "book"),
        ("yellow-umbrella.png", (231, 177, 50), "umbrella"),
    ]
    for filename, color, kind in items:
        image = Image.new("RGB", (520, 360), (238, 244, 241))
        draw = ImageDraw.Draw(image)
        draw.rounded_rectangle((38, 38, 482, 322), radius=30, fill=(255, 255, 255))
        if kind == "bottle":
            draw.rounded_rectangle((207, 100, 315, 278), radius=30, fill=color, outline=(23, 67, 57), width=6)
            draw.rounded_rectangle((228, 78, 294, 112), radius=8, fill=(211, 216, 211), outline=(23, 67, 57), width=5)
            draw.arc((280, 117, 348, 201), 250, 100, fill=(203, 209, 204), width=10)
            draw.ellipse((242, 216, 251, 225), fill=(233, 240, 236))
        elif kind == "book":
            draw.rounded_rectangle((150, 85, 370, 285), radius=12, fill=color, outline=(37, 56, 94), width=6)
            draw.line((181, 104, 181, 267), fill=(195, 217, 248), width=5)
            draw.line((205, 141, 335, 141), fill=(224, 232, 247), width=5)
            draw.line((205, 166, 327, 166), fill=(224, 232, 247), width=5)
            draw.line((205, 191, 315, 191), fill=(224, 232, 247), width=5)
        else:
            draw.pieslice((153, 74, 367, 250), 180, 360, fill=color, outline=(126, 91, 24), width=6)
            draw.line((259, 160, 259, 272), fill=(92, 100, 96), width=9)
            draw.arc((243, 250, 277, 284), 0, 180, fill=(92, 100, 96), width=8)
            for x in (190, 224, 292, 326):
                draw.line((x, 125, 259, 229), fill=(255, 231, 159), width=4)
        image.save(SEEDS / filename, "PNG", optimize=True)


def init_db() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with connect() as db:
        db.executescript(
            """
            CREATE TABLE IF NOT EXISTS reports (
                token TEXT PRIMARY KEY,
                kind TEXT NOT NULL CHECK(kind IN ('lost','found')),
                category TEXT NOT NULL,
                location TEXT NOT NULL,
                occurred_at TEXT NOT NULL,
                description TEXT NOT NULL,
                image_file TEXT,
                image_hash TEXT,
                private_salt TEXT,
                private_digest TEXT,
                demo_proof TEXT,
                attributes_json TEXT NOT NULL DEFAULT '{}',
                analysis_source TEXT NOT NULL DEFAULT 'pending',
                status TEXT NOT NULL DEFAULT 'open',
                is_demo INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS runs (
                token TEXT PRIMARY KEY,
                report_token TEXT,
                kind TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'running',
                result_json TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL,
                completed_at TEXT
            );
            CREATE TABLE IF NOT EXISTS trace_events (
                seq INTEGER PRIMARY KEY AUTOINCREMENT,
                run_token TEXT NOT NULL,
                agent TEXT NOT NULL,
                action TEXT NOT NULL,
                status TEXT NOT NULL,
                attempt INTEGER NOT NULL DEFAULT 1,
                detail_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL,
                FOREIGN KEY(run_token) REFERENCES runs(token)
            );
            CREATE INDEX IF NOT EXISTS trace_run_seq ON trace_events(run_token, seq);
            CREATE TABLE IF NOT EXISTS claims (
                token TEXT PRIMARY KEY,
                lost_token TEXT NOT NULL,
                found_token TEXT NOT NULL,
                run_token TEXT NOT NULL,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL,
                reviewed_at TEXT,
                handover_at TEXT,
                FOREIGN KEY(run_token) REFERENCES runs(token)
            );
            CREATE TABLE IF NOT EXISTS claim_attempts (
                lost_token TEXT NOT NULL,
                found_token TEXT NOT NULL,
                attempts INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY(lost_token, found_token)
            );
            """
        )
    seed_reports()


def hash_clue(clue: str, salt: str) -> str:
    normalized = " ".join(re.findall(r"[a-z0-9]+", clue.lower()))
    return hashlib.sha256((salt + "|" + normalized).encode("utf-8")).hexdigest()


def dhash(path: Path | None) -> str | None:
    if not path or not path.exists():
        return None
    with Image.open(path) as source:
        pixels = list(ImageOps.grayscale(ImageOps.fit(source, (9, 8))).getdata())
    bits = []
    for row in range(8):
        for col in range(8):
            bits.append("1" if pixels[row * 9 + col] > pixels[row * 9 + col + 1] else "0")
    return format(int("".join(bits), 2), "016x")


def insert_seed(
    db: sqlite3.Connection,
    kind: str,
    category: str,
    location: str,
    occurred_at: str,
    description: str,
    image_file: str,
    demo_proof: str | None = None,
) -> str:
    token = secrets.token_urlsafe(24)
    image_path = MEDIA / image_file
    salt = secrets.token_hex(12) if demo_proof else None
    digest = hash_clue(demo_proof, salt) if demo_proof and salt else None
    db.execute(
        """INSERT INTO reports(token,kind,category,location,occurred_at,description,image_file,
             image_hash,private_salt,private_digest,demo_proof,attributes_json,analysis_source,
             status,is_demo,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            token, kind, category, location, occurred_at, description, image_file,
            dhash(image_path), salt, digest, demo_proof,
            json.dumps({"category": category, "item_type": category.lower(), "colors": [], "visual_features": []}),
            "fictional seed attributes", "open", 1, now_iso(),
        ),
    )
    return token


def seed_reports() -> None:
    with connect() as db:
        if db.execute("SELECT COUNT(*) FROM reports").fetchone()[0]:
            return
        make_demo_images()
        yesterday = (date.today() - timedelta(days=1)).isoformat()
        two_days = (date.today() - timedelta(days=2)).isoformat()
        insert_seed(
            db, "lost", "Bottle", "Engineering Atrium", yesterday,
            "Matte forest-green insulated bottle with a silver carry loop.", "seeds/green-bottle.png",
        )
        insert_seed(
            db, "found", "Bottle", "Engineering Atrium", yesterday,
            "Green insulated bottle found near the study tables.", "seeds/green-bottle.png",
            "A small crescent scratch underneath beside the bottle base.",
        )
        insert_seed(
            db, "lost", "Notebook", "Library Steps", two_days,
            "Blue hardcover notebook with a pale elastic band.", "seeds/blue-notebook.png",
        )
        insert_seed(
            db, "found", "Umbrella", "North Cafeteria", date.today().isoformat(),
            "Compact yellow umbrella left beside the entrance.", "seeds/yellow-umbrella.png",
            "A tiny blue fabric patch on the inside of the canopy.",
        )


def add_trace(
    run_token: str,
    agent: str,
    action: str,
    status: str,
    attempt: int = 1,
    detail: dict[str, Any] | None = None,
) -> None:
    with connect() as db:
        db.execute(
            "INSERT INTO trace_events(run_token,agent,action,status,attempt,detail_json,created_at) VALUES(?,?,?,?,?,?,?)",
            (run_token, agent, action, status, attempt, json.dumps(detail or {}), now_iso()),
        )


def set_run(run_token: str, status: str, result: list[dict[str, Any]] | None = None) -> None:
    with connect() as db:
        db.execute(
            "UPDATE runs SET status=?,result_json=?,completed_at=? WHERE token=?",
            (status, json.dumps(result or []), now_iso() if status in ("complete", "failed") else None, run_token),
        )


def location_score(a: str, b: str) -> tuple[int, str]:
    if a == b:
        return 20, "Same campus zone"
    adjacent = {
        "Engineering Atrium": {"Science Block", "Student Commons"},
        "Science Block": {"Engineering Atrium", "Library Steps"},
        "Library Steps": {"Science Block", "Student Commons"},
        "Student Commons": {"Engineering Atrium", "Library Steps", "North Cafeteria"},
        "North Cafeteria": {"Student Commons", "Main Gate"},
        "Sports Hall": {"Student Commons", "Main Gate"},
        "Main Gate": {"North Cafeteria", "Sports Hall"},
    }
    if b in adjacent.get(a, set()):
        return 12, "Nearby campus zones"
    return 3, "Different campus zones"


STOP_WORDS = {
    "the", "and", "with", "near", "found", "lost", "item", "this", "that", "from",
    "left", "beside", "small", "large", "nearby", "was", "for", "of", "a", "an",
}


def content_tokens(text: str) -> set[str]:
    return {word for word in re.findall(r"[a-z0-9]+", text.lower()) if len(word) > 2 and word not in STOP_WORDS}


def score_pair(source: sqlite3.Row, target: sqlite3.Row) -> dict[str, Any]:
    score = 0
    reasons: list[str] = []
    if source["category"].lower() == target["category"].lower():
        score += 24
        reasons.append("Same item category")
    words_a = content_tokens(source["description"] + " " + source["attributes_json"])
    words_b = content_tokens(target["description"] + " " + target["attributes_json"])
    overlap = words_a & words_b
    text_part = round(30 * (len(overlap) / max(1, len(words_a | words_b))))
    score += text_part
    if text_part >= 6:
        reasons.append("Descriptions share visual or item details")
    if source["image_hash"] and target["image_hash"]:
        distance = (int(source["image_hash"], 16) ^ int(target["image_hash"], 16)).bit_count()
        visual_part = round(16 * max(0, 1 - distance / 24))
        score += visual_part
        if visual_part >= 8:
            reasons.append("Uploaded images have similar visual patterns")
    points, location_reason = location_score(source["location"], target["location"])
    score += points
    reasons.append(location_reason)
    try:
        time_a = datetime.fromisoformat(source["occurred_at"].replace("Z", "+00:00"))
        time_b = datetime.fromisoformat(target["occurred_at"].replace("Z", "+00:00"))
        hours_apart = abs((time_a - time_b).total_seconds()) / 3600
    except ValueError:
        hours_apart = 24 * 365
    time_points = 15 if hours_apart <= 36 else 12 if hours_apart <= 72 else 7 if hours_apart <= 168 else 2
    score += time_points
    if hours_apart <= 36:
        reasons.append("Reported within 36 hours")
    elif hours_apart <= 72:
        reasons.append("Reported within three days")
    return {
        "score": min(99, score),
        "reasons": reasons[:4],
        "components": {
            "category": 24 if source["category"].lower() == target["category"].lower() else 0,
            "description": text_part,
            "image": visual_part if source["image_hash"] and target["image_hash"] else 0,
            "location": points,
            "time": time_points,
        },
    }


def public_report(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "kind": row["kind"],
        "category": row["category"],
        "location": row["location"],
        "occurred_at": row["occurred_at"],
        "description": row["description"],
        "photo_url": "/media/" + row["image_file"] if row["image_file"] else None,
        "status": row["status"],
        "is_demo": bool(row["is_demo"]),
    }


def get_report(token: str) -> sqlite3.Row | None:
    with connect() as db:
        return db.execute("SELECT * FROM reports WHERE token=?", (token,)).fetchone()


def get_candidates(report_token: str) -> list[sqlite3.Row]:
    with connect() as db:
        source = db.execute("SELECT * FROM reports WHERE token=?", (report_token,)).fetchone()
        if not source:
            return []
        return db.execute(
            """SELECT * FROM reports WHERE kind != ? AND status='open' AND token != ?
               ORDER BY created_at DESC LIMIT 60""",
            (source["kind"], report_token),
        ).fetchall()


def lookup_image_attributes(image_path: Path | None, report: dict[str, str]) -> tuple[dict[str, Any], str]:
    fallback = {
        "category": report["category"],
        "item_type": report["category"].lower(),
        "colors": [],
        "visual_features": [],
        "confidence": 0.35,
    }
    if not AI_AVAILABLE:
        return fallback, "deterministic fallback"
    image_b64 = None
    if image_path and image_path.exists():
        image_b64 = base64.b64encode(image_path.read_bytes()).decode("ascii")
    prompt = (
        "You are the FINDR visual item extractor. Inspect only the object, not people. "
        "Do not identify or describe faces, people, text identifiers, serial numbers, or private details. "
        "Return concise visible item attributes only: category, item_type, colors, visual_features, confidence. "
        "Use the user's category and public description as context, not as proof of ownership. "
        "Never infer a person or identity. "
        "User category: " + report["category"] + ". Public description: " + report["description"]
    )
    payload: dict[str, Any] = {
        "model": MODEL,
        "stream": False,
        "format": ExtractedAttributes.model_json_schema(),
        "messages": [{"role": "user", "content": prompt, "images": [image_b64] if image_b64 else []}],
        "options": {"temperature": 0.1},
    }
    request = Request(
        OLLAMA + "/api/chat",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(request, timeout=75) as response:
        data = json.loads(response.read().decode("utf-8"))
    content = data.get("message", {}).get("content", "")
    parsed = ExtractedAttributes.model_validate_json(content)
    return parsed.model_dump(), "local Ollama vision"


def trace_retrying(run_token: str, agent: str, action: str, attempt: int, exc: Exception) -> None:
    add_trace(
        run_token, agent, action, "retrying" if attempt < MAX_AGENT_ATTEMPTS else "fallback",
        attempt, {"error_type": type(exc).__name__, "retry_limit": MAX_AGENT_ATTEMPTS},
    )


def process_report(run_token: str, report_token: str) -> None:
    try:
        source = get_report(report_token)
        if not source:
            raise ValueError("report not found")
        add_trace(run_token, "Vision Extractor", "Inspect uploaded image and public description", "running")
        image_path = MEDIA / source["image_file"] if source["image_file"] else None
        public_context = {
            "category": source["category"],
            "description": source["description"],
        }
        attributes = None
        origin = "deterministic fallback"
        for attempt in range(1, MAX_AGENT_ATTEMPTS + 1):
            try:
                attributes, origin = lookup_image_attributes(image_path, public_context)
                add_trace(
                    run_token, "Vision Extractor", "Structured attributes handed to Matcher",
                    "complete", attempt, {"source": origin, "fields": sorted(attributes.keys())},
                )
                break
            except Exception as exc:
                trace_retrying(run_token, "Vision Extractor", "Retry multimodal extraction", attempt, exc)
        if attributes is None:
            attributes = {
                "category": source["category"],
                "item_type": source["category"].lower(),
                "colors": [],
                "visual_features": [],
                "confidence": 0.2,
            }
            add_trace(run_token, "Vision Extractor", "Use explicit fallback after bounded retries", "complete", MAX_AGENT_ATTEMPTS, {"source": "deterministic fallback"})
        with connect() as db:
            db.execute(
                "UPDATE reports SET attributes_json=?,analysis_source=? WHERE token=?",
                (json.dumps(attributes), origin, report_token),
            )
        source = get_report(report_token)
        add_trace(run_token, "Matching Agent", "Query opposite report types in SQLite", "running")
        candidates = None
        for attempt in range(1, MAX_AGENT_ATTEMPTS + 1):
            try:
                candidates = get_candidates(report_token)
                add_trace(
                    run_token, "SQLite Candidate Lookup", "Return up to 60 open opposite-type reports",
                    "complete", attempt, {"rows_returned": len(candidates), "tool": "parameterized SQL"},
                )
                break
            except Exception as exc:
                trace_retrying(run_token, "SQLite Candidate Lookup", "Retry database query", attempt, exc)
        if candidates is None:
            raise RuntimeError("candidate lookup failed after bounded retries")
        ranked = []
        for candidate in candidates:
            if candidate["category"].lower() != source["category"].lower():
                continue
            result = score_pair(source, candidate)
            if result["score"] >= 25:
                ranked.append({
                    "found_token": candidate["token"] if candidate["kind"] == "found" else source["token"],
                    "lost_token": source["token"] if source["kind"] == "lost" else candidate["token"],
                    "report": public_report(candidate),
                    "score": result["score"],
                    "reasons": result["reasons"],
                    "components": result["components"],
                })
        ranked.sort(key=lambda match: match["score"], reverse=True)
        ranked = ranked[:5]
        add_trace(
            run_token, "Matching Agent", "Score image, category, description, location, and date",
            "complete", 1,
            {"candidate_count": len(candidates), "ranked_count": len(ranked), "top_score": ranked[0]["score"] if ranked else None, "tool": "weighted score function"},
        )
        with connect() as db:
            db.execute(
                "UPDATE reports SET status=? WHERE token=?",
                ("match_candidate" if ranked and ranked[0]["score"] >= 48 else "open", report_token),
            )
        with connect() as db:
            db.execute(
                "UPDATE runs SET status='complete',result_json=?,completed_at=? WHERE token=?",
                (json.dumps(ranked), now_iso(), run_token),
            )
        add_trace(run_token, "Coordinator", "Publish ranked candidate list; no owner data released", "complete", 1, {"match_count": len(ranked), "staff_approval_required": True})
    except Exception as exc:
        add_trace(run_token, "Coordinator", "Stop safely and preserve report for review", "failed", 1, {"error_type": type(exc).__name__})
        set_run(run_token, "failed", [])


def create_run(report_token: str, kind: str) -> str:
    token = secrets.token_urlsafe(24)
    with connect() as db:
        db.execute(
            "INSERT INTO runs(token,report_token,kind,status,result_json,created_at) VALUES(?,?,?,?,?,?)",
            (token, report_token, kind, "running", "[]", now_iso()),
        )
    return token


async def save_report(
    kind: str,
    category: str,
    location: str,
    occurred_at: str,
    description: str,
    upload: UploadFile | None,
    private_clue: str | None,
    demo: bool = False,
) -> tuple[str, str]:
    if kind not in ("lost", "found"):
        raise HTTPException(400, "Choose lost or found.")
    if category not in ALLOWED_CATEGORIES or location not in LOCATIONS:
        raise HTTPException(400, "Choose a category and campus zone from the list.")
    if len(description.strip()) < 8 or len(description) > 700:
        raise HTTPException(400, "Add a short description between 8 and 700 characters.")
    try:
        date.fromisoformat(occurred_at[:10])
    except ValueError:
        raise HTTPException(400, "Choose a valid date.")
    if kind == "found" and len((private_clue or "").strip()) < 4:
        raise HTTPException(400, "For found items, add one private distinguishing detail for ownership review.")
    image_file = None
    if upload and upload.filename:
        content_type = (upload.content_type or "").lower()
        if content_type not in {"image/jpeg", "image/png", "image/webp"}:
            raise HTTPException(415, "Upload a JPG, PNG, or WebP image.")
        content = await upload.read(MAX_IMAGE_BYTES + 1)
        if len(content) > MAX_IMAGE_BYTES:
            raise HTTPException(413, "Images must be 6 MB or smaller.")
        try:
            with Image.open(__import__("io").BytesIO(content)) as image:
                image.verify()
        except Exception:
            raise HTTPException(415, "The uploaded file is not a readable image.")
        suffix = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}[content_type]
        image_file = "uploads/" + secrets.token_hex(18) + suffix
        (MEDIA / image_file).write_bytes(content)
    token = secrets.token_urlsafe(24)
    salt = secrets.token_hex(12) if private_clue else None
    digest = hash_clue(private_clue or "", salt) if private_clue and salt else None
    image_hash = dhash(MEDIA / image_file) if image_file else None
    with connect() as db:
        db.execute(
            """INSERT INTO reports(token,kind,category,location,occurred_at,description,image_file,
                 image_hash,private_salt,private_digest,attributes_json,analysis_source,status,is_demo,created_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (token, kind, category, location, occurred_at, description.strip(), image_file,
             image_hash, salt, digest, "{}", "pending", "open", int(demo), now_iso()),
        )
    run_token = create_run(token, "match")
    asyncio.create_task(asyncio.to_thread(process_report, run_token, token))
    return token, run_token


@app.on_event("startup")
async def startup() -> None:
    global AI_AVAILABLE, AI_STATUS
    make_demo_images()
    init_db()
    try:
        request = Request(
            OLLAMA + "/api/show",
            data=json.dumps({"model": MODEL, "verbose": False}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(request, timeout=2) as response:
            info = json.loads(response.read().decode())
        AI_AVAILABLE = "vision" in info.get("capabilities", [])
        AI_STATUS = "ready" if AI_AVAILABLE else "model has no vision capability"
    except Exception:
        AI_AVAILABLE = False
        AI_STATUS = "local vision model unavailable"


@app.get("/api/health")
async def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "ai": {
            "available": AI_AVAILABLE,
            "mode": "local multimodal" if AI_AVAILABLE else "deterministic fallback",
            "model": MODEL if AI_AVAILABLE else None,
            "status": AI_STATUS,
            "image_data_sent_to_cloud": False,
        },
        "database": "SQLite",
    }


@app.get("/api/dashboard")
async def dashboard() -> dict[str, Any]:
    with connect() as db:
        counts = {
            "lost": db.execute("SELECT COUNT(*) FROM reports WHERE kind='lost'").fetchone()[0],
            "found": db.execute("SELECT COUNT(*) FROM reports WHERE kind='found'").fetchone()[0],
            "claims_waiting": db.execute("SELECT COUNT(*) FROM claims WHERE status='verified_waiting_staff'").fetchone()[0],
            "returned": db.execute("SELECT COUNT(*) FROM claims WHERE status='handover_recorded'").fetchone()[0],
        }
        recent = db.execute(
            "SELECT * FROM reports ORDER BY created_at DESC LIMIT 8"
        ).fetchall()
    return {"counts": counts, "reports": [public_report(row) for row in recent], "demo_data": True}


@app.post("/api/reports")
async def create_report(
    kind: str = Form(...),
    category: str = Form(...),
    location: str = Form(...),
    occurred_at: str = Form(...),
    description: str = Form(...),
    private_clue: str = Form(""),
    photo: UploadFile | None = File(None),
) -> dict[str, str]:
    token, run_token = await save_report(kind, category, location, occurred_at, description, photo, private_clue or None)
    return {"case_token": token, "run_token": run_token, "message": "Report saved. Matching is running."}


@app.post("/api/demo/run")
async def run_demo() -> dict[str, str]:
    image = SEEDS / "green-bottle.png"
    with image.open("rb") as handle:
        photo = UploadFile(filename="fictional-water-bottle.png", file=handle, headers={"content-type": "image/png"})
        token, run_token = await save_report(
            "lost",
            "Bottle",
            "Engineering Atrium",
            (date.today() - timedelta(days=1)).isoformat(),
            "Matte forest-green insulated bottle with a silver carry loop, lost near the engineering atrium yesterday.",
            photo,
            None,
            True,
        )
    return {"case_token": token, "run_token": run_token, "message": "Fictional demo report created."}


@app.get("/api/runs/{run_token}")
async def read_run(run_token: str) -> dict[str, Any]:
    with connect() as db:
        row = db.execute("SELECT * FROM runs WHERE token=?", (run_token,)).fetchone()
    if not row:
        raise HTTPException(404, "Run not found.")
    matches = json.loads(row["result_json"])
    for match in matches:
        found = get_report(match["found_token"])
        if found:
            match["report"] = public_report(found)
    return {"status": row["status"], "matches": matches}


@app.get("/api/runs/{run_token}/events")
async def stream_events(run_token: str) -> StreamingResponse:
    with connect() as db:
        exists = db.execute("SELECT 1 FROM runs WHERE token=?", (run_token,)).fetchone()
    if not exists:
        raise HTTPException(404, "Run not found.")

    async def generate():
        last_seq = 0
        deadline = time.monotonic() + 120
        yield "retry: 1000\n\n"
        while time.monotonic() < deadline:
            with connect() as db:
                rows = db.execute(
                    "SELECT seq,agent,action,status,attempt,detail_json,created_at FROM trace_events WHERE run_token=? AND seq>? ORDER BY seq",
                    (run_token, last_seq),
                ).fetchall()
                state = db.execute("SELECT status FROM runs WHERE token=?", (run_token,)).fetchone()
            for row in rows:
                last_seq = row["seq"]
                event = {
                    "agent": row["agent"], "action": row["action"], "status": row["status"],
                    "attempt": row["attempt"], "detail": json.loads(row["detail_json"]),
                    "created_at": row["created_at"],
                }
                yield "data: " + json.dumps(event) + "\n\n"
            if state and state["status"] in ("complete", "failed") and not rows:
                yield "event: done\ndata: " + json.dumps({"status": state["status"]}) + "\n\n"
                return
            await asyncio.sleep(0.25)
        yield "event: done\ndata: {\"status\":\"timeout\"}\n\n"

    return StreamingResponse(generate(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


def verify_claim(run_token: str, lost_token: str, found_token: str, proof: str) -> tuple[bool, str]:
    lost = get_report(lost_token)
    found = get_report(found_token)
    if not lost or not found or lost["kind"] != "lost" or found["kind"] != "found":
        raise HTTPException(404, "Candidate no longer available.")
    add_trace(run_token, "Ownership Reviewer", "Check private item evidence without revealing the stored clue", "running", 1, {"fields_received": ["claimant evidence"], "stored_clue_sent_to_client": False})
    if not found["private_salt"] or not found["private_digest"]:
        add_trace(run_token, "Ownership Reviewer", "Route missing private clue to staff", "complete", 1, {"decision": "manual review"})
        return False, "The report needs staff review before ownership can be confirmed."
    candidate = hash_clue(proof, found["private_salt"])
    matched = hmac.compare_digest(candidate, found["private_digest"])
    add_trace(
        run_token, "Ownership Reviewer", "Compare salted private evidence and return a safe decision",
        "complete", 1, {"decision": "evidence aligned" if matched else "not verified", "stored_clue_sent_to_client": False},
    )
    return matched, "Evidence aligns. Staff approval is still required." if matched else "We could not verify that detail. Please contact campus staff."


async def submit_claim(lost_token: str, found_token: str, proof: str, demo: bool = False) -> dict[str, str]:
    if len(proof.strip()) < 4 or len(proof) > 300:
        raise HTTPException(400, "Enter one short private item detail.")
    if lost_token == found_token:
        raise HTTPException(400, "Choose a possible match first.")
    lost, found = get_report(lost_token), get_report(found_token)
    if not lost or not found or lost["kind"] != "lost" or found["kind"] != "found":
        raise HTTPException(404, "Candidate no longer available.")
    with connect() as db:
        db.execute(
            """INSERT INTO claim_attempts(lost_token,found_token,attempts) VALUES(?,?,1)
               ON CONFLICT(lost_token,found_token) DO UPDATE SET attempts=attempts+1""",
            (lost_token, found_token),
        )
        tries = db.execute(
            "SELECT attempts FROM claim_attempts WHERE lost_token=? AND found_token=?",
            (lost_token, found_token),
        ).fetchone()[0]
    if tries > 3:
        raise HTTPException(429, "This candidate has reached the demo verification limit. Ask campus staff to review it.")
    run_token = create_run(lost_token, "ownership_review")
    matched, message = verify_claim(run_token, lost_token, found_token, proof)
    claim_token = secrets.token_urlsafe(24)
    status = "verified_waiting_staff" if matched else "not_verified"
    with connect() as db:
        db.execute(
            "INSERT INTO claims(token,lost_token,found_token,run_token,status,created_at) VALUES(?,?,?,?,?,?)",
            (claim_token, lost_token, found_token, run_token, status, now_iso()),
        )
        db.execute("UPDATE runs SET status='complete',result_json='[]',completed_at=? WHERE token=?", (now_iso(), run_token))
    return {
        "claim_token": claim_token,
        "run_token": run_token,
        "status": status,
        "message": message,
        "staff_approval_required": "true",
    }


class ClaimBody(BaseModel):
    lost_token: str
    found_token: str
    private_evidence: str = Field(min_length=4, max_length=300)


@app.post("/api/claims")
async def create_claim(body: ClaimBody) -> dict[str, str]:
    return await submit_claim(body.lost_token, body.found_token, body.private_evidence)


class DemoClaimBody(BaseModel):
    lost_token: str
    found_token: str


@app.post("/api/demo/claim")
async def demo_claim(body: DemoClaimBody) -> dict[str, str]:
    found = get_report(body.found_token)
    if not found or not found["is_demo"] or not found["demo_proof"]:
        raise HTTPException(404, "Fictional guided demo candidate not available.")
    # The fictional owner's response stays server-side and never enters the browser response.
    return await submit_claim(body.lost_token, body.found_token, found["demo_proof"], True)


@app.get("/api/admin/claims")
async def admin_claims() -> list[dict[str, Any]]:
    with connect() as db:
        rows = db.execute(
            """SELECT claims.*, reports.category, reports.location
               FROM claims JOIN reports ON reports.token=claims.found_token
               ORDER BY claims.created_at DESC LIMIT 30"""
        ).fetchall()
    return [{
        "claim_token": row["token"],
        "category": row["category"],
        "location": row["location"],
        "status": row["status"],
        "created_at": row["created_at"],
        "handover_at": row["handover_at"],
    } for row in rows]


class StaffAction(BaseModel):
    claim_token: str
    action: str


@app.post("/api/admin/review")
async def staff_review(body: StaffAction) -> dict[str, str]:
    if body.action not in {"approve", "reject", "handover"}:
        raise HTTPException(400, "Choose approve, reject, or handover.")
    with connect() as db:
        claim = db.execute("SELECT * FROM claims WHERE token=?", (body.claim_token,)).fetchone()
        if not claim:
            raise HTTPException(404, "Claim not found.")
        if body.action == "approve":
            if claim["status"] != "verified_waiting_staff":
                raise HTTPException(409, "Only verified claims can be approved.")
            status = "approved"
            db.execute("UPDATE claims SET status=?,reviewed_at=? WHERE token=?", (status, now_iso(), body.claim_token))
            trace_action = "Approve verified claim; await in-person handover"
            message = "Claim approved. Handover still needs to be recorded by staff."
        elif body.action == "reject":
            if claim["status"] != "verified_waiting_staff":
                raise HTTPException(409, "Only verified pending claims can be rejected.")
            status = "rejected"
            db.execute("UPDATE claims SET status=?,reviewed_at=? WHERE token=?", (status, now_iso(), body.claim_token))
            trace_action = "Reject claim and retain the item"
            message = "Claim rejected. The item remains in staff custody."
        else:
            if claim["status"] != "approved":
                raise HTTPException(409, "Approve the claim before recording handover.")
            status = "handover_recorded"
            db.execute("UPDATE claims SET status=?,handover_at=? WHERE token=?", (status, now_iso(), body.claim_token))
            trace_action = "Record in-person handover history"
            message = "Handover recorded by staff."
        run_token = claim["run_token"]
    add_trace(run_token, "Staff Reviewer", trace_action, "complete", 1, {"status": status, "automatic_release": False})
    return {"status": status, "message": message}


@app.get("/api/trace/recent")
async def recent_trace() -> list[dict[str, Any]]:
    with connect() as db:
        rows = db.execute(
            "SELECT agent,action,status,attempt,detail_json,created_at FROM trace_events ORDER BY seq DESC LIMIT 12"
        ).fetchall()
    return [{
        "agent": row["agent"], "action": row["action"], "status": row["status"],
        "attempt": row["attempt"], "detail": json.loads(row["detail_json"]),
        "created_at": row["created_at"],
    } for row in reversed(rows)]
