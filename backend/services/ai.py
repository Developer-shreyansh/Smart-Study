"""AI provider integration (Gemini -> Groq -> OpenRouter automatic fallback) with local fallback."""
from io import BytesIO
import base64
import logging
import re
import time
from backend.config import settings

logger = logging.getLogger(__name__)
_GROQ_VISION_CACHE: dict[str, tuple[float, list[str]]] = {}
_GROQ_VISION_KEYWORDS = ("qwen3.8", "-vl", "vision", "muse-spark", "pixtral", "llava", "multimodal", "scout", "maverick")
_GROQ_EXCLUDED_KEYWORDS = ("whisper", "tts", "guard", "safeguard", "prompt-guard")
_TUTOR_TIME_BUDGET = 19.0


def _request_timeout(deadline: float, maximum: float) -> float:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("Tutor request time budget exhausted")
    return min(maximum, remaining)


def smalltalk_response(prompt: str) -> str | None:
    normalized = re.sub(r"[^a-z ]", " ", prompt.lower())
    normalized = " ".join(normalized.split())
    greetings = {
        "hi", "hello", "hey", "hiya", "howdy", "good morning", "good afternoon",
        "good evening", "how are you", "how are u", "how r u", "how is it going",
        "hows it going", "what is up", "whats up", "are you there",
    }
    if normalized in greetings:
        return "Hi! I’m here and ready to help. What are you studying today?"
    if normalized in {"thanks", "thank you", "thanks a lot", "thx"}:
        return "You’re welcome! What would you like to work on next?"
    if normalized in {"bye", "goodbye", "see you", "see you later"}:
        return "See you later! Good luck with your studies."
    return None


def local_tutor(prompt: str, passages: list[dict]) -> str:
    """Answer from uploaded material without a network service or API credential."""
    greeting = smalltalk_response(prompt)
    if greeting:
        return greeting
    if not passages:
        return ("I can help with your uploaded documents while the AI provider is offline. Choose a document and ask about its contents; "
                "for general questions or image analysis, check that the server can reach your AI provider and that your key and model are valid.")

    question_terms = set(re.findall(r"[a-zA-Z0-9]{3,}", prompt.lower()))
    sentences = []
    for passage in passages:
        for sentence in re.split(r"(?<=[.!?])\s+|\n+", passage["content"]):
            sentence = " ".join(sentence.split())
            if len(sentence) >= 35:
                score = sum(term in sentence.lower() for term in question_terms)
                if score:
                    sentences.append((score, sentence))
    sentences.sort(key=lambda item: item[0], reverse=True)
    selected = []
    for _, sentence in sentences:
        if sentence not in selected:
            selected.append(sentence)
        if len(selected) == 4:
            break
    if not selected:
        return ("I couldn’t find a passage that matches this question in the selected document. "
                "Try using a key term from the document or ask about another section. I won’t make up a document-based answer.")
    return "Here are the most relevant passages from your document:\n\n" + "\n\n".join(f"• {s}" for s in selected)


def _prepare_image_for_ai(image_bytes: bytes, image_mime: str) -> tuple[bytes, str]:
    """Downscale overly large images in memory before sending them to AI APIs."""
    try:
        from PIL import Image
        with Image.open(BytesIO(image_bytes)) as img:
            max_dim = max(img.size)
            if max_dim <= 1600 and len(image_bytes) <= 2_500_000:
                return image_bytes, image_mime
            if max_dim > 1600:
                scale = 1600 / max_dim
                new_size = (max(1, int(img.width * scale)), max(1, int(img.height * scale)))
                img = img.resize(new_size, Image.Resampling.LANCZOS)
            out = BytesIO()
            if image_mime == "image/png" and len(image_bytes) <= 2_500_000:
                img.save(out, format="PNG", optimize=True)
                return out.getvalue(), "image/png"
            if img.mode not in ("RGB", "L"):
                img = img.convert("RGB")
            img.save(out, format="JPEG", quality=85, optimize=True)
            return out.getvalue(), "image/jpeg"
    except Exception:
        return image_bytes, image_mime


def _build_openai_user_content(user_text: str, image_bytes: bytes | None, image_mime: str | None):
    if not image_bytes or not image_mime:
        return user_text
    encoded = base64.b64encode(image_bytes).decode("ascii")
    return [
        {"type": "text", "text": user_text},
        {"type": "image_url", "image_url": {"url": f"data:{image_mime};base64,{encoded}"}},
    ]


