# tools/to_json.py
from openai import AsyncOpenAI

async def create_json(api_key: str, age: int, content: str, dimension: str) -> str:
    """
    Convert validation analysis to structured JSON format.
    
    Args:
        api_key: OpenAI API key
        age: Target age for validation
        content: Raw validation analysis text
        dimension: Validation dimension name
    
    Returns:
        JSON string conforming to EPVL schema
    """
    
    prompt = f"""
You are converting a completed analysis into JSON.
Do not reinterpret or change any decisions. Just map fields exactly.

### JSON Schema
{{
  "dimension": "{dimension}",
  "age": {age},
  "segments": [
    {{
      "segment_id": "<segment_id from analysis (e.g., seg_000, seg_001)>",
      "segment_text": "<exact segment text>",
      "span_start": <character position of segment start in full text>,
      "span_end": <character position of segment end in full text>,
      "flags": [
        {{
          "flag_label": "<flag label>",
          "severity": "<none | minor | moderate | major | critical>",
          "span_start": <character position within segment>,
          "span_end": <character position within segment>,
          "flagged_text": "<the specific text being flagged>",
          "description": "<teacher-friendly explanation>",
          "suggestion": "<suggested revision or empty string>",
          "confidence": <0.0–1.0 float>,
          "policy_ids": ["<rule_id1>", "<rule_id2>"] or ["default"]
        }}
      ]
    }}
  ]
}}

### Conversion Rules
1. **segment_id**: Extract from the analysis (seg_000, seg_001, etc.)
2. **segment_text**: Preserve exact text from the segment
3. **span_start/span_end** (segment level): Preserve the segment's position in the full text (these should be in the input analysis)
4. **flags**: Create an array of flag objects from the Flags in the analysis
   - Each flag represents ONE specific issue in the segment
   - Each flag has its OWN severity field
   - span_start/span_end (flag level) are positions WITHIN the segment (0-indexed from segment start)
   - flagged_text is the actual substring being flagged
   - policy_ids is an array; use ["default"] if no specific policy rules cited
5. **Multiple flags per segment**: Each flag object from the analysis becomes one entry in the flags array
6. **No flags**: If a segment has no issues, the flags array should be empty []
7. **Do NOT add overall_severity** - severity is only at the flag level, not segment level

### Analysis to Convert
{content}
"""
    
    client = AsyncOpenAI(api_key=api_key)

    try:
        response = await client.chat.completions.create(
            model="gpt-5.4",
            messages=[
                {"role": "user", "content": prompt}
            ],
            temperature=0.0,
            response_format={"type": "json_object"},
            seed=42
        )

        return response.choices[0].message.content or ""
    finally:
        await client.close()