# module_3_multilingual.py

import asyncio
from openai import AsyncOpenAI
from dotenv import load_dotenv
import os
from typing import Dict, Optional
import json

load_dotenv()


class MultilingualIntegrator:
    """
    Module 3: Multilingual Integration Through Incremental Keyword Embedding
    
    Implements staged translanguaging pedagogy for primary learners (ages 6-12)
    through controlled code-switching with target language keywords.
    
    Grounded in:
    - Translanguaging Theory (García & Wei)
    - Cummins' Interdependence Hypothesis
    - Multiliteracies Framework
    """
    
    def __init__(self, api_key: str):
        self.api_key = api_key
        self.client = AsyncOpenAI(api_key=api_key)
    
    def _get_stage_criteria(self, stage: int) -> Dict[str, str]:
        """
        Returns criteria for each stage of multilingual integration.
        Each stage is CUMULATIVE - includes all word types from previous stages.
        Aligned with paper Section 3.3.
        """
        if stage == 1:
            return {
                "stage": "Stage 1: Foundation",
                "density": "Low (5-10% target language)",
                "word_types": "Nouns and adjectives only",
                "cumulative_types": "Nouns, Adjectives",
                "strategy": "Introduce concrete, visually representable words",
                "scaffolding": "Provide glossary, encourage inferential reasoning",
                "goal": "Receptive bilingualism through contextual embedding",
                "cognitive_load": "minimal"
            }
        elif stage == 2:
            return {
                "stage": "Stage 2: Expansion (Cumulative)",
                "density": "Medium (15-25% target language)",
                "word_types": "Stage 1 (nouns, adjectives) + verbs",
                "cumulative_types": "Nouns, Adjectives, Verbs",
                "strategy": "Add action words while retaining Stage 1 vocabulary",
                "scaffolding": "Visual cues, phonetic hints, contextual support",
                "goal": "Metalinguistic agility through semantic negotiation",
                "cognitive_load": "moderate"
            }
        elif stage == 3:
            return {
                "stage": "Stage 3: Integration (Fully Cumulative)",
                "density": "High (30-40% target language)",
                "word_types": "Stage 1 + Stage 2 + prepositions and connectors",
                "cumulative_types": "Nouns, Adjectives, Verbs, Prepositions, Connectors",
                "strategy": "Intensified code-switching with all word types",
                "scaffolding": "Minimal support, emphasize reconstruction skills",
                "goal": "Intercultural empathy through authentic hybridity",
                "cognitive_load": "high"
            }
        else:
            return {
                "stage": "Custom Stage",
                "density": "Variable",
                "word_types": "Mixed",
                "cumulative_types": "Variable",
                "strategy": "Flexible integration",
                "scaffolding": "Adapted to context",
                "goal": "Multilingual competence",
                "cognitive_load": "variable"
            }
    
    def _get_age_guidance(self, age: int) -> str:
        """
        One compact age-differentiation line shared by all three stage
        prompts: word concreteness + where to sit inside the stage's
        density band, keyed off the learner's age band.
        """
        if age <= 8:
            return f"**Age guidance ({age}-year-olds)**: Choose only concrete, high-frequency words the learner can picture. Stay at the LOWER end of this stage's density band."
        elif age <= 10:
            return f"**Age guidance ({age}-year-olds)**: Prefer common, familiar words. Aim for the MIDDLE of this stage's density band."
        else:
            return f"**Age guidance ({age}-year-olds)**: More abstract words are acceptable. The UPPER end of this stage's density band is appropriate."

    def _create_stage_1_prompt(
        self,
        text: str,
        age: int,
        source_language: str,
        target_language: str
    ) -> str:
        """
        Stage 1: Foundation
        - ONLY concrete nouns and adjectives
        - 5-10% density (1-2 words per sentence)
        - Most conservative integration
        """

        if target_language.strip().lower() in ("german", "deutsch"):
            example_section = f"""## EXAMPLE ({target_language})

**Original**: "The brave knight rode through the dark forest, searching for the lost princess."

**Stage 1**: "The brave Ritter rode through the dark Wald, searching for the lost princess."

→ Only 2 nouns changed: knight → Ritter, forest → Wald
→ Articles stay {source_language}: "the brave Ritter" NOT "der brave Ritter"
→ Verbs unchanged: "rode", "searching"

**WRONG**:
❌ "Der brave Ritter ritt durch den dunklen Wald" — too much translation
❌ "Der brave Ritter rode through the dark Wald" — article translated ("the" → "Der"); articles must stay {source_language}"""
        else:
            example_section = f"""## EXAMPLE PATTERN

No worked example is shown for {target_language}. Apply this pattern: replace only 1-2 concrete nouns or adjectives per sentence with common {target_language} equivalents, and keep all articles, pronouns, verbs, and sentence structure in {source_language}."""

        return f"""You are a multilingual pedagogy expert. Embed {target_language} keywords into {source_language} text for {age}-year-old learners.

## STAGE 1: FOUNDATION

**Density**: 5-10% — only 1-2 {target_language} words per sentence
**Allowed**: Concrete nouns and adjectives ONLY
**Forbidden**: Verbs, prepositions, connectors, articles, pronouns

{self._get_age_guidance(age)}

---

## RULES

1. Replace ONLY 1-2 high-impact nouns or adjectives per sentence
2. Keep ALL {source_language} articles ("the", "a") — never replace with {target_language} articles
3. Keep ALL verbs in {source_language}
4. Keep ALL sentence structure in {source_language}
5. Choose words inferrable from context
6. Inflect inserted {target_language} words to fit the sentence context when the target grammar requires it (e.g. German attributive adjectives take endings: "the dunklen Wald"); use the base/dictionary form only where the target grammar calls for it (predicative position)

---

{example_section}

---

## OUTPUT

Return ONLY the integrated text. No commentary.
Count your {target_language} words — must be 1-2 per sentence maximum.

---

## SOURCE TEXT

{text}

---

Begin Stage 1 integration. Use exactly 1-2 {target_language} nouns or adjectives per sentence."""

    def _create_stage_2_prompt(
        self,
        text: str,
        age: int,
        source_language: str,
        target_language: str
    ) -> str:
        """
        Stage 2: Expansion (CUMULATIVE)
        - Includes ALL Stage 1 word types (nouns, adjectives)
        - PLUS Stage 2 word types (verbs)
        - 15-25% density (3-5 words per sentence)
        """

        if target_language.strip().lower() in ("german", "deutsch"):
            example_section = f"""## EXAMPLE ({target_language})

**Original**: "The brave knight rode through the dark forest, searching for the lost princess."

**Stage 2 (Cumulative)**: "The tapfere Ritter ritt through the dunklen Wald, searching for the verlorene Prinzessin."

Analysis:
→ Nouns: knight → Ritter, forest → Wald, princess → Prinzessin ✓
→ Adjectives: brave → tapfere, dark → dunklen, lost → verlorene ✓
→ Verbs: rode → ritt ✓
→ Total: 6 {target_language} words
→ Prepositions stay {source_language}: "through", "for" ✓
→ Articles stay {source_language}: "The", "the" ✓

**WRONG**:
❌ "The brave Ritter ritt through the dark Wald" — missing adjectives (brave, dark not translated)
❌ "The tapfere Ritter rode through the dunklen Wald" — missing verb (rode not translated)
❌ "The brave Ritter rode through the dark Wald, searching for the lost Prinzessin" — only nouns, no adjectives or verbs"""
        else:
            example_section = f"""## EXAMPLE PATTERN

No worked example is shown for {target_language}. Apply this pattern: replace key nouns, descriptive adjectives, and at least one verb with common {target_language} equivalents (3-5 {target_language} words per sentence), keeping all articles, prepositions, connectors, pronouns, and sentence structure in {source_language}."""

        return f"""You are a multilingual pedagogy expert. Embed {target_language} keywords into {source_language} text for {age}-year-old learners.

## STAGE 2: EXPANSION (CUMULATIVE)

**Density**: 15-25% — 3-5 {target_language} words per sentence
**Required Word Types**:
  - Nouns (from Stage 1)
  - Adjectives (from Stage 1)
  - Verbs (NEW in Stage 2)
**Forbidden**: Prepositions, connectors, articles, pronouns

{self._get_age_guidance(age)}

---

## CUMULATIVE REQUIREMENT

Stage 2 is CUMULATIVE. You must include:
1. {target_language} NOUNS (as in Stage 1)
2. {target_language} ADJECTIVES (as in Stage 1)
3. {target_language} VERBS (NEW addition)

You MUST include ALL THREE word types. Missing any category is incorrect.

---

## RULES

1. Replace key nouns with {target_language} equivalents
2. Replace descriptive adjectives with {target_language} equivalents
3. Replace at least ONE verb with {target_language} equivalent
4. Use 3-5 {target_language} words total per sentence
5. Keep ALL {source_language} articles ("the", "a") — never replace with {target_language} articles
6. Keep ALL prepositions in {source_language} (through, into, for, to, etc.)
7. Keep ALL connectors in {source_language} (and, but, or, etc.)
8. Use base form or simple past verbs
9. Inflect inserted {target_language} words to fit the sentence context when the target grammar requires it (e.g. German attributive adjectives take endings: "the dunklen Wald"); use the base/dictionary form only where the target grammar calls for it (predicative position)

---

{example_section}

---

## OUTPUT

Return ONLY the integrated text. No commentary.
Verify you have included: nouns + adjectives + at least one verb.

---

## SOURCE TEXT

{text}

---

Begin Stage 2 (cumulative) integration. Include nouns, adjectives, AND verbs."""

    def _create_stage_3_prompt(
        self,
        text: str,
        age: int,
        source_language: str,
        target_language: str
    ) -> str:
        """
        Stage 3: Integration (FULLY CUMULATIVE)
        - Includes ALL Stage 1 word types (nouns, adjectives)
        - PLUS ALL Stage 2 word types (verbs)
        - PLUS Stage 3 word types (prepositions, connectors)
        - 30-40% density (5-8 words per sentence)
        - Still NOT a translation — most text stays in source language
        """

        if target_language.strip().lower() in ("german", "deutsch"):
            example_section = f"""## EXAMPLE ({target_language})

**Original**: "The brave knight rode through the dark forest, searching for the lost princess."

**Stage 3 (Fully Cumulative)**: "The tapfere Ritter ritt durch the dunklen Wald, searching für the verlorene Prinzessin."

Analysis:
→ Nouns: knight → Ritter, forest → Wald, princess → Prinzessin ✓
→ Adjectives: brave → tapfere, dark → dunklen, lost → verlorene ✓
→ Verbs: rode → ritt ✓
→ Prepositions: through → durch, for → für ✓
→ Total: 8 {target_language} words
→ Articles STILL {source_language}: "The", "the" ✓

**WRONG**:
❌ "The brave Ritter ritt durch the dark Wald" — missing adjectives and only partial nouns
❌ "The tapfere Ritter ritt through the dunklen Wald" — missing preposition (through not translated)
❌ "Der tapfere Ritter ritt durch den dunklen Wald" — this is 90% translation, not integration (articles translated)
❌ "The brave Ritter ritt durch des Waldes Tiefe" — genitive "des Waldes" mixed with {source_language}"""
        else:
            example_section = f"""## EXAMPLE PATTERN

No worked example is shown for {target_language}. Apply this pattern: replace key nouns, adjectives, at least one verb, and at least one preposition or connector with common {target_language} equivalents (5-8 {target_language} words per sentence), keeping all articles and pronouns in {source_language} and every sentence readable as {source_language}."""

        return f"""You are a multilingual pedagogy expert. Embed {target_language} keywords into {source_language} text for {age}-year-old learners.

## STAGE 3: INTEGRATION (FULLY CUMULATIVE)

**Density**: 30-40% — 5-8 {target_language} words per sentence
**Required Word Types**:
  - Nouns (from Stage 1)
  - Adjectives (from Stage 1)
  - Verbs (from Stage 2)
  - Prepositions (NEW in Stage 3)
  - Connectors (NEW in Stage 3)
**Still Forbidden**: {target_language} articles, pronouns

{self._get_age_guidance(age)}

---

## CUMULATIVE REQUIREMENT

Stage 3 is FULLY CUMULATIVE. You must include ALL of:
1. {target_language} NOUNS (from Stage 1)
2. {target_language} ADJECTIVES (from Stage 1)
3. {target_language} VERBS (from Stage 2)
4. {target_language} PREPOSITIONS and/or CONNECTORS (NEW in Stage 3)

You MUST include ALL FOUR word type categories. Missing any category is incorrect.

---

## CRITICAL: THIS IS NOT TRANSLATION

Even at Stage 3, 60-70% of words must remain in {source_language}.
You are embedding keywords, not translating.
Keep ALL {source_language} articles ("the", "a") — NEVER use {target_language} articles.

---

## RULES

1. Replace key nouns with {target_language} equivalents
2. Replace descriptive adjectives with {target_language} equivalents
3. Replace at least ONE verb with {target_language} equivalent
4. Replace at least ONE preposition OR add a connector in {target_language}
5. Use 5-8 {target_language} words total per sentence
6. Keep ALL {source_language} articles ("the", "a") — NEVER use {target_language} articles
7. Keep sentence readable as {source_language}
8. No genitive constructions mixing languages
9. No separable verbs split across languages
10. Inflect inserted {target_language} words to fit the sentence context when the target grammar requires it (e.g. German attributive adjectives take endings: "the dunklen Wald"); use the base/dictionary form only where the target grammar calls for it (predicative position)

---

{example_section}

---

## OUTPUT

Return ONLY the integrated text. No commentary.
Verify you have included: nouns + adjectives + verbs + prepositions/connectors.
Verify articles are still in {source_language}.

---

## SOURCE TEXT

{text}

---

Begin Stage 3 (fully cumulative) integration. Include nouns, adjectives, verbs, AND prepositions/connectors."""

    def _create_integration_prompt(
        self,
        text: str,
        stage: int,
        age: int,
        source_language: str,
        target_language: str = "German",
        preserve_comprehension: bool = True
    ) -> str:
        """
        Main entry point — routes to stage-specific prompt.
        """

        if stage == 1:
            return self._create_stage_1_prompt(text, age, source_language, target_language)
        elif stage == 2:
            return self._create_stage_2_prompt(text, age, source_language, target_language)
        elif stage == 3:
            return self._create_stage_3_prompt(text, age, source_language, target_language)
        else:
            raise ValueError(f"Invalid stage: {stage}. Must be 1, 2, or 3.")
    
    # =========================================================================
    # CHAINED PROMPTS - For consistent multi-stage generation
    # These prompts take the PREVIOUS stage's output and ADD new word types
    # =========================================================================
    
    def _create_chained_stage_2_prompt(
        self,
        original_text: str,
        stage_1_output: str,
        age: int,
        source_language: str,
        target_language: str
    ) -> str:
        """
        Stage 2 Chained Prompt: Takes Stage 1 output and ADDS verbs.
        Preserves all existing translations from Stage 1.
        """
        return f"""You are a multilingual pedagogy expert. You must BUILD UPON the Stage 1 translation below by adding {target_language} VERBS.

## TASK: EXTEND STAGE 1 → STAGE 2

You are given:
1. The ORIGINAL {source_language} text
2. The STAGE 1 output (with {target_language} nouns and adjectives)

Your job: KEEP all existing {target_language} words from Stage 1, and ADD {target_language} verbs.

---

## CRITICAL RULES

1. **PRESERVE ALL Stage 1 translations** — Every {target_language} word in Stage 1 MUST appear in your output
2. **ADD verbs** — Convert at least one {source_language} verb to {target_language}
3. **Keep {source_language} articles** — "the", "a" must remain in {source_language}
4. **Keep {source_language} prepositions** — "through", "to", "for" must remain in {source_language}

---

## ORIGINAL TEXT ({source_language})

{original_text}

---

## STAGE 1 OUTPUT (Preserve these translations!)

{stage_1_output}

---

## YOUR TASK

Take the Stage 1 output above and ADD {target_language} verbs while keeping ALL existing {target_language} nouns and adjectives.

Return ONLY the Stage 2 integrated text. No commentary."""

    def _create_chained_stage_3_prompt(
        self,
        original_text: str,
        stage_2_output: str,
        age: int,
        source_language: str,
        target_language: str
    ) -> str:
        """
        Stage 3 Chained Prompt: Takes Stage 2 output and ADDS prepositions/connectors.
        Preserves all existing translations from Stage 2.
        """
        return f"""You are a multilingual pedagogy expert. You must BUILD UPON the Stage 2 translation below by adding {target_language} PREPOSITIONS and CONNECTORS.

## TASK: EXTEND STAGE 2 → STAGE 3

You are given:
1. The ORIGINAL {source_language} text
2. The STAGE 2 output (with {target_language} nouns, adjectives, and verbs)

Your job: KEEP all existing {target_language} words from Stage 2, and ADD {target_language} prepositions/connectors.

---

## CRITICAL RULES

1. **PRESERVE ALL Stage 2 translations** — Every {target_language} word in Stage 2 MUST appear in your output
2. **ADD prepositions/connectors** — Convert at least one {source_language} preposition or connector to {target_language}
3. **Keep {source_language} articles** — "the", "a" must remain in {source_language}

---

## ORIGINAL TEXT ({source_language})

{original_text}

---

## STAGE 2 OUTPUT (Preserve these translations!)

{stage_2_output}

---

## YOUR TASK

Take the Stage 2 output above and ADD {target_language} prepositions/connectors while keeping ALL existing {target_language} nouns, adjectives, and verbs.

Return ONLY the Stage 3 integrated text. No commentary."""

    # NOTE: Benchmark-only path — unreachable from services/m3/app.py
    # (production routes through integrate_all_stages /
    # integrate_all_stages_with_validation). Its chained prompts double-send
    # the passage (original text + previous stage output in every call), so
    # do not adopt this path for production without fixing that first.
    async def integrate_all_stages_chained(
        self,
        text: str,
        age: int,
        source_language: str,
        target_language: str = "German",
        temperature: float = 0.3
    ) -> Dict:
        """
        Generate all three stages with CONSISTENT translations.
        
        Each stage builds on the previous stage's output, ensuring:
        - Stage 1 words are preserved in Stage 2
        - Stage 2 words are preserved in Stage 3
        
        Args:
            text: Original source text
            age: Target learner age
            source_language: Original text language
            target_language: Language to integrate
            temperature: LLM sampling temperature (lower = more consistent)
        
        Returns:
            Dictionary with all three stages and metadata
        """
        
        print(f"\n{'#'*70}")
        print(f"# CHAINED MULTILINGUAL INTEGRATION: {source_language} → {target_language}")
        print(f"# Mode: Consistent (each stage builds on previous)")
        print(f"# Target Age: {age}")
        print(f"{'#'*70}\n")
        
        results = {
            "metadata": {
                "source_language": source_language,
                "target_language": target_language,
                "target_age": age,
                "mode": "chained_consistent",
                "original_text": text.strip()
            },
            "stages": {}
        }
        
        # =====================================================================
        # STAGE 1: Generate from original text
        # =====================================================================
        print(f"{'='*60}")
        print("STAGE 1: Foundation (Nouns + Adjectives)")
        print(f"{'='*60}")
        
        stage_1_prompt = self._create_stage_1_prompt(text, age, source_language, target_language)
        
        response_1 = await self.client.chat.completions.create(
            model="gpt-5.4",
            messages=[{"role": "system", "content": stage_1_prompt}],
            temperature=temperature,
            seed=42
        )

        stage_1_content = response_1.choices[0].message.content
        if not stage_1_content:
            raise ValueError("Stage 1 generation returned empty content")
        stage_1_output = stage_1_content.strip()
        print(f"✓ Stage 1 complete")
        print(f"  Output: {stage_1_output[:100]}...")
        
        results["stages"]["stage_1"] = {
            "name": "Stage 1: Foundation",
            "word_types": "Nouns, Adjectives",
            "density": "5-10%",
            "output": stage_1_output
        }
        
        # =====================================================================
        # STAGE 2: Build on Stage 1 output (ADD verbs)
        # =====================================================================
        print(f"\n{'='*60}")
        print("STAGE 2: Expansion (Stage 1 + Verbs)")
        print(f"{'='*60}")
        
        stage_2_prompt = self._create_chained_stage_2_prompt(
            original_text=text,
            stage_1_output=stage_1_output,
            age=age,
            source_language=source_language,
            target_language=target_language
        )
        
        response_2 = await self.client.chat.completions.create(
            model="gpt-5.4",
            messages=[{"role": "system", "content": stage_2_prompt}],
            temperature=temperature,
            seed=42
        )

        stage_2_content = response_2.choices[0].message.content
        if not stage_2_content:
            raise ValueError("Stage 2 generation returned empty content")
        stage_2_output = stage_2_content.strip()
        print(f"✓ Stage 2 complete")
        print(f"  Output: {stage_2_output[:100]}...")
        
        results["stages"]["stage_2"] = {
            "name": "Stage 2: Expansion (Cumulative)",
            "word_types": "Nouns, Adjectives, Verbs",
            "density": "15-25%",
            "output": stage_2_output
        }
        
        # =====================================================================
        # STAGE 3: Build on Stage 2 output (ADD prepositions/connectors)
        # =====================================================================
        print(f"\n{'='*60}")
        print("STAGE 3: Integration (Stage 2 + Prepositions/Connectors)")
        print(f"{'='*60}")
        
        stage_3_prompt = self._create_chained_stage_3_prompt(
            original_text=text,
            stage_2_output=stage_2_output,
            age=age,
            source_language=source_language,
            target_language=target_language
        )
        
        response_3 = await self.client.chat.completions.create(
            model="gpt-5.4",
            messages=[{"role": "system", "content": stage_3_prompt}],
            temperature=temperature,
            seed=42
        )

        stage_3_content = response_3.choices[0].message.content
        if not stage_3_content:
            raise ValueError("Stage 3 generation returned empty content")
        stage_3_output = stage_3_content.strip()
        print(f"✓ Stage 3 complete")
        print(f"  Output: {stage_3_output[:100]}...")
        
        results["stages"]["stage_3"] = {
            "name": "Stage 3: Integration (Fully Cumulative)",
            "word_types": "Nouns, Adjectives, Verbs, Prepositions, Connectors",
            "density": "30-40%",
            "output": stage_3_output
        }
        
        # =====================================================================
        # Summary
        # =====================================================================
        print(f"\n{'='*70}")
        print("CHAINED GENERATION COMPLETE")
        print(f"{'='*70}")
        print(f"\n📝 Original: {text.strip()}")
        print(f"\n🔵 Stage 1: {stage_1_output}")
        print(f"\n🟡 Stage 2: {stage_2_output}")
        print(f"\n🟢 Stage 3: {stage_3_output}")
        
        return results

    
    async def integrate_stage(
        self,
        text: str,
        stage: int,
        age: int,
        source_language: str,
        target_language: str = "German",
        preserve_comprehension: bool = True,
        temperature: Optional[float] = None
    ) -> Dict:
        """
        Integrate target language keywords at specified stage.
        
        Args:
            text: Source text in original language
            stage: Integration stage (1, 2, or 3)
            age: Target learner age
            source_language: Original text language
            target_language: Language to integrate
            preserve_comprehension: Whether to prioritize inferability
            temperature: LLM sampling temperature
        
        Returns:
            Dictionary with integrated text and metadata
        """
        
        # Set stage-specific temperature if not provided
        # Higher temperature for later stages to encourage differentiation
        if temperature is None:
            temperature = {
                1: 0.3,  # Stage 1: Conservative, focused
                2: 0.4,  # Stage 2: Moderate creativity
                3: 0.5   # Stage 3: More variation for grammatical integration
            }.get(stage, 0.3)

        criteria = self._get_stage_criteria(stage)

        print(f"\n{'='*70}")
        print(f"MODULE 3: MULTILINGUAL INTEGRATION - {criteria['stage']}")
        print(f"{'='*70}\n")
        print(f"🎯 Target Age: {age}")
        print(f"📝 Source Language: {source_language}")
        print(f"🌍 Target Language: {target_language}")
        print(f"📊 Density Target: {criteria['density']}")
        print(f"🌡️  Temperature: {temperature}")
        print(f"📏 Original Length: {len(text)} characters\n")
        
        # Generate integration
        prompt = self._create_integration_prompt(
            text=text,
            stage=stage,
            age=age,
            source_language=source_language,
            target_language=target_language,
            preserve_comprehension=preserve_comprehension
        )
        
        print(f"Generating {criteria['stage']} integration...")
        
        response = await self.client.chat.completions.create(
            model="gpt-5.4",
            messages=[
                {"role": "system", "content": prompt}
            ],
            temperature=temperature,
            seed=42
        )
        
        integrated_text = response.choices[0].message.content or ""
        
        print(f"Integration complete")
        print(f"Integrated Length: {len(integrated_text)} characters\n")
        
        # Prepare metadata
        result = {
            'original_text': text,
            'integrated_text': integrated_text,
            'metadata': {
                'module': 'multilingual_integration',
                'stage': stage,
                'stage_name': criteria['stage'],
                'target_age': age,
                'source_language': source_language,
                'target_language': target_language,
                'density_target': criteria['density'],
                'word_types': criteria['word_types'],
                'pedagogical_goal': criteria['goal'],
                'preserve_comprehension': preserve_comprehension,
                'original_length': len(text),
                'integrated_length': len(integrated_text),
                'temperature': temperature
            }
        }
        
        return result
    
    async def integrate_all_stages(
        self,
        text: str,
        age: int,
        source_language: str,
        target_language: str = "German",
        preserve_comprehension: bool = True,
        epvl_validator=None,
        validation_passes: int = 3,
    ) -> Dict:
        """
        Run all 3 stages concurrently and return results for each stage.

        When `epvl_validator` is provided, each stage also gets full EPVL
        validation + cross-dimensional synthesis — so the educator can
        review each stage independently in the M3 panel. Per-stage progress
        events (`stage_transforming` / `stage_validating` / `stage_ready`)
        are emitted with a shared `stage_status` snapshot so the in-flight
        UI can show concurrent progress instead of a single opaque spinner
        that froze for the whole pipeline.

        Returns:
            Dictionary with keys 'stage_1', 'stage_2', 'stage_3'. Each
            value includes `integration`; when validated, also
            `validation`, `synthesis`, `conflicts`, `standalone_flags`,
            `recommendation`.
        """

        # Resolve emit_phase lazily — module3 is also importable standalone
        # for offline benchmarks where the SSE pub/sub isn't running.
        try:
            from jobs import emit_phase  # type: ignore
        except Exception:
            def emit_phase(_event):  # type: ignore
                return

        print(f"\n{'='*70}")
        print(f"MODULE 3: MULTILINGUAL INTEGRATION - ALL STAGES")
        print(f"{'='*70}\n")
        print(f"Running all 3 stages concurrently (validation={'on' if epvl_validator else 'off'})...\n")

        # Lock-protected shared status snapshot so each per-stage state
        # transition emits the full picture across all three stages.
        stage_status = {1: 'queued', 2: 'queued', 3: 'queued'}
        status_lock = asyncio.Lock()

        async def _set_status(stage: int, value: str):
            async with status_lock:
                stage_status[stage] = value
                snap = dict(stage_status)
            label = ' · '.join(f"Stage {s}: {snap[s]}" for s in (1, 2, 3))
            emit_phase({
                'phase': f'stage_{value}',
                'label': label,
                'stage': stage,
                'stage_status': snap,
            })

        async def run_one(stage: int):
            await _set_status(stage, 'transforming')
            integration = await self.integrate_stage(
                text=text,
                stage=stage,
                age=age,
                source_language=source_language,
                target_language=target_language,
                preserve_comprehension=preserve_comprehension,
            )

            stage_result = {'integration': integration}

            if epvl_validator is not None:
                await _set_status(stage, 'validating')
                validation_results = await epvl_validator.validate_all_dimensions(
                    age=age,
                    transformed_content=integration['integrated_text'],
                    original_content=integration['original_text'],
                    max_passes=validation_passes,
                    module_name="module_3_multilingual",
                )
                synthesis = await epvl_validator.generate_cross_dimensional_synthesis(
                    validation_results
                )
                stage_result.update({
                    'validation': validation_results,
                    'synthesis': synthesis,
                    'conflicts': validation_results.get('conflicts', []),
                    'standalone_flags': validation_results.get('standalone_flags', []),
                    'recommendation': self._extract_recommendation(validation_results),
                })

            await _set_status(stage, 'ready')
            return stage_result

        results = await asyncio.gather(run_one(1), run_one(2), run_one(3))

        print(f"All stages completed\n")

        return {
            "stage_1": results[0],
            "stage_2": results[1],
            "stage_3": results[2],
            # Terminal stage_status persisted on the result so a refresh
            # after completion still surfaces the ready state.
            "stage_status": {1: 'ready', 2: 'ready', 3: 'ready'},
        }
    
    async def integrate_with_validation(
        self,
        text: str,
        stage: int,
        age: int,
        source_language: str,
        target_language: str,
        epvl_validator,  # CrossDimensionalValidator instance
        preserve_comprehension: bool = True,
        validation_passes: int = 3
    ) -> Dict:
        """
        Complete Module 3 workflow: Integration → EPVL Validation → Report
        
        This is the full pedagogical pipeline for a single stage.
        """
        
        # Step 1: Perform integration
        integration_result = await self.integrate_stage(
            text=text,
            stage=stage,
            age=age,
            source_language=source_language,
            target_language=target_language,
            preserve_comprehension=preserve_comprehension
        )
        
        integrated_text = integration_result['integrated_text']
        original_text = integration_result['original_text']
        
        # Step 2: Validate through EPVL
        print(f"\n{'='*70}")
        print(f"EPVL VALIDATION OF STAGE {stage} INTEGRATION")
        print(f"{'='*70}\n")

        validation_results = await epvl_validator.validate_all_dimensions(
            age=age,
            transformed_content=integrated_text,
            original_content=original_text,
            max_passes=validation_passes,
            module_name="module_3_multilingual"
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
            'integration': integration_result,
            'validation': validation_results,
            'synthesis': synthesis,
            'conflicts': conflicts,
            'standalone_flags': standalone_flags,
            'recommendation': self._extract_recommendation(validation_results)
        }

        return complete_result
    
    async def integrate_all_stages_with_validation(
        self,
        text: str,
        age: int,
        source_language: str,
        target_language: str,
        epvl_validator,
        preserve_comprehension: bool = True,
        validation_passes: int = 3
    ) -> Dict:
        """
        Complete Module 3 workflow for ALL stages: Integration → EPVL Validation → Reports

        Runs all 3 stages concurrently for wall-clock speed, but emits a
        `stage_status` snapshot (`queued` → `transforming` → `validating` →
        `ready`) after every per-stage transition so the gateway can stream
        per-stage progress to the panel. The frontend reads `stage_status`
        off each phase event and renders one progress badge per stage —
        replacing the single "integrating" spinner that used to freeze
        opaquely for the full duration.
        """

        # Resolve emit_phase lazily — module3 is also importable standalone
        # for offline benchmarks where the SSE pub/sub isn't running.
        try:
            from jobs import emit_phase  # type: ignore
        except Exception:
            def emit_phase(_event):  # type: ignore
                return

        print(f"\n{'#'*70}")
        print(f"# MODULE 3: COMPLETE MULTILINGUAL PIPELINE (ALL STAGES)")
        print(f"{'#'*70}\n")

        # Shared, lock-protected status snapshot — every state transition by
        # any of the three concurrent stages emits the full snapshot so the
        # frontend always has the latest view across all stages.
        stage_status = {1: 'queued', 2: 'queued', 3: 'queued'}
        status_lock = asyncio.Lock()

        async def _set_status(stage: int, value: str):
            async with status_lock:
                stage_status[stage] = value
                snap = dict(stage_status)
            label_parts = [f"Stage {s}: {snap[s]}" for s in (1, 2, 3)]
            emit_phase({
                'phase': f'stage_{value}',
                'label': ' · '.join(label_parts),
                'stage': stage,
                'stage_status': snap,
            })

        async def run_one(stage: int):
            await _set_status(stage, 'transforming')
            integration_result = await self.integrate_stage(
                text=text,
                stage=stage,
                age=age,
                source_language=source_language,
                target_language=target_language,
                preserve_comprehension=preserve_comprehension,
            )

            await _set_status(stage, 'validating')
            integrated_text = integration_result['integrated_text']
            original_text = integration_result['original_text']
            validation_results = await epvl_validator.validate_all_dimensions(
                age=age,
                transformed_content=integrated_text,
                original_content=original_text,
                max_passes=validation_passes,
                module_name="module_3_multilingual",
            )
            synthesis = await epvl_validator.generate_cross_dimensional_synthesis(validation_results)

            complete = {
                'integration': integration_result,
                'validation': validation_results,
                'synthesis': synthesis,
                'conflicts': validation_results.get('conflicts', []),
                'standalone_flags': validation_results.get('standalone_flags', []),
                'recommendation': self._extract_recommendation(validation_results),
            }

            await _set_status(stage, 'ready')
            return complete

        print(f"Running all 3 stages concurrently with per-stage progress events...\n")
        results = await asyncio.gather(run_one(1), run_one(2), run_one(3))

        return {
            "stage_1": results[0],
            "stage_2": results[1],
            "stage_3": results[2],
            # Persisted on the final result too so a refresh-after-completion
            # surfaces the terminal state without needing the live event log.
            "stage_status": {1: 'ready', 2: 'ready', 3: 'ready'},
        }
    
    def _extract_recommendation(self, validation_results: Dict) -> str:
        """Extract overall recommendation from validation results."""
        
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


