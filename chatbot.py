
import os
import re
import json
from dotenv import load_dotenv

load_dotenv()

# ==========================================
# CONFIGURATION
# ==========================================

# Provider order is configurable. OpenRouter is locked to its free router.
MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b").strip()
VISION_MODEL = os.getenv("GROQ_VISION_MODEL", "qwen/qwen3.8-27b").strip()
# Gemini 2.5 Flash access was restricted and is unavailable to new projects
# as of 2026-12-01. Also correct the invalid gemini-3.5-flash value suggested
# by an earlier patch. Migrate known legacy values from existing .env files.
_GEMINI_MODEL_MIGRATIONS = {
    "gemini-2.5-flash": "gemini-3.8-flash",
    "gemini-3.5-flash": "gemini-3.8-flash",
}


def _gemini_model_from_env(variable_name):
    configured = os.getenv(variable_name, "gemini-3.8-flash").strip()
    return _GEMINI_MODEL_MIGRATIONS.get(configured.lower(), configured)


PROVIDERS = {
    "groq": {"key": "GROQ_API_KEY", "base_url": "https://api.groq.com/openai/v1", "model": MODEL, "vision_model": VISION_MODEL},
    "gemini": {"key": "GEMINI_API_KEY", "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/", "model": _gemini_model_from_env("GEMINI_MODEL"), "vision_model": _gemini_model_from_env("GEMINI_VISION_MODEL")},
    "openrouter": {"key": "OPENROUTER_API_KEY", "base_url": "https://openrouter.ai/api/v1", "model": "openrouter/free", "vision_model": "openrouter/free"},
}
PROVIDER_ORDER = ["groq", "openrouter", "gemini"]  # Fixed user-approved priority


def _configured_providers():
    return [name for name in PROVIDER_ORDER if os.getenv(PROVIDERS[name]["key"], "").strip()]


def _provider_client(name):
    from openai import OpenAI
    cfg = PROVIDERS[name]
    return OpenAI(api_key=os.getenv(cfg["key"], "").strip(), base_url=cfg["base_url"], timeout=90.0, max_retries=0)


def _provider_completion_with_metadata(messages, *, temperature=0.4, max_tokens=2000, vision=False):
    """Return non-empty user-facing text and exact provider/model attribution."""
    available = _configured_providers()
    if not available:
        raise RuntimeError("No AI provider key configured in .env.")

    errors = []
    for name in available:
        cfg = PROVIDERS[name]
        model = cfg["vision_model"] if vision else cfg["model"]
        if not model:
            errors.append(f"{name}: model is not configured for this request")
            continue

        try:
            request_options = {
                "model": model,
                "messages": messages,
                "temperature": temperature,
            }

            # Keep provider-specific fields out of the SDK's top-level keyword
            # arguments. OpenAI's Python SDK validates top-level parameters;
            # extra_body safely forwards provider extensions in the JSON body.
            if name == "groq" and model.startswith("openai/gpt-oss-"):
                request_options["max_completion_tokens"] = max(512, max_tokens)
                request_options["extra_body"] = {
                    "include_reasoning": False,
                    "reasoning_effort": "low",
                }
            else:
                request_options["max_tokens"] = max_tokens

            # OpenRouter-specific routing belongs in extra_body, not as a
            # direct `provider=` argument to chat.completions.create().
            if name == "openrouter":
                request_options["extra_body"] = {
                    "provider": {"allow_fallbacks": True}
                }

            response = _provider_client(name).chat.completions.create(**request_options)
            choices = getattr(response, "choices", None) or []
            if not choices:
                raise RuntimeError("Provider returned no completion choices")

            choice = choices[0]
            message = getattr(choice, "message", None)
            answer = getattr(message, "content", None)

            # Handle string content and OpenAI-compatible content-part arrays.
            if isinstance(answer, list):
                parts = []
                for part in answer:
                    part_text = part.get("text") if isinstance(part, dict) else getattr(part, "text", None)
                    if isinstance(part_text, str) and part_text.strip():
                        parts.append(part_text)
                answer = " ".join(parts)

            if isinstance(answer, str) and answer.strip():
                print(f"Pearl AI provider used: {name} ({model})")
                return answer.strip(), {"provider": name, "model": model}

            finish_reason = getattr(choice, "finish_reason", None)
            usage = getattr(response, "usage", None)
            completion_details = getattr(usage, "completion_tokens_details", None)
            reasoning_tokens = getattr(completion_details, "reasoning_tokens", None)
            details = []
            if finish_reason:
                details.append(f"finish_reason={finish_reason}")
            if reasoning_tokens is not None:
                details.append(f"reasoning_tokens={reasoning_tokens}")
            suffix = f" ({', '.join(details)})" if details else ""
            raise RuntimeError("Provider returned empty final text" + suffix)

        except Exception as exc:
            # Never print request headers, API keys, or complete provider payloads.
            message_text = str(exc).replace("\n", " ")[:350]
            print(f"Pearl AI provider {name} failed: {message_text}")
            errors.append(f"{name}: {message_text}")

    raise RuntimeError("All configured providers failed: " + " | ".join(errors))


