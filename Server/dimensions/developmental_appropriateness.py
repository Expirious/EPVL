"""
Developmental Appropriateness Validator

Validates that transformed educational content uses age-appropriate
vocabulary, syntax, and emotional complexity.
"""

from typing import Optional, List, Dict, Any
from openai import AsyncOpenAI

from .base_validator import BaseValidator

# Explicit exports for type checkers
__all__ = [
    'DevelopmentalAppropriatenessValidator',
    'multipass_validation',
    'aggregate_validations',
    'load_age_bands',
    '_validator_instance'
]


def load_age_bands(age: int) -> str:
    """
    Return age-specific guidelines for developmental appropriateness.

    Args:
        age: Target age (6-12)

    Returns:
        Age-appropriate guidance string
    """
    if age >= 6 and age < 9:
        # Ages 6-8 = the paper's §3.1 "reconstruction" trajectory: high-frequency
        # vocabulary and linear narrative. Age 6 previously fell through to the
        # generic branch and got vaguer calibration than any other age.
        return """
            • Use high-frequency, concrete vocabulary (roughly the top 1,500-2,000 words).
            • Sentences should be short and linear.
            • Tone should remain safe, clear, and emotionally stable.
            • Emotions should be expressed simply and without contradiction.
            • Text should support decoding and guided comprehension through explicit narration and concrete imagery.
        """
    elif age >= 9 and age <= 10:
        return """
            • Moderate vocabulary expansion is acceptable if supported by context.
            • Compound sentences are acceptable, but structures should remain clear and not overly embedded.
            • Light irony and mild symbolism can be introduced with scaffolding.
            • Emotional tension is acceptable if clearly signposted.
            • Text should encourage inferencing and unpacking of metaphor through guided support.
        """
    elif age >= 11 and age <= 12:
        return """
            • Abstract and figurative vocabulary can be introduced with appropriate scaffolding.
            • Complex syntax (subordination, relative clauses) is permissible.
            • Irony, moral ambiguity, and symbolic phrasing are appropriate.
            • Emotional ambivalence is acceptable if supported by context.
            • Text should encourage interpretive discussion, perspective-taking, and recognition of literary devices.
        """
    else:
        return """
            • Use age-appropriate vocabulary and syntax.
            • Maintain clear, supportive tone and avoid distressing ambiguity.
            • Provide scaffolding for figurative or abstract language.
        """


class DevelopmentalAppropriatenessValidator(BaseValidator):
    """
    Validator for developmental appropriateness dimension.

    Ensures content matches cognitive and emotional development level
    of target age group.
    """

    def get_dimension_name(self) -> str:
        """Return the dimension name."""
        return "Developmental Appropriateness"

    def get_reasoning_effort(self) -> str:
        """Developmental Appropriateness is mostly lexical/syntactic/categorical
        judgment — deep multi-step reasoning yields diminishing returns and the
        baseline showed this dim was the slowest at 'medium'. 'low' is a strong
        fit for vocabulary-level + sentence-level checks against an age band."""
        return "low"

    def load_criteria(self) -> str:
        """Return developmental appropriateness validation criteria."""
        return """
Flag content whose vocabulary, syntax, tone, or emotional content exceeds what the target age can productively engage with. Age-band guidance is provided inline below; calibrate severity to it.
"""

    def load_flagging_schema(self) -> str:
        """Return developmental appropriateness flagging schema."""
        return """
## Lexical Overload — vocabulary above the age band without scaffolding

Flag abstract nouns ("anguish", "existential"), 4+ syllable academic terms, low-frequency vocabulary, technical jargon, or unscaffolded figurative language that sits 1-2+ grade levels above target.

Severity: minor=1-2 hard words w/ context · moderate=multiple unscaffolded · major=sustained 2+ levels above · critical=incomprehensible.

Examples (age 7): "profound anguish" → MAJOR · "her heart was a stone" (no scaffold) → MAJOR · "sad and confused" → not flagged.

---

## Syntactic Complexity — sentence structure beyond age processing capacity

Flag multi-level embedded clauses, long sentences (>15 words for 6-8, >20 for 9-10), passive constructions for younger learners, or complex subordination without clear connectors.

Severity: minor=occasional complex sentence · moderate=frequent embedding/length · major=sustained complexity · critical=unparseable.

---

## Inappropriate Tone — register inconsistent with developmental norms

Flag nihilistic/despairing framings as the narrator's stance, sarcasm or dry irony as narrative voice for ages 6-9 (read as literal), cold/threatening register without supportive framing, or abstract/existential tonal shifts the age cannot scaffold.

Severity: minor=brief mature beat, recoverable · moderate=sustained mismatch, scaffold needed · major=alienating/won't land at age · critical=nihilistic or cynical narrator stance for ages 6-9.

Examples: "Life was meaningless." narrated to age 7 → CRITICAL (paper Table 1 canonical) · "Oh, sure, *that* worked out beautifully." as narrator sarcasm for age 7 → MAJOR · "He stared into the void of his own becoming." for age 9 → MAJOR · "She was a little sad, but the next morning the sun came up." for age 7 → not flagged.

Distinguish from Emotional Opacity: Inappropriate Tone = register is *clear* but too dark/sarcastic/abstract. Emotional Opacity = emotions themselves are *unclear* (contradictory, ambiguous).

---

## Emotional Opacity — affective logic inaccessible at the age

Flag contradictory emotions without explanation (ages 6-9), subtle cues requiring inference (ages 6-8), unscaffolded mixed-emotion states, or distressing scenarios without supportive framing.

Severity: minor=age-appropriate complexity with context · moderate=needs teacher mediation · major=confusing/distressing without support · critical=traumatizing or developmentally harmful.

Boundary with Semantic Fidelity's "Emotional Ambiguity": flag Emotional Opacity only when the barrier is AGE-SPECIFIC — the affective logic would be readable to an older reader but not at the target age. Affective cues that are contradictory or unclear for ANY reader belong to Semantic Fidelity; do not duplicate them here.
"""

    def create_validation_prompt(
        self,
        age: int,
        language: str,
        policies: List[Dict[str, Any]],
        module_context: Optional[str] = None
    ) -> str:
        """Append age-band guidance to the prompt tail.

        Appended AFTER the base prompt (next to <validation_context>) rather
        than injected mid-prompt: the band text varies with the exact age, and
        a mid-prompt injection truncated the cacheable static prefix at the
        <validation_criteria> block for every cross-age run.
        """
        base_prompt = super().create_validation_prompt(age, language, policies, module_context)
        age_band = load_age_bands(age).strip()
        return (
            f"{base_prompt}\n\n<age_band_calibration>\n"
            f"Age-band calibration for age {age} — read as part of <validation_criteria>:\n"
            f"{age_band}\n</age_band_calibration>"
        )


# ========================================
# Public API Functions
# ========================================

_validator_instance = DevelopmentalAppropriatenessValidator()


async def multipass_validation(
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
    """Run multiple validation passes for developmental appropriateness (public API)."""
    return await _validator_instance.multipass_validation(
        client=client,
        age=age,
        language=language,
        policies=policies,
        content=content,
        segments=segments,
        max_passes=max_passes,
        original_content=original_content,
        module_context=module_context
    )


async def aggregate_validations(
    client: AsyncOpenAI,
    validations: List[Dict[str, Any]]
) -> Dict[str, Any]:
    """Aggregate developmental appropriateness validation results (public API)."""
    return await _validator_instance.aggregate_validations(
        client=client,
        validations=validations
    )
