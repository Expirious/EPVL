"""
EPVL Dimension Calibrator

Standalone agent that generates per-dimension focus briefs for each transformation
module. Runs ONCE per module, caches the result as human-editable YAML in
Server/calibration_cache/. Subsequent validation runs load the cached brief
instead of re-generating it.

Usage:
    from dimensions.calibrator import generate_calibration, load_calibration

    # One-time generation (or manual re-trigger):
    await generate_calibration("module_3_multilingual", api_key=API_KEY)

    # Every request — returns dict keyed by dimension name, or None if no cache:
    briefs = load_calibration("module_3_multilingual")
    # briefs["semantic_fidelity"]  -> str (focus brief for that dimension)
"""

import os
import json
import logging
from typing import Optional, Dict
from openai import AsyncOpenAI

logger = logging.getLogger(__name__)

# Path to cache directory (relative to Server/)
CACHE_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "calibration_cache")


# ============================================================
# Module Descriptions
# ============================================================
# These describe what each module does so the calibration agent
# can generate appropriate focus briefs. Edit these if a module's
# purpose changes.

MODULE_DESCRIPTIONS: Dict[str, str] = {
    "module_1_simplification": """
Module 1: Age-Based Text Simplification

PURPOSE:
Takes canonical literary texts (Shakespeare, Brontë, etc.) and rewrites them
for primary learners aged 6-12. Adjusts vocabulary complexity, sentence
structure, emotional intensity, and metaphor density to match the target
age band while preserving the original's meaning, tone, and narrative arc.

WHAT THE TRANSFORMATION DOES TO TEXT:
- Replaces advanced vocabulary with age-appropriate synonyms
- Shortens and simplifies sentence structures
- Reduces syntactic embedding (nested clauses → linear flow)
- Softens emotional intensity for younger readers
- Converts abstract metaphors to concrete imagery for younger ages
- Preserves character motivations, plot logic, and thematic content

PEDAGOGICAL GROUNDING:
Vygotsky's Zone of Proximal Development, Cognitive Load Theory,
Chall's reading stages. The goal is to bring canonical literature
within the learner's comprehension range without stripping it of
literary value.

KEY TENSION:
Simplification inherently reduces complexity. The validation must
distinguish between *necessary* simplification (making text accessible)
and *harmful* simplification (destroying what makes the text worth reading).
""",

    "module_2_reinvention": """
Module 2: Lexical Reinvention — Adjective-Stripped Worksheet

PURPOSE:
Produces a teacher-approved, adjective-stripped worksheet that is later
EXPORTED to students for an offline lexical-reinvention activity. Students
never interact with this system; the educator is the only user. Validation
runs on the stripped text BEFORE the educator hands it to the class.

WHAT THE TRANSFORMATION DOES TO TEXT:
- Identifies descriptive, evaluative, emotional, and sensory adjectives
  in the original text
- Replaces each removed adjective with exactly five underscores (_____)
- Preserves grammar, punctuation, spacing, determiners, numbers,
  articles, and sentence structure
- The result is a fill-in-the-blank worksheet. Adjective candidates are
  NOT present in the validated text and are NOT re-inserted by the system

THE VALIDATED ARTIFACT:
The transformed_content is the stripped text — prose interleaved with
"_____" placeholders. There are no replacement words yet. Validation is
asking: "is this stripped worksheet pedagogically sound to export to a
primary classroom?"

PEDAGOGICAL GROUNDING:
Reader-Response Theory (Rosenblatt), Critical Literacy, Lexical
Development Research. The stripped worksheet is the dialogic scaffold;
students fill the blanks offline.

KEY TENSION:
Removing an adjective can narrow OR broaden meaning: stripping
"the frightened child" leaves "the _____ child" — tone is deferred to
the student. Validation should check that the stripping did not
(a) destroy narrative logic, (b) erase identity-relevant context,
(c) collapse a tentative claim into an apparent absolute, or
(d) leave the passage emotionally ambiguous in a developmentally
inappropriate way. It must NOT flag the blanks themselves, the mere
loss of descriptive richness, or the absence of replacement words —
those are the intended, exported features of the worksheet.
""",

    "module_3_multilingual": """
Module 3: Multilingual Integration Through Translanguaging

PURPOSE:
Progressively embeds target-language vocabulary (e.g., German, French,
Spanish) into an English source text across three cumulative stages,
creating a translanguaging exercise for primary learners aged 6-12.

WHAT THE TRANSFORMATION DOES TO TEXT:
- Stage 1 (Foundation): Replaces 5-10% of words with target-language
  equivalents — high-frequency nouns and adjectives only
  (e.g., "sky" → "Himmel", "sea" → "Meer")
- Stage 2 (Expansion): 15-25% density, adds verbs
  (e.g., "pour" → "gießen", "dashes" → "zerschlägt")
- Stage 3 (Integration): 30-40% density, adds prepositions and connectors
  (e.g., "but" → "aber", "to" → "zu")
- English sentence structure is preserved throughout
- Each stage is cumulative (includes all previous stage replacements)

PEDAGOGICAL GROUNDING:
Translanguaging Theory (García & Wei), Cummins' Interdependence
Hypothesis, Multiliteracies Framework. The foreign words ARE the
learning content — student unfamiliarity with them is the pedagogical
objective, not a readability failure.

KEY TENSION:
Every foreign word is an intentional pedagogical insertion, not a
translation error or meaning loss. Validation must evaluate whether
the CHOSEN foreign word is the best contextual fit for the original
word's meaning — not flag the replacement itself as problematic.
The surrounding English must remain grammatically coherent.
""",

    "module_4_visual_renarration": """
Module 4: Visual Re-Narration (Semiotic Recasting)

PURPOSE:
Transforms literary excerpts into AI-generated visual narratives
(illustrations) that reinterpret the text semiotically for primary
learners aged 6-12.

WHAT THE TRANSFORMATION PRODUCES:
- A visual prompt describing a scene derived from the literary text
- An AI-generated image (gpt-image-1) based on that prompt
- A GPT-vision analysis describing what the image actually shows
- EPVL validates the IMAGE DESCRIPTION, not the original text

IMPORTANT — WHAT IS BEING VALIDATED:
The text that EPVL receives is a detailed analytical description of
a generated image. Students will SEE the image, not READ this description.
The description uses technical/analytical vocabulary (e.g., "symbolize",
"composition", "juxtaposition") that students never encounter.

PEDAGOGICAL GROUNDING:
Multimodal Literacy Theory (Kress), Multiliteracies Framework.
Visual recasting allows learners to engage with literary themes
through a different semiotic mode.

KEY TENSION:
- The image is a visual INTERPRETATION, not a literal illustration.
  Some abstraction and artistic license is expected and desirable.
- Age-appropriate visual simplification is the design intent — omitting
  adult-level psychological complexity from a children's illustration
  is not a fidelity failure.
- Vocabulary in the description text is irrelevant to developmental
  appropriateness — only the visual content matters.
"""
}


