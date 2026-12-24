#!/usr/bin/env python3
"""
Consistent Character Image Generator Pipeline
Parses prompts.html, uploads local character reference images,
replaces Face DNA, and generates images via KIE API (nano-banana-2).
"""

import json
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path

import requests
from dotenv import load_dotenv

BASE_DIR = Path(__file__).parent
load_dotenv(BASE_DIR / ".env")

KIE_KEY = os.environ.get("KIE_API_KEY", "")
_KIE_BASE = "https://api.kie.ai/api/v1"
UPLOAD_URL = "https://kieai.redpandaai.co/api/file-stream-upload"

# Directories
CHARACTER_DIR = BASE_DIR / "character-1"
GENERATED_IMAGES_DIR = BASE_DIR / "generated_images"

# Ensure dirs exist
CHARACTER_DIR.mkdir(exist_ok=True)
GENERATED_IMAGES_DIR.mkdir(exist_ok=True)

# Default Face DNA text description if not specified
DEFAULT_FACE_DNA = "a young woman, realistic features, natural soft expression"


def check_env():
    if not KIE_KEY or KIE_KEY == "your_kie_api_key_here":
        print("ERROR: KIE_API_KEY is not set in .env", file=sys.stderr)
        sys.exit(1)


# ══════════════════════════════════════════════════════════════════════════════
# REFERENCE IMAGE UPLOADER & CACHER
# ══════════════════════════════════════════════════════════════════════════════

def upload_reference_images():
    """Upload head and body reference images to KIE and cache URLs."""
    cache_file = CHARACTER_DIR / ".uploaded_urls.json"
    cached_data = {}
    if cache_file.exists():
        try:
            cached_data = json.loads(cache_file.read_text())
        except Exception:
            pass

    headers = {"Authorization": f"Bearer {KIE_KEY}"}
    files_to_upload = {
        "head": CHARACTER_DIR / "df cs headd.jpg",
        "body": CHARACTER_DIR / "df cs body.jpg"
    }

    uploaded_urls = {}
    for key, path in files_to_upload.items():
        if not path.exists():
            print(f"Warning: Character reference image not found at {path}")
            continue

        # Check if already cached
        # Compute size/modified check or just use cache
        stat = path.stat()
        cache_key = f"{path.name}_{stat.st_size}_{stat.st_mtime}"
        if cache_key in cached_data:
            uploaded_urls[key] = cached_data[cache_key]
            continue

        print(f"Uploading local character reference {path.name} to KIE...")
        with open(path, "rb") as f:
            files = {"file": (path.name, f, "image/jpeg")}
            data = {"uploadPath": "images/user-uploads", "fileName": path.name}
            try:
                r = requests.post(UPLOAD_URL, headers=headers, files=files, data=data, timeout=60)
                r.raise_for_status()
                res = r.json()
                if res.get("success") and "data" in res and "downloadUrl" in res["data"]:
                    url = res["data"]["downloadUrl"]
                    uploaded_urls[key] = url
                    cached_data[cache_key] = url
                    print(f"  Successfully uploaded. URL: {url}")
                else:
                    print(f"ERROR uploading {path.name}: {res}", file=sys.stderr)
            except Exception as e:
                print(f"ERROR uploading {path.name}: {e}", file=sys.stderr)

    # Save cache
    try:
        cache_file.write_text(json.dumps(cached_data, indent=2))
    except Exception as e:
        print(f"Warning: Could not save upload cache file: {e}")

    return uploaded_urls


# ══════════════════════════════════════════════════════════════════════════════
# PROMPTS HTML PARSER
# ══════════════════════════════════════════════════════════════════════════════

def parse_prompts():
    """Parse prompts.html and return a list of parsed prompt dictionaries."""
    html_path = BASE_DIR / "prompts.html"
    if not html_path.exists():
        print(f"ERROR: prompts.html not found in {BASE_DIR}", file=sys.stderr)
        sys.exit(1)

    content = html_path.read_text(encoding="utf-8")

    # Regular expression to extract details of each prompt card
    pattern = re.compile(
        r'<div class="prompt-card"\s+data-id="(?P<id>\d+)"\s+data-category="(?P<cat_id>\d+)"\s+data-tool="(?P<tool>[^"]+)">.*?'
        r'<h3 class="prompt-title">(?P<title>[^<]+)</h3>.*?'
        r'<span class="badge badge-cat">(?P<category>[^<]+)</span>.*?'
        r'<div class="prompt-code"\s+id="prompt-raw-\d+">(?P<code>.*?)</div>',
        re.DOTALL
    )

    prompts = []
    for m in pattern.finditer(content):
        d = m.groupdict()
        # Clean HTML tags out of the prompt text
        clean_code = re.sub(r'<[^>]+>', '', d['code']).strip()
        prompts.append({
            "id": int(d["id"]),
            "cat_id": int(d["cat_id"]),
            "tool": d["tool"],
            "title": d["title"].strip(),
            "category": d["category"].strip(),
            "raw_prompt": clean_code
        })

    return prompts


