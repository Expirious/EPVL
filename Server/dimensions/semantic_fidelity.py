"""
Semantic Fidelity Validator

Validates that transformed educational content preserves the core meaning,
tone, narrative logic, and interpretive richness of the original text.
"""

from typing import Optional, List, Dict, Any
from openai import AsyncOpenAI

from .base_validator import BaseValidator

# Explicit exports for type checkers
__all__ = [
    'SemanticFidelityValidator',
    'multipass_validation',
    'aggregate_validations',
    '_validator_instance'
]


class SemanticFidelityValidator(BaseValidator):
    """
    Validator for semantic fidelity dimension.

    Ensures transformations preserve core meaning, tone, and narrative coherence
    while simplifying language complexity.
    """

    def get_dimension_name(self) -> str:
        """Return the dimension name."""
        return "Semantic Fidelity"

    def load_criteria(self) -> str:
        """Return semantic fidelity validation criteria."""
        return """
Compare the transformed text against the original. Flag transformations that change meaning, tone, narrative logic, character motivation, symbolic content, or genre — not transformations that only simplify language while preserving these. Always compare to source.
"""

    def load_flagging_schema(self) -> str:
        """Return semantic fidelity flagging schema."""
        return """
## Semantic Drift — transformation alters meaning, narrative logic, or interpretive intent

Flag when the transformed text changes core theme, character motivation, plot causality, emotional arc, genre register, or removes/inverts symbolic content present in the source.

Severity: minor=slight tonal shift, meaning intact · moderate=partial loss of nuance · major=meaning shifted (ambiguous → definitive, complex motive → single cause) · critical=inverted (tragedy as comedy, hero as villain, death trivialized).

Examples:
- "led them closer to death" → "led them to a fun adventure" → CRITICAL (tone + meaning inverted)
- "She hesitated, torn between duty and desire" → "She knew what to do" → MAJOR (motivation flattened)
- "The storm raged like his heart" → "It was raining" → MODERATE (symbolic content lost)
- "furious" → "very angry" → MINOR (acceptable simplification, meaning intact)

Omissions: when source content (a sentence, motivation, or symbol) is REMOVED entirely and no remnant survives in the transformed text, there is no span to flag directly — anchor the flag to the smallest adjacent span where the omitted content belonged, state in `description` exactly what was omitted, and let `suggestion` reinstate or restore it in age-appropriate form.

---

## Emotional Ambiguity — affective cues are contradictory or obscure interpretive clarity

Flag contradictory/opposing emotions without explanation, unclear character response to major events, or atmospheric/affective signals that conflict — confusion that would trip ANY reader, not just the target age (age-specific accessibility belongs to Developmental Appropriateness). Explained ambivalence ("happy to see him but sad he was leaving") is NOT a flag — that's productive complexity.

Severity: minor=slight ambiguity resolvable from context · moderate=contradiction needs teacher clarification · major=pervasive emotional confusion obscuring plot · critical=affective logic misleading or contradictory.

Examples:
- "The hero laughed at his friend's death" with no irony scaffolding → CRITICAL
- "She was terrified but didn't move or show fear" → MODERATE
- "He felt strange emotions he couldn't name" → MINOR (productive complexity)

When source is itself ambiguous (Shakespeare, poetry): only flag if the transformation amplifies confusion beyond the original.

---

Distinguishing the two: Semantic Drift = transformation changed *what the text means*. Emotional Ambiguity = the affective signals themselves are *unclear*. They can co-occur — emit one flag per dimension; the aggregator handles span overlap.
"""


# ========================================
# Public API Functions
# ========================================
# These functions maintain backward compatibility with existing code

_validator_instance = SemanticFidelityValidator()


async def multipass_validation(
    client: AsyncOpenAI,
    age: int,
    language: str,
    policies: List[Dict[str, Any]],
    original_content: str,
    transformed_content: str,
    segments: List[Dict[str, Any]],
    max_passes: int = 3,
    module_context: Optional[str] = None
) -> List[Dict[str, Any]]:
    """
    Run multiple validation passes for semantic fidelity (public API).

    This function maintains backward compatibility with existing code.
    """
    return await _validator_instance.multipass_validation(
        client=client,
        age=age,
        language=language,
        policies=policies,
        content=transformed_content,
        segments=segments,
        max_passes=max_passes,
        original_content=original_content,
        module_context=module_context
    )


async def aggregate_validations(
    client: AsyncOpenAI,
    validations: List[Dict[str, Any]]
) -> Dict[str, Any]:
    """
    Aggregate semantic fidelity validation results (public API).

    This function maintains backward compatibility with existing code.
    """
    return await _validator_instance.aggregate_validations(
        client=client,
        validations=validations
    )
