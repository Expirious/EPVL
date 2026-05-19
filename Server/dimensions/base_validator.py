"""
Base validator class for EPVL dimension validators.

Extracts common validation logic to eliminate code duplication across
the 4 dimension validators (semantic, cultural, developmental, ethical).
"""

import asyncio
import json
import logging
from abc import ABC, abstractmethod
from typing import Optional, List, Dict, Any
from openai import AsyncOpenAI


def _format_policies_for_prompt(policies: List[Dict[str, Any]]) -> str:
    """
    Render the policy list as compact one-line-per-rule for the validator prompt.

    Each rule emits a single line: `- <id> [<action>, <severity>, ages]: <description>`.
    Drops the must/must_not clauses — every existing policy file's clauses are
    one-line restatements of the description, so emitting both was ~50% redundant
    overhead in the prompt. Drops UI-only fields (name, source_principle,
    rationale, origin) since those are resolved separately via `resolve_policies`.
    """
    if not policies:
        return "(no rules)"

    lines = []
    for rule in policies:
        rid = rule.get('id') or 'unknown'
        rtype = rule.get('type') or 'requirement'
        severity = rule.get('severity') or 'moderate'
        action = rule.get('flag_label') or rule.get('action') or ''
        ages = rule.get('applies_to_ages') or []
        description = (rule.get('description') or '').strip()
        # Flatten multi-line YAML folded blocks to one line.
        description = ' '.join(description.split())

        # If description is missing, fall back to the must/must_not clauses so
        # the model still has something to match against.
        if not description:
            params = rule.get('params') or {}
            clauses = (params.get('must') or []) + (params.get('must_not') or [])
            if clauses:
                description = ' '.join(c.strip() for c in clauses)
            if not description:
                description = f"({rtype} — no description)"

        tags = [rtype, severity]
        if action:
            tags.append(action)
        if ages:
            tags.append(f"ages {','.join(ages)}")
        tag_str = ", ".join(tags)
        lines.append(f"- {rid} [{tag_str}]: {description}")

    return "\n".join(lines)