# ══════════════════════════════════════════════════════════════════════════════
# KIE GENERATION PIPELINE
# ══════════════════════════════════════════════════════════════════════════════

def submit_image_generation(prompt, reference_urls):
    """Submit prompt to KIE API and return task ID."""
    headers = {"Authorization": f"Bearer {KIE_KEY}", "Content-Type": "application/json"}
    payload = {
        "model": "nano-banana-2",
        "input": {
            "prompt": prompt,
            "aspect_ratio": "9:16",
            "resolution": "2K",
            "output_format": "jpg",
        },
    }
    if reference_urls:
        payload["input"]["image_input"] = reference_urls

    r = requests.post(f"{_KIE_BASE}/jobs/createTask", headers=headers, json=payload, timeout=30)
    r.raise_for_status()
    res = r.json()
    if "data" not in res or "taskId" not in res["data"]:
        raise RuntimeError(f"Failed to submit task: {res}")
    return res["data"]["taskId"]


def poll_image_generation(task_id, interval=5):
    """Poll the status of the KIE generation task."""
    headers = {"Authorization": f"Bearer {KIE_KEY}"}
    while True:
        r = requests.get(
            f"{_KIE_BASE}/jobs/recordInfo",
            headers=headers,
            params={"taskId": task_id},
            timeout=30,
        )
        r.raise_for_status()
        d = r.json()["data"]
        state = d["state"]
        if state == "success":
            return extract_result_url(d["resultJson"])
        if state == "fail":
            raise RuntimeError(f"KIE generation task failed: {d.get('failMsg', 'unknown')}")
        print(f"    status: {state}...")
        time.sleep(interval)


def extract_result_url(result_json_str):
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
    raise RuntimeError(f"Cannot extract image URL from result: {result}")


def download_file(url, path):
    r = requests.get(url, stream=True, timeout=180)
    r.raise_for_status()
    with open(path, "wb") as f:
        for chunk in r.iter_content(chunk_size=65536):
            f.write(chunk)


def clean_prompt_ages(prompt):
    """Replace specific age numbers (e.g. 24-year-old) with generic 'young adult' terms."""
    prompt = re.sub(r"(?i)\b\d+-year-old\b", "young adult", prompt)
    prompt = re.sub(r"(?i)\b\d+\s+years\s+old\b", "young adult", prompt)
    return prompt


def clean_prompt_body(prompt):
    """Clean up background blur/bokeh terms and force sharp in-focus background with phone realism."""
    # Case-insensitive replacement patterns
    replacements = {
        r"(?i)\bshallow depth of field\b": "deep depth of field, sharp in-focus background",
        r"(?i)\bblurred backdrop\b": "in-focus backdrop",
        r"(?i)\bblurred background\b": "in-focus background",
        r"(?i)\bsoft blurred\b": "sharp in-focus",
        r"(?i)\bout of focus background\b": "sharp in-focus background",
        r"(?i)\bbokeh\b": "sharp focus",
        r"(?i)\bf/[12]\.[028]\b": "f/8",
        # Swap studio and cinematic references for phone realism
        r"(?i)\bcinematic softbox studio lighting\b": "natural daylight, mobile phone snapshot lighting",
        r"(?i)\bcinematic lighting\b": "flat natural light, raw phone picture lighting",
        # Remove camera/genre markers since style prefix handles it
        r"(?i)\bhyperrealistic photo\b\.?": "",
        r"(?i)\bphotorealistic\b\.?": "",
        r"(?i)\bcinematic video\b\.?": "",
    }
    for pattern, repl in replacements.items():
        prompt = re.sub(pattern, repl, prompt)
    
    # Clean up any duplicated dots or leading dots/spaces
    prompt = re.sub(r'\.\s*\.', '.', prompt)
    prompt = prompt.strip().lstrip(" .").strip()
    return prompt


# ══════════════════════════════════════════════════════════════════════════════
# MAIN PROGRAM
# ══════════════════════════════════════════════════════════════════════════════

