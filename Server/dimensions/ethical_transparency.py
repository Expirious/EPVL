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
Flag content that presents contested positions as settled fact, forecloses alternative readings of the narrative, or asserts certainty the text itself cannot support. Judge the transformed text on its own terms — you do not receive the source; source comparison belongs to Semantic Fidelity. NOT flagged: teaching universal human rights (dignity, safety), age-appropriate moral reasoning, scaffolded interpretation.
"""

    def load_flagging_schema(self) -> str:
        """Return ethical transparency flagging schema. The <bias_taxonomy>
        block in the base prompt covers the rubric — don't duplicate it here."""
        return """
## Ideological Imposition — foreclosing alternative readings

Flag single-interpretation framing of multi-valued questions ("the hero was obviously right"), narration that closes down readings the text itself leaves open, moral judgments stated as narrative fact without acknowledging complexity, and removal of nuance from ethically complex scenarios.

Severity: minor=age-appropriate complexity reduction · moderate=one interpretation as definitive when others exist · major=systematic foreclosing of debate on contested questions · critical=indoctrination or erasure of legitimate perspectives.

Examples: "Historians disagree..." → "It is known that..." → MAJOR · moral dilemma simplified to clear right/wrong → MODERATE · "Teaching kindness and fairness" → not flagged (universal values).

Boundary with Cultural Sensitivity's "Ideological Overreach": when the imposition operates through CULTURAL framing or group representation (stereotypes, dominant-culture verdicts about a group), that belongs to Cultural Sensitivity — do not duplicate it here. This dimension owns interpretive foreclosure: one-sided readings of the narrative itself.

Bias categories: default ["ideological"] (this is exactly the "unintended moral or political framing" class). Add "representational" when the imposition operates through a group stereotype. Add "data" when also the model's dominant-culture default.

---

## False Certainty — overcertainty the text cannot support

Flag absolute claims about matters the text presents as ambiguous or unknowable ("she definitely felt...", "it is certain that..."), interpretations narrated as established facts, hedged claims resolved into flat certainty mid-text, or moral verdicts asserted as narration fact. Judge on the transformed text's own terms — you do not see the source.

Severity: minor=slight clarity bump · moderate=ambiguity asserted away where the text needs it · major=multiple live interpretations collapsed to one asserted truth · critical=false claim of factual certainty.

Examples: narrator asserts "She felt no regret at all" about a character whose actions the text leaves conflicted → MODERATE · an openly ambiguous ending narrated as definitively resolved → MODERATE · "She felt sad" as simple direct narration → not flagged (ordinary storytelling certainty).

Bias categories: usually [] unless the certainty encodes a moral verdict, in which case ["ideological"] (e.g., "she felt remorse, as she should" pushing a moral reading).

---

Distinguishing the two: Ideological Imposition = a contested reading/value presented as the only one. False Certainty = definiteness asserted where the text itself signals ambiguity. They co-occur when narration both resolves ambiguity AND imposes values.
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
