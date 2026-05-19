import openai
import logging
import time

# Set up logging
logger = logging.getLogger(__name__)

def detect_language(api_key: str, text: str, retry: bool = True) -> str:
    """
    Detect the language of the given text using OpenAI's API with retry logic.

    Args:
        api_key: OpenAI API key
        text: Text to detect language for
        retry: Whether to retry once on failure (internal parameter)

    Returns:
        Detected language name (e.g., "English", "Spanish") or "English" as fallback
    """
    system_prompt = "Detect the language of the following text and respond with the language name only. e.g. English, Spanish, French, etc."

    try:
        client = openai.Client(api_key=api_key)
        language = client.chat.completions.create(
            model="gpt-5.4",
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": text}
            ],
            timeout=30.0,  # 30-second timeout
            seed=42
        )

        # Safely extract content with multiple null checks
        if language and hasattr(language, 'choices') and language.choices:
            first_choice = language.choices[0]
            if first_choice and hasattr(first_choice, 'message'):
                message = first_choice.message
                if message and hasattr(message, 'content') and message.content:
                    detected = message.content.strip()
                    logger.info(f"Language detected successfully: {detected}")
                    return detected

        # Response structure was unexpected
        logger.warning("Language detection returned unexpected response structure")
        raise ValueError("Unexpected API response structure")

    except openai.APITimeoutError as e:
        logger.error(f"Language detection timed out: {e}")
        if retry:
            logger.info("Retrying language detection after timeout...")
            time.sleep(2)  # Brief pause before retry
            return detect_language(api_key, text, retry=False)
        else:
            logger.warning("Second attempt failed, defaulting to English")
            return "English"

    except openai.APIError as e:
        logger.error(f"OpenAI API error during language detection: {e}")
        if retry:
            logger.info("Retrying language detection after API error...")
            time.sleep(2)  # Brief pause before retry
            return detect_language(api_key, text, retry=False)
        else:
            logger.warning("Second attempt failed, defaulting to English")
            return "English"

    except Exception as e:
        logger.error(f"Unexpected error during language detection: {e}")
        if retry:
            logger.info("Retrying language detection after unexpected error...")
            time.sleep(2)  # Brief pause before retry
            return detect_language(api_key, text, retry=False)
        else:
            logger.warning("Second attempt failed, defaulting to English")
            return "English"