def _discover_groq_vision_models(api_key: str) -> list[str]:
    """Query Groq's /models endpoint (cached for 10m) to find active vision-capable model IDs."""
    now = time.monotonic()
    cached = _GROQ_VISION_CACHE.get(api_key)
    if cached and now - cached[0] < 600:
        return list(cached[1])
    try:
        import requests
        resp = requests.get(
            "https://api.groq.com/openai/v1/models",
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=3,
        )
        resp.raise_for_status()
        models = []
        for item in resp.json().get("data", []):
            mid = str(item.get("id", ""))
            low = mid.lower()
            if not mid or any(bad in low for bad in _GROQ_EXCLUDED_KEYWORDS):
                continue
            if any(good in low for good in _GROQ_VISION_KEYWORDS):
                models.append(mid)
        _GROQ_VISION_CACHE[api_key] = (now, models)
        return list(models)
    except Exception:
        logger.debug("Could not fetch Groq model list", exc_info=True)
        return []


def ask(
    prompt: str,
    context: str = "",
    image_bytes: bytes | None = None,
    image_mime: str | None = None,
) -> tuple[str, bool]:
    deadline = time.monotonic() + _TUTOR_TIME_BUDGET
    user_text = (context + "\n\n" if context else "") + prompt
    prepared_bytes, prepared_mime = (
        _prepare_image_for_ai(image_bytes, image_mime)
        if image_bytes and image_mime
        else (None, None)
    )
    has_image = bool(prepared_bytes and prepared_mime)
    last_error: str | None = None

    # 1. Primary provider: Google Gemini
    if settings.gemini_api_key:
        try:
            from google import genai
            from google.genai import types
            client = genai.Client(
                api_key=settings.gemini_api_key,
                http_options=types.HttpOptions(
                    timeout=int(_request_timeout(deadline, 5) * 1000),
                    retry_options=types.HttpRetryOptions(attempts=1),
                ),
            )
            contents = (
                [types.Part.from_bytes(data=prepared_bytes, mime_type=prepared_mime), user_text]
                if has_image
                else user_text
            )
            response = client.models.generate_content(model=settings.gemini_model, contents=contents)
            if not response.text or not response.text.strip():
                raise ValueError("Gemini returned an empty answer")
            return response.text, True
        except Exception as exc:
            logger.exception("Gemini request failed; checking backup providers")
            status = getattr(exc, "code", None)
            if status == 503:
                last_error = "Gemini is temporarily overloaded (503). Please try again in a minute. Your key and model were accepted."
            elif status == 429:
                last_error = "Gemini’s free-tier rate limit was reached. Wait for the quota to reset, or use offline document help for now."
            elif status in (401, 403):
                last_error = "Gemini rejected the API key. Check that the key is active and belongs to a project with Gemini API access."
            elif status == 404:
                last_error = f"Gemini could not find model ‘{settings.gemini_model}’. Update GEMINI_MODEL to a model enabled for your account."
            else:
                last_error = (
                    f"Gemini could not respond ({type(exc).__name__}). Check the API key, model, quota, and server connection. "
                    "Offline document help is available below."
                )

    # 2. Backup provider: Groq
    if settings.groq_api_key:
        try:
            import requests
            user_content = _build_openai_user_content(user_text, prepared_bytes, prepared_mime)
            groq_models = [settings.groq_model]
            if has_image:
                vision_model = getattr(settings, "groq_vision_model", "qwen/qwen3.8-27b")
                if vision_model:
                    if settings.groq_model == "openai/gpt-oss-20b":
                        groq_models = [vision_model]
                    elif vision_model not in groq_models:
                        groq_models.append(vision_model)

            discovered_added = False
            idx = 0
            while idx < len(groq_models):
                model_name = groq_models[idx]
                try:
                    response = requests.post(
                        "https://api.groq.com/openai/v1/chat/completions",
                        headers={"Authorization": f"Bearer {settings.groq_api_key}", "Content-Type": "application/json"},
                        json={"model": model_name, "messages": [
                            {"role": "system", "content": "You are Smart Study, a clear and encouraging study tutor. If document context or an image is supplied, ground your answer in it and say if it does not contain the answer. When asked for code, provide a complete correct solution and explain it briefly."},
                            {"role": "user", "content": user_content},
                        ]}, timeout=_request_timeout(deadline, 6),
                    )
                    response.raise_for_status()
                    answer = response.json()["choices"][0]["message"]["content"]
                    if not isinstance(answer, str) or not answer.strip():
                        raise ValueError("Groq returned an empty answer")
                    return answer, True
                except Exception as exc:
                    status = getattr(getattr(exc, "response", None), "status_code", None)
                    if has_image and status in (400, 404, 422):
                        if not discovered_added and idx + 1 >= len(groq_models) and deadline - time.monotonic() > 11:
                            discovered_added = True
                            for candidate in _discover_groq_vision_models(settings.groq_api_key):
                                if candidate not in groq_models:
                                    groq_models.append(candidate)
                        if idx + 1 < len(groq_models):
                            logger.warning("Groq model %s rejected image input (status %s); retrying with %s", model_name, status, groq_models[idx + 1])
                            idx += 1
                            continue
                    raise
        except Exception as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            if has_image and status in (400, 404, 422):
                logger.warning("Groq model rejected multimodal image input (status %s)", status)
                last_error = last_error or "The configured Groq model does not support image analysis. Use a vision-capable model or configure Gemini."
            else:
                logger.exception("Groq request failed; checking backup providers")
                if status == 429:
                    last_error = last_error or "Groq’s rate limit or quota was reached. Please wait and try again."
                elif status in (401, 403):
                    last_error = last_error or "Groq rejected the API key. Check that it is active in your Groq account."
                elif status == 503:
                    last_error = last_error or "Groq is temporarily unavailable. Please try again shortly."
                else:
                    last_error = last_error or f"Groq could not respond ({type(exc).__name__}). Check the key, model, and connection."

    # 3. Backup provider: OpenRouter
    if settings.openrouter_api_key:
        try:
            import requests
            user_content = _build_openai_user_content(user_text, prepared_bytes, prepared_mime)
            response = requests.post(
                "https://openrouter.ai/api/v1/chat/completions",
                headers={"Authorization": f"Bearer {settings.openrouter_api_key}", "Content-Type": "application/json", "X-Title": "Smart Study"},
                json={"model": settings.openrouter_model, "messages": [
                    {"role": "system", "content": "You are Smart Study, a clear and encouraging study tutor. If document context or an image is supplied, ground answers only in it and say when it does not contain the answer."},
                    {"role": "user", "content": user_content},
                ]}, timeout=_request_timeout(deadline, 8),
            )
            response.raise_for_status()
            answer = response.json()["choices"][0]["message"]["content"]
            if isinstance(answer, list):
                answer = "\n".join(part.get("text", "") for part in answer if isinstance(part, dict))
            if not isinstance(answer, str) or not answer.strip():
                raise ValueError("OpenRouter returned an empty answer")
            return answer, True
        except Exception as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            if has_image and status in (400, 404, 422):
                logger.warning("OpenRouter model %s rejected multimodal image input (status %s)", settings.openrouter_model, status)
                last_error = last_error or "The configured OpenRouter model does not support image analysis. Use a vision-capable model or configure Gemini."
            else:
                logger.exception("OpenRouter request failed")
                if status == 429:
                    last_error = last_error or "OpenRouter’s free request limit or provider capacity was reached. Please try again later."
                elif status in (401, 403):
                    last_error = last_error or "OpenRouter rejected the key. Check that it is active in your OpenRouter account."
                else:
                    last_error = last_error or f"OpenRouter could not respond ({type(exc).__name__}). Check your connection and free-model availability."

    if last_error:
        return last_error, False
    return local_tutor(prompt, []) if not context else (context, False)


def extract_image_text(image_bytes: bytes, image_mime: str) -> tuple[str, bool]:
    """Use the configured vision AI provider to extract readable text and study notes from an image."""
    prompt = (
        "Extract all readable text, headings, formulas, and equations from this study image accurately. "
        "If the image contains diagrams, charts, tables, or handwritten notes, include a concise, clear "
        "description of those visual elements so a student can search, study, and generate quizzes from it. "
        "Return plain readable text without markdown code fences."
    )
    return ask(prompt, image_bytes=image_bytes, image_mime=image_mime)