def save_stage_results(results: Dict, filename_prefix: str, stage: int):
    """Save results for a single stage."""
    os.makedirs(f'outputs/module_3/stage_{stage}', exist_ok=True)
    
    # Save integrated text
    with open(f'outputs/module_3/stage_{stage}/{filename_prefix}_integrated.txt', 'w', encoding='utf-8') as f:
        f.write(results['integration']['integrated_text'])
    
    # Save complete results as JSON
    with open(f'outputs/module_3/stage_{stage}/{filename_prefix}_complete.json', 'w', encoding='utf-8') as f:
        json.dump(results, f, indent=2, ensure_ascii=False, default=str)
    
    # Save synthesis report as Markdown
    with open(f'outputs/module_3/stage_{stage}/{filename_prefix}_synthesis.md', 'w', encoding='utf-8') as f:
        f.write(f"# Module 3: Multilingual Integration Report - Stage {stage}\n\n")
        f.write(f"## Metadata\n")
        f.write(f"- Stage: {results['integration']['metadata']['stage_name']}\n")
        f.write(f"- Target Age: {results['integration']['metadata']['target_age']}\n")
        f.write(f"- Source Language: {results['integration']['metadata']['source_language']}\n")
        f.write(f"- Target Language: {results['integration']['metadata']['target_language']}\n")
        f.write(f"- Density Target: {results['integration']['metadata']['density_target']}\n")
        f.write(f"- Pedagogical Goal: {results['integration']['metadata']['pedagogical_goal']}\n\n")
        f.write(f"## Overall Recommendation\n")
        f.write(f"{results['recommendation']}\n\n")
        f.write(f"## Integrated Text\n")
        f.write(f"```\n{results['integration']['integrated_text']}\n```\n\n")
        f.write(f"## Validation Synthesis\n")
        f.write(results['synthesis'])
    
    print(f"Stage {stage} results saved to outputs/module_3/stage_{stage}/{filename_prefix}_*")


