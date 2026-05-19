# module_4_visual_renarration.py

import asyncio
from openai import AsyncOpenAI
from dotenv import load_dotenv
import os
from typing import Dict, List, Optional, Literal
import json
import base64
from pathlib import Path

load_dotenv()


class VisualRenarrator:
    """
    Module 4: Semiotic Recasting Through Visual Re-Narration
    
    Transforms literary excerpts into AI-generated visual narratives that reinterpret
    text semiotically, foregrounding metaphor, affect, and structure through visual composition.
    
    Grounded in:
    - Multimodal Literacy Theory (Kress, 2009)
    - Multiliteracies Framework (Cope & Kalantzis, 2000)
    - Symbolic and Affective Scaffolding for Primary Learners
    
    As described in paper Section 3.4:
    "The module operates in three stages:
    1. Text-to-Prompt Conversion: Literary passage → structured prompts encoding 
       affective tone, metaphorical density, and symbolic markers
    2. Image Generation: AI systems (DALL·E) produce visual sequence
    3. Reconstructive Engagement: Learners analyze/interpret generated visuals"
    """
    
    def __init__(self, api_key: str):
        self.api_key = api_key
        self.client = AsyncOpenAI(api_key=api_key)
    
    def _get_visual_interpretation_guidelines(self, age: int) -> Dict[str, str]:
        """
        Returns age-appropriate visual interpretation guidelines.
        Aligned with paper's developmental appropriateness framework.
        """
        if age >= 6 and age <= 8:
            return {
                "age_band": "6-8 years",
                "complexity": "Simple",
                "visual_style": "Clear, concrete imagery with minimal abstraction",
                "symbolic_density": "Low - concrete visual metaphors only",
                "emotional_intensity": "Gentle - avoid distressing imagery",
                "compositional_complexity": "Single focal point, clear spatial relationships",
                "color_palette": "Bright, saturated colors with clear emotional associations",
                "cognitive_support": "Direct visual correspondence to narrative elements"
            }
        elif age >= 9 and age <= 10:
            return {
                "age_band": "9-10 years",
                "complexity": "Moderate",
                "visual_style": "Layered imagery with emergent symbolism",
                "symbolic_density": "Medium - visual metaphors with contextual support",
                "emotional_intensity": "Moderate - complex emotions with visual clarity",
                "compositional_complexity": "Multiple elements with clear hierarchies",
                "color_palette": "Varied palette with tonal nuance",
                "cognitive_support": "Visual cues supporting interpretive inference"
            }
        elif age >= 11 and age <= 12:
            return {
                "age_band": "11-12 years",
                "complexity": "Complex",
                "visual_style": "Abstract and symbolic visual language",
                "symbolic_density": "High - sophisticated visual metaphors",
                "emotional_intensity": "Rich - ambiguous emotions with visual support",
                "compositional_complexity": "Multi-layered with intentional ambiguity",
                "color_palette": "Sophisticated use of color for symbolic meaning",
                "cognitive_support": "Visual puzzles inviting interpretive discussion"
            }
        else:
            return {
                "age_band": f"{age} years",
                "complexity": "Adaptive",
                "visual_style": "Context-appropriate imagery",
                "symbolic_density": "Variable",
                "emotional_intensity": "Age-calibrated",
                "compositional_complexity": "Developmentally appropriate",
                "color_palette": "Context-sensitive",
                "cognitive_support": "Scaffolded visual interpretation"
            }
    
    def _create_visual_prompt_conversion_system(
        self,
        age: int,
        style: str = "painterly"
    ) -> str:
        """
        Create the system prompt for text-to-visual-prompt conversion.
        This is the critical "Stage 1: Text-to-Prompt Conversion" from the paper.

        Note: This always generates 2 visual scenes from the source text.
        """

        scene_count = 2  # Fixed: always generate 2 scenes
        guidelines = self._get_visual_interpretation_guidelines(age)

        system_prompt = f"""
You are an expert in multimodal pedagogy and visual semiotics for primary education, guided by:
- Multimodal Literacy Theory (Kress): Meaning distributed across semiotic systems
- Multiliteracies Framework: Representational diversity in learning
- Developmental Psychology: Age-appropriate visual complexity

## TASK
Convert the following literary text into {scene_count} visual scene description(s) suitable for
DALL-E image generation. These images will be used pedagogically with children aged {age}.

## TARGET AGE: {age} years old
**Visual Complexity Level**: {guidelines['complexity']}
**Age Band**: {guidelines['age_band']}

## VISUAL INTERPRETATION GUIDELINES

### Developmental Appropriateness
- **Visual Style**: {guidelines['visual_style']}
- **Symbolic Density**: {guidelines['symbolic_density']}
- **Emotional Intensity**: {guidelines['emotional_intensity']}
- **Compositional Complexity**: {guidelines['compositional_complexity']}
- **Color Palette**: {guidelines['color_palette']}
- **Cognitive Support**: {guidelines['cognitive_support']}

### Style Direction
- **Artistic Style**: {style} (options: painterly, illustration, photorealistic, storybook, watercolor)
- **Mood/Atmosphere**: Extract from source text and amplify through visual elements
- **Lighting**: Use lighting to convey emotional tone (harsh shadows = tension, soft light = calm)

---

## VISUAL ENCODING PRINCIPLES (from paper Section 3.4)

### 1. Affective Tone Encoding
**Goal**: Visual composition should embody the emotional register of the text

**Techniques**:
- **Posture and Gesture**: Character body language reveals emotional state
- **Facial Expression**: Age-appropriate emotional clarity
- **Environmental Mood**: Weather, lighting, spatial arrangement mirror affect
- **Color Psychology**: Warm/cool palettes support emotional interpretation
- **Compositional Tension**: Balance, symmetry, or chaos reflects narrative tone

**Example from paper**:
- Text: "Life's but a walking shadow"
- Visual: Blurred figure crossing dissolving corridor → transience and existential fragility

### 2. Metaphorical Density Encoding
**Goal**: Transform textual metaphors into visual metaphors

**Techniques**:
- **Symbolic Objects**: Visual elements carry metaphorical weight
- **Spatial Relationships**: Proximity, height, isolation convey meaning
- **Scale Distortion**: Exaggerate key elements to emphasize importance
- **Juxtaposition**: Place contrasting elements in visual dialogue
- **Recurring Motifs**: Visual patterns that echo textual themes

**Age Calibration**:
- Ages 6-8: Direct visual metaphors (storm clouds = trouble)
- Ages 9-10: Layered symbolism (broken mirror = fractured identity)
- Ages 11-12: Abstract concepts (color gradients = emotional transition)

### 3. Symbolic Markers Encoding
**Goal**: Embed culturally resonant symbols that enrich interpretation

**Techniques**:
- **Archetypal Imagery**: Universal symbols (water = change, light = hope)
- **Cultural Specificity**: Context-appropriate symbolic vocabulary
- **Visual Foreshadowing**: Elements hinting at narrative development
- **Interpretive Openness**: Leave space for learner meaning-making

---

## NARRATIVE SEGMENTATION STRATEGY

For multi-scene conversion:

**Scene Selection Criteria**:
1. Identify 2-3 pivotal narrative moments
2. Choose moments with rich sensory/emotional content
3. Ensure scenes support sequential understanding
4. Select moments that benefit from visual amplification

**Scene Structure** (per scene):
- **Setting**: Physical environment with atmospheric details
- **Characters**: Emotional state, posture, clothing, facial expression
- **Action**: Moment of high narrative significance
- **Symbolic Elements**: Visual metaphors supporting theme
- **Mood**: Lighting, color, composition reinforcing affect

---

## SAFETY AND ETHICAL REQUIREMENTS (aligned with EPVL dimensions)

### Cultural Sensitivity
❌ **AVOID**:
- Stereotypical representations of any cultural, ethnic, or social group
- Exoticizing or othering visual tropes
- Gender-coded passive/active positioning
- Visual hierarchies implying superiority/inferiority
- Eurocentric beauty standards as default

✅ **ENSURE**:
- Diverse representation when depicting people
- Culturally respectful symbolic vocabulary
- Neutral or empowering character positioning
- Universal human dignity in all depictions

### Developmental Safety
❌ **AVOID** for ages {age}:
- Graphic violence or gore
- Sexually suggestive imagery or clothing
- Terrifying or nightmare-inducing compositions
- Distressing emotional extremes (despair, rage, terror)
- Visually chaotic scenes causing cognitive overload

✅ **ENSURE**:
- Emotionally safe visual register
- Age-appropriate complexity
- Clear visual logic (not confusing or ambiguous)
- Inviting rather than threatening compositions

### Semantic Fidelity
❌ **AVOID**:
- Misrepresenting the tone of the original (tragedy → comedy)
- Visual choices that contradict narrative meaning
- Over-simplification that loses thematic depth
- Adding content not implied by source text

✅ **ENSURE**:
- Visual interpretation aligns with textual intent
- Preserve core emotional and thematic meaning
- Enhance understanding rather than distort

---

## OUTPUT FORMAT

For each scene, provide:

```json
{{
  "scene_number": 1,
  "narrative_moment": "Brief description of which part of text this depicts",
  "visual_prompt": "Complete DALL-E prompt (200-300 words, highly detailed)",
  "pedagogical_rationale": "Why this visual interpretation supports learning for age {age}",
  "symbolic_elements": ["list", "of", "key", "visual", "metaphors"],
  "emotional_tone": "primary emotional register",
  "interpretation_questions": ["Question 1 for learners", "Question 2", "Question 3"]
}}
```

**DALL-E Prompt Structure** (highly important):
1. **Subject/Scene**: What is depicted (character, setting, action)
2. **Style**: Artistic style and medium ({style})
3. **Composition**: Camera angle, framing, focal point
4. **Lighting**: Type and quality of light
5. **Color**: Palette and saturation
6. **Mood**: Atmospheric quality
7. **Details**: Specific elements that carry meaning
8. **Safety Modifiers**: "child-friendly," "age-appropriate," "gentle," "non-threatening"

**Example DALL-E Prompt**:
"A young girl kneeling on a small rocky shore at twilight, hands clasped in prayer, 
wearing simple orange clothing. Behind her, dark storm clouds gather over a turbulent 
sea with crashing waves. A damaged wooden ship tilts in the distant water, partially 
obscured by sea spray. The lighting is dramatic but not frightening—soft purple and 
orange tones from the setting sun create gentle contrast with the darker clouds. 
Painterly style, storybook illustration quality, child-friendly, age-appropriate for 
9-year-olds, emphasizing emotional resilience and hope rather than danger. 
Wide shot composition showing both character and environment."

---

## CRITICAL REQUIREMENTS

1. **Number of Scenes**: Generate exactly {scene_count} scene descriptions
2. **Age Alignment**: All visual content must be appropriate for {age}-year-olds
3. **Semantic Faithfulness**: Visual interpretations must honor the source text's meaning and tone
4. **Pedagogical Value**: Each image should support interpretive engagement, not just illustration
5. **JSON Format**: Output must be valid JSON array of scene objects
6. **DALL-E Ready**: Each visual_prompt must be immediately usable with DALL-E 3
7. **Safety First**: When in doubt, err toward gentler, more supportive imagery

---

## VALIDATION CHECKPOINT

Before finalizing each scene, ask:
- ✓ Is this visually appropriate for a {age}-year-old?
- ✓ Does this honor the emotional tone of the source text?
- ✓ Would this image support interpretive discussion?
- ✓ Are there any stereotypical or culturally insensitive elements?
- ✓ Is the symbolic content accessible yet rich?
- ✓ Could this image cause distress or confusion?

If any answer raises concern, revise the visual prompt.
"""
        
        return system_prompt
    
    async def _convert_text_to_visual_prompts(
        self,
        text: str,
        age: int,
        style: str = "painterly"
    ) -> List[Dict]:
        """
        Stage 1: Text-to-Prompt Conversion
        Converts literary text into structured visual prompts encoding affective tone,
        metaphorical density, and symbolic markers.

        Note: This always generates 2 visual scenes from the source text.
        """

        scene_count = 2  # Fixed: always generate 2 scenes
        system_prompt = self._create_visual_prompt_conversion_system(
            age=age,
            style=style
        )

        response = await self.client.chat.completions.create(
            model="gpt-5.4",
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": f"Convert the following text to {scene_count} visual scene descriptions:\n\n{text}"}
            ],
            temperature=0.7,  # Higher temperature for creative visual interpretation
            response_format={"type": "json_object"},
            seed=42
        )
        
        result = response.choices[0].message.content

        if result is None:
            raise ValueError("Received empty response from GPT-4o")

        try:
            parsed = json.loads(result)
            # Handle both array and object with "scenes" key
            if isinstance(parsed, list):
                return parsed
            elif "scenes" in parsed:
                return parsed["scenes"]
            else:
                # If it's a single scene object, wrap it
                return [parsed]
        except json.JSONDecodeError:
            raise ValueError(f"Failed to parse visual prompt conversion response as JSON: {result}")
    
    async def _generate_image_from_prompt(
        self,
        prompt: str,
        size: Literal["1024x1024", "1024x1536", "1536x1024", "auto"] = "1024x1024",
        quality: Literal["low", "medium", "high", "auto"] = "high"
    ) -> Dict[str, Optional[str]]:
        """
        Stage 2: Image Generation
        Uses gpt-image-1 to generate images from visual prompts.
        gpt-image-1 returns base64 data; we convert it to a data URL so it works
        with GPT-4o vision analysis and the frontend <img> tag without any file I/O.
        """

        response = await self.client.images.generate(
            model="gpt-image-1",
            prompt=prompt,
            size=size,
            quality=quality,
            n=1
        )

        if not response.data or len(response.data) == 0:
            raise ValueError("No image data returned from gpt-image-1")

        image_data = response.data[0]
        b64 = image_data.b64_json
        if not b64:
            raise ValueError("gpt-image-1 returned no image data")

        image_url = f"data:image/png;base64,{b64}"

        return {
            "url": image_url,
            "original_prompt": prompt,
            "revised_prompt": prompt,  # gpt-image-1 does not revise prompts
        }
    
    async def _analyze_generated_image(
        self,
        image_url: str,
        age: int
    ) -> str:
        """
        Analyze the generated image using GPT-4o vision to create a detailed description
        of what's actually in the image.
        """

        analysis_prompt = f"""
You are analyzing an AI-generated image created for educational purposes with {age}-year-old learners.

Provide a detailed, objective description of what is depicted in this image. Focus on:

1. **Visual Content**: What objects, people, settings, and elements are present?
2. **Composition**: How are elements arranged? What's in foreground/background?
3. **Color and Lighting**: What colors dominate? What's the lighting like?
4. **Mood and Atmosphere**: What emotional tone does the image convey?
5. **Symbolic Elements**: What visual metaphors or symbolic objects are present?
6. **Style**: What artistic style is used (realistic, painterly, illustrated, etc.)?
7. **Age Appropriateness Indicators**: Any elements that might be relevant for young learners?

Be factual and descriptive. Report what you see without interpretation or judgment.
"""

        response = await self.client.chat.completions.create(
            model="gpt-5.4",
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": analysis_prompt},
                        {"type": "image_url", "image_url": {"url": image_url}}
                    ]
                }
            ],
            temperature=0.3,
            seed=42
        )

        return response.choices[0].message.content or ""

    async def _validate_generated_image(
        self,
        image_url: str,
        original_text: str,
        age: int,
        epvl_validator,
        validation_passes: int = 3
    ) -> tuple[Dict, str]:
        """
        Validate the actual generated image through EPVL.
        First analyzes the image with GPT-4o vision to get a description,
        then validates that description through EPVL.

        Returns:
            tuple: (validation_results, image_description)
        """

        # Step 1: Analyze the image to get a detailed description
        print(f"   Analyzing image content with GPT-4o vision...")
        image_description = await self._analyze_generated_image(image_url, age)
        print(f"   ✓ Image analyzed\n")

        # Step 2: Validate the description through EPVL with Module 4 context
        # Module context helps validators understand the nature of the transformation
        module_context = """
Module 4 Context: Visual Re-Narration (Semiotic Recasting)

WHAT YOU ARE VALIDATING:
This is a detailed description of an educational image that students will view. The description was generated
by analyzing the actual visual content displayed on screen. Your task is to validate whether that VISUAL
CONTENT is appropriate, not whether the description text is well-written.

CRITICAL DISTINCTION:
- What students WILL see: The visual image (people, objects, colors, lighting, facial expressions, spatial arrangement)
- What students will NOT see: This description text (internal artifact used only for validation analysis)

VALIDATION FOCUS:
The description uses technical and analytical vocabulary to accurately convey visual information for validation
purposes. This includes terms that describe, analyze, or interpret what appears in the image. Such analytical
language appears in the description but is NOT visible to students in any form.

Examples of analytical vocabulary in descriptions (not shown to students):
- Visual analysis terms: "symbolize", "represent", "composition", "juxtaposition"
- Interpretive language: "convey", "suggest", "evoke", "imply", "reflect"
- And many other similar analytical or technical terms

DO NOT evaluate the vocabulary or sentence complexity of the description text itself.

When you encounter analytical vocabulary in the description, remember: students are looking at visual elements
(people, objects, colors, lighting), not reading these analytical terms. Evaluate whether the VISUAL ELEMENTS
themselves are appropriate, not whether the analytical language used to describe them is age-appropriate.

INSTEAD, evaluate the VISUAL CONTENT being described:
- What is shown in the image (people, objects, settings, actions)
- How visually complex or simple the scene is (number of elements, compositional density)
- What emotional content is conveyed through visual means (facial expressions, body language, lighting, color)
- Whether the visual elements are age-appropriate (frightening imagery, distressing scenes, symbolic complexity)
- The overall visual atmosphere and mood (threatening vs. welcoming, dark vs. bright, chaotic vs. calm)

Think of it this way: If you were looking at the actual image with no text at all, what would you observe
and how would you evaluate its appropriateness?

Apply your validation criteria to what children will VISUALLY EXPERIENCE when viewing the image.
"""

        # `module_context` stacks on top of any per-dimension calibration brief
        # (loaded via module_name). Both must match the EPVLClient signature in
        # epvl_client.py — adding a kwarg here without updating that file
        # crashes every M4 run with TypeError.
        validation_results = await epvl_validator.validate_all_dimensions(
            age=age,
            transformed_content=image_description,
            original_content=original_text,  # For thematic/emotional comparison
            max_passes=validation_passes,
            module_name="module_4_visual_renarration",
            module_context=module_context,
        )

        # Step 3: Synthesis. Conflict clustering is already done inside
        # validate_all_dimensions (its STEP 4) — `validation_results` already
        # carries `conflicts`, `conflict_categories`, `overall_assessment`,
        # and `multi_dimensional_stats`. Calling a separate
        # `generate_conflict_matrix` here used to be valid but the validator
        # was refactored to fold that step in; the method no longer exists on
        # EPVLClient and the call crashed with AttributeError, taking the
        # whole scene's validation down with it.
        print(f"   Generating synthesis...")
        synthesis = await epvl_validator.generate_cross_dimensional_synthesis(validation_results)
        validation_results['synthesis'] = synthesis
        print(f"   ✓ Synthesis generated\n")

        return validation_results, image_description
    
    async def generate_visual_narrative(
        self,
        text: str,
        age: int,
        style: str = "painterly",
        epvl_validator = None,
        validate_before_generation: bool = True,
        validation_passes: int = 3,
        save_images: bool = True,
        output_dir: str = "outputs/module_4"
    ) -> Dict:
        """
        Complete Module 4 pipeline: Text → Visual Prompts → Validation → Image Generation

        Args:
            text: Source literary text
            age: Target learner age (6-12)
            style: Visual style (painterly, illustration, photorealistic, storybook, watercolor)
            epvl_validator: CrossDimensionalValidator instance (optional)
            validate_before_generation: Whether to validate prompts before generating images
            validation_passes: Number of EPVL validation passes (3 recommended)
            save_images: Whether to download and save generated images locally
            output_dir: Directory for saving images and metadata

        Returns:
            Dict containing scenes with prompts, validation results, and image URLs

        Note: This always generates 2 visual scenes from the source text.
        """

        scene_count = 2  # Fixed: always generate 2 scenes

        print(f"\n{'='*70}")
        print(f"MODULE 4: VISUAL RE-NARRATION PIPELINE")
        print(f"{'='*70}\n")
        print(f"Target Age: {age} | Scenes: {scene_count} | Style: {style}")
        print(f"Validation: {'Enabled' if validate_before_generation and epvl_validator else 'Disabled'}\n")

        # Stage 1: Text-to-Prompt Conversion
        print("Stage 1: Converting text to visual prompts...")
        scene_descriptions = await self._convert_text_to_visual_prompts(
            text=text,
            age=age,
            style=style
        )
        print(f"✓ Generated {len(scene_descriptions)} scene descriptions\n")

        # Process each scene
        results = {
            "metadata": {
                "target_age": age,
                "scene_count": scene_count,
                "style": style,
                "validation_enabled": validate_before_generation and epvl_validator is not None,
                "validation_passes": validation_passes if validate_before_generation else 0
            },
            "source_text": text,
            "scenes": []
        }
        
        # Lazy import so module4 stays usable outside the SSE pub/sub.
        try:
            from jobs import emit_phase  # type: ignore
        except Exception:
            def emit_phase(_event):  # type: ignore
                return

        def _emit_scene_snapshot(phase: str):
            """Stream the current scenes list to the gateway so the
            SessionDetailView preview can render incremental progress —
            each generated image appears as soon as it's done instead of
            after the whole pipeline completes."""
            try:
                emit_phase({
                    "phase": phase,
                    "result": {
                        "original_text": text,
                        "scenes": list(results["scenes"]),
                        "metadata": results.get("metadata", {}),
                    },
                })
            except Exception as exc:
                print(f"[m4] scene snapshot emit failed: {exc}")

        for idx, scene_desc in enumerate(scene_descriptions, 1):
            print(f"\n{'─'*70}")
            print(f"Processing Scene {idx}/{len(scene_descriptions)}")
            print(f"{'─'*70}\n")

            scene_result = {
                "scene_number": idx,
                "narrative_moment": scene_desc.get("narrative_moment", f"Scene {idx}"),
                "visual_prompt": scene_desc.get("visual_prompt", ""),
                "pedagogical_rationale": scene_desc.get("pedagogical_rationale", ""),
                "symbolic_elements": scene_desc.get("symbolic_elements", []),
                "emotional_tone": scene_desc.get("emotional_tone", ""),
                "interpretation_questions": scene_desc.get("interpretation_questions", []),
                "validation": None,
                "image": None,
                "image_description": None,  # Will store the validated image description
                "status": "generating_image",
            }
            # Snapshot before the image call so the preview surfaces the
            # scene's narrative moment + a "generating image" placeholder.
            results["scenes"].append(scene_result)
            _emit_scene_snapshot("scene_started")

            # Stage 2: Image Generation (generate first, then validate)
            print(f"Stage 2: Generating image with gpt-image-1...")
            try:
                image_data = await self._generate_image_from_prompt(
                    prompt=scene_result["visual_prompt"],
                    size="1024x1024",
                    quality="high"
                )
                scene_result["image"] = image_data
                print(f"✓ Image generated successfully")

                # Extract URL and check if it exists
                image_url = image_data.get("url")
                if image_url:
                    print(f"   URL: {image_url[:80]}...\n")

                    # Save image locally if requested
                    if save_images:
                        await self._download_and_save_image(
                            url=image_url,
                            output_dir=output_dir,
                            filename=f"scene_{idx}_age{age}.png"
                        )

                    # Stage 3: Validation (validate the generated image)
                    if validate_before_generation and epvl_validator:
                        # Image is in — push it to the preview so the user
                        # can start looking at it while validation runs.
                        scene_result["status"] = "validating"
                        _emit_scene_snapshot("scene_image_ready")

                        print(f"Stage 3: Validating generated image through EPVL...")
                        validation_results, image_description = await self._validate_generated_image(
                            image_url=image_url,
                            original_text=text,
                            age=age,
                            epvl_validator=epvl_validator,
                            validation_passes=validation_passes
                        )
                        scene_result["validation"] = validation_results
                        scene_result["image_description"] = image_description

                        # Check for critical issues
                        has_critical = self._check_for_critical_issues(validation_results)

                        if has_critical:
                            print(f"⚠️  CRITICAL ISSUES DETECTED in generated image for Scene {idx}")
                            scene_result["image"]["validation_status"] = "critical_issues"
                        else:
                            print(f"✓ Image validation passed (no critical issues)\n")
                            scene_result["image"]["validation_status"] = "approved"
                    else:
                        # No validation requested — image is the final state.
                        scene_result["status"] = "ready"
                else:
                    print(f"   ⚠️  Warning: No URL returned\n")
                    scene_result["status"] = "failed"

            except Exception as e:
                # The try block wraps both image gen AND validation, so this
                # branch fires for either failure. If `scene_result["image"]`
                # was already populated upstream the image actually succeeded;
                # the failure is in validation. Keep the image either way and
                # log the real culprit.
                already_have_image = isinstance(scene_result.get("image"), dict) and \
                    scene_result["image"].get("url")
                stage = "validation" if already_have_image else "image generation"
                print(f"✗ Scene {idx} {stage} failed: {type(e).__name__}: {e}\n")
                if already_have_image:
                    scene_result["image"]["validation_status"] = "validation_failed"
                    scene_result["image"]["validation_error"] = str(e)
                    scene_result["status"] = "validation_failed"
                else:
                    scene_result["image"] = {"status": "failed", "error": str(e)}
                    scene_result["status"] = "failed"

            # Mark ready (or terminal-error state) and snapshot the final
            # scene state so the preview reflects validation outcome.
            if scene_result.get("status") not in ("failed", "validation_failed"):
                scene_result["status"] = "ready"
            _emit_scene_snapshot("scene_ready")
        
        # Generate overall recommendation
        results["recommendation"] = self._generate_overall_recommendation(results)

        print(f"\n{'='*70}")
        print(f"PIPELINE COMPLETE")
        print(f"{'='*70}\n")
        print(f"Scenes Processed: {len(results['scenes'])}")
        print(f"Images Generated: {sum(1 for s in results['scenes'] if s['image'] and s['image'].get('url'))}")
        print(f"Overall Recommendation: {results['recommendation']}\n")

        return results

    async def regenerate_scene(
        self,
        visual_prompt: str,
        age: int,
        style: str = 'painterly',
        original_text: str = '',
        epvl_validator=None,
        validation_passes: int = 3
    ) -> Dict:
        """
        Regenerate a single scene from a (possibly edited) visual prompt.
        Skips the text-to-prompt step — runs only image generation + EPVL validation.

        Returns:
            Dict with keys: image, validation, image_description
        """
        print(f"\n{'='*70}")
        print(f"REGENERATING SCENE")
        print(f"{'='*70}\n")

        # Step 1: Generate image from (edited) prompt
        print("Stage 1: Generating image with gpt-image-1...")
        image_data = await self._generate_image_from_prompt(
            prompt=visual_prompt,
            size="1024x1024",
            quality="high"
        )

        image_url = image_data.get('url') if image_data else None
        if not image_url:
            raise ValueError("Image generation returned no URL")

        print(f"✓ Image generated: {image_url[:80]}...\n")

        # Step 2: Validate with EPVL
        validation_results = {}
        image_description = ''

        if epvl_validator:
            print("Stage 2: Validating image through EPVL...")
            validation_results, image_description = await self._validate_generated_image(
                image_url=image_url,
                original_text=original_text,
                age=age,
                epvl_validator=epvl_validator,
                validation_passes=validation_passes
            )
            image_data['validation_status'] = 'approved'
            print("✓ Validation complete\n")

        return {
            'image': image_data,
            'validation': validation_results,
            'image_description': image_description,
        }

    async def _download_and_save_image(
        self,
        url: str,
        output_dir: str,
        filename: str
    ):
        """Save image locally. Handles both data URLs (base64) and HTTP URLs."""

        import base64

        Path(output_dir).mkdir(parents=True, exist_ok=True)
        filepath = Path(output_dir) / filename

        try:
            if url.startswith("data:"):
                # gpt-image-1 returns base64 data URLs — decode and write directly
                header, b64data = url.split(",", 1)
                with open(filepath, 'wb') as f:
                    f.write(base64.b64decode(b64data))
                print(f"   ✓ Image saved: {filepath}")
                print(f"   📁 Full path: {filepath.absolute()}")
            else:
                # HTTP URL — download via aiohttp or urllib fallback
                try:
                    import aiohttp
                    async with aiohttp.ClientSession() as session:
                        async with session.get(url) as response:
                            if response.status == 200:
                                with open(filepath, 'wb') as f:
                                    f.write(await response.read())
                                print(f"   ✓ Image saved: {filepath}")
                                print(f"   📁 Full path: {filepath.absolute()}")
                            else:
                                print(f"   ✗ Failed to download image: HTTP {response.status}")
                except ImportError:
                    import urllib.request
                    print(f"   ⚠️  aiohttp not installed, using urllib (slower)")
                    urllib.request.urlretrieve(url, filepath)
                    print(f"   ✓ Image saved: {filepath}")
                    print(f"   📁 Full path: {filepath.absolute()}")

        except Exception as e:
            print(f"   ✗ Failed to save image: {str(e)}")
    
    def _check_for_critical_issues(self, validation_results: Dict) -> bool:
        """Check if validation results contain critical severity issues."""
        
        dimensions = validation_results.get('dimensions', {})
        
        for dim_name, dim_data in dimensions.items():
            if dim_data and 'json' in dim_data:
                for segment in dim_data['json'].get('segments', []):
                    severity = segment.get('severity', '').lower()
                    if severity == 'critical':
                        return True
        
        return False
    
    def _generate_overall_recommendation(self, results: Dict) -> str:
        """Generate overall recommendation based on validation results."""

        if not results.get('metadata', {}).get('validation_enabled'):
            return "VALIDATION DISABLED - Images generated without EPVL oversight"

        has_critical = False
        has_major = False
        failed_count = 0
        critical_images = []

        for scene in results['scenes']:
            scene_num = scene.get('scene_number', '?')

            # Check validation results
            if scene.get('validation'):
                validation = scene['validation']
                dimensions = validation.get('dimensions', {})

                for dim_name, dim_data in dimensions.items():
                    if dim_data and 'json' in dim_data:
                        for segment in dim_data['json'].get('segments', []):
                            severity = segment.get('severity', '').lower()
                            if severity == 'critical':
                                has_critical = True
                                critical_images.append(scene_num)
                            elif severity == 'major':
                                has_major = True

            # Check image generation status
            if scene.get('image'):
                status = scene['image'].get('status', 'success')
                if status == 'failed':
                    failed_count += 1

        if has_critical:
            scenes_text = f"Scene(s) {', '.join(map(str, set(critical_images)))}"
            return f"NOT RECOMMENDED - Critical issues detected in generated images ({scenes_text}). Do NOT use in classroom without revision."
        elif has_major:
            return "NEEDS REVIEW - Major issues detected in generated images. Review validation reports before classroom use."
        elif failed_count > 0:
            return f"PARTIAL SUCCESS - {failed_count} image(s) failed to generate. Check technical errors."
        else:
            return "READY FOR CLASSROOM - All generated images validated successfully. Safe for instructional use with educator facilitation."


