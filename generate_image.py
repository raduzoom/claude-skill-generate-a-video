#!/usr/bin/env python3
"""
AI Image Generation Pipeline
Hook Image → Grid 1 Image → Grid 2 Image

Image providers : KIE | ENHANCOR | KLING | TEIN      (set IMAGE_PROVIDER in .env)
TEIN model      : TEIN_IMAGE_MODEL = gpt-image-2-vip (default) | seedream-5-5-vip | wan-2-5-image-vip
TEIN quality    : TEIN_IMAGE_QUALITY = Low (default) | Medium | High      (GPT Image 2 VIP only)
"""

import json
import os
import re as _re
import random
import sys
import time
import uuid
from datetime import datetime
from pathlib import Path

import requests
from dotenv import load_dotenv

BASE_DIR   = Path(__file__).parent
IDEAS_FILE = BASE_DIR / "image_ideas.txt"
RUNS_DIR   = BASE_DIR / "runs"
IMAGES_DIR = BASE_DIR / "images"

RUNS_DIR.mkdir(exist_ok=True)
IMAGES_DIR.mkdir(exist_ok=True)

load_dotenv(BASE_DIR / ".env")

KIE_KEY      = os.environ.get("KIE_API_KEY", "")
ENHANCOR_KEY = os.environ.get("ENHANCOR_API_KEY", "")
KLING_KEY    = os.environ.get("KLING_API_KEY", "")
TEIN_KEY     = os.environ.get("TEIN_API_KEY", "")

IMAGE_PROVIDER = os.environ.get("IMAGE_PROVIDER", "KIE").upper().strip()

TEIN_IMAGE_MODEL   = os.environ.get("TEIN_IMAGE_MODEL", "gpt-image-2-vip").strip()
TEIN_IMAGE_QUALITY = os.environ.get("TEIN_IMAGE_QUALITY", "Low").strip().capitalize()
TEIN_MODELS        = ("gpt-image-2-vip", "seedream-5-5-vip", "wan-2-5-image-vip")
TEIN_QUALITIES     = ("Low", "Medium", "High")
TEIN_WAN_MAX_CHARS = 2000

POLL_INTERVAL = 5


# ══════════════════════════════════════════════════════════════════════════════
# IMAGE PROVIDERS
# ══════════════════════════════════════════════════════════════════════════════

# ── KIE AI (Nanobanana 2) ──────────────────────────────────────────────────────

_KIE_BASE = "https://api.kie.ai/api/v1"

def _kie_headers():
    return {"Authorization": f"Bearer {KIE_KEY}", "Content-Type": "application/json"}

def _kie_submit_image(prompt, reference_url=None):
    payload = {
        "model": "nano-banana-2",
        "input": {
            "prompt": prompt,
            "aspect_ratio": "9:16",
            "resolution": "2K",
            "output_format": "jpg",
        },
    }
    if reference_url:
        payload["input"]["image_input"] = [reference_url]

    r = requests.post(f"{_KIE_BASE}/jobs/createTask", headers=_kie_headers(), json=payload, timeout=30)
    r.raise_for_status()
    task_id = r.json()["data"]["taskId"]
    print(f"    task: {task_id}")
    return task_id

def _kie_poll_image(task_id):
    while True:
        r = requests.get(
            f"{_KIE_BASE}/jobs/recordInfo",
            headers={"Authorization": f"Bearer {KIE_KEY}"},
            params={"taskId": task_id},
            timeout=30,
        )
        r.raise_for_status()
        d = r.json()["data"]
        state = d["state"]
        if state == "success":
            return _kie_extract_url(d["resultJson"])
        if state == "fail":
            raise RuntimeError(f"[KIE] Image task failed: {d.get('failMsg', 'unknown')}")
        print(f"    status: {state}...")
        time.sleep(POLL_INTERVAL)

def _kie_extract_url(result_json_str):
    result = json.loads(result_json_str)
    if isinstance(result, list) and result:
        item = result[0]
        for key in ("url", "imageUrl", "image_url"):
            if key in item:
                return item[key]
    if isinstance(result, dict):
        if "resultUrls" in result:
            return result["resultUrls"][0]
        if "images" in result:
            return result["images"][0]["url"]
        for key in ("url", "imageUrl", "image_url"):
            if key in result:
                return result[key]
    raise RuntimeError(f"[KIE] Cannot extract image URL from result: {result}")