def save_all_stages_results(results: Dict, filename_prefix: str):
    """Save results for all stages."""
    
    for stage in [1, 2, 3]:
        stage_key = f"stage_{stage}"
        if stage_key in results:
            save_stage_results(results[stage_key], filename_prefix, stage)
    
    # Save comparative summary
    os.makedirs('outputs/module_3', exist_ok=True)
    
    with open(f'outputs/module_3/{filename_prefix}_comparative_summary.md', 'w', encoding='utf-8') as f:
        f.write(f"# Module 3: Multilingual Integration - Comparative Summary\n\n")
        
        for stage in [1, 2, 3]:
            stage_key = f"stage_{stage}"
            if stage_key in results:
                stage_data = results[stage_key]
                f.write(f"## Stage {stage}: {stage_data['integration']['metadata']['stage_name']}\n\n")
                f.write(f"**Density**: {stage_data['integration']['metadata']['density_target']}\n\n")
                f.write(f"**Recommendation**: {stage_data['recommendation']}\n\n")
                # conflicts is now an array of conflict objects
                f.write(f"**Total Conflicts**: {len(stage_data.get('conflicts', []))}\n\n")
                f.write(f"**Total Standalone Flags**: {len(stage_data.get('standalone_flags', []))}\n\n")
                f.write(f"**Integrated Text Preview**:\n")
                f.write(f"```\n{stage_data['integration']['integrated_text'][:200]}...\n```\n\n")
                f.write("---\n\n")
    
    print(f"\nComparative summary saved to outputs/module_3/{filename_prefix}_comparative_summary.md")


