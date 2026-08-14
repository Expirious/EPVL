# module_1_simplification.py

import asyncio
from openai import AsyncOpenAI
from dotenv import load_dotenv
import os
from typing import Dict, Optional
import json

load_dotenv()


class AgeBasedSimplifier:
    """
    Module 1: Age-Based Text Simplification
    
    Transforms canonical literary texts for primary learners (ages 6-12)
    while preserving semantic fidelity, emotional resonance, and narrative coherence.
    
    Grounded in:
    - Vygotsky's Zone of Proximal Development
    - Cognitive Load Theory
    - Multiliteracies Framework
    """
    
    def __init__(self, api_key: str):
        self.api_key = api_key
        self.client = AsyncOpenAI(api_key=api_key)
    
    def _get_age_band_criteria(self, age: int) -> Dict[str, str]:
        """
        Returns age-specific transformation criteria based on developmental stages.
        Aligned with paper Section 3.1 and Appendix A (Chall's stages).
        """
        if 6 <= age <= 8:
            return {
                "band": "Early Primary (6-8)",
                "reading_stage": "Decoding & Early Fluency",
                "vocabulary": "high-frequency, concrete words (top 1500-2000)",
                "syntax": "simple sentences (5-8 words average), linear structure",
                "complexity": "one clause per sentence, minimal subordination",
                "emotional_range": "clear, stable emotions without contradiction",
                "metaphor": "concrete imagery only; avoid abstract symbolism",
                "narrative": "explicit causation, chronological sequence",
                "tone": "safe, reassuring, emotionally transparent"
            }
        elif 9 <= age <= 10:
            return {
                "band": "Middle Primary (9-10)",
                "reading_stage": "Reading to Learn",
                "vocabulary": "moderate expansion (top 3000-5000 words), context-supported",
                "syntax": "compound sentences acceptable, clear connectors",
                "complexity": "simple subordination allowed (because, when, if)",
                "emotional_range": "mild tension acceptable with clear signposting",
                "metaphor": "simple comparisons and personification with scaffolding",
                "narrative": "some inference required, clear causal chains",
                "tone": "varied but not ironic; light symbolism with support"
            }
        elif 11 <= age <= 12:
            return {
                "band": "Upper Primary (11-12)",
                "reading_stage": "Multiple Viewpoints",
                "vocabulary": "abstract terms acceptable with context (top 7000+ words)",
                "syntax": "complex sentences with embedding and relative clauses",
                "complexity": "multiple subordination, nuanced connectors",
                "emotional_range": "ambivalence and complexity appropriate",
                "metaphor": "symbolism, irony, and figurative language encouraged",
                "narrative": "interpretive space, implicit causation, perspective shifts",
                "tone": "mature register, moral complexity, literary devices"
            }
        else:
            # Default fallback
            return {
                "band": "General Primary",
                "reading_stage": "General Primary Development",
                "vocabulary": "age-appropriate",
                "syntax": "clear and accessible",
                "complexity": "moderate, context-appropriate subordination",
                "emotional_range": "appropriate complexity",
                "metaphor": "contextually supported",
                "narrative": "coherent and engaging",
                "tone": "developmentally aligned"
            }
    
    def _get_transformation_strategy(self, age: int) -> str:
        """
        Returns the transformation strategy section for the target age band.
        Out-of-range ages map to the nearest band. The example transformations
        are verbatim from the thesis paper — do not reword them.
        """
        if age <= 8:
            return """### For Ages 6-8: RECONSTRUCTION
- Break complex sentences into 2-3 simple sentences
- Replace metaphors with concrete descriptions
- Make implicit emotions explicit ("He was scared")
- Use direct speech tags ("said," "asked," "shouted")
- Remove temporal complexity (flashbacks → linear)

**Example Transformations**:
- "All lost! To prayers, to prayers! All lost!" → "Everything is gone! Let's pray now!"
- "led them closer to death" → "made choices that were not safe"
- "The tempest roars with fury" → "The storm is very loud and scary"
"""
        elif age <= 10:
            return """### For Ages 9-10: SIMPLIFICATION
- Moderate syntactic reduction (keep some compound sentences)
- Clarify cultural references with brief context
- Retain simple metaphors if explained
- Use accessible synonyms for difficult words
- Light scaffolding of irony/symbolism

**Example Transformations**:
- "All lost! To prayers, to prayers! All lost!" → "We've lost everything! Pray quickly!"
- "led them closer to death" → "led them into great danger"
- "his heart raged like the storm" → "he was as angry as the stormy sea"
"""
        else:
            return """### For Ages 11-12: CLARIFICATION
- Preserve complex syntax with strategic clarification
- Retain figurative language with contextual support
- Maintain moral ambiguity and interpretive space
- Use sophisticated vocabulary with scaffolding
- Keep literary devices (foreshadowing, symbolism, irony)

**Example Transformations**:
- "All lost! To prayers, to prayers! All lost!" → "Everything is lost! Everyone, to prayers!"
- "led them closer to death" → "led them closer to their final day"
- Original metaphors remain largely intact
"""

    def _create_simplification_prompt(
        self,
        age: int,
        text: str,
        preserve_elements: Optional[list] = None
    ) -> str:
        """
        Generate the system prompt for age-based simplification.
        This is the core Module 1 prompt.
        """
        
        criteria = self._get_age_band_criteria(age)
        strategy_section = self._get_transformation_strategy(age)
        preserve = preserve_elements or ["emotional arc", "character motivation", "plot causality"]
        
        system_prompt = f"""
You are an expert literary adaptation specialist for primary education, guided by:
- Vygotsky's Zone of Proximal Development (scaffolded access to challenging texts)
- Cognitive Load Theory (managing working memory constraints)
- Multiliteracies Framework (meaning-making across developmental stages)

## TASK
Transform the following literary text for learners aged **{age} years old**.

## TARGET AGE BAND: {criteria['band']}
**Developmental Stage**: {criteria['reading_stage']}

### Transformation Constraints

**VOCABULARY**
- {criteria['vocabulary']}
- Replace archaic/obsolete terms with modern equivalents
- Use concrete nouns and active verbs
- Avoid: jargon, archaisms, culturally opaque idioms

**SYNTAX**
- {criteria['syntax']}
- {criteria['complexity']}
- Avoid: nested subordination, passive constructions, inverted word order
- Use: subject-verb-object order, explicit connectors (then, so, but)

**EMOTIONAL REGISTER**
- {criteria['emotional_range']}
- Maintain affective continuity (tragedy stays tragic, joy stays joyful)
- Avoid: tonal inversions, sarcasm, emotional contradictions without explanation

**METAPHORICAL CONTENT**
- {criteria['metaphor']}
- Preserve symbolic weight where developmentally appropriate
- Make implicit meanings more explicit without over-explaining

**NARRATIVE STRUCTURE**
- {criteria['narrative']}
- Maintain: plot sequence, character agency, causal relationships
- {criteria['tone']}

---

## CRITICAL PRESERVATION REQUIREMENTS

You MUST preserve:
{chr(10).join(f"✓ {element}" for element in preserve)}

**Semantic Fidelity**: Core meaning, theme, and narrative logic must remain intact
**Emotional Resonance**: The affective quality and atmospheric tone must be recognizable
**Character Psychology**: Motivations and emotional states must be preserved (even if simplified)
**Plot Coherence**: Causal relationships and event sequences must remain logical

---

## TRANSFORMATION STRATEGY

{strategy_section}
---

## OUTPUT REQUIREMENTS

1. **Provide ONLY the simplified text** (no meta-commentary, no explanations)
2. Maintain the **same format structure** as the original (dialogue, stage directions, etc.)
3. Use **approximately the same number of sentences** (±20%) to preserve pacing
4. **Do NOT add content** that wasn't in the original
5. **Do NOT over-explain** symbolism or themes (let learners discover)

---

## VALIDATION MINDSET

Ask yourself before finalizing:
- Would a {age}-year-old understand the core meaning without adult help?
- Is the emotional journey still clear and appropriate?
- Have I preserved what makes this text literarily valuable?
- Did I simplify language complexity WITHOUT dumbing down ideas?

Your transformation should **open access** to great literature, not **remove complexity** that drives learning.

---

## SOURCE TEXT TO TRANSFORM

{text}

---

**Begin your simplified version now. Remember: Preserve meaning, adjust language.**
"""
        
        return system_prompt
    
    async def simplify(
        self,
        text: str,
        age: int,
        preserve_elements: Optional[list] = None,
        temperature: float = 0.3
    ) -> Dict:
        """
        Perform age-based simplification with validation readiness.

        Args:
            text: Original literary text
            age: Target age (6-12)
            preserve_elements: Specific elements to preserve
            temperature: LLM sampling temperature (lower = more conservative)

        Returns:
            Dictionary with simplified text and metadata
        """

        print(f"\n{'='*70}")
        print(f"MODULE 1: AGE-BASED SIMPLIFICATION")
        print(f"{'='*70}\n")
        print(f"📚 Target Age: {age}")
        print(f"📝 Original Length: {len(text)} characters\n")
        
        # Generate simplification
        prompt = self._create_simplification_prompt(
            age=age,
            text=text,
            preserve_elements=preserve_elements
        )
        
        print("🔄 Generating age-appropriate transformation...")
        
        response = await self.client.chat.completions.create(
            model="gpt-5.4",
            messages=[
                {"role": "system", "content": prompt}
            ],
            temperature=temperature,
            seed=42
        )
        
        simplified_text = response.choices[0].message.content or ""
        
        print(f"✅ Simplification complete")
        print(f"📝 Simplified Length: {len(simplified_text)} characters")
        print(f"📊 Length Change: {len(simplified_text) - len(text):+d} characters ({(len(simplified_text)/len(text) - 1)*100:+.1f}%)\n")
        
        # Prepare metadata for EPVL validation
        criteria = self._get_age_band_criteria(age)
        
        result = {
            'original_text': text,
            'simplified_text': simplified_text,
            'metadata': {
                'module': 'age_based_simplification',
                'target_age': age,
                'age_band': criteria['band'],
                'preserved_elements': preserve_elements or ["emotional arc", "character motivation", "plot causality"],
                'transformation_type': 'reconstruction' if age <= 8 else 'simplification' if age <= 10 else 'clarification',
                'original_length': len(text),
                'simplified_length': len(simplified_text),
                'temperature': temperature
            }
        }
        
        return result
    
    async def simplify_with_validation(
        self,
        text: str,
        age: int,
        epvl_validator,  # CrossDimensionalValidator instance
        preserve_elements: Optional[list] = None,
        validation_passes: int = 3
    ) -> Dict:
        """
        Complete Module 1 workflow: Simplification → EPVL Validation → Report
        
        This is the full pedagogical pipeline as described in the paper.
        """
        
        # Step 1: Perform simplification
        simplification_result = await self.simplify(
            text=text,
            age=age,
            preserve_elements=preserve_elements
        )
        
        simplified_text = simplification_result['simplified_text']
        original_text = simplification_result['original_text']
        
        # Step 2: Validate through EPVL
        print(f"\n{'='*70}")
        print(f"EPVL VALIDATION OF SIMPLIFIED TEXT")
        print(f"{'='*70}\n")
        
        validation_results = await epvl_validator.validate_all_dimensions(
            age=age,
            transformed_content=simplified_text,
            original_content=original_text,
            max_passes=validation_passes,
            module_name="module_1_simplification"
        )
        
        # Step 3: Generate synthesis report
        print(f"\n{'='*70}")
        print(f"GENERATING PEDAGOGICAL REPORTS")
        print(f"{'='*70}\n")

        print("📊 Generating synthesis report...")
        synthesis = await epvl_validator.generate_cross_dimensional_synthesis(validation_results)
        print("   ✅ Report generated\n")

        # Extract conflicts and standalone_flags from validation_results
        # (they are already computed by validate_all_dimensions)
        conflicts = validation_results.get('conflicts', [])
        standalone_flags = validation_results.get('standalone_flags', [])

        # Combine results
        complete_result = {
            'simplification': simplification_result,
            'validation': validation_results,
            'synthesis': synthesis,
            'conflicts': conflicts,
            'standalone_flags': standalone_flags,
            'recommendation': self._extract_recommendation(validation_results)
        }

        return complete_result
    
    def _extract_recommendation(self, validation_results: Dict) -> str:
        """Extract overall recommendation from validation results."""
        
        # Simple heuristic: check for critical flags
        dimensions = validation_results.get('dimensions', {})
        
        has_critical = False
        has_major = False
        
        for dim_name, dim_data in dimensions.items():
            if dim_data and 'json' in dim_data:
                for segment in dim_data['json'].get('segments', []):
                    severity = segment.get('severity', '').lower()
                    if severity == 'critical':
                        has_critical = True
                    elif severity == 'major':
                        has_major = True
        
        if has_critical:
            return "NOT RECOMMENDED - Critical issues detected. Significant revision required."
        elif has_major:
            return "NEEDS REVISION - Major issues detected. Review and modify before classroom use."
        else:
            return "READY FOR CLASSROOM - Minor or no issues detected. Safe for instructional use with educator oversight."