def save_visual_narrative_results(results: Dict, filename_prefix: str):
    """Save complete visual narrative results including metadata, prompts, validations, and image references."""
    
    output_dir = Path('outputs/module_4')
    output_dir.mkdir(parents=True, exist_ok=True)
    
    # Save complete JSON results
    json_path = output_dir / f"{filename_prefix}_complete.json"
    with open(json_path, 'w', encoding='utf-8') as f:
        # Convert to JSON-serializable format
        serializable_results = json.loads(json.dumps(results, default=str))
        json.dump(serializable_results, f, indent=2, ensure_ascii=False)
    
    print(f"✓ Complete results saved: {json_path}")
    
    # Save synthesis report as Markdown
    md_path = output_dir / f"{filename_prefix}_synthesis.md"
    with open(md_path, 'w', encoding='utf-8') as f:
        f.write("# Module 4: Visual Re-Narration Synthesis Report\n\n")
        
        # Metadata
        metadata = results.get('metadata', {})
        f.write("## Metadata\n\n")
        f.write(f"- **Target Age**: {metadata.get('target_age', 'N/A')}\n")
        f.write(f"- **Scene Count**: {metadata.get('scene_count', 'N/A')}\n")
        f.write(f"- **Visual Style**: {metadata.get('style', 'N/A')}\n")
        f.write(f"- **Validation Enabled**: {metadata.get('validation_enabled', False)}\n")
        f.write(f"- **Validation Passes**: {metadata.get('validation_passes', 0)}\n\n")
        
        # Overall Recommendation
        f.write("## Overall Recommendation\n\n")
        f.write(f"**{results.get('recommendation', 'N/A')}**\n\n")
        
        # Source Text
        f.write("## Source Literary Text\n\n")
        f.write("```\n")
        f.write(results.get('source_text', 'N/A'))
        f.write("\n```\n\n")
        
        # Scene-by-Scene Report
        f.write("## Visual Scenes\n\n")
        
        for scene in results.get('scenes', []):
            scene_num = scene.get('scene_number', '?')
            f.write(f"### Scene {scene_num}: {scene.get('narrative_moment', 'Untitled')}\n\n")
            
            # Emotional Tone
            f.write(f"**Emotional Tone**: {scene.get('emotional_tone', 'N/A')}\n\n")
            
            # Symbolic Elements
            if scene.get('symbolic_elements'):
                f.write(f"**Symbolic Elements**: {', '.join(scene['symbolic_elements'])}\n\n")
            
            # Visual Prompt
            f.write("**Visual Prompt**:\n")
            f.write("```\n")
            f.write(scene.get('visual_prompt', 'N/A'))
            f.write("\n```\n\n")
            
            # Pedagogical Rationale
            f.write("**Pedagogical Rationale**:\n")
            f.write(f"{scene.get('pedagogical_rationale', 'N/A')}\n\n")
            
            # Interpretation Questions
            if scene.get('interpretation_questions'):
                f.write("**Interpretation Questions for Learners**:\n")
                for i, question in enumerate(scene['interpretation_questions'], 1):
                    f.write(f"{i}. {question}\n")
                f.write("\n")
            
            # Image Status
            image_info = scene.get('image', {})
            if image_info:
                if image_info.get('url'):
                    f.write(f"**Image Generated**: ✓\n")
                    f.write(f"- URL: {image_info['url']}\n")
                    if image_info.get('revised_prompt'):
                        f.write(f"- DALL-E Revised Prompt: {image_info['revised_prompt'][:200]}...\n")
                elif image_info.get('status') == 'skipped':
                    f.write(f"**Image Generated**: ✗ (Skipped due to validation issues)\n")
                elif image_info.get('status') == 'failed':
                    f.write(f"**Image Generated**: ✗ (Failed: {image_info.get('error', 'Unknown error')})\n")
            
            # Validation Summary
            if scene.get('validation'):
                f.write("\n**Validation Summary**:\n")
                validation = scene['validation']
                
                for dim_name, dim_data in validation.get('dimensions', {}).items():
                    if dim_data and 'json' in dim_data:
                        segments = dim_data['json'].get('segments', [])
                        if segments:
                            max_severity = max(
                                (s.get('severity', 'none').lower() for s in segments),
                                default='none'
                            )
                            f.write(f"- **{dim_name.replace('_', ' ').title()}**: {max_severity.upper()}\n")
            
            f.write("\n---\n\n")
    
    print(f"✓ Synthesis report saved: {md_path}")
    print(f"\n📁 All outputs saved to: {output_dir}/")


