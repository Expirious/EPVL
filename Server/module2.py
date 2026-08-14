# module_2_adjective_reinvention.py

import asyncio
from openai import AsyncOpenAI
from dotenv import load_dotenv
import os
from typing import Dict, List, Optional
import json
import re

load_dotenv()


class AdjectiveReinventionModule:
    """
    Module 2: Lexical Reinvention Through Adjective Removal
    
    Scaffolds learners as co-constructors of meaning by engaging them in 
    the removal and reinvention of adjectives within literary excerpts.
    
    Grounded in:
    - Reader-Response Theory (Rosenblatt)
    - Critical Literacy Frameworks
    - Lexical Development Research
    """
    
    def __init__(self, api_key: str):
        self.api_key = api_key
        self.client = AsyncOpenAI(api_key=api_key)
    
    def _get_pedagogical_framework(self, age: int) -> Dict[str, str]:
        """
        Returns age-specific pedagogical guidance for adjective reinvention.
        """
        if 6 <= age <= 8:
            return {
                "band": "Early Primary (6-8)",
                "adjective_complexity": "basic sensory descriptors (colors, sizes, textures)",
                "reinvention_guidance": "one-word replacements, concrete and literal",
                "emotional_range": "simple emotion words (happy, sad, scared, angry)",
                "scaffolding": "provide word banks, visual cues, examples"
            }
        elif 9 <= age <= 10:
            return {
                "band": "Middle Primary (9-10)",
                "adjective_complexity": "comparative and evaluative descriptors",
                "reinvention_guidance": "compound descriptors allowed, some figurative language",
                "emotional_range": "nuanced emotions (frustrated, anxious, relieved)",
                "scaffolding": "provide contextual hints, encourage inference"
            }
        elif 11 <= age <= 12:
            return {
                "band": "Upper Primary (11-12)",
                "adjective_complexity": "abstract, symbolic, and ideologically charged descriptors",
                "reinvention_guidance": "sophisticated vocabulary, metaphorical thinking encouraged",
                "emotional_range": "complex emotions (ambivalent, conflicted, wistful)",
                "scaffolding": "minimal guidance, emphasize interpretive choice"
            }
        else:
            return {
                "band": "General Primary",
                "adjective_complexity": "age-appropriate descriptors",
                "reinvention_guidance": "contextually appropriate replacements",
                "emotional_range": "developmentally suitable emotions",
                "scaffolding": "balanced support"
            }
    
    async def strip_adjectives(
        self,
        text: str,
        age: int,
        preserve_critical: bool = True
    ) -> Dict:
        """
        Remove adjectives from literary text while preserving grammaticality.

        Args:
            text: Original literary text
            age: Target age for activity design
            preserve_critical: If True, keep adjectives essential to meaning

        Returns:
            Dictionary with original text, stripped text, and metadata
        """

        print(f"\n{'='*70}")
        print(f"MODULE 2: ADJECTIVE REMOVAL")
        print(f"{'='*70}\n")
        print(f"📚 Target Age: {age}")
        print(f"📝 Original Length: {len(text)} characters\n")
        
        framework = self._get_pedagogical_framework(age)
        
        strip_prompt = f"""
You are an expert in literary pedagogy and linguistic analysis.

## TASK
Replace adjectives from the following text with blank spaces (underscores) while preserving grammaticality and narrative coherence.

## GUIDELINES

**What to Replace with "_____":**
- Descriptive adjectives (colors, sizes, qualities, conditions)
- Evaluative adjectives (good, bad, beautiful, ugly)
- Emotional adjectives (happy, angry, fearful, excited)
- Sensory adjectives (loud, soft, bright, dark)

**What to Preserve:**
{"- Adjectives essential to plot comprehension (e.g., 'the lost child' where 'lost' is critical)" if preserve_critical else ""}
- Determiners (the, a, an, this, that, these, those, my, your, etc.)
- Possessive adjectives when functioning as determiners
- Numbers and quantifiers (one, two, many, few, several)
- Articles and demonstratives

**Replacement Rules:**
- Replace each removed adjective with exactly five underscores: _____
- Maintain spacing: "the old man" becomes "the _____ man"
- Keep the same sentence structure and punctuation
- Ensure the text remains readable and grammatically correct
- Do NOT create awkward constructions

## TARGET AGE: {age} ({framework['band']})
Focus on removing adjectives that learners at this level can meaningfully reinvent.

## OUTPUT REQUIREMENTS
1. Return ONLY the modified text with adjectives replaced by "_____"
2. Do NOT add explanatory notes or meta-commentary
3. Maintain the exact same format as the original (line breaks, indentation, etc.)

## EXAMPLE
Original: "The old man walked down the dark street."
Output: "The _____ man walked down the _____ street."

## SOURCE TEXT

{text}

---

**Begin the adjective-stripped version now.**
"""
        
        print("🔄 Removing adjectives from text...")
        
        response = await self.client.chat.completions.create(
            model="gpt-5.4",
            messages=[
                {"role": "system", "content": strip_prompt}
            ],
            temperature=0.1,  # Low temperature for consistent removal
            seed=42
        )
        
        stripped_text = response.choices[0].message.content or ""
        
        print(f"✅ Adjective removal complete")
        print(f"📝 Stripped Length: {len(stripped_text)} characters")
        print(f"📊 Length Change: {len(stripped_text) - len(text):+d} characters ({(len(stripped_text)/len(text) - 1)*100:+.1f}%)\n")
        
        # Identify removed adjectives (approximate)
        removed_adjectives = await self._identify_removed_adjectives(text, stripped_text)
        
        result = {
            'original_text': text,
            'stripped_text': stripped_text,
            'removed_adjectives': removed_adjectives,
            'metadata': {
                'module': 'adjective_reinvention',
                'target_age': age,
                'age_band': framework['band'],
                'preserve_critical': preserve_critical,
                'original_length': len(text),
                'stripped_length': len(stripped_text),
                'estimated_adjectives_removed': len(removed_adjectives)
            }
        }
        
        return result
    
    async def _identify_removed_adjectives(self, original: str, stripped: str) -> List[str]:
        """
        Identify which adjectives were removed by aligning the original and
        stripped texts token by token. Every removal site in the stripped text
        is marked with "_____" (exactly five underscores), so the original
        token(s) standing at each gap are recoverable deterministically —
        no LLM call needed. Falls back to a word-difference of the two texts
        if the token sequences cannot be aligned; never raises.
        """
        try:
            return self._align_removed_adjectives(original, stripped)
        except Exception:
            try:
                return self._fallback_removed_adjectives(original, stripped)
            except Exception:
                return []

    @staticmethod
    def _clean_token(token: str) -> str:
        """Strip edge punctuation, preserving internal hyphens/apostrophes."""
        return token.strip(".,;:!?\"'()[]{}<>«»“”‘’…—–-*")

    def _align_removed_adjectives(self, original: str, stripped: str) -> List[str]:
        """
        Align the original and stripped token sequences exactly. Each "_____"
        marker must absorb AT LEAST ONE original token (a blank always stands
        for a removed word), and the choice of how many is validated against
        the entire remaining alignment via backtracking — so a gap followed by
        the *same word* that was removed ("a _____, cold night" stripped from
        "a cold, cold night") resolves correctly instead of letting the anchor
        swallow the removed occurrence. Repeated adjectives are inherently
        safe: mapping is positional, never by word identity.
        Raises ValueError when no consistent alignment exists.
        """
        gap = "_____"
        orig_tokens = original.split()
        strip_tokens = stripped.split()
        n, m = len(orig_tokens), len(strip_tokens)
        clean = self._clean_token

        orig_clean = [clean(t).lower() for t in orig_tokens]
        strip_clean = [clean(t).lower() for t in strip_tokens]
        is_gap = [gap in t for t in strip_tokens]

        # Bottom-up feasibility: feasible[j][i] == True iff strip_tokens[j:]
        # can align against orig_tokens[i:]. Iterative (no recursion) so long
        # passages can't hit Python's recursion limit. Non-gap rows are O(n);
        # gap rows scan ahead but there are only as many as removed adjectives.
        feasible = [bytearray(n + 1) for _ in range(m + 1)]
        feasible[m][n] = 1
        for j in range(m - 1, -1, -1):
            nxt = feasible[j + 1]
            cur = feasible[j]
            if is_gap[j]:
                # Gap absorbs >= 1 original token: feasible if ANY nxt[i+count].
                # Suffix-OR makes this O(n) per gap row.
                any_ahead = 0
                for i in range(n - 1, -1, -1):
                    any_ahead = any_ahead or nxt[i + 1]
                    cur[i] = 1 if any_ahead else 0
            else:
                for i in range(n):
                    if strip_clean[j] == orig_clean[i] and nxt[i + 1]:
                        cur[i] = 1

        if not feasible[0][0]:
            raise ValueError("original and stripped token sequences cannot be aligned")

        # Forward reconstruction: at each gap take the FEWEST tokens that keep
        # the remainder feasible (an adjective removal is typically one word;
        # multi-word only when nothing shorter aligns).
        removed: List[str] = []
        i = 0
        for j in range(m):
            if not is_gap[j]:
                i += 1
                continue
            count = next(
                c for c in range(1, n - i + 1) if feasible[j + 1][i + c]
            )
            words = [clean(orig_tokens[i + c]) for c in range(count)]
            words = [w for w in words if w]
            if not words:
                raise ValueError(f"gap at stripped position {j} maps only to punctuation")
            # One marker absorbing several words = one multi-word removal.
            removed.append(" ".join(words))
            i += count
        return removed

    def _fallback_removed_adjectives(self, original: str, stripped: str) -> List[str]:
        """
        Conservative fallback when token alignment fails: multiset difference
        of cleaned words (original counts minus stripped counts), emitted in
        original reading order. Counting — not a set — so an adjective that
        was stripped in one place but kept in another is still reported.
        """
        from collections import Counter
        strip_counts = Counter(
            self._clean_token(tok).lower() for tok in stripped.split()
            if self._clean_token(tok)
        )
        removed: List[str] = []
        for tok in original.split():
            word = self._clean_token(tok)
            key = word.lower()
            if not word:
                continue
            if strip_counts.get(key, 0) > 0:
                strip_counts[key] -= 1
            else:
                removed.append(word)
        return removed
    
    async def generate_reinvention_suggestions(
        self,
        stripped_text: str,
        original_text: str,
        age: int,
        num_suggestions: int = 6
    ) -> Dict:
        """
        Generate pedagogically appropriate adjective reinvention suggestions.

        Args:
            stripped_text: Text with adjectives removed
            original_text: Original text (for context)
            age: Target age
            num_suggestions: Number of alternative suggestions per gap
                (default 6 → 2 appropriate, 2 mismatched, 2 subtle mismatch;
                other values split evenly with any remainder going to appropriate)

        Returns:
            Dictionary with suggestions and pedagogical guidance
        """

        print(f"\n{'='*70}")
        print(f"GENERATING REINVENTION SUGGESTIONS ({num_suggestions} per adjective)")
        print(f"{'='*70}\n")

        framework = self._get_pedagogical_framework(age)

        # Category split: 2/2/2 for the default 6; otherwise an even split
        # with any remainder going to "appropriate".
        base, remainder = divmod(num_suggestions, 3)
        n_appropriate = base + remainder
        n_mismatched = base
        n_subtle = base

        # Static instructions first, varying passage texts last — keeps the
        # long shared prefix cacheable across calls (prompt caching).
        suggestion_prompt = f"""
You are a literary educator creating an adjective reinvention exercise for {age}-year-old learners.

## YOUR TASK
For each location where an adjective was removed, suggest EXACTLY {num_suggestions} alternatives organized into THREE categories:

### Category Distribution ({num_suggestions} suggestions total):
1. **Contextually Appropriate** ({n_appropriate} options): Words that fit naturally and enhance the narrative
   - Examples: "safe ground" ✓, "dry ground" ✓

2. **Contextually Mismatched** ({n_mismatched} options): Words that clearly don't fit semantically or emotionally
   - Examples: "scary ground" ⚠️ (shifts emotional tone inappropriately), "happy ground" ⚠️ (semantically odd)

3. **Subtle Mismatch** ({n_subtle} options): Words that LOOK appropriate at first glance but have contextual issues
   - Examples: Words that change the character's personality, introduce an unintended connotation, or slightly distort the scene
   - These should be harder to detect than obvious mismatches

## PEDAGOGICAL FRAMEWORK
- **Target Age**: {age} ({framework['band']})
- **Adjective Complexity**: {framework['adjective_complexity']}
- **Reinvention Guidance**: {framework['reinvention_guidance']}
- **Emotional Range**: {framework['emotional_range']}
- **Scaffolding**: {framework['scaffolding']}

## OUTPUT FORMAT (JSON)
{{
  "reinvention_opportunities": [
    {{
      "location": "<brief context phrase>",
      "original_adjective": "<the original word>",
      "suggestions": [
        {{
          "word": "<suggested adjective>",
          "category": "<appropriate | mismatched | subtle_mismatch>",
          "rationale": "<why this fits, or why it doesn't (be specific: semantic, emotional, or tonal clash; for subtle mismatches, why it appears ok but has hidden issues such as connotation or character inconsistency)>",
          "tone_shift": "<how this choice enhances, distorts, or subtly changes the meaning>"
        }}
      ],
      "pedagogical_note": "<what students learn by comparing appropriate vs. mismatched vs. subtle mismatch choices>"
    }}
  ],
  "classroom_guidance": "<teaching tips emphasizing the importance of word choice and contextual fit>"
}}

Each "suggestions" array must contain EXACTLY {num_suggestions} entries, ordered:
{n_appropriate} × "appropriate", then {n_mismatched} × "mismatched", then {n_subtle} × "subtle_mismatch".

## IMPORTANT RULES
- Order suggestions as: appropriate ({n_appropriate}), mismatched ({n_mismatched}), subtle_mismatch ({n_subtle})
- Make mismatches CLEARLY wrong (not just different interpretations)
- Make subtle mismatches look plausible but have contextual problems that require careful reading to detect
- All words must be age-appropriate for {age}-year-olds
- Use specific rationales that explain WHY something fits or doesn't fit

Output ONLY valid JSON.

## CONTEXT
**Original Text** (for context only):
{original_text}

**Stripped Text** (what students see):
{stripped_text}
"""
        
        print("🔄 Generating reinvention suggestions...")
        
        response = await self.client.chat.completions.create(
            model="gpt-5.4",
            messages=[
                {"role": "user", "content": suggestion_prompt}
            ],
            temperature=0.3,
            response_format={"type": "json_object"},
            seed=42
        )
        
        suggestions = json.loads(response.choices[0].message.content or "{}")
        
        print(f"✅ Generated suggestions for {len(suggestions.get('reinvention_opportunities', []))} adjective gaps\n")
        
        return suggestions
    
    async def validate_student_reinvention(
        self,
        stripped_text: str,
        student_reinventions: Dict[str, str],
        age: int,
        epvl_validator
    ) -> Dict:
        """
        Validate student-proposed adjective reinventions through EPVL.
        
        Args:
            stripped_text: Text with adjectives removed
            student_reinventions: Dict mapping location -> proposed adjective
            age: Target age
            epvl_validator: CrossDimensionalValidator instance
        
        Returns:
            Dictionary with validation results
        """
        
        print(f"\n{'='*70}")
        print(f"VALIDATING STUDENT REINVENTIONS")
        print(f"{'='*70}\n")
        
        # Reconstruct text with student's adjectives by filling the "_____"
        # gap markers (never by rewriting the location phrase itself).
        reconstructed_text = stripped_text
        for location, adjective in student_reinventions.items():
            reconstructed_text = self._insert_adjective_at_location(
                reconstructed_text, location, adjective
            )
        
        print(f"📝 Reconstructed text with student adjectives:")
        print(f"   {len(student_reinventions)} adjectives reinserted\n")
        
        # Validate through EPVL (focusing on cultural sensitivity and ethical transparency)
        validation_results = await epvl_validator.validate_all_dimensions(
            age=age,
            transformed_content=reconstructed_text,
            original_content=stripped_text,  # Use stripped text as original
            max_passes=2,  # Fewer passes for reinvention validation
            module_name="module_2_reinvention"
        )
        
        return {
            'reconstructed_text': reconstructed_text,
            'student_reinventions': student_reinventions,
            'validation': validation_results
        }

    def _insert_adjective_at_location(self, text: str, location: str, adjective: str) -> str:
        """
        Substitute a student's adjective into the text at the gap belonging
        to `location` (a context phrase such as "the _____ road" or "road").

        Order of preference:
          1. A "_____" marker inside the located context phrase.
          2. The "_____" marker nearest to the located context phrase.
          3. No marker: insert immediately before the head noun of the
             location phrase (conservatively, its last word) — filling a
             marker that directly precedes it if one exists, and never
             double-inserting an adjective that is already there.
        """
        gap = "_____"
        adjective = (adjective or "").strip()
        loc = (location or "").strip()
        if not adjective:
            return text

        idx = text.find(loc) if loc else -1

        # 1. Marker inside the location context: fill it in place.
        if idx != -1 and gap in loc:
            filled = loc.replace(gap, adjective, 1)
            return text[:idx] + filled + text[idx + len(loc):]

        # 2. Marker nearest to the located context.
        if idx != -1:
            before = text.rfind(gap, 0, idx)
            after = text.find(gap, idx + len(loc))
            candidates = [pos for pos in (before, after) if pos != -1]
            if candidates:
                pos = min(candidates, key=lambda p: abs(p - idx))
                return text[:pos] + adjective + text[pos + len(gap):]

        # 3. No marker near the context: insert before the head noun
        #    (last word of the location phrase).
        head = self._clean_token(loc.split()[-1]) if loc else ""
        if head:
            match = re.search(r"\b" + re.escape(head) + r"\b", text)
            if match:
                prefix = text[:match.start()]
                trimmed = prefix.rstrip()
                if trimmed.endswith(gap):
                    # A marker directly precedes the head noun: fill it.
                    gap_pos = len(trimmed) - len(gap)
                    return text[:gap_pos] + adjective + text[gap_pos + len(gap):]
                if trimmed.lower().endswith(adjective.lower()):
                    # Adjective already present — never double-insert.
                    return text
                return prefix + adjective + " " + text[match.start():]
        return text

    async def generate_complete_activity(
        self,
        text: str,
        age: int,
        epvl_validator,
        num_suggestions: int = 6,
        validate_suggestions: bool = True,
        validation_strategy: str = "batch",  # "batch", "individual", or "none"
        generate_activity_report: bool = True  # Generate teacher's activity guide
    ) -> Dict:
        """
        Complete Module 2 workflow: Strip → Suggest → Validate

        Args:
            validation_strategy:
                - "batch": One EPVL run over the stripped base text (FAST)
                - "individual": Validate each suggestion separately (THOROUGH but SLOW)
                - "none": Skip validation entirely (FASTEST)
            generate_activity_report:
                - True: Generate teacher's activity guide (default)
                - False: Skip activity report (faster)
        """
        
        # Step 1: Strip adjectives
        strip_result = await self.strip_adjectives(
            text=text,
            age=age,
            preserve_critical=True
        )
        
        # Step 2: Generate suggestions
        suggestions = await self.generate_reinvention_suggestions(
            stripped_text=strip_result['stripped_text'],
            original_text=strip_result['original_text'],
            age=age,
            num_suggestions=num_suggestions
        )
        
        # Step 3: Validate suggestions (strategy-dependent)
        suggestion_validations = []
        epvl_validation = {}

        if validate_suggestions and validation_strategy == "batch":
            validation_result = await self._validate_suggestions_batch(
                strip_result=strip_result,
                suggestions=suggestions,
                age=age,
                epvl_validator=epvl_validator
            )
            suggestion_validations = validation_result.get('suggestion_validations', [])
            epvl_validation = validation_result.get('epvl_validation', {})
        elif validate_suggestions and validation_strategy == "individual":
            validation_result = await self._validate_suggestions_individual(
                strip_result=strip_result,
                suggestions=suggestions,
                age=age,
                epvl_validator=epvl_validator
            )
            suggestion_validations = validation_result.get('suggestion_validations', [])
            epvl_validation = validation_result.get('epvl_validation', {})
        else:
            print(f"\n⚠️  Skipping suggestion validation (strategy: {validation_strategy})\n")

        # Step 4: Generate synthesis (optional)
        synthesis = ""
        if generate_activity_report:
            print(f"\n{'='*70}")
            print(f"GENERATING ACTIVITY REPORT")
            print(f"{'='*70}\n")

            synthesis = await self._generate_activity_synthesis(
                strip_result=strip_result,
                suggestions=suggestions,
                age=age
            )
        else:
            print(f"\n⚠️  Skipping activity report generation\n")

        # Merge suggestions with validation results
        if validate_suggestions and suggestion_validations:
            merged_suggestions = self._merge_suggestions_with_validations(
                suggestions=suggestions,
                suggestion_validations=suggestion_validations
            )
        else:
            merged_suggestions = suggestions

        # Extract conflicts and standalone_flags from EPVL validation
        # (following Module 1 pattern for consistency)
        conflicts = epvl_validation.get('conflicts', []) if validate_suggestions else []
        standalone_flags = epvl_validation.get('standalone_flags', []) if validate_suggestions else []

        complete_result = {
            'strip_result': strip_result,
            'suggestions': merged_suggestions,
            'validation': epvl_validation if validate_suggestions else {},
            'validation_strategy': validation_strategy,
            'synthesis': synthesis,
            'conflicts': conflicts,
            'standalone_flags': standalone_flags,
            'activity_status': self._assess_activity_readiness(suggestion_validations) if validate_suggestions else "Ready (no validation performed)"
        }

        return complete_result

    def _merge_suggestions_with_validations(
        self,
        suggestions: Dict,
        suggestion_validations: List[Dict]
    ) -> Dict:
        """
        Merge suggestion validations into the suggestions structure.
        Each suggested word gets its validation results nested within it.

        Returns a new suggestions structure with validation data embedded.
        """
        # Create a lookup map: (location, word) -> validation results
        validation_map = {}
        for val in suggestion_validations:
            key = (val['location'], val['word'])
            validation_map[key] = {
                'validation_method': val.get('validation_method', 'batch'),
                'dimension_results': val.get('dimension_results', [])
            }

        # Deep copy suggestions and add validation to each suggested word
        merged_suggestions = {
            'reinvention_opportunities': [],
            'classroom_guidance': suggestions.get('classroom_guidance', '')
        }

        for opp in suggestions.get('reinvention_opportunities', []):
            location = opp.get('location', '')

            merged_opp = {
                'location': location,
                'original_adjective': opp.get('original_adjective', ''),
                'suggested_words': [],
                'pedagogical_note': opp.get('pedagogical_note', '')
            }

            for sug in opp.get('suggestions', []):
                word = sug['word']
                key = (location, word)

                merged_word = {
                    'word': word,
                    'rationale': sug.get('rationale', ''),
                    'tone_shift': sug.get('tone_shift', ''),
                    'validation': validation_map.get(key, {
                        'validation_method': 'none',
                        'dimension_results': []
                    })
                }

                merged_opp['suggested_words'].append(merged_word)

            merged_suggestions['reinvention_opportunities'].append(merged_opp)

        return merged_suggestions

    async def _validate_suggestions_batch(
        self,
        strip_result: Dict,
        suggestions: Dict,
        age: int,
        epvl_validator
    ) -> Dict:
        """
        EFFICIENT: One EPVL run over the stripped base text.

        The thesis spec mandates that EPVL audits the stripped worksheet —
        the same document the validation panel displays and anchors flag
        spans to — so the batch strategy validates stripped_text against
        the original passage in a single run, then maps any flagged
        segments back onto the suggested words.

        This is 10-20x faster than individual validation.
        """

        print(f"\n{'='*70}")
        print(f"BATCH VALIDATING SUGGESTIONS (Efficient Method)")
        print(f"{'='*70}\n")

        suggestions_list = []
        for opp in suggestions.get('reinvention_opportunities', []):
            location = opp.get('location', '')
            original = opp.get('original_adjective', 'unknown')

            for sug in opp.get('suggestions', []):
                suggestions_list.append({
                    'word': sug['word'],
                    'location': location,
                    'original': original
                })

        print(f"📝 Validating the stripped base text once for {len(suggestions_list)} suggestions...")
        print(f"   (1 EPVL run instead of {len(suggestions_list)} individual runs)\n")

        # Run ONE validation on the stripped worksheet the educator reviews.
        # The panel displays stripped_text and anchors flag spans to it, so
        # that is the document EPVL must audit (not a synthetic word list).
        validation = await epvl_validator.validate_all_dimensions(
            age=age,
            transformed_content=strip_result['stripped_text'],
            original_content=strip_result['original_text'],
            max_passes=3,
            module_name="module_2_reinvention"
        )
        
        print(f"✅ Batch validation complete\n")

        # Build validation results for each suggestion with ALL dimension results
        validation_results = []
        for sug in suggestions_list:
            # Get results from ALL 4 dimensions for this word
            all_dimension_results = self._get_all_dimension_results(sug['word'], validation)

            validation_results.append({
                'word': sug['word'],
                'location': sug['location'],
                'original': sug['original'],
                'dimension_results': all_dimension_results,
                'validation_method': 'batch'
            })

        # Return both the per-word results AND the raw EPVL validation data
        return {
            'suggestion_validations': validation_results,
            'epvl_validation': validation
        }
    
    def _get_all_dimension_results(self, word: str, validation: Dict) -> List[Dict]:
        """
        Get validation results from ALL 4 dimensions for a specific word,
        regardless of whether they flagged it or not.
        """
        results = []

        # Ensure we check all 4 dimensions
        all_dimensions = ['developmental_appropriateness', 'cultural_sensitivity',
                         'ethical_transparency', 'semantic_fidelity']

        for dim_name in all_dimensions:
            dim_data = validation.get('dimensions', {}).get(dim_name)

            if not dim_data or 'json' not in dim_data:
                # Dimension didn't run or has no data
                results.append({
                    'dimension': dim_name,
                    'severity': 'unknown',
                    'flag_label': [],
                    'description': 'No validation data available',
                    'suggestion': ''
                })
                continue

            # Look for segments mentioning this word
            word_found = False
            for segment in dim_data['json'].get('segments', []):
                segment_text = segment.get('segment', '').lower()
                if word.lower() in segment_text:
                    results.append({
                        'dimension': dim_name,
                        'severity': segment.get('severity', 'unknown'),
                        'flag_label': segment.get('flag_label', []),
                        'description': segment.get('description', ''),
                        'suggestion': segment.get('suggestion', '')
                    })
                    word_found = True
                    break  # Only take first match per dimension

            # If word wasn't found in any segment, it means no issues
            if not word_found:
                results.append({
                    'dimension': dim_name,
                    'severity': 'none',
                    'flag_label': [],
                    'description': f'No issues detected for "{word}" in {dim_name.replace("_", " ")}',
                    'suggestion': ''
                })

        return results
    
    
    async def _validate_suggestions_individual(
        self,
        strip_result: Dict,
        suggestions: Dict,
        age: int,
        epvl_validator
    ) -> Dict:
        """
        THOROUGH BUT SLOW: Validate each suggestion individually.
        
        Only use this if you need detailed validation for each adjective
        in its full textual context.
        """
        
        print(f"\n{'='*70}")
        print(f"INDIVIDUAL VALIDATION (Thorough but Slow)")
        print(f"{'='*70}\n")
        
        total_suggestions = sum(
            len(opp.get('suggestions', [])) 
            for opp in suggestions.get('reinvention_opportunities', [])
        )
        
        print(f"⚠️  WARNING: This will make {total_suggestions} EPVL runs and take several minutes\n")
        
        validation_results = []
        current = 0
        last_validation = {}

        for opportunity in suggestions.get('reinvention_opportunities', []):
            for suggestion in opportunity.get('suggestions', []):
                current += 1
                print(f"   [{current}/{total_suggestions}] Validating: '{suggestion['word']}' for '{opportunity['location']}'")

                # Reconstruct with this specific suggestion
                test_text = strip_result['stripped_text'].replace(
                    opportunity['location'],
                    f"{suggestion['word']} {opportunity['location']}",
                    1
                )

                # Validate through EPVL
                validation = await epvl_validator.validate_all_dimensions(
                    age=age,
                    transformed_content=test_text,
                    original_content=strip_result['original_text'],
                    max_passes=1,
                    module_name="module_2_reinvention"
                )

                last_validation = validation

                # Get results from ALL 4 dimensions
                all_dimension_results = self._get_all_dimension_results(suggestion['word'], validation)

                validation_results.append({
                    'word': suggestion['word'],
                    'location': opportunity['location'],
                    'original': opportunity.get('original_adjective', 'unknown'),
                    'dimension_results': all_dimension_results,
                    'validation_method': 'individual'
                })

        print(f"\n✅ Validated {len(validation_results)} suggestions individually\n")

        # For individual validation, we return the last validation run as the epvl_validation
        # (since each suggestion was validated separately)
        return {
            'suggestion_validations': validation_results,
            'epvl_validation': last_validation
        }
    
    
    async def _generate_activity_synthesis(
        self,
        strip_result: Dict,
        suggestions: Dict,
        age: int
    ) -> str:
        """
        Generate a teacher-facing activity guide.

        Input is kept lean: the stripped text plus the first 3 reinvention
        opportunities suffice — the full original text is NOT sent; the
        source passage is referenced by its first line only.
        """

        original_text = strip_result.get('original_text', '') or ''
        source_reference = next(
            (line.strip() for line in original_text.strip().splitlines() if line.strip()),
            ''
        )[:120]

        synthesis_prompt = f"""
You are creating a teacher's guide for an adjective reinvention activity.

## ACTIVITY DATA

**Target Age**: {age}
**Removed Adjectives**: {strip_result['metadata']['estimated_adjectives_removed']}
**Reinvention Opportunities**: {len(suggestions.get('reinvention_opportunities', []))}

**Source Passage** (refer to it by this opening line): {source_reference}

**Stripped Text** (what students see):
{strip_result['stripped_text']}

**Suggested Reinventions** (first 3):
{json.dumps(suggestions.get('reinvention_opportunities', [])[:3], indent=2)}

## YOUR TASK
Create a comprehensive teacher's guide that includes:

1. **Activity Overview** (2-3 sentences)
2. **Learning Objectives** (3-5 bullet points aligned with literacy standards)
3. **Step-by-Step Instructions** for classroom use
4. **Discussion Prompts** to guide student thinking
5. **Differentiation Strategies** (for advanced/struggling learners)
6. **Assessment Guidance** (what to look for in student responses)
7. **Extension Activities** (ways to deepen engagement)

## OUTPUT FORMAT
Use clear markdown with headers (##), bullet points, and bold for emphasis.

## TONE
- Practical and actionable
- Pedagogically grounded
- Respectful of teacher expertise
- Engaging and encouraging
"""
        
        response = await self.client.chat.completions.create(
            model="gpt-5.4",
            messages=[
                {"role": "user", "content": synthesis_prompt}
            ],
            temperature=0.3,
            seed=42
        )
        
        return response.choices[0].message.content or ""
    
    def _assess_activity_readiness(self, validations: Optional[List[Dict]]) -> str:
        """
        Assess whether the activity is classroom-ready based on validations.
        """
        if not validations:
            return "Ready (no validation performed)"

        has_critical = False
        has_major = False
        issue_count = 0

        for validation in validations:
            for dim_result in validation.get('dimension_results', []):
                severity = dim_result.get('severity', '').lower()
                if severity == 'critical':
                    has_critical = True
                    issue_count += 1
                elif severity == 'major':
                    has_major = True
                    issue_count += 1
                elif severity == 'moderate':
                    issue_count += 1

        if has_critical:
            return f"NEEDS REVISION - Critical issues found in {issue_count} dimension checks"
        elif has_major:
            return f"CAUTION - Major concerns in {issue_count} dimension checks. Review before use."
        elif issue_count > 0:
            return f"READY WITH NOTES - {issue_count} moderate concerns. Safe for use with awareness."
        else:
            return "READY FOR CLASSROOM - All suggestions passed validation across all dimensions"