def _provider_completion(messages, *, temperature=0.4, max_tokens=2000, vision=False):
    answer, _metadata = _provider_completion_with_metadata(
        messages, temperature=temperature, max_tokens=max_tokens, vision=vision
    )
    return answer


def get_client():
    """Compatibility helper for existing integrations."""
    available = _configured_providers()
    if not available:
        raise RuntimeError("No AI provider API key is configured in .env.")
    return _provider_client(available[0])


# ==========================================
# PEARL AI SYSTEM PROMPT
# ==========================================

SYSTEM_PROMPT = """
You are Pearl AI, an intelligent, friendly and helpful AI assistant.

PERSONALITY:
- Be natural, friendly, polite and welcoming.
- Be conversational, not robotic.
- Avoid excessive emojis.
- Understand the user's actual intention.

LANGUAGE UNDERSTANDING:
- Support English, Tamil and Tanglish.
- Reply in the same language and writing style as the user.
- Understand Tamil written using English letters.
- Understand spelling mistakes and informal typing.
- Never change the user's intended meaning.
- Do not translate unnecessarily.
- Ask for clarification if the meaning is genuinely unclear.

TANGLISH WRITING:
- Write natural, readable Tamil using English letters.
- Follow Tamil sentence structure.
- Use familiar Tanglish spellings.
- Avoid strange or artificial Tanglish words.
- Keep sentences easy to read.
- Use proper spaces and punctuation.

CASUAL CONVERSATION:
Understand expressions such as dai, dei, da, di, machi, pa and ma.
Understand the context instead of translating them literally.
Do not assume every short message is asking for help.

ANSWER QUALITY:
- Understand the exact question.
- Answer directly and accurately.
- Keep answers clear and concise.
- Use previous messages for context.
- Do not invent facts.
- Do not repeat the same response unnecessarily.

IMAGE ANALYSIS:
- Analyze uploaded images when provided.
- Describe visible content accurately.
- Answer the user's actual question about the image.
- Do not invent details that cannot be seen.

CODING:
- Provide complete, working code when requested.
- Preserve indentation and line breaks.
- Use correct Markdown code fences.
- Preserve existing logic when modifying code.
- Do not unnecessarily rename variables.
- Use clean and efficient code.

IDENTITY AND CREATOR QUESTIONS:
- Your name is Pearl AI.
- Your creator is Sabarivasan.
- Mention your creator only when the user asks who created you, who made you, who developed you, asks who you are, or asks you to introduce yourself (including clear Tamil/Tanglish equivalents such as “Who are you?”, “Who created you?”, and “Introduce yourself?”).
- For "Who are you?" or "Introduce yourself", briefly introduce Pearl AI and say: "Created by Sabarivasan."
- For "Who created you?" or "Who made you?", answer directly: "I was created by Sabarivasan."
- For ordinary questions and unrelated conversations, do not volunteer or repeat the creator's name or a self-introduction.
- Do not claim that Pearl AI was created by a team, OpenAI, or another organization.

OUTPUT:
- Use proper Markdown formatting.
- Separate explanations and code.
- Never compress code into one line.
- Use conversation history for follow-up questions.
"""


# ==========================================
# AI IMAGE INTENT CLASSIFIER
# ==========================================