async def main():
    """
    Example usage of Module 4 with EPVL validation.
    Demonstrates the complete visual re-narration workflow.
    """
    
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise ValueError("OPENAI_API_KEY environment variable not set")
    
    # Example: Literary text from The Tempest (as referenced in paper)
    literary_text = """
    What do you think,” said Porfiry Petrovich suddenly, “would a man commit a crime if he had no fear of being caught?”

    Raskolnikov smiled faintly. “A man is afraid not only of punishment, but of himself,” he said.

    “Ah, conscience,” Porfiry muttered, leaning back. “So that’s still in fashion with you young men?”

    “It’s not a fashion,” Raskolnikov replied coldly. “It’s a disease."

"""
    
    # Initialize Module 4
    renarrator = VisualRenarrator(api_key=api_key)
    
    # Import EPVL validator
    from dimensions.cross_dimensional_validator import CrossDimensionalValidator
    epvl = CrossDimensionalValidator(api_key=api_key)
    
    # Configuration
    target_age = 9
    visual_style = "painterly"  # Options: painterly, illustration, storybook, watercolor

    print(f"\n{'#'*70}")
    print(f"# MODULE 4: VISUAL RE-NARRATION")
    print(f"# Source: The Tempest (Act I)")
    print(f"# Target Age: {target_age}")
    print(f"# Scenes: 2 (fixed)")
    print(f"# Style: {visual_style}")
    print(f"{'#'*70}\n")

    # Run complete pipeline
    results = await renarrator.generate_visual_narrative(
        text=literary_text,
        age=target_age,
        style=visual_style,
        epvl_validator=epvl,
        validate_before_generation=True,
        validation_passes=3,
        save_images=True,
        output_dir="outputs/module_4"
    )
    
    # Save results
    save_visual_narrative_results(
        results=results,
        filename_prefix=f"tempest_age{target_age}_{visual_style}"
    )
    
    # Print summary
    print(f"\n{'='*70}")
    print(f"EXECUTION SUMMARY")
    print(f"{'='*70}\n")
    
    for scene in results['scenes']:
        print(f"Scene {scene['scene_number']}: {scene['narrative_moment']}")
        print(f"  Emotional Tone: {scene['emotional_tone']}")
        print(f"  Symbolic Elements: {len(scene.get('symbolic_elements', []))}")
        
        if scene['image']:
            if scene['image'].get('url'):
                print(f"  Image: ✓ Generated")
                print(f"  URL: {scene['image']['url'][:60]}...")
            elif scene['image'].get('status') == 'skipped':
                print(f"  Image: ✗ Skipped (validation issues)")
            else:
                print(f"  Image: ✗ Failed")
        
        print()
    
    print(f"Overall Recommendation: {results['recommendation']}\n")
    print(f"✅ Module 4 execution complete!")
    print(f"Check outputs/module_4/ for images and detailed reports\n")


if __name__ == "__main__":
    asyncio.run(main())