def main():
    import argparse
    parser = argparse.ArgumentParser(description="Generate consistent character images using prompts from prompts.html")
    parser.add_argument("--list", action="store_true", help="List all prompt categories and exit")
    parser.add_argument("--list-prompts", type=int, metavar="CATEGORY_ID", help="List all prompts in category ID")
    parser.add_argument("--id", type=int, help="Prompt ID to generate")
    parser.add_argument("--dna", type=str, help="Text description to replace [PASTE YOUR FACE DNA HERE]")
    parser.add_argument("--ref-type", choices=["head", "body", "both", "none"], default="both",
                        help="Which reference images to use (default: both)")
    parser.add_argument("--sharp-bg", action="store_true", default=True,
                        help="Modify prompt to keep background sharp and in focus (default: True)")
    parser.add_argument("--no-sharp-bg", dest="sharp_bg", action="store_false",
                        help="Do not modify the prompt to make background sharp")
    args = parser.parse_args()

    check_env()

    # Parse prompt library
    prompts = parse_prompts()
    if not prompts:
        print("ERROR: No prompts found in prompts.html", file=sys.stderr)
        sys.exit(1)

    # 1. Handle --list
    if args.list:
        categories = sorted(list(set((p["cat_id"], p["category"]) for p in prompts)))
        print("\nAvailable Prompt Categories:")
        for cat_id, cat_name in categories:
            count = sum(1 for p in prompts if p["cat_id"] == cat_id)
            print(f"  [{cat_id}] {cat_name} ({count} prompts)")
        print()
        sys.exit(0)

    # 2. Handle --list-prompts
    if args.list_prompts is not None:
        cat_id = args.list_prompts
        matching = [p for p in prompts if p["cat_id"] == cat_id]
        if not matching:
            print(f"No prompts found for Category ID {cat_id}")
            sys.exit(1)
        print(f"\nPrompts in Category: {matching[0]['category']}")
        for p in matching:
            print(f"  #{p['id']:03d} | {p['title']}")
        print()
        sys.exit(0)

    # Upload character references
    urls = upload_reference_images()
    
    # 3. Interactive Mode (if no specific prompt ID is specified)
    selected_prompt = None
    if args.id is None:
        print("\n==============================================")
        print("  Consistent Character Image Generator CLI")
        print("==============================================\n")
        
        # List categories
        categories = sorted(list(set((p["cat_id"], p["category"]) for p in prompts)))
        print("Select a Category:")
        for idx, (cat_id, cat_name) in enumerate(categories, 1):
            count = sum(1 for p in prompts if p["cat_id"] == cat_id)
            print(f"  {idx}. {cat_name} ({count} prompts)")
        
        try:
            choice = input(f"\nEnter category number (1-{len(categories)}): ").strip()
            cat_idx = int(choice) - 1
            if cat_idx < 0 or cat_idx >= len(categories):
                raise ValueError()
            target_cat_id = categories[cat_idx][0]
        except (ValueError, IndexError, KeyboardInterrupt):
            print("Invalid category selection.")
            sys.exit(1)

        # List prompts in category
        matching_prompts = [p for p in prompts if p["cat_id"] == target_cat_id]
        print(f"\nSelect a Prompt from '{categories[cat_idx][1]}':")
        for idx, p in enumerate(matching_prompts, 1):
            print(f"  {idx}. #{p['id']:03d} - {p['title']}")

        try:
            choice = input(f"\nEnter prompt number (1-{len(matching_prompts)}): ").strip()
            prompt_idx = int(choice) - 1
            if prompt_idx < 0 or prompt_idx >= len(matching_prompts):
                raise ValueError()
            selected_prompt = matching_prompts[prompt_idx]
        except (ValueError, IndexError, KeyboardInterrupt):
            print("Invalid prompt selection.")
            sys.exit(1)
    else:
        # Find prompt by ID
        matches = [p for p in prompts if p["id"] == args.id]
        if not matches:
            print(f"ERROR: Prompt with ID {args.id} not found", file=sys.stderr)
            sys.exit(1)
        selected_prompt = matches[0]

    # Handle Face DNA Text
    face_dna = args.dna
    if face_dna is None:
        if args.id is None:
            # Interactive prompt for Face DNA
            prompt_text = f"Enter Face DNA text description (or press Enter to use default: '{DEFAULT_FACE_DNA}'): "
            user_dna = input(prompt_text).strip()
            face_dna = user_dna if user_dna else DEFAULT_FACE_DNA
        else:
            face_dna = DEFAULT_FACE_DNA

    # Determine reference image URLs based on --ref-type
    ref_urls = []
    if args.ref_type == "both":
        if "head" in urls: ref_urls.append(urls["head"])
        if "body" in urls: ref_urls.append(urls["body"])
    elif args.ref_type == "head" and "head" in urls:
        ref_urls.append(urls["head"])
    elif args.ref_type == "body" and "body" in urls:
        ref_urls.append(urls["body"])

    # Build separated prompt text parts
    raw_prompt_text = selected_prompt["raw_prompt"]
    original_prompt_body = raw_prompt_text.replace("[PASTE YOUR FACE DNA HERE]", "").strip().lstrip(".").strip()
    original_prompt_body = clean_prompt_ages(original_prompt_body)
    
    if args.sharp_bg:
        original_prompt_body = clean_prompt_body(original_prompt_body)
        style_prefix = "raw cell phone photo, snapshot."
        style_suffix = "The shot is a raw mobile phone snapshot, shot on iPhone, flat lighting, amateur photograph, real life, the background is completely in focus, sharp and detailed, deep depth of field, f/8 aperture, no background blur."
    else:
        style_prefix = ""
        style_suffix = ""

    # Determine reference spec style part
    style_references = ""
    if len(ref_urls) == 2:
        style_references = "@Image1 is the reference for her head and @Image2 for her body."
    elif len(ref_urls) == 1:
        if args.ref_type == "head" or (args.ref_type == "both" and "head" in urls and "body" not in urls):
            style_references = "@Image1 is the reference for her head."
        else:
            style_references = "@Image1 is the reference for her body."

    # Concatenate final prompt
    prompt_parts = []
    
    # Character dna
    if face_dna:
        char_clean = face_dna.strip().strip(".")
        prompt_parts.append(f"{char_clean}.")
    
    # Style prefix
    if style_prefix:
        prompt_parts.append(style_prefix)
        
    # Original prompt body
    prompt_parts.append(original_prompt_body)
    
    # Style suffix
    if style_suffix:
        prompt_parts.append(style_suffix)
        
    # Style references
    if style_references:
        prompt_parts.append(style_references)

    final_prompt = " ".join(prompt_parts)

    print(f"\nSelected Prompt: #{selected_prompt['id']:03d} | {selected_prompt['title']}")
    print(f"Using Face DNA:   \"{face_dna}\"")
    print(f"Reference images: {len(ref_urls)} uploaded URL(s)")
    print(f"Final Prompt:\n  {final_prompt}\n")

    print("Submitting task to KIE...")
    try:
        task_id = submit_image_generation(final_prompt, ref_urls)
        print(f"Task submitted. Task ID: {task_id}")
        
        print("Polling status...")
        result_url = poll_image_generation(task_id)
        print(f"Generation successful! Image URL: {result_url}")
        
        # Determine filename prefix
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        slug = selected_prompt["title"].lower().replace(" ", "-")
        slug = re.sub(r'[^a-z0-9_-]', '', slug)
        prefix = f"{ts}_prompt_{selected_prompt['id']}_{slug}"
        
        img_dest = GENERATED_IMAGES_DIR / f"{prefix}.jpg"
        json_dest = GENERATED_IMAGES_DIR / f"{prefix}.json"
        
        print(f"Downloading image to {img_dest}...")
        download_file(result_url, img_dest)
        
        # Build character info mapping @Image1 and @Image2
        char_info = {
            "face_dna": face_dna
        }
        if len(ref_urls) == 2:
            char_info["@Image1"] = ref_urls[0]
            char_info["@Image2"] = ref_urls[1]
        elif len(ref_urls) == 1:
            char_info["@Image1"] = ref_urls[0]

        style_info = {
            "prefix": style_prefix.strip(" ."),
            "suffix": style_suffix.strip(" ."),
            "references": style_references.strip(" .")
        }

        prompt_metadata = {
            "prompt_id": selected_prompt["id"],
            "prompt_title": selected_prompt["title"],
            "category": selected_prompt["category"],
            "character": char_info,
            "style": style_info if (style_prefix or style_suffix or style_references) else {},
            "prompt": original_prompt_body,
            "final_prompt": final_prompt,
            "image_input": ref_urls
        }
        
        print(f"Saving final prompt and metadata to {json_dest}...")
        json_dest.write_text(json.dumps(prompt_metadata, indent=2), encoding="utf-8")
        print("Done!\n")

        # Save result JSON for easy script consumption
        result = {
            "prompt_id": selected_prompt["id"],
            "prompt_title": selected_prompt["title"],
            "category": selected_prompt["category"],
            "character": char_info,
            "style": style_info if (style_prefix or style_suffix or style_references) else {},
            "prompt": original_prompt_body,
            "final_prompt": final_prompt,
            "local_file": str(img_dest),
            "prompt_file": str(json_dest),
            "result_url": result_url
        }
        print("---RESULT_JSON---")
        print(json.dumps(result, indent=2))
        print("---END_RESULT---")

    except Exception as e:
        print(f"ERROR during image generation pipeline: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
