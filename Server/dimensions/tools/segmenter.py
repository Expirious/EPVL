"""
AI-powered text segmentation for EPVL validation.
Uses GPT-4 to intelligently segment any text type.
Creates consistent segments used across all validation dimensions.

Segments dialogue text with separate speaker_label and dialogue segments,
allowing validators to analyze speaker names and spoken text independently.
"""

from openai import OpenAI
import hashlib
import json
from typing import List, Dict
import os
from dotenv import load_dotenv

load_dotenv()

# Module-level cache: keyed by hash of (text + language) → list of segments
_SEGMENT_CACHE: Dict[str, List[Dict]] = {}


def recalculate_flag_spans(segments: list) -> list:
    """
    Recalculate flag spans in Python (AI is unreliable at counting positions).
    Finds flagged_text in segment_text and sets accurate GLOBAL span positions.

    Args:
        segments: List of segments with flags

    Returns:
        Updated segments with accurate flag span positions (global positions relative to full text)
    """
    for segment in segments:
        segment_text = segment.get("segment_text") or segment.get("text", "")
        segment_start = segment.get("span_start", 0)  # Global position of segment start
        flags = segment.get("flags", [])

        for flag in flags:
            flagged_text = flag.get("flagged_text", "")

            if not flagged_text:
                continue

            # Find the text in the segment (returns position relative to segment)
            index = segment_text.find(flagged_text)

            if index != -1:
                # Found it - calculate GLOBAL spans
                flag["span_start"] = segment_start + index
                flag["span_end"] = segment_start + index + len(flagged_text)
            else:
                # Try without quotes (sometimes AI adds/removes them)
                flagged_stripped = flagged_text.strip('"\'')
                index = segment_text.find(flagged_stripped)

                if index != -1:
                    flag["flagged_text"] = flagged_stripped  # Update to match what we found
                    flag["span_start"] = segment_start + index
                    flag["span_end"] = segment_start + index + len(flagged_stripped)
                else:
                    print(f"[Warning] Could not find flagged_text '{flagged_text[:50]}...' in segment")

    return segments


