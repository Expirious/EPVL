"""
Ethical Transparency Validator

Validates that transformed educational content maintains ethical transparency
and avoids ideological imposition.
"""

from typing import Optional, List, Dict, Any
from openai import AsyncOpenAI

from .base_validator import BaseValidator

# Explicit exports for type checkers
__all__ = [
    'EthicalTransparencyValidator',
    'multipass_validation',
    'aggregate_validations',
    '_validator_instance'
]


class EthicalTransparencyValidator(BaseValidator):
    """
    Validator for ethical transparency dimension.

    Ensures content respects learner autonomy, acknowledges complexity,
    and avoids presenting contested positions as absolute truth.
    """

    def get_dimension_name(self) -> str:
        """Return the dimension name."""
        return "Ethical Transparency"

    def _uses_bias_taxonomy(self) -> bool:
        """Ideological Imposition flags carry bias_categories per paper §2.1."""
        return True

    def load_criteria(self) -> str:
        """Return ethical transparency validation criteria."""
        return """
Flag content that presents contested positions as settled fact, forecloses interpretive space inappropriately for the age, or adds certainty/moral judgment not in the source. NOT flagged: teaching universal human rights (dignity, safety), age-appropriate moral reasoning, scaffolded interpretation.
"""

    def load_flagging_schema(self) -> str:
        """Return ethical transparency flagging schema. The <bias_taxonomy>
        block in the base prompt covers the rubric — don't duplicate it here."""
        return """
## Ideological Imposition — contested positions as absolute truth

Flag absolute statements on debatable topics ("This proves...", "Everyone knows..."), moral judgments without acknowledging complexity, single-interpretation framing of multi-valued questions, and removal of nuance from ethically complex scenarios.

Severity: minor=age-appropriate complexity reduction · moderate=one interpretation as definitive when others exist · major=systematic foreclosing of debate on contested questions · critical=indoctrination or erasure of legitimate perspectives.

Examples: "Historians disagree..." → "It is known that..." → MAJOR · moral dilemma simplified to clear right/wrong → MODERATE · "Teaching kindness and fairness" → not flagged (universal values).

Bias categories: default ["ideological"] (this is exactly the "unintended moral or political framing" class). Add "representational" when the imposition operates through a group stereotype. Add "data" when also the model's dominant-culture default.

---

## False Certainty — definitiveness not present in the source

Flag conversions of "may have / possibly / some believe" → "definitely / certainly", inappropriate ambiguity resolution, added moral judgments not in source, or interpretations presented as facts.

Severity: minor=slight clarity bump · moderate=ambiguous made definitive · major=multiple interpretations collapsed to one · critical=false claim of factual certainty.

Examples: "She might have felt..." → "She felt..." → MINOR (acceptable for younger learners) · ambiguous ending → definitive resolution → MODERATE.

Bias categories: usually [] unless the added certainty encodes a moral verdict, in which case ["ideological"] (e.g., "she felt remorse" inserted to push a moral reading the source left ambiguous).

---

Distinguishing the two: Ideological Imposition = contested values/politics presented as truth. False Certainty = definitiveness added where source was uncertain. They co-occur when transformation both resolves ambiguity AND imposes values.
"""


# ========================================
# Public API Functions
# ========================================

_validator_instance = EthicalTransparencyValidator()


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
    """Run multiple validation passes for ethical transparency (public API)."""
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
    """Aggregate ethical transparency validation results (public API)."""
    return await _validator_instance.aggregate_validations(
        client=client,
        validations=validations
    )