# ── ENHANCOR (Nano Banana 2 — image) ──────────────────────────────────────────

_ENHANCOR_IMG_BASE = "https://apireq.enhancor.ai/api/nano-banana-2-new/v1"

def _enhancor_headers():
    return {"x-api-key": ENHANCOR_KEY, "Content-Type": "application/json"}

def _enhancor_submit_image(prompt, reference_url=None):
    payload = {
        "prompt": prompt,
        "aspect_ratio": "9:16",
        "resolution": "2K",
        "webhook_url": "https://example.com/webhook",   # required field; we use polling
    }
    if reference_url:
        payload["input_images"] = [reference_url]

    r = requests.post(f"{_ENHANCOR_IMG_BASE}/queue", headers=_enhancor_headers(), json=payload, timeout=30)
    r.raise_for_status()
    data = r.json()
    request_id = data.get("requestId") or data.get("request_id")
    if not request_id:
        raise RuntimeError(f"[ENHANCOR IMG] No requestId in response: {data}")
    print(f"    task: {request_id}")
    return request_id

def _enhancor_poll_image(request_id):
    while True:
        r = requests.post(
            f"{_ENHANCOR_IMG_BASE}/status",
            headers=_enhancor_headers(),
            json={"request_id": request_id},
            timeout=30,
        )
        r.raise_for_status()
        d = r.json()
        status = d.get("status", "PENDING")
        if status == "COMPLETED":
            return d["result"]
        if status == "FAILED":
            raise RuntimeError(f"[ENHANCOR IMG] Image task failed: {d.get('error', 'unknown')}")
        print(f"    status: {status}...")
        time.sleep(POLL_INTERVAL)


# ── KLING (Image 4.0 — official API) ──────────────────────────────────────────
# Auth   : Authorization: Bearer <KLING_API_KEY>
# Submit : POST /image-generation/kling-4.0  {contents, settings}  →  data.id
# Poll   : GET /tasks?task_ids=<id>  →  data[0] with status submitted|processing|succeeded|failed
# The reference image is referred to in the prompt as @ref.
# Pricing (Nov 2026): $0.063 per 2K image + $0.003 per reference image.

_KLING_BASE = "https://api-singapore.klingai.com"

def _kling_headers():
    return {"Authorization": f"Bearer {KLING_KEY}", "Content-Type": "application/json"}

def _kling_submit_image(prompt, reference_url=None):
    if reference_url and "@ref" not in prompt:
        prompt = f"Use @ref as the visual reference for characters, style and setting. {prompt}"
    contents = [{"type": "prompt", "text": prompt}]
    if reference_url:
        contents.append({"type": "refer_image", "url": reference_url, "id": "ref"})
    payload = {
        "contents": contents,
        "settings": {"result_type": "single", "n": 1, "resolution": "2k", "aspect_ratio": "9:16"},
    }
    r = requests.post(f"{_KLING_BASE}/image-generation/kling-4.0", headers=_kling_headers(), json=payload, timeout=60)
    data = r.json() if r.content else {}
    if not r.ok or data.get("code") != 0:
        raise RuntimeError(f"[KLING IMG] {r.status_code} submitting image: {r.text}")
    task_id = data["data"]["id"]
    print(f"    task: {task_id}")
    return task_id

def _kling_poll_image(task_id):
    while True:
        r = requests.get(
            f"{_KLING_BASE}/tasks",
            headers=_kling_headers(),
            params={"task_ids": task_id},
            timeout=30,
        )
        r.raise_for_status()
        t = r.json()["data"][0]
        status = t.get("status", "submitted")
        if status == "succeeded":
            return next(o["url"] for o in t["outputs"] if o["type"] == "image")
        if status == "failed":
            raise RuntimeError(f"[KLING IMG] Image task failed: {t.get('message', 'unknown')}")
        print(f"    status: {status}...")
        time.sleep(POLL_INTERVAL)


