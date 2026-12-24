# Specification: Consistent Character Image Generator

## Goal
The goal of this tool is to apply user-provided character reference images (e.g., face and body) to various creative prompts from the library in `prompts.html` using the KIE API (`nano-banana-2` model).

## Requirements
1. **User-Provided Character Images**:
   - The user manually provides the character reference images (e.g., in `/character-1/` folder).
   - The application does NOT generate or create these character models/reference images itself.
2. **Character Context Injection**:
   - The application uploads these user-provided reference images to KIE API's temporary storage to get web-accessible URLs.
   - These URLs are passed to the KIE generation tasks via the `image_input` field (first element is the head reference, second is the body reference).
   - In the prompt sent to the API, it specifies that `@Image1` is the reference for her head and `@Image2` is the reference for her body.
3. **Prompt Library Processing**:
   - The application parses prompts from `prompts.html`.
   - It replaces the `[PASTE YOUR FACE DNA HERE]` placeholder with a text description of the character (Face DNA text) provided by the user.
4. **Output Management**:
   - Saves the generated consistent character images to a folder named `generated_images/`.
   - For each generation, it saves:
     - `[[PROMPT_SUMARIZED]].jpg` - The downloaded image.
     - `[[PROMPT_SUMARIZED]].json` - A JSON file containing:
       - `prompt`: The actual prompt fed to the API.
       - `image_input`: The array of reference image URLs (`image_input`).
       - `prompt_id`, `prompt_title`, `category`, `face_dna`.
     - The `[[PROMPT_SUMARIZED]]` filename prefix is a summarized slug of the prompt title (e.g. `natural-light-editorial-portrait`), optionally timestamped to prevent overwriting.
5. **Prompt Styles Adjustments**:
   - Unconditionally replaces specific age values (e.g., `24-year-old`, `26-year-old`) with generic `young adult` terms to generalize the prompt.
   - When running with background sharpness enabled (`--sharp-bg`), it replaces studio/cinematic/blur terms with flat daylight, iPhone snapshot style, and deep depth-of-field rules to enforce raw mobile phone camera realism.