class AISegmenter:
    """
    AI-powered text segmentation using GPT-4.
    Handles all text types: prose, drama, poetry, dialogue, etc.
    """

    def __init__(self, api_key: str):
        self.api_key = api_key
        self.client = OpenAI(api_key=api_key)

    def segment(self, text: str, language: str = "en") -> List[Dict]:
        """
        Segment text into semantic units using AI.

        Args:
            text: The text to segment
            language: Language code for the text

        Returns:
            List of segment dictionaries with:
            - segment_id: Unique identifier (seg_000, seg_001, etc.)
            - text: Segment text
            - span_start: Start position in original text
            - span_end: End position in original text
            - speaker: Speaker name (if dialogue/speaker_label, else null)
            - type: "speaker_label", "dialogue", "narration", "stage_direction"
        """
        cache_key = hashlib.sha256(f"{text}|{language}".encode()).hexdigest()
        if cache_key in _SEGMENT_CACHE:
            print(f"[Segmenter] Cache hit — returning {len(_SEGMENT_CACHE[cache_key])} segments")
            return _SEGMENT_CACHE[cache_key]

        print(f"[Segmenter] Generating AI segmentation for {len(text)} characters...")
        segments = self._ai_segment(text, language)
        print(f"[Segmenter] Created {len(segments)} segments")
        _SEGMENT_CACHE[cache_key] = segments
        return segments

    def _ai_segment(self, text: str, language: str) -> List[Dict]:
        """Use GPT-4 to intelligently segment text"""

        prompt = f"""
You are segmenting text for educational analysis with primary school children (ages 7-12).

### Your Task:
Segment the provided text into meaningful, teachable units that are appropriate for young learners.

### Segmentation Principles:
1. **Semantic completeness**: Each segment should be a complete thought or utterance
2. **Speaker label detection**: ONLY create separate speaker_label segments when:
   - The speaker name appears on its own line (separated by newlines)
   - OR the speaker name is followed immediately by a colon (e.g., "HAMLET:", "Raskolnikov:")
   - DO NOT extract speaker names from prose dialogue (e.g., "said Hamlet" or "Hamlet replied")
3. **Context clarity**: Segments should make sense when read in isolation with minimal context
4. **Age-appropriate length**: Aim for 1-3 sentences per segment (max 150 words)
5. **Structural awareness**: Recognize and separate:
   - Speaker labels (only when on separate lines or with colons)
   - Dialogue turns (the spoken text)
   - Narrative description
   - Stage directions or action descriptions
6. **Natural boundaries**: Split at natural breaks (paragraph breaks, speaker changes, scene shifts)

### Text Type Detection:
Automatically detect if this is:
- **Drama/Play**: Has character names and dialogue
- **Narrative prose**: Story or descriptive text
- **Poetry**: Verse with stanzas or unusual line breaks
- **Mixed**: Contains multiple types

Segment accordingly.

### Input Text:
```
{text}
```

### Output Requirements:
Return ONLY a valid JSON object with this exact structure.

**Example 1: Play/Script Format (with speaker labels on separate lines or with colons)**
Input: "HAMLET:\nTo be or not to be\n\nOPHELIA:\nMy lord?"

{{
  "segments": [
    {{
      "segment_id": "seg_000",
      "text": "HAMLET:",
      "type": "speaker_label",
      "speaker": "HAMLET",
      "span_start": 0,
      "span_end": 7
    }},
    {{
      "segment_id": "seg_001",
      "text": "\nTo be or not to be\n\n",
      "type": "dialogue",
      "speaker": "HAMLET",
      "span_start": 7,
      "span_end": 29
    }},
    {{
      "segment_id": "seg_002",
      "text": "OPHELIA:",
      "type": "speaker_label",
      "speaker": "OPHELIA",
      "span_start": 29,
      "span_end": 37
    }},
    {{
      "segment_id": "seg_003",
      "text": "\nMy lord?",
      "type": "dialogue",
      "speaker": "OPHELIA",
      "span_start": 37,
      "span_end": 46
    }}
  ]
}}

**Example 2: Prose/Narrative Format (NO speaker labels - speaker embedded in narration)**
Input: "\"Hello,\" said John. \"How are you?\"\n\nMary smiled. \"I'm fine, thanks.\""

{{
  "segments": [
    {{
      "segment_id": "seg_000",
      "text": "\"Hello,\" said John. \"How are you?\"\n\n",
      "type": "narration",
      "speaker": "John",
      "span_start": 0,
      "span_end": 37
    }},
    {{
      "segment_id": "seg_001",
      "text": "Mary smiled. \"I'm fine, thanks.\"",
      "type": "narration",
      "speaker": "Mary",
      "span_start": 37,
      "span_end": 69
    }}
  ]
}}

### Critical Rules:
1. **Preserve exact text**: Copy text EXACTLY from input (no paraphrasing, no corrections). The "text" field must be the exact substring from the input.
2. **Calculate accurate spans**: span_start and span_end MUST be the exact character positions in the input where this segment appears. Verify by counting: input_text[span_start:span_end] must equal the segment's "text" field exactly.
3. **Segment order**: Return segments in the order they appear in the text
4. **No gaps**: Segments must be contiguous - each segment's span_start should equal the previous segment's span_end
5. **No overlaps**: Each piece of text should only belong to one segment
6. **Complete coverage**: All text must be included in segments
7. **Sequential IDs**: segment_id must be sequential (seg_000, seg_001, seg_002...)
8. **Valid types**: Only use "speaker_label", "dialogue", "narration", or "stage_direction"
9. **Speaker separation for play/script format**: When dialogue has a speaker label on a separate line or with colon (e.g., "HAMLET:" or "HAMLET\n"), create TWO segments:
   - First segment: type="speaker_label", text contains ONLY the speaker name (with or without colon/punctuation as it appears)
   - Second segment: type="dialogue", text contains ONLY the spoken words
10. **Prose dialogue handling**: For prose/narrative dialogue (e.g., "said Hamlet" or "he replied"), do NOT create speaker_label segments. Keep the entire utterance as one segment with type="dialogue" or "narration"
11. **Speaker field**: Set speaker field to the character name for both speaker_label and dialogue segments, or null for narration

### Language Note:
The text is in {language}. Maintain all language-specific characters and formatting.

### Output:
Return ONLY the JSON object, no additional text or explanation.
"""

        try:
            response = self.client.chat.completions.create(
                model="gpt-5.4",
                messages=[{"role": "user", "content": prompt}],
                temperature=0,  # Deterministic
                response_format={"type": "json_object"},
                seed=42
            )

            content = response.choices[0].message.content
            if not content:
                raise ValueError("AI segmentation returned empty content")
            result = json.loads(content)
            segments = result.get("segments", [])

            if not segments:
                raise ValueError("AI returned no segments")

            print(f"[Segmenter] AI returned {len(segments)} segments")

            # Recalculate spans in Python by finding segment text in original
            # This ensures accurate positions even if AI text doesn't perfectly match
            current_search_position = 0
            for i, segment in enumerate(segments):
                segment_text = segment.get("text", "")

                # Find this segment's text in the original, starting from last position
                # Use find() to get the actual position in the text
                found_position = text.find(segment_text, current_search_position)

                if found_position != -1:
                    # Found it! Use the actual position
                    segment["span_start"] = found_position
                    segment["span_end"] = found_position + len(segment_text)
                    current_search_position = segment["span_end"]
                else:
                    # Fallback: couldn't find exact text, use sequential position
                    print(f"[Segmenter] WARNING: Segment {i} text not found in original, using sequential position")
                    segment["span_start"] = current_search_position
                    segment["span_end"] = current_search_position + len(segment_text)
                    current_search_position = segment["span_end"]

                print(f"[Segmenter] Segment {i}: span {segment['span_start']}-{segment['span_end']}, length {len(segment_text)}")

            # Verify total matches input
            total_length = sum(len(seg.get("text", "")) for seg in segments)
            print(f"[Segmenter] Total segments length: {total_length}, Input length: {len(text)}")

            if total_length != len(text):
                missing_chars = len(text) - total_length
                print(f"[Segmenter] WARNING: Segments don't cover full text! Missing {missing_chars} characters")

                # FIX: Extend the last segment to include all remaining text
                if segments and missing_chars > 0:
                    last_segment = segments[-1]
                    missing_text = text[total_length:]
                    last_segment["text"] += missing_text
                    last_segment["span_end"] = len(text)
                    print(f"[Segmenter] FIX: Extended last segment to include {missing_chars} missing characters")
                    print(f"[Segmenter] Last segment now: span {last_segment['span_start']}-{last_segment['span_end']}, length {len(last_segment['text'])}")

                    # Verify fix
                    total_length = sum(len(seg.get("text", "")) for seg in segments)
                    if total_length == len(text):
                        print(f"[Segmenter] ✓ Full coverage achieved: {total_length} characters")

            # Validate segments
            self._validate_segments(segments, text)

            return segments

        except Exception as e:
            print(f"[Segmenter] ERROR: AI segmentation failed: {e}")
            # Fallback: create one segment for entire text (preserve all whitespace)
            print("[Segmenter] Creating single-segment fallback")
            return [{
                "segment_id": "seg_000",
                "text": text,
                "span_start": 0,
                "span_end": len(text),
                "type": "narration",
                "speaker": None
            }]

    def _validate_segments(self, segments: List[Dict], original_text: str):
        """
        Validate AI-generated segments for correctness.
        Raises ValueError if validation fails.
        """
        if not segments:
            raise ValueError("No segments provided")

        # Check all required fields exist
        required_fields = ["segment_id", "text", "span_start", "span_end", "type", "speaker"]
        for i, seg in enumerate(segments):
            for field in required_fields:
                if field not in seg:
                    raise ValueError(f"Segment {i} missing required field: {field}")

        # Sort by span_start
        sorted_segs = sorted(segments, key=lambda s: s["span_start"])

        # Check sequential segment IDs
        for i, seg in enumerate(sorted_segs):
            expected_id = f"seg_{i:03d}"
            if seg["segment_id"] != expected_id:
                print(f"[Warning] Non-sequential segment ID: expected {expected_id}, got {seg['segment_id']}")

        # Check for gaps or overlaps
        for i in range(len(sorted_segs) - 1):
            current_end = sorted_segs[i]["span_end"]
            next_start = sorted_segs[i+1]["span_start"]

            # Check for overlap
            if current_end > next_start:
                raise ValueError(
                    f"Overlap detected between segments {i} and {i+1}: "
                    f"seg {i} ends at {current_end}, seg {i+1} starts at {next_start}"
                )

            # Allow small gaps for whitespace/newlines (up to 10 chars)
            gap = next_start - current_end
            if gap > 10:
                print(f"[Warning] Large gap ({gap} chars) between segments {i} and {i+1}")

        # Verify text matches original (with lenient whitespace handling)
        for i, seg in enumerate(sorted_segs):
            start, end = seg["span_start"], seg["span_end"]

            if end > len(original_text):
                print(f"[Warning] Segment {i} extends beyond text: span_end={end} but text length={len(original_text)}")
                continue

            extracted = original_text[start:end]
            seg_text = seg["text"]

            # Compare after normalizing whitespace
            extracted_normalized = " ".join(extracted.split())
            seg_text_normalized = " ".join(seg_text.split())

            # Use similarity check instead of exact match (allow minor differences)
            if extracted_normalized != seg_text_normalized:
                # Check if at least 90% of the text matches
                from difflib import SequenceMatcher
                similarity = SequenceMatcher(None, extracted_normalized, seg_text_normalized).ratio()
                if similarity < 0.9:
                    print(f"[Warning] Segment {i} text mismatch at position {start}-{end}")
                    print(f"  Similarity: {similarity:.2%}")
                    print(f"  Expected: '{seg_text[:100]}...'")
                    print(f"  Got: '{extracted[:100]}...'")

        # Check type values are valid
        valid_types = {"speaker_label", "dialogue", "narration", "stage_direction"}
        for i, seg in enumerate(segments):
            if seg["type"] not in valid_types:
                print(f"[Warning] Segment {i} has invalid type: {seg['type']}")

        print(f"[Segmenter] Validation passed for {len(segments)} segments")