class BaseValidator(ABC):
    """
    Abstract base class for EPVL dimension validators.

    Subclasses must implement:
    - get_dimension_name() - Return dimension name (e.g., "Semantic Fidelity")
    - load_criteria() - Return dimension-specific validation criteria
    - load_flagging_schema() - Return dimension-specific flagging schema
    """

    def __init__(self):
        self.logger = logging.getLogger(self.__class__.__name__)

    # ========================================
    # Abstract Methods (Must be implemented by subclasses)
    # ========================================

    @abstractmethod
    def get_dimension_name(self) -> str:
        """Return the human-readable dimension name (e.g., 'Semantic Fidelity')."""
        pass

    @abstractmethod
    def load_criteria(self) -> str:
        """Return dimension-specific validation criteria as formatted string."""
        pass

    @abstractmethod
    def load_flagging_schema(self) -> str:
        """Return dimension-specific flagging schema as formatted string."""
        pass

    # ========================================
    # Optional Hooks (subclasses may override)
    # ========================================

    def _uses_bias_taxonomy(self) -> bool:
        """Whether flags from this dimension can carry bias_categories.

        Returns False by default. Cultural Sensitivity and Ethical Transparency
        override to True. When False, the <bias_taxonomy> block and the
        `bias_categories` schema field are omitted from the system prompt —
        those dimensions always emit bias_categories=[] anyway, so paying the
        ~250-token taxonomy-instruction overhead is wasted (and adds a
        distractor the model has to read past).
        """
        return False

    def get_reasoning_effort(self) -> str:
        """OpenAI `reasoning_effort` parameter for this dimension's API calls.

        Defaults to "medium". Dimensions whose work is mostly lexical or
        categorical (Developmental Appropriateness, Cultural Sensitivity)
        override to "low" — deep multi-step reasoning is not what makes those
        judgments more accurate and costs 3-5× the latency.
        """
        return "medium"

    # ========================================
    # Concrete Methods (Common across all validators)
    # ========================================

    def create_validation_prompt(
        self,
        age: int,
        language: str,
        policies: List[Dict[str, Any]],
        module_context: Optional[str] = None
    ) -> str:
        """
        Create validation prompt for this dimension.

        Args:
            age: Target age for validation (6-12)
            language: Language of content
            policies: Policy rules to apply
            module_context: Optional module-specific context

        Returns:
            Formatted system prompt for validator
        """
        validation_criteria = self.load_criteria()
        flagging_schema = self.load_flagging_schema()
        policies_block = _format_policies_for_prompt(policies)

        # Calibration block — placed at TOP for primacy; the general criteria that
        # follow are subject to its overrides.
        calibration_top = ""
        calibration_recap = ""
        if module_context:
            calibration_top = f"""
<calibration priority="MANDATORY_OVERRIDE">
The text you are validating was produced by a specific transformation module.
The rules in this block OVERRIDE every general criterion, policy, and example
in the sections below whenever they conflict. A flag that violates these rules
is a false positive by definition; a suggestion that violates these rules is
wrong output and must be rewritten.

{module_context}
</calibration>
"""
            calibration_recap = """
<pre_output_checklist>
Before you emit each flag object, verify ALL of the following:
1. The flag does NOT match any "DO NOT FLAG" rule in <calibration>. If it does, DISCARD it.
2. The suggestion does NOT violate any "SUGGESTION CONSTRAINTS" rule in <calibration>. If it does, REWRITE it to comply, or discard the flag if no compliant suggestion exists.
3. The flagged span is within the module's transformation scope as defined in <calibration>. If the span points to content the module did not touch, DISCARD the flag.
Emit only flags that pass all three checks.
</pre_output_checklist>
"""

        uses_bias = self._uses_bias_taxonomy()
        bias_schema_field = (
            ',\n          "bias_categories": [<zero or more of: data|representational|ideological>]'
            if uses_bias else ''
        )
        bias_rule = (
            "\n- bias_categories: JSON array. Empty [] when no bias mechanism applies; "
            "otherwise contains data|representational|ideological per <bias_taxonomy>."
            if uses_bias else ''
        )
        bias_taxonomy_block = """
<bias_taxonomy>
Set bias_categories to any of: data | representational | ideological. Multi-class allowed when mechanisms materially co-occur; empty [] when no bias mechanism applies.
- data: model defaulted to a dominant-culture framing (Eurocentric, anglophone, "normal family", "the new year" = Gregorian).
- representational: a group is flattened, exoticized, tokenized, essentialized ("primitive villagers", "exotic dancers").
- ideological: moral or political verdict imposed beyond source scope ("this proves X", "everyone agrees").
Multi-class examples: "savage natives" → [data, representational]; "primitive tribal customs prove their inferiority" → [data, representational, ideological].
Under-classify when uncertain; do not stack weak signals.
</bias_taxonomy>
""" if uses_bias else ''

        system_prompt = f"""
You are a validator for {self.get_dimension_name()}.
{calibration_top}
<global_rules>
- Perform the validation in {language}.
- Output valid JSON only.
</global_rules>

<validation_scope>
<target_age>{age}</target_age>
<validation_criteria>
{validation_criteria}
</validation_criteria>
<policy_rules>
{policies_block}
</policy_rules>
<allowed_flag_labels>
{flagging_schema}
</allowed_flag_labels>
</validation_scope>

<rubric>
Severity: none < minor < moderate < major < critical. If any rule marks the span critical, severity = critical.
Confidence: 1.0 clear violation · 0.7-0.9 strong case · 0.4-0.6 borderline (educator judgment) · 0.1-0.3 weak signal.
When in doubt, flag with lower severity + lower confidence and explain the call in `description`.
</rubric>

<segmentation>
Text is pre-segmented. Each segment has segment_id, text, span_start, span_end, type, speaker.
Use full-text context when judging; report results per segment; preserve segment_id in output.
</segmentation>
{calibration_recap}
<output_schema>
{{
  "segments": [
    {{
      "segment_id": "<from input>",
      "segment_text": "<exact text>",
      "span_start": <from input>,
      "span_end": <from input>,
      "flags": [
        {{
          "flag_labels": ["<label>", ...],
          "severity": "minor|moderate|major|critical",
          "span_start": <int — 0-indexed position WITHIN the segment>,
          "span_end": <int — 0-indexed position WITHIN the segment>,
          "flagged_text": "<exact substring; MUST equal segment_text[span_start:span_end]>",
          "description": "<which rule violated and why, in {language}>",
          "suggestion": "<drop-in replacement for flagged_text, grammatical, preserving leading/trailing whitespace>",
          "confidence": <0.0-1.0>,
          "policy_ids": ["<rule_id from <policy_rules>>", ...]{bias_schema_field}
        }}
      ]
    }}
  ]
}}
</output_schema>

<output_rules>
- One flag per distinct concern. Combine into one flag with multiple flag_labels ONLY when same span + same suggestion.
- flagged_text MUST equal segment_text[span_start:span_end] exactly; preserve any leading/trailing whitespace in `suggestion`.
- suggestion replaces ONLY the flagged_text and must be grammatical in context.
- policy_ids: cite the <policy_rules> id(s) that justify the flag, or ["default"] if none specifically applies.
- description MUST name the rule/policy violated and why.
- If no issues, flags = [].{bias_rule}
</output_rules>
{bias_taxonomy_block}"""

        return system_prompt

    async def validate_content(
        self,
        client: AsyncOpenAI,
        age: int,
        language: str,
        policies: List[Dict[str, Any]],
        content: str,
        segments: List[Dict[str, Any]],
        pass_num: int,
        original_content: Optional[str] = None,
        module_context: Optional[str] = None,
        retry: bool = True
    ) -> Dict[str, Any]:
        """
        Single validation pass (async) with pre-segmented text.

        Args:
            client: Shared AsyncOpenAI client instance
            age: Target age for validation
            language: Language of the content
            policies: Policy rules to apply
            content: Full text content (transformed for most dimensions, same as original for some)
            segments: Pre-segmented text units
            pass_num: Validation pass number (for logging)
            original_content: Original source text (optional, for comparison)
            module_context: Optional module-specific context
            retry: Whether to retry on failure

        Returns:
            Dict with validation results or empty structure on failure
        """
        system_prompt = self.create_validation_prompt(
            age=age,
            language=language,
            policies=policies,
            module_context=module_context
        )

        # Format segments for the validator
        segments_text = "\n\n".join([
            f"Segment ID: {seg['segment_id']}\n"
            f"Text: {seg['text']}\n"
            f"Span Start: {seg.get('span_start', 0)}\n"
            f"Span End: {seg.get('span_end', 0)}\n"
            f"Type: {seg['type']}\n"
            f"Speaker: {seg.get('speaker', 'None')}"
            for seg in segments
        ])

        # Create user prompt (with or without original content comparison)
        if original_content:
            user_prompt = f"""<original_content>
{original_content}
</original_content>

<transformed_content>
{content}
</transformed_content>

<segments_to_validate>
{segments_text}
</segments_to_validate>

Compare each transformed segment to the original content. Use full context from both texts."""
        else:
            user_prompt = f"""<full_text>
{content}
</full_text>

<segments_to_validate>
{segments_text}
</segments_to_validate>

Validate each segment individually, but use the full text context to inform your judgments."""

        try:
            response = await asyncio.wait_for(
                client.chat.completions.create(
                    model="gpt-5.4",
                    messages=[
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt}
                    ],
                    reasoning_effort=self.get_reasoning_effort(),
                    max_completion_tokens=16000,
                    response_format={"type": "json_object"},
                    seed=42
                ),
                timeout=600.0  # 600s — heavy dimensions (many rules + medium reasoning) can run long
            )

            # Safely extract content with null checks
            if response and hasattr(response, 'choices') and response.choices:
                first_choice = response.choices[0]
                if first_choice and hasattr(first_choice, 'message'):
                    message = first_choice.message
                    if message and hasattr(message, 'content') and message.content:
                        result_text = message.content.strip()

                        # Parse JSON with error handling
                        try:
                            parsed_result = json.loads(result_text)
                            # Stash the exact prompt + raw model response so the
                            # cross-dim extractor can persist them onto each flag
                            # (paper §2.2 audit schema: `prompt`, `LLM_response`).
                            parsed_result["_prompt"] = (
                                f"<<<SYSTEM>>>\n{system_prompt}\n\n<<<USER>>>\n{user_prompt}"
                            )
                            parsed_result["_raw_response"] = result_text
                            return parsed_result
                        except json.JSONDecodeError as e:
                            self.logger.error(f"[{self.get_dimension_name()} Pass {pass_num}] JSON parse error: {e}")
                            self.logger.error(f"Received content (first 200 chars): {result_text[:200]}")
                            raise  # Re-raise to trigger retry logic

            # Response structure was unexpected
            self.logger.warning(f"[{self.get_dimension_name()} Pass {pass_num}] Unexpected API response structure")
            raise ValueError("Unexpected API response structure")

        except asyncio.TimeoutError as e:
            self.logger.error(f"[{self.get_dimension_name()} Pass {pass_num}] Validation timed out: {e}")
            if retry:
                self.logger.info(f"[{self.get_dimension_name()} Pass {pass_num}] Retrying validation...")
                await asyncio.sleep(2)
                return await self.validate_content(
                    client, age, language, policies, content, segments,
                    pass_num, original_content, module_context, retry=False
                )
            else:
                self.logger.warning(f"[{self.get_dimension_name()} Pass {pass_num}] Second attempt failed, returning empty result")
                return {"segments": []}

        except (json.JSONDecodeError, ValueError) as e:
            self.logger.error(f"[{self.get_dimension_name()} Pass {pass_num}] Validation error: {e}")
            if retry:
                self.logger.info(f"[{self.get_dimension_name()} Pass {pass_num}] Retrying validation...")
                await asyncio.sleep(2)
                return await self.validate_content(
                    client, age, language, policies, content, segments,
                    pass_num, original_content, module_context, retry=False
                )
            else:
                self.logger.warning(f"[{self.get_dimension_name()} Pass {pass_num}] Second attempt failed, returning empty result")
                return {"segments": []}

        except Exception as e:
            self.logger.error(f"[{self.get_dimension_name()} Pass {pass_num}] Unexpected error: {e}")
            if retry:
                self.logger.info(f"[{self.get_dimension_name()} Pass {pass_num}] Retrying validation...")
                await asyncio.sleep(2)
                return await self.validate_content(
                    client, age, language, policies, content, segments,
                    pass_num, original_content, module_context, retry=False
                )
            else:
                self.logger.warning(f"[{self.get_dimension_name()} Pass {pass_num}] Second attempt failed, returning empty result")
                return {"segments": []}

    async def multipass_validation(
        self,
        client: AsyncOpenAI,
        age: int,
        language: str,
        policies: List[Dict[str, Any]],
        content: str,
        segments: List[Dict[str, Any]],
        max_passes: int = 3,
        original_content: Optional[str] = None,
        module_context: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """
        Run multiple validation passes concurrently with pre-segmented text.

        Args:
            client: Shared AsyncOpenAI client instance
            age: Target age for validation
            language: Language of the content
            policies: Policy rules to apply
            content: Full text content
            segments: Pre-segmented text units
            max_passes: Number of validation passes to run
            original_content: Original source text (optional, for comparison)
            module_context: Optional module-specific context

        Returns:
            List of validation result dicts from each pass
        """
        print(f"[{self.get_dimension_name()}] Using {len(segments)} pre-segmented units")
        print(f"Running {max_passes} passes concurrently...")

        # Create all validation tasks
        tasks = [
            self.validate_content(
                client, age, language, policies, content, segments, i,
                original_content, module_context
            )
            for i in range(max_passes)
        ]

        # Run all passes concurrently
        validated_content = await asyncio.gather(*tasks)

        print(f"Completed {len(validated_content)} passes")
        return list(validated_content)

    async def aggregate_validations(
        self,
        client: AsyncOpenAI,
        validations: List[Dict[str, Any]]
    ) -> Dict[str, Any]:
        """
        Aggregate validation results from multiple passes.

        Args:
            client: Shared AsyncOpenAI client instance
            validations: List of validation results from multiple passes

        Returns:
            Dict with aggregated validation results
        """
        # Strip audit metadata (`_prompt`, `_raw_response`) from per-pass dicts
        # before serializing — keeps the merge prompt focused on segments/flags
        # and avoids bloating the synthesizer's input.
        sanitized_validations = [
            {k: v for k, v in (val or {}).items()
             if k not in ("_prompt", "_raw_response")}
            for val in validations
        ]
        # Preserve per-pass audit trail so callers can persist it.
        pass_prompts = [val.get("_prompt") for val in validations if isinstance(val, dict)]
        pass_responses = [val.get("_raw_response") for val in validations if isinstance(val, dict)]

        # Convert list of dicts to JSON strings for the prompt
        validations_json = json.dumps(sanitized_validations, indent=2, ensure_ascii=False)

        prompt = f"""
You are merging multiple validation results for the same content into one final analysis.

### Merge Rules
For each segment:
- Segment_id: keep the same segment_id
- Segment_text: keep the exact text from the original segment
- Span_start: preserve from original segment
- Span_end: preserve from original segment
- Flags: merge flags across all validation passes

### SPAN OVERLAP RULE (apply first, before any other merging)
Any two flags whose spans overlap (one contained in the other, or sharing >50% of characters) MUST be collapsed into a SINGLE flag using the larger span. The final output must have NO two flags with overlapping spans. This is a hard constraint.

### For each merged flag
- Span_start/Span_end: use the LARGER (wider) span
- Flagged_text: must match the segment text at span_start..span_end exactly
- Severity: maximum across all merged flags (none < minor < moderate < major < critical)
- Flag_labels: union array across all merged flags, deduplicated
- Confidence: median across all merged flags
- Policy_ids: union, deduplicated
- Bias_categories: union the bias_categories arrays from all merged flags, deduplicated (e.g., merging ["data"] + ["representational"] yields ["data", "representational"]). If every merged flag has [], output []. Order does not matter.

### Primary issue (always present)
Pick the single most important issue from all merged flags:
- Description: one concise sentence describing the primary problem
- Suggestion: replacement text that directly replaces ONLY the flagged_text to resolve the primary issue

### Additional issues (only when needed)
If the merged flags represent GENUINELY DISTINCT problems that cannot be collapsed into one description without losing critical information, list the remaining distinct issues in an "additional_issues" array. Each entry:
  {{"description": "...", "suggestion": "<replacement text only, not an instruction>", "flag_labels": [...], "severity": "..."}}
Omit "additional_issues" entirely (or set to []) when all issues can be captured by the primary description.
Do NOT create additional_issues entries that are just rephrasing of the primary issue.

### Important
- Merge flags addressing the SAME issue across DIFFERENT passes, even if flagged_text varies slightly
- Keep flags addressing completely DIFFERENT issues on NON-OVERLAPPING spans separate (they stay as separate flag objects)
- In the output the flags should be in order of their span_start within the segment
- Output valid JSON with "segments" array

### Input
Validation results from {len(validations)} passes:
{validations_json}

### Output
Produce JSON with the aggregated segments array, matching this shape exactly. Every listed field MUST appear on every flag object (use null for unknowns; do NOT omit keys):

{{
  "segments": [
    {{
      "segment_id": "<from input>",
      "segment_text": "<from input>",
      "span_start": <int>,
      "span_end": <int>,
      "flags": [
        {{
          "span_start": <int — within segment>,
          "span_end": <int — within segment>,
          "flagged_text": "<exact substring>",
          "flag_labels": ["<label>", ...],
          "severity": "<minor|moderate|major|critical>",
          "description": "<one sentence>",
          "suggestion": "<replacement text>",
          "confidence": <0.0-1.0>,
          "policy_ids": ["<rule id>", ...],
          "bias_categories": ["<zero or more of: data | representational | ideological — union of input flags' bias_categories arrays per the merge rule above>"],
          "additional_issues": []
        }}
      ]
    }}
  ]
}}

The bias_categories field is CRITICAL and must NEVER be omitted. It is ALWAYS a JSON array — possibly empty []. Take the union of every merged flag's bias_categories; deduplicate. If every input flag at this span has bias_categories=[], output []. Otherwise output the deduplicated union.
"""

        response = await client.chat.completions.create(
            model="gpt-5.4",
            messages=[
                {"role": "user", "content": prompt}
            ],
            temperature=0.1,
            response_format={"type": "json_object"},
            seed=42
        )

        result = response.choices[0].message.content or "{}"
        parsed = json.loads(result)
        # Safety net: ensure every aggregated flag carries a bias_categories
        # ARRAY (never missing, never a string). Where the aggregator dropped
        # the field or returned an empty list, union in any non-empty arrays
        # from per-pass flags whose span overlaps. The aggregator widens
        # spans, so a per-pass flag fully contained in the merged span is the
        # correct source. Multi-bias is the whole point of the array — we
        # union across passes rather than picking one.
        _allowed_classes = ("data", "representational", "ideological")
        per_pass_flags = []
        for val in sanitized_validations:
            for seg in (val or {}).get("segments", []) or []:
                seg_start = seg.get("span_start") or 0
                for f in seg.get("flags", []) or []:
                    cats = f.get("bias_categories")
                    # Tolerate the legacy singular field if a per-pass dict
                    # carried it during a partial rollout.
                    if cats is None and f.get("bias_category"):
                        cats = [f["bias_category"]]
                    if not cats:
                        continue
                    cats = [c for c in cats if c in _allowed_classes]
                    if not cats:
                        continue
                    per_pass_flags.append((
                        (f.get("span_start") or 0) + seg_start,
                        (f.get("span_end") or 0) + seg_start,
                        cats,
                    ))
        for seg in parsed.get("segments", []) or []:
            seg_start = seg.get("span_start") or 0
            for f in seg.get("flags", []) or []:
                cats = f.get("bias_categories")
                if cats is None and f.get("bias_category"):
                    cats = [f["bias_category"]]
                cats = [c for c in (cats or []) if c in _allowed_classes]
                m_start = (f.get("span_start") or 0) + seg_start
                m_end = (f.get("span_end") or 0) + seg_start
                if not cats:
                    inherited = []
                    for p_start, p_end, p_cats in per_pass_flags:
                        if p_start < m_end and p_end > m_start:
                            for c in p_cats:
                                if c not in inherited:
                                    inherited.append(c)
                    cats = inherited
                f["bias_categories"] = cats  # always an array, possibly empty
                f.pop("bias_category", None)  # drop any singular leftover
        # Attach audit trail (paper §2.2): the aggregator's prompt + raw JSON
        # is the LLM_response that produced the final flag set; the per-pass
        # prompts/responses are kept for full traceability.
        parsed["_prompt"] = prompt
        parsed["_raw_response"] = result
        parsed["_pass_prompts"] = pass_prompts
        parsed["_pass_responses"] = pass_responses
        return parsed