def save_results(results: Dict, filename_prefix: str):
    """Save complete results to files."""
    os.makedirs('outputs/module_1', exist_ok=True)
    
    # Save simplified text
    with open(f'outputs/module_1/{filename_prefix}_simplified.txt', 'w', encoding='utf-8') as f:
        f.write(results['simplification']['simplified_text'])
    
    # Save complete results as JSON
    with open(f'outputs/module_1/{filename_prefix}_complete.json', 'w', encoding='utf-8') as f:
        json.dump(results, f, indent=2, ensure_ascii=False, default=str)
    
    # Save synthesis report as Markdown
    with open(f'outputs/module_1/{filename_prefix}_synthesis.md', 'w', encoding='utf-8') as f:
        f.write(f"# Module 1: Age-Based Simplification Report\n\n")
        f.write(f"## Metadata\n")
        f.write(f"- Target Age: {results['simplification']['metadata']['target_age']}\n")
        f.write(f"- Age Band: {results['simplification']['metadata']['age_band']}\n\n")
        f.write(f"## Overall Recommendation\n")
        f.write(f"{results['recommendation']}\n\n")
        f.write(f"## Simplified Text\n")
        f.write(f"```\n{results['simplification']['simplified_text']}\n```\n\n")
        f.write(f"## Validation Synthesis\n")
        f.write(results['synthesis'])
    
    # Save conflict summary as Markdown
    conflicts_list = results.get('conflicts', [])
    overall = results.get('validation', {}).get('overall_assessment', {})
    with open(f'outputs/module_1/{filename_prefix}_conflicts.md', 'w', encoding='utf-8') as f:
        f.write(f"# Conflict Matrix Report\n\n")
        f.write(f"## Summary\n")
        f.write(f"- **Total Conflicts**: {overall.get('total_conflicts', len(conflicts_list))}\n")
        f.write(f"- **Resolvable with Minor Edits**: {overall.get('resolvable_with_minor_edits', 0)}\n")
        f.write(f"- **Requires Significant Revision**: {overall.get('requires_significant_revision', 0)}\n")
        f.write(f"- **Overall Recommendation**: {overall.get('recommendation', 'N/A').upper()}\n\n")

        f.write(f"\n## Detailed Conflicts\n\n")
        for i, conflict in enumerate(conflicts_list, 1):
            f.write(f"### Conflict {i}\n")
            f.write(f"**Dimensions Involved**: {', '.join(conflict.get('dimensions_involved', []))}\n\n")
            f.write(f"**Flagged Text**: {conflict.get('flagged_text', 'N/A')}\n\n")
            f.write(f"**Severity**: {conflict.get('max_severity', 'N/A')}\n\n")
            f.write(f"**Category**: {conflict.get('conflict_category', 'N/A')}\n\n")
            f.write(f"**Description**: {conflict.get('description', 'N/A')}\n\n")
            f.write(f"**Precedence**: {conflict.get('precedence', 'N/A')}\n\n")
            f.write(f"**Suggested Resolution**: {conflict.get('suggested_resolution', 'N/A')}\n\n")
            f.write(f"**Resolvable**: {conflict.get('resolvable', 'N/A')}\n\n")
            f.write("---\n\n")
    
    print(f"\n✅ Results saved to outputs/module_1/{filename_prefix}_*")