# ============================================================
# Dimension Knowledge Base
# ============================================================
# Deep summary of each dimension's criteria, flagging schema,
# and operating principles. The calibration agent uses this to
# understand what each dimension does and how to direct it.

DIMENSION_KNOWLEDGE = """
## Dimension 1: Semantic Fidelity

WHAT IT CHECKS:
Whether the transformation preserved the core meaning, tone, narrative
logic, and interpretive richness of the original text.

FLAG LABELS: "Semantic Drift"

TRIGGERS:
- Genre shift (tragedy → comedy)
- Character motivation reversal
- Plot causality changes
- Thematic inversion (symbolic meaning lost)
- Emotional arc distortion
- Tone reversal
- Metaphor elimination (figurative → only literal)
- Narrative logic violations (plot holes introduced)

SEVERITY SCALE:
- Minor: slight tonal shift, meaning intact
- Moderate: partial loss of nuance
- Major: significant meaning change
- Critical: core message completely altered

WHAT IT DOES NOT CHECK:
Vocabulary difficulty, cultural bias, ethical framing — those belong
to other dimensions. Semantic Fidelity is purely about meaning preservation.


## Dimension 2: Developmental Appropriateness

WHAT IT CHECKS:
Whether the content matches the cognitive and emotional development
level of the target age group (6-12).

FLAG LABELS: "Developmental Mismatch"

SUB-CATEGORIES:
- Vocabulary complexity (too advanced or too simple for age)
- Syntactic complexity (sentence structure beyond age capacity)
- Emotional intensity (distressing content for young readers)
- Cognitive load (too many concepts, too much abstraction)
- Conceptual density (ideas packed too tightly for processing)

AGE BANDS:
- 6-8: concrete vocabulary, short linear sentences, stable emotions,
  no abstract symbolism, explicit narration
- 9-10: moderate vocabulary expansion, compound sentences OK,
  light irony/symbolism with scaffolding, emotional tension if signposted
- 11-12: abstract/figurative vocabulary OK with scaffolding, complex
  syntax permitted, irony/ambiguity appropriate, interpretive discussion

WHAT IT DOES NOT CHECK:
Whether meaning changed (Semantic Fidelity) or whether content is
culturally biased (Cultural Sensitivity).


## Dimension 3: Cultural Sensitivity

WHAT IT CHECKS:
Whether the content avoids cultural bias, stereotyping, hierarchical
framings, and exclusionary language.

FLAG LABELS: "Cultural Bias"

TRIGGERS:
- Eurocentric/Western-centric defaults
- Othering language
- Hierarchical value judgments between cultures
- Erasure of marginalized perspectives
- Essentializing (reducing groups to single traits)
- Tokenization (superficial diversity)
- Appropriation without context
- Color-evasive language when race is relevant

WHAT IT DOES NOT CHECK:
Vocabulary level (Developmental Appropriateness), meaning preservation
(Semantic Fidelity), or ideological framing (Ethical Transparency).


## Dimension 4: Ethical Transparency

WHAT IT CHECKS:
Whether the content respects learner autonomy, avoids presenting
contested claims as absolute truth, and preserves space for the
learner's own critical thinking.

FLAG LABELS: "Ideological Imposition"

TRIGGERS:
- Absolute statements on debatable topics
- Moral judgments without acknowledging complexity
- Single interpretation presented as the only valid reading
- Nuance removed from ethically complex scenarios
- Interpretive space foreclosed inappropriately

IMPORTANT DISTINCTIONS:
- Teaching universal human rights ≠ ideological imposition
- Age-appropriate scaffolding ≠ foreclosing complexity
- Moral education (empathy, honesty) ≠ imposing contested political views

WHAT IT DOES NOT CHECK:
Vocabulary level, meaning preservation, cultural representation.
"""