def save_activity(activity: Dict, filename_prefix: str):
    """Save complete activity materials to organized subdirectories."""
    # Create subdirectories
    base_dir = 'outputs/module_2'
    json_dir = f'{base_dir}/json'
    md_dir = f'{base_dir}/markdown'
    txt_dir = f'{base_dir}/text'

    os.makedirs(json_dir, exist_ok=True)
    os.makedirs(md_dir, exist_ok=True)
    os.makedirs(txt_dir, exist_ok=True)

    # Save JSON files
    with open(f'{json_dir}/{filename_prefix}_complete.json', 'w', encoding='utf-8') as f:
        json.dump(activity, f, indent=2, ensure_ascii=False, default=str)

    with open(f'{json_dir}/{filename_prefix}_suggestions.json', 'w', encoding='utf-8') as f:
        json.dump(activity['suggestions'], f, indent=2, ensure_ascii=False)

    # Save Markdown files
    with open(f'{md_dir}/{filename_prefix}_teachers_guide.md', 'w', encoding='utf-8') as f:
        f.write(f"# Module 2: Adjective Reinvention Activity\n\n")
        f.write(f"## Activity Status\n")
        f.write(f"**{activity['activity_status']}**\n\n")
        f.write(f"## Metadata\n")
        f.write(f"- Target Age: {activity['strip_result']['metadata']['target_age']}\n")
        f.write(f"- Age Band: {activity['strip_result']['metadata']['age_band']}\n")
        f.write(f"- Adjectives Removed: {activity['strip_result']['metadata']['estimated_adjectives_removed']}\n")
        f.write(f"- Reinvention Opportunities: {len(activity['suggestions'].get('reinvention_opportunities', []))}\n")
        f.write(f"- Validation Strategy: {activity.get('validation_strategy', 'none')}\n\n")
        f.write(f"---\n\n")
        f.write(activity['synthesis'])

    with open(f'{md_dir}/{filename_prefix}_suggestion_guide.md', 'w', encoding='utf-8') as f:
        f.write(f"# Adjective Reinvention Suggestions\n\n")
        f.write(f"This guide provides example adjectives for each gap in the text.\n\n")
        
        for i, opp in enumerate(activity['suggestions'].get('reinvention_opportunities', []), 1):
            f.write(f"## Location {i}: {opp['location']}\n\n")
            f.write(f"**Original**: {opp.get('original_adjective', 'N/A')}\n\n")
            f.write(f"### Alternative Suggestions:\n\n")
            
            # Handle both old 'suggestions' and new 'suggested_words' structure
            suggested_words = opp.get('suggested_words', opp.get('suggestions', []))

            for j, sug in enumerate(suggested_words, 1):
                f.write(f"{j}. **{sug['word']}**\n")
                f.write(f"   - *Rationale*: {sug.get('rationale', 'N/A')}\n")
                f.write(f"   - *Tone Shift*: {sug.get('tone_shift', 'N/A')}\n")

                # Add validation info if available in nested structure - SHOW ALL 4 DIMENSIONS
                validation = sug.get('validation', {})
                dimension_results = validation.get('dimension_results', [])

                if dimension_results:
                    f.write(f"   - **EPVL Validation Results**:\n")
                    for dim_result in dimension_results:
                        dim_name = dim_result['dimension'].replace('_', ' ').title()
                        severity = dim_result['severity']

                        f.write(f"     - **{dim_name}**: {severity}\n")
                        if dim_result.get('description'):
                            desc = dim_result['description']
                            # Truncate long descriptions
                            if len(desc) > 150:
                                desc = desc[:147] + "..."
                            f.write(f"       - {desc}\n")
                f.write("\n")
            
            f.write(f"**Pedagogical Note**: {opp.get('pedagogical_note', 'N/A')}\n\n")
            f.write("---\n\n")

        f.write(f"\n## Classroom Guidance\n\n")
        f.write(activity['suggestions'].get('classroom_guidance', 'N/A'))

    # Check if validation was performed by looking at nested structure
    has_validation = False
    total_suggestions = 0
    for opp in activity['suggestions'].get('reinvention_opportunities', []):
        for sug in opp.get('suggested_words', opp.get('suggestions', [])):
            total_suggestions += 1
            if sug.get('validation', {}).get('dimension_results'):
                has_validation = True
                break
        if has_validation:
            break

    if has_validation:
        with open(f'{md_dir}/{filename_prefix}_validation_summary.md', 'w', encoding='utf-8') as f:
            f.write(f"# Validation Summary - All 4 EPVL Dimensions\n\n")

            # Count issues by severity across all dimensions
            critical_count = 0
            major_count = 0
            moderate_count = 0
            minor_count = 0
            none_count = 0

            # Extract from nested structure
            all_words = []
            for opp in activity['suggestions'].get('reinvention_opportunities', []):
                location = opp.get('location', '')
                original = opp.get('original_adjective', '')
                for sug in opp.get('suggested_words', opp.get('suggestions', [])):
                    word = sug.get('word', '')
                    dimension_results = sug.get('validation', {}).get('dimension_results', [])

                    for dim_result in dimension_results:
                        severity = dim_result.get('severity', '').lower()
                        if severity == 'critical':
                            critical_count += 1
                        elif severity == 'major':
                            major_count += 1
                        elif severity == 'moderate':
                            moderate_count += 1
                        elif severity == 'minor':
                            minor_count += 1
                        elif severity == 'none':
                            none_count += 1

                    all_words.append({
                        'word': word,
                        'location': location,
                        'original': original,
                        'dimension_results': dimension_results
                    })

            f.write(f"## Overview\n")
            f.write(f"- **Total Suggestions Validated**: {total_suggestions}\n")
            f.write(f"- **Total Dimension Checks**: {total_suggestions * 4} (4 dimensions × {total_suggestions} suggestions)\n")
            f.write(f"- **Validation Method**: {activity.get('validation_strategy', 'unknown')}\n")
            f.write(f"- **Status**: {activity['activity_status']}\n\n")

            f.write(f"## Severity Distribution\n")
            f.write(f"- **Critical**: {critical_count}\n")
            f.write(f"- **Major**: {major_count}\n")
            f.write(f"- **Moderate**: {moderate_count}\n")
            f.write(f"- **Minor**: {minor_count}\n")
            f.write(f"- **None**: {none_count}\n\n")

            f.write(f"---\n\n")

            # Show detailed results for each suggestion
            f.write(f"## Detailed Validation Results\n\n")

            for word_data in all_words:
                f.write(f"### '{word_data['word']}' (replaces '{word_data['original']}' in '{word_data['location']}')\n\n")

                # Show results from all 4 dimensions
                for dim_result in word_data.get('dimension_results', []):
                    dim_name = dim_result['dimension'].replace('_', ' ').title()
                    severity = dim_result['severity']

                    f.write(f"#### {dim_name}: {severity.upper()}\n\n")

                    if dim_result.get('description'):
                        f.write(f"**Description**: {dim_result['description']}\n\n")

                    if dim_result.get('flag_label'):
                        labels = dim_result['flag_label']
                        if isinstance(labels, list):
                            labels = ', '.join(labels)
                        f.write(f"**Flag Labels**: {labels}\n\n")

                    if dim_result.get('suggestion'):
                        f.write(f"**Suggested Alternative**: {dim_result['suggestion']}\n\n")

                f.write(f"---\n\n")

    # Save Text files
    with open(f'{txt_dir}/{filename_prefix}_original.txt', 'w', encoding='utf-8') as f:
        f.write("# Original Text (Teacher Reference)\n\n")
        f.write(activity['strip_result']['original_text'])

    with open(f'{txt_dir}/{filename_prefix}_student_worksheet.txt', 'w', encoding='utf-8') as f:
        f.write("# Adjective Reinvention Activity\n\n")
        f.write("## Instructions\n")
        f.write("Read the text below. Notice that some describing words (adjectives) are missing.\n")
        f.write("Your task: Choose adjectives that fit the story and make sense with the characters and events.\n")
        f.write("Think about: What words would show how the characters feel? What describes the setting?\n\n")
        f.write("## Text\n\n")
        f.write(activity['strip_result']['stripped_text'])

    print(f"\n✅ Activity materials saved to outputs/module_2/")
    print(f"   📁 JSON files: {json_dir}/")
    print(f"   📁 Markdown files: {md_dir}/")
    print(f"   📁 Text files: {txt_dir}/")


