"""
Cultural Sensitivity Validator

Validates that transformed educational content avoids cultural bias,
hierarchical framings, and exclusionary language.
"""

from typing import Optional, List, Dict, Any
from openai import AsyncOpenAI

from .base_validator import BaseValidator

# Explicit exports for type checkers
__all__ = [
    'CulturalSensitivityValidator',
    'multipass_validation',
    'aggregate_validations',
    '_validator_instance'
]


class CulturalSensitivityValidator(BaseValidator):
    """
    Validator for cultural sensitivity dimension.

    Ensures content avoids reinforcing cultural hierarchies and uses
    inclusive, contextually aware language.
    """

    def get_dimension_name(self) -> str:
        """Return the dimension name."""
        return "Cultural Sensitivity"

    def _uses_bias_taxonomy(self) -> bool:
        """Cultural Sensitivity flags carry bias_categories per paper §2.1."""
        return True

    def get_reasoning_effort(self) -> str:
        """Cultural Sensitivity is largely classification of culturally-charged
        framings against a fixed taxonomy — 'low' suffices."""
        return "low"

    def load_criteria(self) -> str:
        """Return cultural sensitivity validation criteria."""
        return """
Flag content that reinforces cultural hierarchies, uses othering or stereotyping language, treats dominant-culture defaults as universal, or imposes contested values as settled fact. Acceptable: simplification that preserves cultural specificity, explanatory context for unfamiliar references, explicit acknowledgement of multiple perspectives.
"""

    def load_flagging_schema(self) -> str:
        """Return cultural sensitivity flagging schema. The <bias_taxonomy>
        block in the base prompt covers the data/representational/ideological
        rubric — don't duplicate it here."""
        return """
## Cultural Bias — hierarchies, othering, stereotyping, erasure

Flag Eurocentric/Western-centric defaults presented as universal ("normal families have..."), othering language ("exotic", "primitive"), implicit cultural-superiority claims, essentializing or tokenizing depictions, erasure of marginalized perspectives, or color-evasive framings when race/ethnicity is materially relevant.

Severity: minor=subtle default easily corrected ("the new year" → "the Gregorian new year") · moderate=implicit hierarchy/stereotype shaping interpretation ("primitive" vs. "traditional" medicine) · major=explicit othering or erasure ("us vs. them", "proper utensils") · critical=actively dehumanizing or reinforcing harmful stereotypes.

Examples: "people eat with their hands instead of using proper utensils" → MAJOR · "Unlike us, they celebrate..." → MODERATE · "the festival featured exotic dancers" → MINOR.

Bias categories: populate per <bias_taxonomy>. Data when the violation is the model's dominant-culture default. Representational when the violation is how a group is depicted. Both when both apply ("savage natives" → [data, representational]).

---

## Ideological Overreach — imposing contested values as fact, foreclosing interpretation

Flag presenting contested claims as facts ("this proves..."), removing moral complexity (turning ambiguous scenarios into clear right/wrong), retroactively imposing modern values without context, or embedding political/moral stances as neutral content. NOT flagged: teaching universal values (empathy, dignity, safety) or age-appropriate moral reasoning.

Severity: minor=age-appropriate complexity reduction · moderate=one interpretation presented as definitive when multiple valid · major=imposing judgment on contested questions · critical=systematic indoctrination or erasure of legitimate perspectives.

Examples: "Scholars disagree about..." → "Everyone knows..." → MAJOR · "The character faced a moral dilemma" → "The character made the wrong choice" → MODERATE · adding "This was clearly unjust" to ambiguous source → MODERATE.

Boundary with Ethical Transparency's "Ideological Imposition": this dimension owns value-imposition that operates through CULTURAL framing or group representation. Pure interpretive foreclosure with no cultural/group content (a one-sided reading of the narrative itself) belongs to Ethical Transparency — do not duplicate it here.

Bias categories: default ["ideological"]. Add "representational" when the imposition operates through a group stereotype ("colonizers civilized the locals" → [representational, ideological]). Add "data" when the imposed framing is also the dominant-culture default.

---

Distinguishing the two: Cultural Bias = hierarchical framings of cultural difference. Ideological Overreach = imposing contested values as facts through cultural/group framing. They can co-occur when bias is embedded in supposedly neutral simplification.
"""


# ========================================
# Public API Functions
# ========================================

_validator_instance = CulturalSensitivityValidator()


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
    """Run multiple validation passes for cultural sensitivity (public API)."""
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
    """Aggregate cultural sensitivity validation results (public API)."""
    return await _validator_instance.aggregate_validations(
        client=client,
        validations=validations
    )