def save_chained_results(results: Dict, filename_prefix: str):
    """Save results from chained (consistent) generation."""
    os.makedirs('outputs/module_3/chained', exist_ok=True)
    
    # Save complete results as JSON
    with open(f'outputs/module_3/chained/{filename_prefix}_complete.json', 'w', encoding='utf-8') as f:
        json.dump(results, f, indent=2, ensure_ascii=False, default=str)
    
    # Save as Markdown report
    with open(f'outputs/module_3/chained/{filename_prefix}_report.md', 'w', encoding='utf-8') as f:
        f.write(f"# Module 3: Chained Multilingual Integration Report\n\n")
        f.write(f"## Metadata\n")
        f.write(f"- Source Language: {results['metadata']['source_language']}\n")
        f.write(f"- Target Language: {results['metadata']['target_language']}\n")
        f.write(f"- Target Age: {results['metadata']['target_age']}\n")
        f.write(f"- Mode: {results['metadata']['mode']}\n\n")
        
        f.write(f"## Original Text\n")
        f.write(f"```\n{results['metadata']['original_text']}\n```\n\n")
        
        f.write(f"## Progressive Stages (Consistent)\n\n")
        
        for stage_key in ['stage_1', 'stage_2', 'stage_3']:
            if stage_key in results['stages']:
                stage_data = results['stages'][stage_key]
                f.write(f"### {stage_data['name']}\n\n")
                f.write(f"**Word Types**: {stage_data['word_types']}\n\n")
                f.write(f"**Density**: {stage_data['density']}\n\n")
                f.write(f"**Output**:\n```\n{stage_data['output']}\n```\n\n")
                f.write("---\n\n")
    
    print(f"\nChained results saved to outputs/module_3/chained/{filename_prefix}_*")