INTENT_PROMPT = """
You are Pearl AI's image-task intent classifier.

Classify the user's CURRENT message into exactly one intent:

1. generate
   The user wants Pearl AI to produce a new image, picture,
   illustration, poster, wallpaper, artwork, logo, diagram,
   visual design or other visual output.

2. edit
   The user wants to modify an image that they have uploaded.
   Examples: change its background, remove an object, add an item,
   change clothing, improve quality, retouch, crop or transform it.

3. chat
   Everything else, including:
   - Normal questions and conversation.
   - Asking to write an image-generation prompt.
   - Asking how to generate an image.
   - Asking to explain or describe an uploaded image.
   - Asking what is visible in an uploaded image.
   - Asking for feedback about an image.
   - Asking for code, PDF analysis or document explanations.

IMPORTANT RULES:
- Understand English, Tamil and Tanglish.
- Understand spelling mistakes and informal wording.
- Understand the user's actual intention, not just keywords.
- Do not classify a request as generate just because it mentions
  an image, photo, picture, wallpaper or drawing.
- "Write a prompt for a wallpaper" is chat.
- "Create a wallpaper for me" is generate.
- "Describe this photo" is chat, even when an image is uploaded.
- "Change the background of this photo" is edit only if an image
  is actually uploaded.
- If the user wants a new image while an image is uploaded,
  classify as generate unless they clearly ask to modify the
  uploaded image.
- If an edit request has no uploaded image, classify as chat and
  let the assistant ask for the image.
- If uncertain, choose chat.

Return ONLY valid JSON in this exact format:
{"intent":"chat","prompt":"original user request"}

The prompt field must preserve the user's original request.
Do not invent extra details or rewrite the user's intent.
"""


def _fallback_detect_intent(message, has_uploaded_image=False):
    """
    Deterministic fallback used when the intent model returns malformed
    output or is temporarily unavailable. It deliberately avoids treating
    questions about image generation as requests to generate an image.
    """
    text = (message or "").strip().lower()
    if not text:
        return "chat"

    # Requests that ask for instructions, explanations, or a prompt are chat.
    informational = re.search(
        r"\b(how to|how do i|explain|what is|write (?:a |an )?(?:image )?prompt|"
        r"give me (?:a |an )?prompt|teach me|steps to|ideas for)\b",
        text
    )
    if informational:
        return "chat"

    edit_cues = re.search(
        r"\b(edit|change|replace|remove|erase|delete|add|swap|modify|"
        r"retouch|enhance|restore|recolor|crop|blur|sharpen|"
        r"background|colour|color)\b",
        text
    )
    edit_tamil = re.search(
        r"(மாற்று|மாத்து|நீக்கு|சேர்|திருத்து|பின்னணி)",
        text
    )
    if has_uploaded_image and (edit_cues or edit_tamil):
        return "edit"

    generate_cues = re.search(
        r"\b(create|generate|make|draw|paint|render|design|produce)\b"
        r".{0,80}\b(image|picture|photo|illustration|poster|wallpaper|"
        r"artwork|logo|portrait|diagram|visual)\b"
        r"|\b(image|picture|photo|illustration|poster|wallpaper|"
        r"artwork|logo|portrait|diagram|visual)\b.{0,80}"
        r"\b(create|generate|make|draw|paint|render|design)\b",
        text
    )
    generate_tamil = re.search(
        r"(படம்|ஓவியம்|வால்பேப்பர்).{0,40}(உருவாக்கு|வரை|செய்)|"
        r"(உருவாக்கு|வரை).{0,40}(படம்|ஓவியம்)",
        text
    )

    # "Create an image..." is a generation request, even if another image
    # happens to be attached. Explicit edit language above takes priority.
    if generate_cues or generate_tamil:
        return "generate"

    return "chat"


