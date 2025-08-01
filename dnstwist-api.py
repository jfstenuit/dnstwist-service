from fastapi import FastAPI, HTTPException, Request, Header
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from typing import Optional
import sqlite3
import uuid
import datetime
import sys
import os
import subprocess
import time
import json
import queue
from dotenv import load_dotenv

# Load environment variables
load_dotenv()
API_KEY = os.getenv("API_KEY")
DB_PATH = os.getenv("DB_PATH", "dnstwist_jobs.db")
POLL_INTERVAL = int(os.getenv("POLL_INTERVAL", 5))  # seconds
THREADS = int(os.getenv("THREADS", 4))

sys.path.insert(0, os.getenv("DNSTWIST_SRC", "/opt/dnstwist"))
import dnstwist

app = FastAPI()

# Database setup
def init_db():
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY,
                domain TEXT NOT NULL,
                status TEXT NOT NULL,
                submitted_at TEXT NOT NULL,
                completed_at TEXT,
                result TEXT
            )
        """)

init_db()

# Pydantic model for input
class ScanRequest(BaseModel):
    domain: str

# Helper to verify Bearer auth
def verify_auth(authorization: Optional[str]) -> bool:
    if not authorization:
        return False
    scheme, _, token = authorization.partition(" ")
    return scheme.lower() == "bearer" and token == API_KEY

@app.middleware("http")
async def authenticate_request(request: Request, call_next):
    if request.url.path.startswith("/health"):
        return await call_next(request)

    auth = request.headers.get("Authorization")
    if not verify_auth(auth):
        return JSONResponse(status_code=401, content={"detail": "Unauthorized"})
    return await call_next(request)

@app.post("/scan")
def submit_scan(scan_request: ScanRequest):
    job_id = str(uuid.uuid4())
    now = datetime.datetime.utcnow().isoformat()
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("""
            INSERT INTO jobs (id, domain, status, submitted_at) VALUES (?, ?, ?, ?)
        """, (job_id, scan_request.domain, "pending", now))
    return {"job_id": job_id, "status": "submitted"}

@app.get("/scan/{job_id}/status")
def get_status(job_id: str):
    with sqlite3.connect(DB_PATH) as conn:
        row = conn.execute("SELECT status, submitted_at, completed_at FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Job not found")
        return {
            "job_id": job_id,
            "status": row[0],
            "submitted_at": row[1],
            "completed_at": row[2]
        }

@app.get("/scan/{job_id}/results")
def get_results(job_id: str):
    with sqlite3.connect(DB_PATH) as conn:
        row = conn.execute("SELECT status, result FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Job not found")
        status, result = row
        if status != "complete":
            raise HTTPException(status_code=202, detail="Scan not complete yet")
        try:
            structured_result = json.loads(result)
        except json.JSONDecodeError:
            raise HTTPException(status_code=500, detail="Stored result is not valid JSON")
        return {"job_id": job_id, "result": structured_result}

@app.get("/health")
def health_check():
    return {"status": "ok"}

# ---- Worker Loop ----
def run_worker():
    print("[WORKER] Starting dnstwist worker loop...")

    while True:
        with sqlite3.connect(DB_PATH) as conn:
            row = conn.execute("SELECT id, domain FROM jobs WHERE status = 'pending' ORDER BY submitted_at LIMIT 1").fetchone()
            if row:
                job_id, domain = row
                print(f"[WORKER] Processing job {job_id} for domain {domain}")
                conn.execute("UPDATE jobs SET status = 'running' WHERE id = ?", (job_id,))
                conn.commit()
                try:
                    url = dnstwist.UrlParser(domain)
                    fuzzer = dnstwist.Fuzzer(url.domain)
                    fuzzer.generate()

                    # Perform scan using internal scanner logic
                    jobs = queue.Queue()
                    for d in fuzzer.domains:
                        jobs.put(d)

                    threads = []
                    for _ in range(THREADS):  # From env or default
                        scanner = dnstwist.Scanner(jobs)
                        scanner.option_extdns = dnstwist.MODULE_DNSPYTHON
                        scanner.option_geoip = dnstwist.MODULE_GEOIP
                        scanner.start()
                        threads.append(scanner)

                    for t in threads:
                        t.join()

                    # Get results
                    results = fuzzer.permutations(registered=True)
                    output = dnstwist.Format(results).json() # JSON as string

                    now = datetime.datetime.utcnow().isoformat()
                    conn.execute("""
                        UPDATE jobs
                        SET status = ?, completed_at = ?, result = ?
                        WHERE id = ?
                    """, ("complete", now, output, job_id))
                    print(f"[WORKER] Completed job {job_id}")

                except Exception as e:
                    print(f"[WORKER] Error processing job {job_id}: {e}")
                    conn.execute("UPDATE jobs SET status = 'error', result = ? WHERE id = ?", (str(e), job_id))
                conn.commit()
            else:
                time.sleep(POLL_INTERVAL)

if __name__ == "__main__":
    run_worker()