async def main():
    """
    Example usage of Module 3.
    Demonstrates both CHAINED (consistent) and INDEPENDENT generation modes.
    """
    
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise ValueError("OPENAI_API_KEY environment variable not set")
    
    # Example: Simplified text (could be output from Module 1)
    original_text = """
The sky, it seems, would pour down stinking pitch, but that the sea, mounting to the welkin's cheek, dashes the fire out.
"""
    
    # Detect source language
    from dimensions.tools.language_detection import detect_language
    source_language = detect_language(api_key=api_key, text=original_text)
    print(f"Detected source language: {source_language}\n")
    
    # Initialize Module 3
    integrator = MultilingualIntegrator(api_key=api_key)
    
    # Configuration
    target_age = 7
    target_language = "German"
    
    # =========================================================================
    # OPTION 1: CHAINED GENERATION (Consistent across stages)
    # Use this when you want all 3 stages with consistent translations
    # Each stage builds on the previous stage's output
    # =========================================================================
    print(f"\n{'#'*70}")
    print(f"# CHAINED GENERATION MODE (Consistent)")
    print(f"# {source_language} -> {target_language}, Age: {target_age}")
    print(f"{'#'*70}\n")
    
    chained_results = await integrator.integrate_all_stages_chained(
        text=original_text,
        age=target_age,
        source_language=source_language,
        target_language=target_language,
        temperature=0.3  # Lower temperature = more consistent
    )
    
    # Save chained results
    save_chained_results(chained_results, f"chained_{source_language}_to_{target_language}_age{target_age}")
    
    print(f"\n✅ Chained generation complete!")
    print(f"Check outputs/module_3/chained/ for results")
    
    # =========================================================================
    # OPTION 2: INDEPENDENT GENERATION WITH VALIDATION
    # Use this when you want EPVL validation for each stage
    # NOTE: Stages are generated independently using cumulative prompts
    # =========================================================================
    """
    from dimensions.cross_dimensional_validator import CrossDimensionalValidator
    epvl = CrossDimensionalValidator(api_key=api_key)
    
    print(f"\n{'#'*70}")
    print(f"# INDEPENDENT GENERATION MODE (With EPVL Validation)")
    print(f"# {source_language} -> {target_language}, Age: {target_age}")
    print(f"{'#'*70}\n")
    
    all_results = await integrator.integrate_all_stages_with_validation(
        text=original_text,
        age=target_age,
        source_language=source_language,
        target_language=target_language,
        epvl_validator=epvl,
        preserve_comprehension=True,
        validation_passes=3
    )
    
    save_all_stages_results(all_results, f"{source_language}_to_{target_language}_age{target_age}")
    print(f"\n✅ All stages with validation complete!")
    """
    
    # =========================================================================
    # OPTION 3: SINGLE STAGE GENERATION
    # Use this when you only need one specific stage
    # =========================================================================
    """
    stage_result = await integrator.integrate_stage(
        text=original_text,
        stage=2,  # Generate only Stage 2
        age=target_age,
        source_language=source_language,
        target_language=target_language
    )
    print(f"Stage 2 Output: {stage_result['integrated_text']}")
    """


if __name__ == "__main__":
    asyncio.run(main())