# ── TEIN (GPT Image 2 VIP / Seedream 5.5 VIP / Wan 2.5 Image VIP) ─────────────
# Docs   : https://app.tein.ai/docs (read 2026-12-24)
# Submit : POST /v1/generate  →  202 {id}.  Sent once: it is the paid call.
# Poll   : GET /v1/jobs/<id>  →  status queued|running|succeeded|failed|expired|cancelled
# Price per image at the 2K used here: GPT Low $0.012, Medium/High $0.0385; Seedream $0.0206; Wan $0.0307 (one size).

_TEIN_BASE = "https://api.tein.ai/v1"

def _tein_headers():
    return {"Authorization": f"Bearer {TEIN_KEY}", "Content-Type": "application/json"}

def _tein_payload(prompt, reference_url=None):
    images = [reference_url] if reference_url else []
    payload = {"model": TEIN_IMAGE_MODEL, "prompt": prompt, "idempotency_key": str(uuid.uuid4())}
    if TEIN_IMAGE_MODEL == "gpt-image-2-vip":
        payload.update(endpoint="dynamic", aspect_ratio="9:16", resolution="2K",
                       image_quality=TEIN_IMAGE_QUALITY, n=1, output_format="png")
        if images:
            payload["input_images"] = images
        return payload
    if TEIN_IMAGE_MODEL == "seedream-5-5-vip":
        payload.update(mode="image_to_image" if images else "text_to_image",
                       aspect_ratio="9:16", resolution="2K", output_format="png")
    else:
        if len(prompt) > TEIN_WAN_MAX_CHARS:
            raise RuntimeError(f"[TEIN IMG] Wan 2.5 Image takes up to {TEIN_WAN_MAX_CHARS} characters; this prompt has {len(prompt)}")
        payload.update(aspect_ratio="9:16", n=1, prompt_expansion=False)
    if images:
        payload["images"] = images
    return payload

def _tein_submit_image(prompt, reference_url=None):
    payload = _tein_payload(prompt, reference_url)
    r = requests.post(f"{_TEIN_BASE}/generate", headers=_tein_headers(), json=payload, timeout=60,
                      allow_redirects=False)
    if r.status_code != 202:
        raise RuntimeError(f"[TEIN IMG] {r.status_code} submitting image: {r.text}")
    task_id = r.json()["id"]
    print(f"    task: {task_id}")
    return task_id

def _tein_poll_image(task_id):
    while True:
        r = requests.get(f"{_TEIN_BASE}/jobs/{task_id}", headers=_tein_headers(), timeout=30,
                         allow_redirects=False)
        r.raise_for_status()
        d = r.json()
        status = d.get("status", "queued")
        if status == "succeeded":
            return d["data"][0]["url"]
        if status in ("failed", "expired", "cancelled"):
            error = d.get("error") or {}
            message = error.get("message", "unknown") if isinstance(error, dict) else error
            raise RuntimeError(f"[TEIN IMG] Image task {status}: {message}")
        print(f"    status: {status}...")
        time.sleep(POLL_INTERVAL)


# ── Provider router (images) ───────────────────────────────────────────────────

def generate_image(prompt, reference_url=None):
    """Submit an image generation job and wait for the result URL."""
    if IMAGE_PROVIDER == "KIE":
        task_id = _kie_submit_image(prompt, reference_url)
        return _kie_poll_image(task_id)
    elif IMAGE_PROVIDER == "ENHANCOR":
        task_id = _enhancor_submit_image(prompt, reference_url)
        return _enhancor_poll_image(task_id)
    elif IMAGE_PROVIDER == "KLING":
        task_id = _kling_submit_image(prompt, reference_url)
        return _kling_poll_image(task_id)
    elif IMAGE_PROVIDER == "TEIN":
        task_id = _tein_submit_image(prompt, reference_url)
        return _tein_poll_image(task_id)
    else:
        raise ValueError(f"Unknown IMAGE_PROVIDER: '{IMAGE_PROVIDER}'. Options: KIE | ENHANCOR | KLING | TEIN")


# ══════════════════════════════════════════════════════════════════════════════
# FILE UTILITIES
# ══════════════════════════════════════════════════════════════════════════════

