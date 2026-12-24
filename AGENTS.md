# image-generator-via-api

## Image providers (applies when changing generate_image.py or running it)

- `IMAGE_PROVIDER` in `.env`: `KIE`, `ENHANCOR`, `KLING` or `TEIN`. Keys: `KIE_API_KEY`, `ENHANCOR_API_KEY`, `KLING_API_KEY`, `TEIN_API_KEY`.
- Tein: `TEIN_IMAGE_MODEL` = `gpt-image-2-vip` (default), `seedream-5-5-vip` or `wan-2-5-image-vip`; `TEIN_IMAGE_QUALITY` = `Low` (default), `Medium` or `High`, GPT only. Always 9:16, 2K (Wan has one size, about 1.6 MP, and takes prompts up to 2,000 characters). The submit is sent once and never retried.
- Tein added 2026-12-24 from https://app.tein.ai/docs and checked with fake replies only: no real run yet. Every run costs money (3 images).