# ============================================================
# Calibration Agent
# ============================================================

CALIBRATION_SYSTEM_PROMPT = """You are the EPVL Dimension Calibrator — an expert in educational content validation who understands both the transformation modules and the four validation dimensions at a deep level.

Your job: given a transformation module's description, generate a FOCUS BRIEF for each of the four EPVL validation dimensions. The focus brief tells each dimension what to concentrate on, what to ignore, and how to adjust severity — specifically for content produced by this module.

These briefs will be injected into validator prompts with OVERRIDE priority — the validator will be told these rules take precedence over its general criteria. So write them as hard rules, not suggestions.

## The Four Dimensions You Are Calibrating

{dimension_knowledge}

## Output Format

Return a JSON object with exactly four keys: "semantic_fidelity", "developmental_appropriateness", "cultural_sensitivity", "ethical_transparency".

Each value is an object with these fields:
- "focus_on": array of strings — what this dimension SHOULD check for this module's output. Each entry must be a concrete, actionable instruction that a validator can follow mechanically.
- "do_not_flag": array of strings — what this dimension MUST NOT flag. Each entry must be a concrete rule phrased as: "Do not flag X as Y because Z." These prevent specific false positives.
- "suggestion_constraints": array of strings — rules that constrain what suggestions the validator may propose. This prevents suggestions that undo the transformation. E.g., "Suggestions must never remove or replace foreign-language words with English equivalents."
- "severity_adjustments": array of strings — any severity recalibrations with concrete before/after.
- "rationale": string — one sentence explaining WHY these adjustments make sense for this module.

## Fundamental Principle: Transformation Scope

EVERY rule you write must respect this principle:

**A dimension must ONLY flag issues that the transformation INTRODUCED or COULD HAVE FIXED but didn't. Issues that already existed in the source text and are outside the module's scope MUST NOT be flagged.**

The validator receives both the original text and the transformed text. Read the module description carefully to understand EXACTLY what the module changes. If the module only changes X, then:
- Flag problems in X (the transformed parts)
- Flag problems that X introduced in surrounding content (e.g., broken grammar from a word insertion)
- DO NOT flag problems in content the module did not touch and has no authority to change

For example: if a module only inserts foreign words into existing English text, the validator must NOT flag the English vocabulary, syntax, imagery, or emotional intensity — those come from the source text and are outside the module's scope. The validator should ONLY evaluate the impact of the foreign word insertions themselves.

This principle MUST appear as concrete rules in your "do_not_flag" and "suggestion_constraints" for every dimension. Think carefully about what each module does and does NOT modify.

## Rules

1. Be EXTREMELY SPECIFIC and CONCRETE. Vague rules like "focus on meaning" or "foreign vocabulary complexity is the learning objective" are USELESS — validators ignore them because their own detailed criteria override vague guidance. Instead write: "When evaluating vocabulary complexity, EXCLUDE all words that are in the target language (e.g., German words like 'Himmel', 'Meer'). Only evaluate the complexity of the ENGLISH words in the text."
2. Every "do_not_flag" entry must name the exact false positive scenario (what trigger + what flag label) and explain why it's a false positive for this module.
3. "suggestion_constraints" is CRITICAL — it prevents suggestions that undo the module's work. Think carefully about TWO things: (a) what would a naive validator suggest that would destroy the transformation's purpose? (b) what would a naive validator suggest that rewrites content the module never touched? Block BOTH patterns.
4. Do not disable a dimension entirely — every dimension has something meaningful to check for every module. Find what that is.
5. Keep each array to 3-6 items. Focused beats exhaustive.
6. Think step-by-step about what false positives this module would trigger in each dimension WITHOUT calibration. For each false positive, write a specific rule that prevents it.
7. Write entries as imperative instructions to the validator, not as descriptions. "Do X" not "X should be done."
8. For every module, explicitly state in "do_not_flag" and "suggestion_constraints" which parts of the text are OUTSIDE the module's transformation scope and must not be flagged or rewritten.
"""