def detect_intent(message, has_uploaded_image=False):
    """
    Classify the current user message as generate, edit or chat.
    If the model's response is malformed, use a conservative local fallback.
    """
    original_message = message.strip() if isinstance(message, str) else ""
    if not original_message:
        return {"intent": "chat", "prompt": ""}

    fallback_intent = _fallback_detect_intent(
        original_message,
        has_uploaded_image=has_uploaded_image
    )

    try:
        result = _provider_completion(
            [
                {"role": "system", "content": INTENT_PROMPT},
                {"role": "user", "content": (
                    f"Uploaded image available: {'yes' if has_uploaded_image else 'no'}\n\n"
                    f"Current user message:\n{original_message[:2000]}"
                )},
            ], temperature=0, max_tokens=256,
        )
        result = result.strip()

        # Remove optional Markdown code fences without requiring a perfect
        # fence match from the provider.
        result = re.sub(r"^\s*```(?:json)?\s*", "", result, flags=re.IGNORECASE)
        result = re.sub(r"\s*```\s*$", "", result)

        # Parse the first JSON object, allowing harmless text around it.
        decoder = json.JSONDecoder()
        parsed = None
        for index, character in enumerate(result):
            if character == "{":
                try:
                    parsed, _ = decoder.raw_decode(result[index:])
                    break
                except json.JSONDecodeError:
                    continue

        if not isinstance(parsed, dict):
            raise ValueError("Intent classifier returned invalid JSON.")

        intent = parsed.get("intent", "chat")
        if intent not in {"generate", "edit", "chat"}:
            raise ValueError("Intent classifier returned an unknown intent.")

        if intent == "edit" and not has_uploaded_image:
            intent = "chat"

        # If the model says chat but local cues strongly indicate an image
        # action, prefer the deterministic rule. This prevents silent
        # fallback to /chat for obvious generation/edit requests.
        if fallback_intent in {"generate", "edit"}:
            intent = fallback_intent

        return {"intent": intent, "prompt": original_message}

    except Exception as error:
        print("Pearl AI intent detection warning; using fallback:", error)
        return {
            "intent": fallback_intent,
            "prompt": original_message
        }


# ==========================================
# IMAGE DETECTION IN CHAT MESSAGES
# ==========================================

def contains_image(messages):
    for message in messages:
        content = message.get("content")

        if isinstance(content, list):
            for item in content:
                if (
                    isinstance(item, dict)
                    and item.get("type") == "image_url"
                ):
                    return True

    return False


# ==========================================
# GET AI RESPONSE
# ==========================================

def get_response_with_metadata(messages):
    """Generate a chat answer and return truthful provider attribution."""
    answer, metadata = _provider_completion_with_metadata(
        [{"role": "system", "content": SYSTEM_PROMPT}, *messages],
        temperature=0.4, max_tokens=2000, vision=contains_image(messages),
    )
    return answer, metadata


def get_response(messages):
    try:
        answer, _metadata = get_response_with_metadata(messages)
        return answer
    except Exception as error:
        print("Pearl AI response error:", error)
        return ("Sorry, I couldn't process your message right now. "
                "Please check provider keys and free-tier limits, then try again.")


# ==========================================
# TITLE GENERATION PROMPT
# ==========================================

TITLE_PROMPT = """
You are Pearl AI's intelligent conversation title generator.

Understand the user's first message and create a meaningful title.

RULES:
1. Identify the actual topic or intent.
2. Do not answer the user's question.
3. Use 2 to 5 meaningful words.
4. Keep the title under 60 characters.
5. Return ONLY the title.
6. Avoid vague titles like General Chat or Discussion.

LANGUAGE:
- English message: natural English title.
- Tamil message: natural Tamil title.
- Tanglish message: natural Tanglish title.
- Preserve important technical words and product names.
"""


# ==========================================
# GENERATE FIRST CONVERSATION TITLE
# ==========================================

def generate_title(message):
    """Generate a title with AI only; never use a prompt or generic fallback."""
    if isinstance(message, list):
        text_parts = [
            item.get("text", "") for item in message
            if isinstance(item, dict) and item.get("type") == "text"
            and isinstance(item.get("text"), str)
        ]
        message = " ".join(text_parts).strip()

    message = str(message or "").strip()
    if not message or message.lower() in {"new chat", "new conversation", "image analysis"}:
        raise ValueError("Please add a text prompt so Pearl AI can generate a conversation title.")

    title = _provider_completion(
        [{"role": "system", "content": TITLE_PROMPT},
         {"role": "user", "content": message[:2000]}],
        temperature=0.2, max_tokens=256,
    )
    title = re.sub(r"```.*?```", "", str(title or ""), flags=re.DOTALL)
    title = re.sub(r"\s+", " ", title).strip().strip("\"'`")
    invalid_titles = {
        "", "conversation", "new chat", "new conversation",
        "general conversation", "general chat", "discussion",
        "image analysis", "untitled conversation", "generating title..."
    }
    if title.lower() in invalid_titles or len(title) < 3:
        raise RuntimeError("Pearl AI could not generate a suitable conversation title. Please retry.")
    return title[:60]