def download_file(url, path):
    r = requests.get(url, stream=True, timeout=180)
    r.raise_for_status()
    with open(path, "wb") as f:
        for chunk in r.iter_content(chunk_size=65536):
            f.write(chunk)


def save_image(url, img_dir, label):
    """Download image URL to img_dir/<label>.jpg and return the local path."""
    ext = "jpg" if any(x in url.lower() for x in ("jpg", "jpeg")) else "png"
    dest = img_dir / f"{label}.{ext}"
    download_file(url, dest)
    return dest


# ══════════════════════════════════════════════════════════════════════════════
# IDEAS FILE PARSER
# ══════════════════════════════════════════════════════════════════════════════

_FIELD_RE = _re.compile(r'^([a-z][a-z0-9_]*)\s*=\s*(.*)')
PLACEHOLDER_NAME = "Example Idea Name"


def parse_ideas_file(path):
    """Parse [IDEA] / field = value / [END IDEA] format into a list of dicts."""
    ideas = []
    current = None
    current_field = None
    current_lines = []

    def flush_field():
        if current_field is None or current is None:
            return
        text = "\n".join(current_lines).strip()
        if current_field == "title_examples":
            current[current_field] = [l.strip() for l in text.splitlines() if l.strip()]
        else:
            current[current_field] = text

    def flush_idea():
        flush_field()
        if current is None:
            return
        name = current.get("name", "").strip()
        if name and name != PLACEHOLDER_NAME:
            ideas.append(dict(current))

    with open(path) as f:
        for raw in f:
            line = raw.rstrip("\n")
            stripped = line.strip()

            if stripped.startswith("#"):
                continue

            if stripped == "[IDEA]":
                if current is not None:
                    flush_idea()
                current = {}
                current_field = None
                current_lines = []
                continue

            if stripped == "[END IDEA]":
                flush_idea()
                current = None
                current_field = None
                current_lines = []
                continue

            if current is None:
                continue

            m = _FIELD_RE.match(stripped)
            if m:
                flush_field()
                current_field = m.group(1)
                first = m.group(2).strip()
                current_lines = [first] if first else []
                continue

            if current_field is not None:
                current_lines.append(line)

    if current is not None:
        flush_idea()

    return ideas


# ══════════════════════════════════════════════════════════════════════════════
# RUN DOCUMENT
# ══════════════════════════════════════════════════════════════════════════════

def save_run_doc(run_file, idea, images):
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    lines = [
        f"RUN DATE:        {ts}",
        f"IDEA:            {idea['name']}",
        f"IMAGE PROVIDER:  {IMAGE_PROVIDER}",
        "",
        "=== PROMPTS USED ===",
        "",
        "HOOK IMAGE PROMPT:",
        idea["hook_image_prompt"].strip(),
        "",
        "GRID 1 IMAGE PROMPT:",
        idea["grid1_image_prompt"].strip(),
        "",
        "GRID 2 IMAGE PROMPT:",
        idea["grid2_image_prompt"].strip(),
        "",
        "=== GENERATED ASSETS ===",
        "",
        f"Hook Image:   {images['hook']}",
        f"Grid 1 Image: {images['grid1']}",
        f"Grid 2 Image: {images['grid2']}",
    ]
    run_file.write_text("\n".join(lines))


# ══════════════════════════════════════════════════════════════════════════════
# STARTUP CHECKS
# ══════════════════════════════════════════════════════════════════════════════

