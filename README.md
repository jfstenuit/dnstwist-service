# dnstwist-service

A simple FastAPI-based microservice that queues and runs [dnstwist](https://github.com/elceef/dnstwist) scans for typosquatting domains. It exposes an authenticated web API for submitting and polling scan jobs, and runs the scans using a background worker.

## 🧱 Architecture

This service combines both:

- A **FastAPI web service** (with `/scan`, `/status`, `/results`, `/health`)
- A **background worker** that continuously polls a SQLite database for pending jobs and executes `dnstwist`

These two roles are handled in **the same Python file**, but intended to be run as **two separate processes**:

- `uvicorn api:app` for the web API
- `python api.py` for the worker (when `__name__ == "__main__"`)

---

## 📦 Installation

1. Install dependencies:

```bash
pip install fastapi uvicorn python-dotenv
````

2. Install `dnstwist` (required):

```bash
pip install dnstwist
```

3. Create a `.env` file in the project root:

```env
API_KEY=your_static_api_token
DB_PATH=db/dnstwist_jobs.db
POLL_INTERVAL=5
DNSTWIST_SRC=/path/to/dnstwist/source/tree
```

4. Initialize the database (optional; auto-created at runtime):

```bash
python api.py  # Will init DB and start worker loop
```

---

## 🚀 Running

### Start the API server:

```bash
uvicorn dnstwist-api:app --host 127.0.0.1 --port 8001
```

### Start the background worker (in a separate terminal or process manager):

```bash
python dnstwist-api.py
```

---

## 🔐 Authentication

All API endpoints (except `/health`) require a static `Bearer` token provided in the `.env` file.

---

## 🧪 Example Usage

### Submit a scan

```bash
curl -X POST http://localhost:8001/scan \
  -H "Authorization: Bearer your_static_api_token" \
  -H "Content-Type: application/json" \
  -d '{"domain": "example.com"}'
```

Returns:

```json
{
  "job_id": "123e4567-e89b-12d3-a456-426614174000",
  "status": "submitted"
}
```

### Check scan status

```bash
curl -H "Authorization: Bearer your_static_api_token" \
  http://localhost:8001/scan/123e4567-e89b-12d3-a456-426614174000/status
```

### Get scan results (once complete)

```bash
curl -H "Authorization: Bearer your_static_api_token" \
  http://localhost:8001/scan/123e4567-e89b-12d3-a456-426614174000/results
```

---

## 🐍 Example Python Client

```python
import requests

API_URL = \"http://localhost:8001\"
API_KEY = \"your_static_api_token\"
HEADERS = {\"Authorization\": f\"Bearer {API_KEY}\"}

# Submit scan
domain = \"example.com\"
resp = requests.post(f\"{API_URL}/scan\", json={\"domain\": domain}, headers=HEADERS)
job_id = resp.json()[\"job_id\"]

# Poll status
status = requests.get(f\"{API_URL}/scan/{job_id}/status\", headers=HEADERS).json()
print(\"Status:\", status)

# (Optional) Wait and get results
import time
while True:
    status = requests.get(f\"{API_URL}/scan/{job_id}/status\", headers=HEADERS).json()
    if status[\"status\"] == \"complete\":
        break
    print(\"Waiting...\")
    time.sleep(5)

results = requests.get(f\"{API_URL}/scan/{job_id}/results\", headers=HEADERS).json()
print(\"Results:\", results)
```

---

## ✅ Health Check

```bash
curl http://localhost:8001/health
```

Returns:

```json
{ "status": "ok" }
```