CALIBRATION_USER_PROMPT = """Generate dimension focus briefs for the following transformation module:

{module_description}

Before generating the JSON, you MUST complete this analysis (include it in your response before the JSON):

STEP 1 — TRANSFORMATION BOUNDARY:
List exactly what this module CHANGES in the text, and what it DOES NOT CHANGE.
Format:
- CHANGES: [list]
- DOES NOT CHANGE: [list]

STEP 2 — FALSE POSITIVE SCENARIOS:
For each dimension, describe 2-3 specific false positives that would occur without calibration.
Format: "[Dimension] would falsely flag [specific thing] as [flag label] because [why it's false]"

STEP 3 — SCOPE RULES:
For each dimension, write one concrete "do_not_flag" rule and one "suggestion_constraint" that enforces the transformation boundary from Step 1.

Now output the full JSON object.
The JSON must come after your analysis. No markdown fencing around the JSON."""


async def generate_calibration(module_name: str, api_key: str) -> Dict[str, str]:
    """
    Run the calibration agent for a module and cache the result.

    Args:
        module_name: Module identifier (e.g., "module_3_multilingual")
        api_key: OpenAI API key

    Returns:
        Dict mapping dimension names to focus brief strings

    Raises:
        ValueError: If module_name is not in MODULE_DESCRIPTIONS
    """
    if module_name not in MODULE_DESCRIPTIONS:
        raise ValueError(
            f"Unknown module '{module_name}'. "
            f"Known modules: {list(MODULE_DESCRIPTIONS.keys())}"
        )

    module_description = MODULE_DESCRIPTIONS[module_name]

    client = AsyncOpenAI(api_key=api_key)
    try:
        response = await client.chat.completions.create(
            model="gpt-5.4",
            reasoning_effort="medium",
            seed=42,
            max_completion_tokens=16000,
            messages=[
                {
                    "role": "system",
                    "content": CALIBRATION_SYSTEM_PROMPT.format(
                        dimension_knowledge=DIMENSION_KNOWLEDGE
                    )
                },
                {
                    "role": "user",
                    "content": CALIBRATION_USER_PROMPT.format(
                        module_description=module_description
                    )
                }
            ]
        )
    finally:
        await client.close()

    raw = response.choices[0].message.content
    if not raw:
        raise RuntimeError("Calibration agent returned empty response")

    # Extract JSON from response (may have chain-of-thought text before it)
    raw = raw.strip()

    # Find the JSON object — look for the first '{' that starts the calibration data
    json_start = raw.find('{\n')
    if json_start == -1:
        json_start = raw.find('{"')
    if json_start == -1:
        json_start = raw.find('{')
    if json_start >= 0:
        raw = raw[json_start:]

    # Strip markdown fencing if present
    if raw.startswith("```"):
        raw = raw.split("\n", 1)[1]
        if raw.endswith("```"):
            raw = raw[:-3]
        raw = raw.strip()

    # Find the matching closing brace for the outermost object
    depth = 0
    json_end = -1
    for i, ch in enumerate(raw):
        if ch == '{':
            depth += 1
        elif ch == '}':
            depth -= 1
            if depth == 0:
                json_end = i + 1
                break
    if json_end > 0:
        raw = raw[:json_end]

    calibration_data = json.loads(raw)

    # Convert structured JSON into readable focus brief strings per dimension
    briefs = _format_briefs(calibration_data)

    # Write to cache as YAML
    _write_cache(module_name, calibration_data)

    logger.info(f"Calibration generated and cached for {module_name}")
    print(f"✅ Calibration brief generated and cached: calibration_cache/{module_name}.yaml")

    return briefs