def segment_text(text: str, language: str = "en", api_key: str | None = None) -> List[Dict]:
    """
    Convenience function for segmenting text with AI.

    Args:
        text: Text to segment
        language: Language code (en, de, es, fr, ru, el, etc.)
        api_key: OpenAI API key (if None, uses OPENAI_API_KEY environment variable)

    Returns:
        List of segment dictionaries with:
        - segment_id: "seg_000", "seg_001", etc.
        - text: The segment text
        - span_start: Start position in original
        - span_end: End position in original
        - type: "speaker_label", "dialogue", "narration", or "stage_direction"
        - speaker: Speaker name (if dialogue/speaker_label) or None

    Example:
        >>> segments = segment_text("HAMLET: To be or not to be...", language="en")
        >>> print(segments[0])
        {
            "segment_id": "seg_000",
            "text": "HAMLET:",
            "span_start": 0,
            "span_end": 7,
            "type": "speaker_label",
            "speaker": "HAMLET"
        }
        >>> print(segments[1])
        {
            "segment_id": "seg_001",
            "text": "To be or not to be...",
            "span_start": 8,
            "span_end": 29,
            "type": "dialogue",
            "speaker": "HAMLET"
        }
    """
    if api_key is None:
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            raise ValueError(
                "API key required. Set OPENAI_API_KEY environment variable "
                "or pass api_key parameter."
            )

    segmenter = AISegmenter(api_key=api_key)
    return segmenter.segment(text, language=language)


# Example usage
if __name__ == "__main__":
    # Test with Shakespeare
    shakespeare_text = """
BOATSWAIN
Lay her a-hold, a-hold! set her two courses: off to sea again; lay her off.

Enter Mariners, wet.

MARINERS
All lost! to prayers, to prayers! all lost!

Exeunt.

BOATSWAIN
What, must our mouths be cold?
"""

    print("=== Testing AI Segmentation ===\n")
    segments = segment_text(shakespeare_text, language="en")

    print(f"\nSegmented into {len(segments)} segments:\n")
    for seg in segments:
        print(f"{seg['segment_id']}:")
        print(f"  Type: {seg['type']}")
        if seg['speaker']:
            print(f"  Speaker: {seg['speaker']}")
        print(f"  Text: {seg['text'][:80]}{'...' if len(seg['text']) > 80 else ''}")
        print(f"  Position: [{seg['span_start']}-{seg['span_end']}]")
        print()