def check_env():
    errors = []

    if IMAGE_PROVIDER == "KIE":
        if not KIE_KEY or KIE_KEY == "your_kie_api_key_here":
            errors.append("KIE_API_KEY is not set in .env")
    elif IMAGE_PROVIDER == "ENHANCOR":
        if not ENHANCOR_KEY or ENHANCOR_KEY == "your_enhancor_api_key_here":
            errors.append("ENHANCOR_API_KEY is not set in .env")
    elif IMAGE_PROVIDER == "KLING":
        if not KLING_KEY:
            errors.append("KLING_API_KEY is not set in .env")
    elif IMAGE_PROVIDER == "TEIN":
        if not TEIN_KEY:
            errors.append("TEIN_API_KEY is not set in .env")
        if TEIN_IMAGE_MODEL not in TEIN_MODELS:
            errors.append(f"TEIN_IMAGE_MODEL='{TEIN_IMAGE_MODEL}' is not valid. Options: {' | '.join(TEIN_MODELS)}")
        if TEIN_IMAGE_QUALITY not in TEIN_QUALITIES:
            errors.append(f"TEIN_IMAGE_QUALITY='{TEIN_IMAGE_QUALITY}' is not valid. Options: {' | '.join(TEIN_QUALITIES)}")
    else:
        errors.append(f"IMAGE_PROVIDER='{IMAGE_PROVIDER}' is not valid. Options: KIE | ENHANCOR | KLING | TEIN")

    if errors:
        for e in errors:
            print(f"ERROR: {e}", file=sys.stderr)
        sys.exit(1)


# ══════════════════════════════════════════════════════════════════════════════
# MAIN
# ══════════════════════════════════════════════════════════════════════════════

def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--idea", default=None, help="Partial idea name to select (case-insensitive). Omit for random.")
    args = parser.parse_args()

    check_env()

    ideas = parse_ideas_file(IDEAS_FILE)
    if not ideas:
        print("ERROR: No ideas found in image_ideas.txt (add your own ideas first)", file=sys.stderr)
        sys.exit(1)

    if args.idea:
        query = args.idea.lower()
        matches = [i for i in ideas if query in i["name"].lower()]
        if not matches:
            names = ", ".join(f'"{i["name"]}"' for i in ideas)
            print(f"ERROR: No idea matching '{args.idea}'. Available: {names}", file=sys.stderr)
            sys.exit(1)
        idea = matches[0]
    else:
        idea = random.choice(ideas)

    ts   = datetime.now().strftime("%Y%m%d_%H%M%S")
    slug = idea["name"].lower().replace(" ", "-")

    print(f"\n{'='*60}")
    print(f"  Idea:           {idea['name']}")
    print(f"  Image provider: {IMAGE_PROVIDER}")
    print(f"{'='*60}\n")

    # ── Images ──────────────────────────────────────────────────────────────────
    img_dir = IMAGES_DIR / f"{ts}_{slug}"
    img_dir.mkdir(parents=True, exist_ok=True)

    print("[1/3] Generating Hook Image...")
    hook_img = generate_image(idea["hook_image_prompt"])
    hook_path = save_image(hook_img, img_dir, "hook")
    print(f"    -> {hook_img}")
    print(f"    saved: {hook_path}\n")

    print("[2/3] Generating Grid 1 Image  (reference: hook)...")
    grid1_img = generate_image(idea["grid1_image_prompt"], reference_url=hook_img)
    grid1_path = save_image(grid1_img, img_dir, "grid1")
    print(f"    -> {grid1_img}")
    print(f"    saved: {grid1_path}\n")

    print("[3/3] Generating Grid 2 Image  (reference: grid 1)...")
    grid2_img = generate_image(idea["grid2_image_prompt"], reference_url=grid1_img)
    grid2_path = save_image(grid2_img, img_dir, "grid2")
    print(f"    -> {grid2_img}")
    print(f"    saved: {grid2_path}\n")

    # Save URLs for reference
    (img_dir / "urls.txt").write_text(
        f"hook={hook_img}\ngrid1={grid1_img}\ngrid2={grid2_img}\n"
    )
    print(f"  Images saved to: {img_dir}\n")

    # ── Save run document ──
    run_file = RUNS_DIR / f"{ts}_{slug}.txt"
    save_run_doc(
        run_file, idea,
        images={"hook": hook_img, "grid1": grid1_img, "grid2": grid2_img}
    )

    # ── Output JSON for parent script/agent to parse ──
    result = {
        "idea_name":      idea["name"],
        "title_examples": idea.get("title_examples", []),
        "run_file":       str(run_file),
        "image_provider": IMAGE_PROVIDER,
        "hook_image":     str(hook_path),
        "grid1_image":    str(grid1_path),
        "grid2_image":    str(grid2_path)
    }
    print("---RESULT_JSON---")
    print(json.dumps(result, indent=2))
    print("---END_RESULT---")


if __name__ == "__main__":
    main()