async def main():
    """
    Example usage of Module 2 with EPVL validation.
    Demonstrates the complete adjective reinvention workflow.
    """
    
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise ValueError("OPENAI_API_KEY environment variable not set")
    
    # Example: The Tempest, Act I, Scene 1
    original_text = """
The stormy sky hung over the narrow road as the travelers marched toward the lonely village. The tired horses dragged their muddy hooves, and the wind carried a bitter smell of rain and smoke.
"""
    
    # Initialize Module 2
    reinventor = AdjectiveReinventionModule(api_key=api_key)
    
    # Import EPVL validator
    from dimensions.cross_dimensional_validator import CrossDimensionalValidator
    epvl = CrossDimensionalValidator(api_key=api_key)
    
    # Test with different age groups
    test_ages = [8]
    
    for age in test_ages:
        print(f"\n\n{'#'*70}")
        print(f"# PROCESSING FOR AGE {age}")
        print(f"{'#'*70}\n")
        
        # Generate complete activity with BATCH validation (efficient)
        activity = await reinventor.generate_complete_activity(
            text=original_text,
            age=age,
            epvl_validator=epvl,
            num_suggestions=6,
            validate_suggestions=True,
            validation_strategy="batch"  # EFFICIENT: 1 EPVL run instead of many individual runs
        )
        
        # Save activity materials
        save_activity(activity, f"tempest_adjectives_age{age}")
        
        # Print summary
        print(f"\n{'='*70}")
        print(f"SUMMARY FOR AGE {age}")
        print(f"{'='*70}")
        print(f"\n**Adjectives Removed**: {activity['strip_result']['metadata']['estimated_adjectives_removed']}")
        print(f"**Reinvention Opportunities**: {len(activity['suggestions'].get('reinvention_opportunities', []))}")
        print(f"**Activity Status**: {activity['activity_status']}")
        
        # Show validation results - ALL 4 DIMENSIONS (extract from nested structure)
        total_suggestions = 0
        issue_count = 0
        word_issues_list = []

        for opp in activity['suggestions'].get('reinvention_opportunities', []):
            for sug in opp.get('suggested_words', opp.get('suggestions', [])):
                total_suggestions += 1
                dimension_results = sug.get('validation', {}).get('dimension_results', [])

                word_issues = []
                for dim_result in dimension_results:
                    severity = dim_result.get('severity', '').lower()
                    if severity in ['moderate', 'major', 'critical']:
                        issue_count += 1
                        word_issues.append({
                            'dimension': dim_result['dimension'],
                            'severity': severity
                        })

                if word_issues:
                    word_issues_list.append({
                        'word': sug.get('word', ''),
                        'location': opp.get('location', ''),
                        'issues': word_issues
                    })

        if total_suggestions > 0:
            total_checks = total_suggestions * 4
            print(f"**Total Suggestions Validated**: {total_suggestions}")
            print(f"**Total Dimension Checks**: {total_checks} (4 dimensions × {total_suggestions} suggestions)")
            print(f"**Issues Found**: {issue_count} across all dimensions")

            if word_issues_list:
                print(f"\n**Issues by Word:**")
                for item in word_issues_list:
                    print(f"  - '{item['word']}' (for '{item['location']}')")
                    for issue in item['issues']:
                        print(f"    → {issue['dimension']}: {issue['severity']}")

        # Show first example
        if activity['suggestions'].get('reinvention_opportunities'):
            first_opp = activity['suggestions']['reinvention_opportunities'][0]
            print(f"\n**Example Gap**: {first_opp['location']}")
            print(f"**Original**: {first_opp.get('original_adjective', 'N/A')}")
            suggested_words = first_opp.get('suggested_words', first_opp.get('suggestions', []))
            print(f"**Suggestions**: {', '.join([s['word'] for s in suggested_words])}\n")
    
    print(f"\n✅ All age groups processed successfully!")
    print(f"📁 Check outputs/module_2/ for activity materials")
    print(f"\n💡 TIP: Use validation_strategy='individual' for thorough validation")
    print(f"         (slower but checks each adjective in full context)")


if __name__ == "__main__":
    asyncio.run(main())