async def main():
    """
    Example usage of Module 1 with EPVL validation.
    Demonstrates the complete pedagogical workflow.
    """
    
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise ValueError("OPENAI_API_KEY environment variable not set")
    
    # Example: Crime and Punishment — Porfiry/Raskolnikov exchange on conscience
    original_text = """
“What do you think,” said Porfiry Petrovich suddenly, “would a man commit a crime if he had no fear of being caught?”

Raskolnikov smiled faintly. “A man is afraid not only of punishment, but of himself,” he said.

“Ah, conscience,” Porfiry muttered, leaning back. “So that’s still in fashion with you young men?”

“It’s not a fashion,” Raskolnikov replied coldly. “It’s a disease."
"""
    
    # Initialize Module 1
    simplifier = AgeBasedSimplifier(api_key=api_key)
    
    # Import EPVL validator
    from dimensions.cross_dimensional_validator import CrossDimensionalValidator
    epvl = CrossDimensionalValidator(api_key=api_key)
    
    # Test with different age groups
    test_ages = [7]
    
    for age in test_ages:
        print(f"\n\n{'#'*70}")
        print(f"# PROCESSING FOR AGE {age}")
        print(f"{'#'*70}\n")
        
        # Run complete workflow
        results = await simplifier.simplify_with_validation(
            text=original_text,
            age=age,
            epvl_validator=epvl,
            preserve_elements=[
                "emotional arc (fear and desperation)",
                "character relationships (noble vs. crew)",
                "plot event (shipwreck)",
                "atmospheric tension"
            ],
            validation_passes=3
        )
        
        # Save results
        save_results(results, f"tempest_age{age}")
        
        # Print summary
        print(f"\n{'='*70}")
        print(f"SUMMARY FOR AGE {age}")
        print(f"{'='*70}")
        print(f"\n**Original** (first 150 chars):\n{original_text[:150]}...\n")
        print(f"**Simplified** (first 150 chars):\n{results['simplification']['simplified_text'][:150]}...\n")
        print(f"**Recommendation**: {results['recommendation']}")
        overall = results.get('validation', {}).get('overall_assessment', {})
        print(f"**Total Conflicts**: {overall.get('total_conflicts', len(results.get('conflicts', [])))}")
        print(f"**Conflict Recommendation**: {overall.get('recommendation', 'N/A').upper()}\n")
    
    print(f"\n✅ All age groups processed successfully!")
    print(f"📁 Check outputs/module_1/ for detailed reports")


if __name__ == "__main__":
    asyncio.run(main())