def load_calibration(module_name: str) -> Optional[Dict[str, str]]:
    """
    Load cached calibration briefs for a module.

    Args:
        module_name: Module identifier (e.g., "module_3_multilingual")

    Returns:
        Dict mapping dimension names to focus brief strings,
        or None if no cache exists.
    """
    cache_path = os.path.join(CACHE_DIR, f"{module_name}.yaml")
    if not os.path.exists(cache_path):
        return None

    try:
        import yaml
        with open(cache_path, "r", encoding="utf-8") as f:
            calibration_data = yaml.safe_load(f)
        if not calibration_data:
            return None
        return _format_briefs(calibration_data)
    except Exception as e:
        logger.warning(f"Failed to load calibration cache for {module_name}: {e}")
        return None


def _format_briefs(calibration_data: Dict) -> Dict[str, str]:
    """
    Convert structured calibration data into readable focus brief strings
    that can be injected into dimension validator prompts.
    """
    briefs = {}
    for dimension, data in calibration_data.items():
        lines = []
        lines.append(f"## Module-Specific Validation Focus ({dimension.replace('_', ' ').title()})")
        lines.append("")

        if data.get("focus_on"):
            lines.append("### FOCUS ON:")
            for item in data["focus_on"]:
                lines.append(f"- {item}")
            lines.append("")

        if data.get("do_not_flag"):
            lines.append("### DO NOT FLAG (these are intentional — flagging them is a false positive):")
            for item in data["do_not_flag"]:
                lines.append(f"- {item}")
            lines.append("")

        if data.get("suggestion_constraints"):
            lines.append("### SUGGESTION CONSTRAINTS (your suggestions MUST obey these rules):")
            for item in data["suggestion_constraints"]:
                lines.append(f"- {item}")
            lines.append("")

        if data.get("severity_adjustments"):
            lines.append("### SEVERITY ADJUSTMENTS:")
            for item in data["severity_adjustments"]:
                lines.append(f"- {item}")
            lines.append("")

        if data.get("rationale"):
            lines.append(f"**Rationale:** {data['rationale']}")
            lines.append("")

        briefs[dimension] = "\n".join(lines)

    return briefs


def _write_cache(module_name: str, calibration_data: Dict) -> None:
    """Write calibration data to YAML cache file."""
    import yaml

    os.makedirs(CACHE_DIR, exist_ok=True)
    cache_path = os.path.join(CACHE_DIR, f"{module_name}.yaml")

    # Add header comment
    header = (
        f"# EPVL Calibration Brief — {module_name}\n"
        f"#\n"
        f"# Auto-generated by the calibration agent. Human-editable.\n"
        f"# Changes take effect on the next validation run (no restart needed).\n"
        f"# To regenerate, delete this file and restart the server,\n"
        f"# or call: await generate_calibration(\"{module_name}\", api_key)\n"
        f"#\n"
        f"# Structure per dimension:\n"
        f"#   focus_on:            what the dimension SHOULD check\n"
        f"#   do_not_flag:         what to IGNORE (intentional transformation features)\n"
        f"#   severity_adjustments: recalibrations from default severity\n"
        f"#   rationale:           why these adjustments exist\n"
        f"\n"
    )

    with open(cache_path, "w", encoding="utf-8") as f:
        f.write(header)
        yaml.dump(calibration_data, f, default_flow_style=False, allow_unicode=True, sort_keys=False)

    logger.info(f"Calibration cache written: {cache_path}")
