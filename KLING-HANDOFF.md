# Handoff: add Kling Image 4.0 as an image provider

Written 2026-11-24 from the video-generator-via-api session that added `VIDEO_PROVIDER=KLING` there.

## Goal

Add `IMAGE_PROVIDER=KLING` to `generate_image.py`, next to `KIE` and `ENHANCOR`, with the same interface:
`_kling_submit_image(prompt, reference_url=None)` returns a task id, `_kling_poll_image(task_id)` returns the image URL,
plus a branch in `generate_image()` and in `check_env()`. Nothing else in the pipeline changes.

The same block can later be copied into `../video-generator-via-api/generate_video.py` (its `generate_image()` has the
identical signature), if the user wants Kling images there too.

Every generation is paid. Get the user's yes, with the price, before any real run
(`~/Dropbox/Configs/claude/.claude/guides/paid-generation.md`).

## Key

`KLING_API_KEY` in `.env`, sent as `Authorization: Bearer <key>`. It is an API key from the Kling console, not the
legacy access key / secret key pair (those need a JWT and only work with the legacy `model_name` endpoints).
Check this project's `.env` has it; the key the user added was in `video-generator-via-api/.env`.

## API facts (from kling.ai/document-api, read 2026-11-24)

Base: `https://api-singapore.klingai.com` (replaces `api.klingai.com` for servers outside China).

**Create.** `POST /image-generation/kling-4.0`

```json
{
  "contents": [
    {"type": "prompt", "text": "Keep the character from @ref. ..."},
    {"type": "refer_image", "url": "https://... or raw base64", "id": "ref"}
  ],
  "settings": {"result_type": "single", "n": 1, "resolution": "2k", "aspect_ratio": "9:16"}
}
```

- `contents[].type`: `prompt` (required, not empty) | `refer_image` | `element`. Up to 10 reference images + elements.
- A reference image is used through its `id` in the prompt as `@id`. When `reference_url` is given, add the
  `refer_image` item and make sure the prompt mentions `@ref` (prepend something like
  `Use @ref as the visual reference for characters, style and setting.` if it doesn't).
- Reference image: .jpg/.jpeg/.png, max 30 MB, min 300 px, aspect 2:5 to 5:2. `url` takes a URL or raw Base64.
- `settings.resolution`: `2k` (default) | `4k` | `8k` (no 1k on 4.0).
- `settings.aspect_ratio`: `16:9` | `9:16` | `1:1` | `4:3` | `3:4` | `3:2` | `2:3` | `21:9` | `auto` (default `auto`, so set `9:16`).
- `settings.result_type`: `single` (default) | `series`; `n` 1–9 (single only).
- Optional `options`: `callback_url`, `external_task_id`, `watermark_info: {"enabled": false}` (default false).
- Response: `{"code": 0, "data": {"id": "...", "status": "submitted"}}`. Treat `code != 0` as an error.

**Poll.** `GET /tasks?task_ids=<id>` (comma-separated ids allowed).
- `data` is an **array**; `data[0].status`: `submitted` | `processing` | `succeeded` | `failed` (`message` holds the reason).
- Image URL: the item in `data[0].outputs[]` with `type == "image"`, field `url`. Kling keeps results 30 days,
  so download right away (the existing `save_image()` already does).

This is the same auth, host and `/tasks` query the video provider uses, so `_kling_poll_videos()` in
`../video-generator-via-api/generate_video.py` is a working reference for the polling loop.

## Price (kling.ai/document-api/pricing/base/image, read 2026-11-24)

- Kling Image 4.0: 2K $0.063, 4K $0.094, 8K $0.157 per output image, plus $0.003 per reference image.
- A hook + grid1 + grid2 run at 2K with one reference on the grids: about $0.20.
- Cheaper alternatives: Kling Image 3.0 / 3.0 Omni / O1 at $0.028 per image (1K/2K). They use the older
  flat endpoints (`POST /v1/images/omni-image` with `model_name`, `image_list`, prompt references as `<<<image_1>>>`,
  poll `GET /v1/images/omni-image/{id}`, status `succeed`), so they need different code.

## Verify

1. `py_compile`, then a mocked test of submit + poll (patch `requests.post` / `requests.get`), as done for the
   video provider.
2. One real run only after the user approves the price.
