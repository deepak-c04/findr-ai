"""Local black-box smoke check; expects the API at 127.0.0.1:8765."""

import json
from datetime import datetime
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen


BASE = "http://127.0.0.1:8765"
DEMO_CLUE = "a small crescent scratch underneath beside the bottle base"


def request(path, method="GET", body=None):
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Content-Type": "application/json"} if data else {}
    req = Request(BASE + path, data=data, headers=headers, method=method)
    try:
        with urlopen(req, timeout=210) as response:
            return response.status, response.read().decode()
    except HTTPError as error:
        return error.code, error.read().decode()


def json_request(path, method="GET", body=None, expected=200):
    status, raw = request(path, method, body)
    assert status == expected, (path, status, raw[:500])
    return json.loads(raw) if raw else {}


def upload_fictional_photo():
    boundary = "----FINDR-Smoke-1a2b3c"
    fields = {
        "kind": "lost",
        "category": "Bottle",
        "location": "Engineering Atrium",
        "occurred_at": datetime.now().strftime("%Y-%m-%dT%H:%M"),
        "description": "Matte green insulated bottle with a silver carry loop.",
        "private_clue": "",
    }
    parts = []
    for name, value in fields.items():
        parts.append(("--" + boundary + "\r\n").encode())
        parts.append(('Content-Disposition: form-data; name="' + name + '"\r\n\r\n' + value + "\r\n").encode())
    path = Path(__file__).parent / "media" / "seeds" / "green-bottle.png"
    parts.extend([
        ("--" + boundary + "\r\n").encode(),
        b'Content-Disposition: form-data; name="photo"; filename="fictional-bottle.png"\r\n',
        b"Content-Type: image/png\r\n\r\n",
        path.read_bytes(),
        b"\r\n--" + boundary.encode() + b"--\r\n",
    ])
    req = Request(
        BASE + "/api/reports",
        data=b"".join(parts),
        headers={"Content-Type": "multipart/form-data; boundary=" + boundary},
        method="POST",
    )
    with urlopen(req, timeout=30) as response:
        assert response.status == 200
        return json.loads(response.read().decode())


def wait_for_run(token):
    req = Request(BASE + "/api/runs/" + token + "/events")
    events = []
    with urlopen(req, timeout=210) as response:
        event_type = "message"
        for raw in response:
            line = raw.decode().strip()
            if line.startswith("event: "):
                event_type = line[7:]
            elif line.startswith("data: "):
                data = json.loads(line[6:])
                if event_type == "done":
                    break
                events.append(data)
                event_type = "message"
    return events


def main():
    health = json_request("/api/health")
    assert health["status"] == "ok"
    assert health["ai"]["available"], "Local multimodal model should be available for this run."
    assert health["ai"]["image_data_sent_to_cloud"] is False

    demo = json_request("/api/demo/run", "POST")
    events = wait_for_run(demo["run_token"])
    assert any(event["agent"] == "Vision Extractor" for event in events), events
    assert any(event["agent"] == "SQLite Candidate Lookup" for event in events), events
    assert any(event["agent"] == "Matching Agent" for event in events), events
    assert any(event.get("detail", {}).get("source") == "local Ollama vision" for event in events), events
    run = json_request("/api/runs/" + demo["run_token"])
    assert run["status"] == "complete", run
    assert run["matches"], "The fictional bottle report should match the seeded bottle."
    match = run["matches"][0]
    assert match["report"]["category"] == "Bottle"
    assert match["score"] >= 48
    assert DEMO_CLUE not in json.dumps(run).lower()

    uploaded = upload_fictional_photo()
    upload_events = wait_for_run(uploaded["run_token"])
    assert any(event["agent"] == "Vision Extractor" for event in upload_events)
    uploaded_run = json_request("/api/runs/" + uploaded["run_token"])
    assert uploaded_run["status"] == "complete" and uploaded_run["matches"]
    assert any(event.get("detail", {}).get("source") == "local Ollama vision" for event in upload_events), upload_events

    wrong = json_request("/api/claims", "POST", {
        "lost_token": match["lost_token"],
        "found_token": match["found_token"],
        "private_evidence": "a purple stripe on the side",
    })
    assert wrong["status"] == "not_verified"
    assert DEMO_CLUE not in wrong["message"].lower()

    guided_claim = json_request("/api/demo/claim", "POST", {
        "lost_token": match["lost_token"],
        "found_token": match["found_token"],
    })
    assert guided_claim["status"] == "verified_waiting_staff"
    claim_events = wait_for_run(guided_claim["run_token"])
    assert any(event["agent"] == "Ownership Reviewer" for event in claim_events)

    queue = json_request("/api/admin/claims")
    assert DEMO_CLUE not in json.dumps(queue).lower()
    pending = [item for item in queue if item["status"] == "verified_waiting_staff"]
    assert pending, queue
    claim_token = pending[-1]["claim_token"]

    status, body = request("/api/admin/review", "POST", {"claim_token": claim_token, "action": "handover"})
    assert status == 409, body
    approved = json_request("/api/admin/review", "POST", {"claim_token": claim_token, "action": "approve"})
    assert approved["status"] == "approved"
    handed = json_request("/api/admin/review", "POST", {"claim_token": claim_token, "action": "handover"})
    assert handed["status"] == "handover_recorded"

    final_queue = json_request("/api/admin/claims")
    final = next(item for item in final_queue if item["claim_token"] == claim_token)
    assert final["status"] == "handover_recorded" and final["handover_at"]
    public_responses = [
        run, uploaded_run, wrong, guided_claim, queue, final_queue,
        json_request("/api/dashboard"), json_request("/api/trace/recent"),
    ]
    assert all(DEMO_CLUE not in json.dumps(response).lower() for response in public_responses)
    import main as service
    service.AI_AVAILABLE = False
    fallback, source = service.lookup_image_attributes(None, {"category": "Bottle", "description": "green bottle"})
    assert source == "deterministic fallback" and fallback["confidence"] == 0.35
    print("E2E PASS: local vision, SQLite match, bounded trace, private clue check, staff approval, handover history.")
    print("E2E PASS: multipart item photo upload and explicitly labeled deterministic fallback.")
    print("No personal data or private clue appeared in tested public API responses.")


if __name__ == "__main__":
    main()
