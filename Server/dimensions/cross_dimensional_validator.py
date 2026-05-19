# cross_dimensional_validator.py

import asyncio
import sys
from openai import AsyncOpenAI
from dotenv import load_dotenv
import os
import json
from typing import Dict, List, Optional, Any

# Fix for Windows event loop issues
if sys.platform == 'win32':
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

from .cultural_sensitivity import (
    multipass_validation as cultural_validation,
    aggregate_validations as cultural_aggregate
)
from .developmental_appropriateness import (
    multipass_validation as developmental_validation,
    aggregate_validations as developmental_aggregate
)
from .ethical_transparency import (
    multipass_validation as ethical_validation,
    aggregate_validations as ethical_aggregate
)
from .semantic_fidelity import (
    multipass_validation as semantic_validation,
    aggregate_validations as semantic_aggregate
)
from .tools.language_detection import detect_language
from .tools.policy_loader import parse_policies_directory
from .tools.segmenter import segment_text, recalculate_flag_spans
from .calibrator import load_calibration, generate_calibration

# Progress reporting for SSE-streamed jobs. No-op if called outside a job
# context (e.g. the legacy synchronous endpoints).
try:
    from jobs import emit_phase  # type: ignore
except Exception:
    def emit_phase(event):  # type: ignore
        return

load_dotenv()


# Audit fields attached to per-dimension `json` blobs by base_validator so the
# flag-extractor can persist them per paper §2.2. Strip them when reserializing
# the validation dict for LLM prompts or for Mongo storage.
_AUDIT_FIELDS = ("_prompt", "_raw_response", "_pass_prompts", "_pass_responses")

# Per-flag audit fields. These exist on every flag dict in standalone_flags,
# conflicts[].flags, conflicts[].flags_by_dimension[*], and (after cross-dim
# extraction) inside dimensions[].json.segments[].flags[]. They're for ES
# indexing (paper §2.2) — the synthesizer has no use for them and they each
# weigh thousands of tokens. `policies_resolved` is similarly for the UI and
# duplicates policy_ids + the synthesizer's own policy_sources arg.
_FLAG_AUDIT_FIELDS = ("prompt", "LLM_response", "policies_resolved")


def _slim_flag(flag: Any) -> Any:
    if not isinstance(flag, dict):
        return flag
    return {k: v for k, v in flag.items() if k not in _FLAG_AUDIT_FIELDS}


def _strip_audit_fields(validation_results: Dict[str, Any]) -> Dict[str, Any]:
    """Slim `validation_results` for the synthesis prompt.

    Removes (in a shallow copy; original untouched):
    - per-dim audit blobs (`_prompt`, `_raw_response`, `_pass_prompts`,
      `_pass_responses`) from `dimensions[name]['json']`
    - per-flag audit blobs (`prompt`, `LLM_response`, `policies_resolved`)
      from EVERY flag dict in `dimensions[name]['json']['segments'][].flags[]`,
      `standalone_flags[]`, `conflicts[].flags[]`, and
      `conflicts[].flags_by_dimension[*][]`. These are paper §2.2 ES-audit
      fields that the synthesis call doesn't need; each `prompt` blob is
      ~21k chars and `LLM_response` is ~5.7k chars, so leaving them in
      bloats the synthesis prompt by tens of thousands of tokens.
    """
    if not isinstance(validation_results, dict):
        return validation_results

    out: Dict[str, Any] = {**validation_results}

    # 1) dimensions[name].json — strip per-dim audit fields + slim each flag
    dims = out.get("dimensions")
    if isinstance(dims, dict):
        cleaned_dims: Dict[str, Any] = {}
        for name, dim in dims.items():
            if isinstance(dim, dict) and isinstance(dim.get("json"), dict):
                dim_json = {k: v for k, v in dim["json"].items() if k not in _AUDIT_FIELDS}
                segs = dim_json.get("segments")
                if isinstance(segs, list):
                    new_segs = []
                    for s in segs:
                        if isinstance(s, dict) and isinstance(s.get("flags"), list):
                            new_segs.append({**s, "flags": [_slim_flag(f) for f in s["flags"]]})
                        else:
                            new_segs.append(s)
                    dim_json = {**dim_json, "segments": new_segs}
                cleaned_dims[name] = {**dim, "json": dim_json}
            else:
                cleaned_dims[name] = dim
        out["dimensions"] = cleaned_dims

    # 2) standalone_flags[]
    sf = out.get("standalone_flags")
    if isinstance(sf, list):
        out["standalone_flags"] = [_slim_flag(f) for f in sf]

    # 3) conflicts[].flags and conflicts[].flags_by_dimension
    conflicts = out.get("conflicts")
    if isinstance(conflicts, list):
        new_conflicts = []
        for c in conflicts:
            if not isinstance(c, dict):
                new_conflicts.append(c)
                continue
            new_c: Dict[str, Any] = {**c}
            if isinstance(c.get("flags"), list):
                new_c["flags"] = [_slim_flag(f) for f in c["flags"]]
            fbd = c.get("flags_by_dimension")
            if isinstance(fbd, dict):
                new_fbd: Dict[str, Any] = {}
                for dim_name, flag_list in fbd.items():
                    if isinstance(flag_list, list):
                        new_fbd[dim_name] = [_slim_flag(f) for f in flag_list]
                    else:
                        new_fbd[dim_name] = flag_list
                new_c["flags_by_dimension"] = new_fbd
            new_conflicts.append(new_c)
        out["conflicts"] = new_conflicts

    return out


# ========================================
# Policy Hot-Reload Caching System
# ========================================
# Automatically detects when policy files change and reloads them
# No server restart required - edit policies and they take effect immediately

_POLICY_CACHE = {}
_POLICY_CACHE_TIMESTAMP = {}

# Cache for policy source metadata (loaded once from YAML files, never changes at runtime)
_POLICY_METADATA_CACHE: Optional[Dict] = None

# Cache for per-rule metadata indexed by rule id (e.g. "pace.child_dignity").
# Populated alongside _POLICY_METADATA_CACHE; used to enrich flag payloads with
# user-facing policy details (rule name, description, source principle, parent policy).
_POLICY_RULE_CACHE: Optional[Dict[str, Dict]] = None


def resolve_policies(policy_ids: List[str]) -> List[Dict]:
    """
    Resolve a flag's policy_ids (rule IDs) into user-facing metadata.

    Returns a list of dicts — one per known rule ID — each shaped:
        {
            "rule_id": "pace.child_dignity",
            "rule_name": "Child Dignity",
            "rule_description": "...",
            "source_principle": "Respect for Human Rights & Dignity",
            "policy_id": "pace-ai-guidelines",
            "policy_name": "PACE Principles on AI in Education"
        }

    Unknown or non-rule IDs (e.g. "default") are silently skipped.
    The cache must be populated before this is called (happens in
    validate_all_dimensions once per process).
    """
    if not policy_ids or _POLICY_RULE_CACHE is None:
        return []
    resolved = []
    for pid in policy_ids:
        if not pid or pid == "default":
            continue
        entry = _POLICY_RULE_CACHE.get(pid)
        if entry:
            resolved.append(entry)
    return resolved


def get_cached_policies(dimension: str, force_refresh: bool = False) -> List[Dict]:
    """
    Get policies with automatic hot-reload on file changes.

    Detects when policy files are modified and automatically reloads them.
    No server restart required - edit policies and they take effect immediately.

    Args:
        dimension: Dimension name (e.g., 'developmental_appropriateness')
        force_refresh: Set to True to force reload (default: False)

    Returns:
        List of policy rule dictionaries
    """
    import time

    # Resolve the flat policies directory the same way parse_policies_directory
    # does: prefer <cwd>/policies, fall back to <this file>/../policies. The
    # cache is keyed by dimension, but the files themselves live in one shared
    # directory (there are no per-dimension subfolders).
    if os.path.isdir(os.path.join(os.getcwd(), 'policies')):
        policy_dir = os.path.join(os.getcwd(), 'policies')
    else:
        policy_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'policies')

    # Force refresh bypasses cache
    if force_refresh:
        _POLICY_CACHE.pop(dimension, None)
        _POLICY_CACHE_TIMESTAMP.pop(dimension, None)

    # Check if cache exists
    if dimension in _POLICY_CACHE and not force_refresh:
        cache_time = _POLICY_CACHE_TIMESTAMP[dimension]

        # Check if any policy file was modified after cache time
        try:
            # Get all .yaml files in the flat policies directory
            policy_files = [
                os.path.join(policy_dir, f)
                for f in os.listdir(policy_dir)
                if f.endswith('.yaml') or f.endswith('.yml')
            ]

            if policy_files:
                # Get the most recent modification time
                latest_mod_time = max(os.path.getmtime(f) for f in policy_files)

                # If files were modified after cache, invalidate
                if latest_mod_time > cache_time:
                    print(f"🔄 Policy files updated, hot-reloading {dimension}...")
                    # Cache is stale, will reload below
                else:
                    # Cache is still valid, return it
                    return _POLICY_CACHE[dimension]

        except (OSError, ValueError) as e:
            # If file check fails, fall through to reload
            print(f"⚠️  Error checking policy files: {e}, reloading...")

    # Load from disk (either first time or files changed)
    policies = parse_policies_directory(dimension=dimension)

    # Update cache with current time
    _POLICY_CACHE[dimension] = policies
    _POLICY_CACHE_TIMESTAMP[dimension] = time.time()

    return policies


def clear_policy_cache(dimension: Optional[str] = None):
    """
    Manually clear policy cache to force reload on next request.

    Args:
        dimension: Specific dimension to clear, or None to clear all
    """
    if dimension:
        _POLICY_CACHE.pop(dimension, None)
        _POLICY_CACHE_TIMESTAMP.pop(dimension, None)
        print(f"✅ Cleared policy cache for {dimension}")
    else:
        _POLICY_CACHE.clear()
        _POLICY_CACHE_TIMESTAMP.clear()
        print("✅ Cleared all policy caches")


def extract_all_flags(validation_results: Dict) -> List[Dict]:
    """
    Extract all flags from all dimensions with their metadata.

    Returns a flat list of flags with dimension and segment information.
    """
    all_flags = []

    for dimension_name, dimension_data in validation_results.get('dimensions', {}).items():
        segments = dimension_data.get('json', {}).get('segments', [])

        for segment in segments:
            segment_id = segment.get('segment_id', '')
            segment_text = segment.get('segment', '') or segment.get('segment_text', '')

            for flag in segment.get('flags', []):
                policy_ids = flag.get('policy_ids', [])
                all_flags.append({
                    'dimension': dimension_name,
                    'segment_id': segment_id,
                    'segment_text': segment_text,
                    'span_start': flag.get('span_start'),
                    'span_end': flag.get('span_end'),
                    'flagged_text': flag.get('flagged_text', '') or flag.get('text', ''),
                    'description': flag.get('description', ''),
                    'suggestion': flag.get('suggestion', ''),
                    'severity': flag.get('severity', 'minor'),
                    'flag_labels': flag.get('flag_labels', []),
                    'policy_ids': policy_ids,
                    'policies_resolved': resolve_policies(policy_ids),
                    'bias_categories': flag.get('bias_categories') or []
                })

    return all_flags


def spans_overlap(span1_start: int, span1_end: int, span2_start: int, span2_end: int) -> bool:
    """
    Check if two spans overlap.

    Returns True if spans have any overlap (including exact match, partial overlap, or nesting).
    """
    # Exact match
    if span1_start == span2_start and span1_end == span2_end:
        return True

    # Partial overlap: one span starts inside the other
    if span1_start < span2_end and span2_start < span1_end:
        return True

    # One contains the other
    if (span1_start <= span2_start and span1_end >= span2_end) or \
       (span2_start <= span1_start and span2_end >= span1_end):
        return True

    return False


def group_overlapping_flags(all_flags: List[Dict]) -> List[List[Dict]]:
    """
    Group all flags with overlapping spans into clusters (same or different dimensions).

    Uses a union-find (disjoint set) approach to cluster flags that transitively overlap.
    Returns clusters of 2+ flags with overlapping spans.

    Example:
        If flag A overlaps with flag B, and flag B overlaps with flag C,
        all three flags are grouped into a single cluster even if A and C don't directly overlap.
    """
    if len(all_flags) == 0:
        return []

    # Filter to only valid flags with span information
    valid_flags = [
        flag for flag in all_flags
        if flag['span_start'] is not None and flag['span_end'] is not None
    ]

    if len(valid_flags) == 0:
        return []

    # Union-Find data structure
    parent = list(range(len(valid_flags)))

    def find(x):
        if parent[x] != x:
            parent[x] = find(parent[x])  # Path compression
        return parent[x]

    def union(x, y):
        px, py = find(x), find(y)
        if px != py:
            parent[px] = py

    # Find all overlapping pairs and union them (same or different dimensions)
    for i in range(len(valid_flags)):
        for j in range(i + 1, len(valid_flags)):
            flag1 = valid_flags[i]
            flag2 = valid_flags[j]

            # Check if they overlap (any overlapping flags are potential conflicts)
            if spans_overlap(flag1['span_start'], flag1['span_end'],
                           flag2['span_start'], flag2['span_end']):
                union(i, j)

    # Group flags by their root parent (cluster ID)
    clusters_dict = {}
    for i in range(len(valid_flags)):
        root = find(i)
        if root not in clusters_dict:
            clusters_dict[root] = []
        clusters_dict[root].append(valid_flags[i])

    # Return all clusters with 2+ overlapping flags (same or different dimensions)
    clusters = [cluster for cluster in clusters_dict.values() if len(cluster) >= 2]

    return clusters


def find_overlapping_flag_pairs(all_flags: List[Dict]) -> List[Dict]:
    """
    DEPRECATED: Use group_overlapping_flags() for multi-dimensional conflict detection.

    Find all pairs of flags from different dimensions that have overlapping spans.
    Returns a list of flag pair dictionaries.

    This function is kept for backward compatibility but generates redundant conflicts
    when 3+ dimensions flag the same span.
    """
    overlapping_pairs = []

    for i, flag1 in enumerate(all_flags):
        for flag2 in all_flags[i+1:]:
            # Only consider pairs from DIFFERENT dimensions
            if flag1['dimension'] == flag2['dimension']:
                continue

            # Check if spans are valid
            if flag1['span_start'] is None or flag1['span_end'] is None or \
               flag2['span_start'] is None or flag2['span_end'] is None:
                continue

            # Check for overlap
            if spans_overlap(flag1['span_start'], flag1['span_end'],
                           flag2['span_start'], flag2['span_end']):

                # Determine overlap type
                if flag1['span_start'] == flag2['span_start'] and flag1['span_end'] == flag2['span_end']:
                    overlap_type = 'exact'
                elif (flag1['span_start'] <= flag2['span_start'] and flag1['span_end'] >= flag2['span_end']) or \
                     (flag2['span_start'] <= flag1['span_start'] and flag2['span_end'] >= flag1['span_end']):
                    overlap_type = 'nested'
                else:
                    overlap_type = 'partial'

                overlapping_pairs.append({
                    'flag1': flag1,
                    'flag2': flag2,
                    'overlap_type': overlap_type,
                    'overlap_start': max(flag1['span_start'], flag2['span_start']),
                    'overlap_end': min(flag1['span_end'], flag2['span_end'])
                })

    return overlapping_pairs


class CrossDimensionalValidator:
    """
    Orchestrates validation across all four EPVL dimensions:
    1. Developmental Appropriateness
    2. Cultural Sensitivity
    3. Semantic Fidelity
    4. Ethical Transparency
    """
    
    def __init__(self, api_key: str):
        self.api_key = api_key
        self.client = AsyncOpenAI(api_key=api_key)

    async def close(self):
        """Close the async client properly"""
        await self.client.close()

    async def validate_all_dimensions(
        self,
        age: int,
        transformed_content: str,
        original_content: str,
        max_passes: int = 3,
        module_name: Optional[str] = None,
        module_context: Optional[str] = None,
    ) -> Dict:
        """
        Run validation across all four dimensions with fully concurrent execution.

        Args:
            age: Target age for content
            transformed_content: The transformed/generated content to validate
            original_content: Original source text (required for semantic fidelity and language detection)
            max_passes: Number of validation passes per dimension
            module_name: Module identifier (e.g., "module_3_multilingual"). Used to load
                        cached calibration briefs that tell each dimension what to focus on.
            module_context: Optional free-form brief that's prepended to every
                        per-dimension prompt (used by module 4 to scope all four
                        validators to "image content, not the description text").
                        Stacks on top of any per-dimension calibration briefs.

        Returns:
            Dictionary containing results from all dimensions
        """

        # Load calibration briefs for this module (if available)
        dimension_briefs: Dict[str, str] = {}
        if module_name:
            briefs = load_calibration(module_name)
            if briefs:
                print(f"📋 Loaded calibration briefs for {module_name}")
                dimension_briefs = briefs
            else:
                print(f"⚠️  No calibration cache for {module_name} — generating now...")
                try:
                    dimension_briefs = await generate_calibration(module_name, self.api_key)
                except Exception as e:
                    print(f"⚠️  Calibration generation failed: {e}")
                    print("   Proceeding without module-specific calibration.")

        # If the caller supplied a module_context, prepend it to every per-dim
        # brief so all four dimension validators see it. Stacks on top of the
        # calibration brief rather than replacing it.
        if module_context:
            for _dim in (
                'developmental_appropriateness',
                'cultural_sensitivity',
                'ethical_transparency',
                'semantic_fidelity',
            ):
                existing = dimension_briefs.get(_dim, '')
                dimension_briefs[_dim] = (
                    f"{module_context}\n\n{existing}".strip() if existing else module_context
                )

        emit_phase({'phase': 'detecting_language', 'label': 'Detecting language'})
        print("🔍 Detecting language...")
        language = detect_language(api_key=self.api_key, text=original_content)
        print(f"   Language detected: {language}\n")

        # Segment text using unified segmenter (ONCE for all dimensions)
        emit_phase({'phase': 'segmenting', 'label': 'Segmenting text'})
        print("✂️  Segmenting text with AI...")
        segments = segment_text(text=transformed_content, language=language, api_key=self.api_key)
        print(f"   Created {len(segments)} unified segments\n")

        # Load policies for each dimension (with hot-reload caching)
        print("📋 Loading policy frameworks...")
        policies = {
            'developmental': get_cached_policies(dimension='developmental_appropriateness'),
            'cultural': get_cached_policies(dimension='cultural_sensitivity'),
            'ethical': get_cached_policies(dimension='ethical_transparency'),
            'semantic': get_cached_policies(dimension='semantic_fidelity')
        }
        print(f"   Loaded {sum(len(p) for p in policies.values())} policy rules\n")
        
        # Load policy source metadata once and cache it for all subsequent requests
        global _POLICY_METADATA_CACHE, _POLICY_RULE_CACHE
        if _POLICY_METADATA_CACHE is None or _POLICY_RULE_CACHE is None:
            _POLICY_METADATA_CACHE = {}
            _POLICY_RULE_CACHE = {}
            import yaml
            # Resolve policies dir robustly: prefer <cwd>/policies, else
            # <this file>/../../policies (matches parse_policies_directory).
            policies_dir = './policies'
            if not os.path.exists(policies_dir):
                policies_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'policies')
            if os.path.exists(policies_dir):
                for filename in os.listdir(policies_dir):
                    if filename.endswith('.yaml') or filename.endswith('.yml'):
                        file_path = os.path.join(policies_dir, filename)
                        try:
                            with open(file_path, 'r', encoding='utf-8') as f:
                                policy_data = yaml.safe_load(f)
                                if not policy_data:
                                    continue
                                policy_id = policy_data.get('policy_id')
                                policy_name = policy_data.get('name') or policy_data.get('source', policy_id)
                                source = policy_data.get('source', policy_id)
                                if policy_id:
                                    _POLICY_METADATA_CACHE[policy_id] = source
                                # Index every rule under every dimension by rule id
                                for dim in policy_data.get('dimensions', []):
                                    for rule in dim.get('rules', []):
                                        rid = rule.get('id')
                                        if not rid:
                                            continue
                                        _POLICY_RULE_CACHE[rid] = {
                                            'rule_id': rid,
                                            'rule_name': rule.get('name') or rid,
                                            'rule_description': (rule.get('description') or '').strip(),
                                            'source_principle': rule.get('source_principle') or '',
                                            'policy_id': policy_id,
                                            'policy_name': policy_name,
                                        }
                        except Exception as e:
                            print(f"Warning: Could not read policy metadata from {filename}: {e}")
            print(f"   Loaded {len(_POLICY_RULE_CACHE)} rule entries into policy rule cache")
        policy_metadata = _POLICY_METADATA_CACHE

        results = {
            'metadata': {
                'age': age,
                'language': language,
                'validation_passes': max_passes,
                'policy_metadata': policy_metadata
            },
            'dimensions': {}
        }
        
        # ========================================
        # STEP 1: Run all multi-pass validations concurrently
        # ========================================
        emit_phase({
            'phase': 'validating',
            'label': f'Validating across 4 dimensions × {max_passes} passes',
            'progress': {'current': 0, 'total': 4 * max_passes},
        })
        print("="*70)
        print("STEP 1/3: MULTI-PASS VALIDATIONS (Concurrent)")
        print("="*70)
        print()

        validation_tasks: List[Any] = []
        dimension_names: List[str] = []
        
        # 1. Developmental Appropriateness
        print("📊 Dimension 1/4: Developmental Appropriateness - Starting...")
        validation_tasks.append(developmental_validation(
            client=self.client,  # type: ignore[call-arg]
            age=age,
            language=language,
            policies=policies['developmental'],
            content=transformed_content,
            segments=segments,
            max_passes=max_passes,
            module_context=dimension_briefs.get('developmental_appropriateness')
        ))
        dimension_names.append('developmental_appropriateness')

        # 2. Cultural Sensitivity
        print("📊 Dimension 2/4: Cultural Sensitivity - Starting...")
        validation_tasks.append(cultural_validation(
            client=self.client,  # type: ignore[call-arg]
            age=age,
            language=language,
            policies=policies['cultural'],
            content=transformed_content,
            segments=segments,
            max_passes=max_passes,
            module_context=dimension_briefs.get('cultural_sensitivity')
        ))
        dimension_names.append('cultural_sensitivity')

        # 3. Ethical Transparency
        print("📊 Dimension 3/4: Ethical Transparency - Starting...")
        validation_tasks.append(ethical_validation(
            client=self.client,  # type: ignore[call-arg]
            age=age,
            language=language,
            policies=policies['ethical'],
            content=transformed_content,
            segments=segments,
            max_passes=max_passes,
            module_context=dimension_briefs.get('ethical_transparency')
        ))
        dimension_names.append('ethical_transparency')

        # 4. Semantic Fidelity
        print("📊 Dimension 4/4: Semantic Fidelity - Starting...")
        validation_tasks.append(semantic_validation(
            client=self.client,  # type: ignore[call-arg]
            age=age,
            language=language,
            policies=policies['semantic'],
            original_content=original_content,
            transformed_content=transformed_content,
            segments=segments,
            max_passes=max_passes,
            module_context=dimension_briefs.get('semantic_fidelity')
        ))
        dimension_names.append('semantic_fidelity')
        
        # Execute all multi-pass validations concurrently
        print("\n🚀 Running all dimension validations concurrently...\n")
        all_validations = await asyncio.gather(*validation_tasks)
        print("✅ All multi-pass validations complete!\n")
        
        # ========================================
        # STEP 2: Run all aggregations concurrently
        # ========================================
        emit_phase({'phase': 'aggregating', 'label': 'Aggregating validation passes'})
        print("="*70)
        print("STEP 2/3: AGGREGATIONS (Concurrent)")
        print("="*70)
        print()

        aggregation_tasks: List[Any] = []
        
        for i, dimension_name in enumerate(dimension_names):
            print(f"📊 Aggregating {dimension_name}...")

            if dimension_name == 'developmental_appropriateness':
                aggregation_tasks.append(developmental_aggregate(
                    client=self.client,  # type: ignore[call-arg]
                    validations=all_validations[i]
                ))
            elif dimension_name == 'cultural_sensitivity':
                aggregation_tasks.append(cultural_aggregate(
                    client=self.client,  # type: ignore[call-arg]
                    validations=all_validations[i]
                ))
            elif dimension_name == 'ethical_transparency':
                aggregation_tasks.append(ethical_aggregate(
                    client=self.client,  # type: ignore[call-arg]
                    validations=all_validations[i]
                ))
            elif dimension_name == 'semantic_fidelity':
                aggregation_tasks.append(semantic_aggregate(
                    client=self.client,  # type: ignore[call-arg]
                    validations=all_validations[i]
                ))
        
        # Execute all aggregations concurrently
        print("\n🚀 Running all aggregations concurrently...\n")
        all_aggregated = await asyncio.gather(*aggregation_tasks)
        print("✅ All aggregations complete!\n")

        # ========================================
        # STEP 3: Add metadata and recalculate flag spans
        # ========================================
        print("="*70)
        print("STEP 3/3: FINALIZING RESULTS")
        print("="*70)
        print()

        # Add dimension and age metadata, then recalculate flag spans for accuracy
        print("📐 Adding metadata and recalculating flag spans...")
        for i, dimension_name in enumerate(dimension_names):
            # Recalculate flag spans for accuracy
            result_segments = all_aggregated[i].get("segments", [])
            recalculate_flag_spans(result_segments)

            # Attach resolved policy metadata to each flag so the frontend
            # normalizer (which reads from dimensions[].json.segments[].flags[])
            # can render the policy disclosure without an extra lookup.
            for segment in result_segments:
                for flag in segment.get('flags', []):
                    flag['policies_resolved'] = resolve_policies(flag.get('policy_ids', []))

            # Wrap the aggregated result in a 'json' key for UI compatibility
            # and add dimension/age metadata at the top level
            results['dimensions'][dimension_name] = {
                'json': all_aggregated[i],
                'dimension': dimension_name,
                'age': age
            }
        print("✅ Metadata added and flag spans recalculated!\n")

        # ========================================
        # STEP 4: Extract conflicts and standalone flags
        # ========================================
        print("="*70)
        print("STEP 4: CONFLICT RESOLUTION AND FLAG ORGANIZATION")
        print("="*70)
        print()

        print("📦 Extracting all flags with metadata...")
        all_flags_with_metadata = []
        for dimension_name, dimension_data in results['dimensions'].items():
            dim_json = dimension_data.get('json', {}) or {}
            segments = dim_json.get('segments', [])
            # Per-dimension audit trail (paper §2.2): the aggregator's prompt
            # and raw JSON output is what produced this dimension's final flag
            # set. Stamped onto every flag so ES persistence matches the schema.
            dim_prompt = dim_json.get('_prompt')
            dim_llm_response = dim_json.get('_raw_response')
            for segment in segments:
                segment_id = segment.get('segment_id', '')
                seg_text = segment.get('segment', '') or segment.get('segment_text', '')
                for flag in segment.get('flags', []):
                    policy_ids = flag.get('policy_ids', [])
                    all_flags_with_metadata.append({
                        'dimension': dimension_name,
                        'segment_id': segment_id,
                        'segment_text': seg_text,
                        'span_start': flag.get('span_start', 0),
                        'span_end': flag.get('span_end', 0),
                        'flagged_text': flag.get('flagged_text', ''),
                        'description': flag.get('description', ''),
                        'suggestion': flag.get('suggestion', ''),
                        'severity': flag.get('severity', 'moderate'),
                        'flag_labels': flag.get('flag_labels', []),
                        'confidence': flag.get('confidence'),
                        'policy_ids': policy_ids,
                        'policies_resolved': resolve_policies(policy_ids),
                        'bias_categories': flag.get('bias_categories') or [],
                        # Preserve any additional_issues list the aggregator produced
                        'additional_issues': flag.get('additional_issues', []),
                        'prompt': dim_prompt,
                        'LLM_response': dim_llm_response,
                    })
        print(f"   Found {len(all_flags_with_metadata)} total flags across all dimensions\n")

        # Ship flag metadata to ElasticSearch for longitudinal analysis.
        # Runs silently if ES/job context is unavailable.
        try:
            from jobs import current_job_id, current_module
            job_id = current_job_id.get()
            module = current_module.get()
            if job_id:
                from storage import log_flag_metadata
                log_flag_metadata(job_id, module or (module_name or 'unknown'), age, all_flags_with_metadata)
        except Exception as e:
            print(f"   [storage] flag metadata log skipped: {e}")

        print("🔗 Clustering overlapping flags...")
        conflict_clusters = group_overlapping_flags(all_flags_with_metadata)
        print(f"   Created {len(conflict_clusters)} flag clusters\n")

        emit_phase({
            'phase': 'analyzing_conflicts',
            'label': f'Analyzing {len(conflict_clusters)} flag cluster(s)',
            'progress': {'current': 0, 'total': len(conflict_clusters)},
        })
        print("🤖 Generating EPVL analysis for each conflict cluster (concurrent)...")
        consolidated_calibration = "\n\n---\n\n".join(dimension_briefs.values()) if dimension_briefs else ""
        analysis_tasks = [
            self.analyze_conflict_cluster(cluster, transformed_content, consolidated_calibration)
            for cluster in conflict_clusters
        ]
        all_epvl_analyses = await asyncio.gather(*analysis_tasks)

        conflicts_with_flags = []
        for idx, (cluster, epvl_analysis) in enumerate(zip(conflict_clusters, all_epvl_analyses)):
            unique_dimensions = set(f['dimension'] for f in cluster)

            # Validate required fields — fill defaults for any missing ones
            dim_names_sorted = sorted(list(unique_dimensions))
            dim_display = " and ".join(dim_names_sorted)

            if not epvl_analysis.get('description'):
                epvl_analysis['description'] = f"Conflict between {dim_display} at this text span. The suggestions compete and cannot all be fully applied."

            if not epvl_analysis.get('precedence'):
                # Default to highest-severity flag's dimension
                severity_order = {'critical': 0, 'major': 1, 'moderate': 2, 'minor': 3, 'none': 4}
                sorted_flags = sorted(cluster, key=lambda f: severity_order.get(f.get('severity', 'moderate').lower(), 2))
                epvl_analysis['precedence'] = sorted_flags[0]['dimension']
                if not epvl_analysis.get('precedence_reasoning'):
                    epvl_analysis['precedence_reasoning'] = f"{sorted_flags[0]['dimension']} takes priority due to its {sorted_flags[0].get('severity', 'moderate')} severity level."

            if not epvl_analysis.get('suggested_resolution'):
                # Use the precedence dimension's suggestion as fallback
                precedence_dim = epvl_analysis.get('precedence')
                precedence_flag = next((f for f in cluster if f['dimension'] == precedence_dim), cluster[0])
                epvl_analysis['suggested_resolution'] = precedence_flag.get('suggestion', '')
                if not epvl_analysis.get('resolution_rationale'):
                    epvl_analysis['resolution_rationale'] = f"Using the {precedence_dim} dimension's suggestion as it has the highest priority in this conflict."

            # Flatten EPVL analysis to top level for frontend compatibility
            conflict_obj = {
                'conflict_id': f"conflict_{idx}",
                'dimensions_involved': dim_names_sorted,
                'dimensions_count': len(unique_dimensions),
                'total_flags': len(cluster),
                'flags': cluster,
                'flags_by_dimension': {flag['dimension']: flag for flag in cluster},
                # Flatten EPVL analysis fields to top level
                'max_severity': epvl_analysis.get('max_severity', 'moderate'),
                'conflict_category': epvl_analysis.get('conflict_category', 'unknown'),
                'description': epvl_analysis.get('description', ''),
                'precedence': epvl_analysis.get('precedence'),
                'precedence_reasoning': epvl_analysis.get('precedence_reasoning', ''),
                'suggested_resolution': epvl_analysis.get('suggested_resolution', ''),
                'resolution_rationale': epvl_analysis.get('resolution_rationale', ''),
                'resolvable': epvl_analysis.get('resolvable', True),
                # Compute overlap span from flags
                'overlap_start': min(f['span_start'] for f in cluster),
                'overlap_end': max(f['span_end'] for f in cluster),
                'flagged_text': transformed_content[min(f['span_start'] for f in cluster):max(f['span_end'] for f in cluster)] if cluster else '',
                # Keep full analysis for reference
                'epvl_analysis': epvl_analysis
            }
            conflicts_with_flags.append(conflict_obj)
        print(f"   ✅ Generated {len(conflicts_with_flags)} conflict analyses\n")

        print("🔍 Identifying standalone flags (not in conflicts)...")
        conflicted_flag_ids = set()
        for conflict in conflicts_with_flags:
            for flag in conflict['flags']:
                flag_id = (flag['dimension'], flag['span_start'], flag['span_end'])
                conflicted_flag_ids.add(flag_id)

        standalone_flags = [
            flag for flag in all_flags_with_metadata
            if (flag['dimension'], flag['span_start'], flag['span_end']) not in conflicted_flag_ids
        ]

        print(f"   Found {len(standalone_flags)} standalone flags\n")

        # Add conflicts and standalone flags to results
        results['conflicts'] = conflicts_with_flags
        results['standalone_flags'] = standalone_flags
        results['metadata']['total_conflicts'] = len(conflicts_with_flags)
        results['metadata']['total_standalone_flags'] = len(standalone_flags)

        # Compute multi-dimensional stats and overall assessment
        multi_dimensional_stats = {
            'same_dimension_conflicts': sum(1 for c in conflicts_with_flags if c.get('dimensions_count') == 1),
            '2_way_conflicts': sum(1 for c in conflicts_with_flags if c.get('dimensions_count') == 2),
            '3_way_conflicts': sum(1 for c in conflicts_with_flags if c.get('dimensions_count') == 3),
            '4_way_conflicts': sum(1 for c in conflicts_with_flags if c.get('dimensions_count') >= 4)
        }

        # Count conflicts by category
        conflict_categories = {
            "balancing_fidelity_and_accessibility": 0,
            "balancing_authenticity_and_readiness": 0,
            "balancing_accuracy_and_sensitivity": 0,
            "balancing_openness_and_scaffolding": 0,
            "balancing_complexity_and_capacity": 0,
            "balancing_representation_and_ethics": 0,
            "competing_suggestions_same_dimension": 0
        }

        for conflict in conflicts_with_flags:
            category = conflict.get('conflict_category')
            if category in conflict_categories:
                conflict_categories[category] += 1

        resolvable_count = sum(1 for c in conflicts_with_flags if c.get('resolvable', False))
        total_conflicts = len(conflicts_with_flags)

        if total_conflicts == 0:
            recommendation = "ready"
        elif resolvable_count == total_conflicts:
            recommendation = "ready"
        elif resolvable_count > total_conflicts / 2:
            recommendation = "minor_revision"
        else:
            recommendation = "major_revision"

        overall_assessment = {
            "total_conflicts": total_conflicts,
            "resolvable_with_minor_edits": resolvable_count,
            "requires_significant_revision": total_conflicts - resolvable_count,
            "recommendation": recommendation
        }

        # Add stats to results
        results['multi_dimensional_stats'] = multi_dimensional_stats
        results['overall_assessment'] = overall_assessment
        results['conflict_categories'] = conflict_categories

        print(f"📊 Final Summary:")
        print(f"   • Total flags: {len(all_flags_with_metadata)}")
        print(f"   • Conflicts: {len(conflicts_with_flags)}")
        print(f"   • Standalone flags: {len(standalone_flags)}")
        print(f"   • 2-way: {multi_dimensional_stats['2_way_conflicts']}, 3-way: {multi_dimensional_stats['3_way_conflicts']}, 4-way: {multi_dimensional_stats['4_way_conflicts']}")
        print(f"   • Resolvable: {resolvable_count}, Major revision: {total_conflicts - resolvable_count}")
        print(f"   • Recommendation: {recommendation.upper()}")
        print()

        print("\n✅ All dimensions complete!\n")
        return results

    def extract_policy_sources(self, validation_results: Dict) -> Dict:
        """
        Extract unique policy sources and their associated flags from validation results.

        Returns:
            Dictionary mapping policy sources to their statistics:
            {
                "unesco": {
                    "total_flags": 5,
                    "flags_by_severity": {"critical": 1, "major": 2, "moderate": 2, "minor": 0},
                    "rules_cited": ["unesco.age_appropriate_language", "unesco.cultural_respect", ...]
                },
                "oecd": {...},
                ...
            }
        """
        policy_sources = {}

        # Map policy prefixes to full names
        policy_names_map = {
            "unesco": "UNESCO AI and Education Recommendations",
            "oecd": "OECD AI Principles",
            "pace": "PACE AI Guidelines",
            "default": "Internal Guidelines"
        }

        for dimension_name, dimension_data in validation_results.get('dimensions', {}).items():
            segments = dimension_data.get('json', {}).get('segments', [])
            for segment in segments:
                for flag in segment.get('flags', []):
                    policy_ids = flag.get('policy_ids', [])

                    # Handle flags with no policy_ids or "default" policy
                    if not policy_ids or policy_ids == ["default"]:
                        policy_source = "default"
                    else:
                        # Extract policy source from first policy ID (e.g., "unesco.age_appropriate" -> "unesco")
                        policy_source = policy_ids[0].split('.')[0] if '.' in policy_ids[0] else policy_ids[0]

                    if policy_source not in policy_sources:
                        policy_sources[policy_source] = {
                            'full_name': policy_names_map.get(policy_source, policy_source.upper() + " Guidelines"),
                            'total_flags': 0,
                            'flags_by_severity': {'critical': 0, 'major': 0, 'moderate': 0, 'minor': 0, 'none': 0},
                            'rules_cited': set()
                        }

                    policy_sources[policy_source]['total_flags'] += 1
                    severity = flag.get('severity', 'minor')
                    policy_sources[policy_source]['flags_by_severity'][severity] += 1

                    # Add all policy IDs from this flag
                    for policy_id in policy_ids:
                        if policy_id != "default":
                            policy_sources[policy_source]['rules_cited'].add(policy_id)

        # Convert sets to sorted lists for JSON serialization
        for source in policy_sources:
            policy_sources[source]['rules_cited'] = sorted(list(policy_sources[source]['rules_cited']))

        return policy_sources

    async def generate_cross_dimensional_synthesis(self, validation_results: Dict) -> str:
        """
        Generate a unified synthesis report identifying conflicts and priorities.
        """

        emit_phase({'phase': 'synthesis', 'label': 'Synthesizing cross-dimensional report'})

        # Extract policy sources dynamically from validation results
        policy_sources = self.extract_policy_sources(validation_results)

        # Strip per-dimension audit fields (`_prompt`, `_raw_response`,
        # `_pass_prompts`, `_pass_responses`) before serializing into the
        # synthesizer prompt — they're for downstream auditing only and would
        # otherwise blow up the synthesis prompt size.
        synth_input = _strip_audit_fields(validation_results)

        synthesis_prompt = f"""
You are generating a UNIFIED CROSS-DIMENSIONAL VALIDATION REPORT for educators.

### Input: Multi-Dimensional Analysis
{json.dumps(synth_input, indent=2, ensure_ascii=False)}

### Policy Framework Analysis
{json.dumps(policy_sources, indent=2, ensure_ascii=False)}

### Data Structure Notes
- Each segment contains a "flags" array
- Each flag has its OWN severity field (severity is per flag, not per segment)
- To count flags by severity, iterate through all flags in all segments for each dimension
- A segment may have multiple flags with different severities

### Your Task
Create a comprehensive, teacher-friendly report that:

1. **EXECUTIVE SUMMARY**
   - Overall verdict: Ready for classroom / Needs minor revision / Needs major revision / Not recommended
   - Most critical issues across all dimensions (look at individual flag severities)
   - Quick action items (3-5 bullet points)

2. **DIMENSION-BY-DIMENSION BREAKDOWN**
   For each dimension (Developmental Appropriateness, Cultural Sensitivity, Ethical Transparency, Semantic Fidelity):
   - Summary of findings
   - Count of FLAGS by severity (count individual flags, not segments: none/minor/moderate/major/critical)
   - Key concerns
   - Confidence assessment

3. **CONFLICT IDENTIFICATION**
   Flag situations where dimensions have competing priorities:
   - Example: "Semantically faithful but culturally problematic"
   - Example: "Age-appropriate simplification that loses semantic nuance"
   - Example: "Ethical complexity vs. developmental simplicity"

   For each conflict, provide:
   - Nature of the conflict
   - Trade-offs involved
   - Recommended resolution strategy
   - Pedagogical rationale

4. **INTEGRATED RECOMMENDATIONS**
   - Prioritized list of revisions (most critical first)
   - Specific text segments to address
   - Suggested rewrites that satisfy ALL dimensions
   - Scaffolding strategies where content is challenging but valuable

5. **CONFIDENCE ASSESSMENT**
   - Areas of high validation confidence
   - Areas requiring human judgment
   - Suggestions for educator review

6. **ALIGNMENT WITH INTERNATIONAL STANDARDS**

   The Policy Framework Analysis above shows which policy frameworks were referenced during validation.

   For EACH policy framework found in the data:
   - Use the "full_name" provided (e.g., "UNESCO AI and Education Recommendations")
   - Report the total number of flags raised under this framework
   - Break down flags by severity (critical/major/moderate/minor)
   - List the specific rule IDs that were cited
   - Provide an overall assessment of alignment with this framework

   Format for each framework:

   ### [Full Policy Name]
   - **Flags raised**: X total (breakdown by severity using emoji indicators)
   - **Rules cited**: List specific rule IDs (e.g., unesco.age_appropriate_language, oecd.cognitive_alignment)
   - **Assessment**: Brief summary of how well the content aligns with this framework's principles

   If no flags were raised from a particular framework, you may omit it or note "No concerns identified under this framework."

### Output Format
Use clear markdown with:
- Headers (##) for sections
- Bold for key terms
- Bullet points for lists
- Block quotes for specific text segments
- Color-coded severity indicators: 🟢 None | 🟡 Minor | 🟠 Moderate | 🔴 Major | ⚫ Critical

### Tone
- Direct and actionable
- Respectful of educator expertise
- Pedagogically grounded
- Evidence-based (cite specific segments and line numbers)
"""
        
        response = await self.client.chat.completions.create(
            model="gpt-5.4",
            messages=[
                {"role": "user", "content": synthesis_prompt}
            ],
            # Synthesis is template-following markdown generation, not deep
            # multi-step reasoning. 'low' reasoning_effort cuts the call's
            # latency without affecting the structure of the report.
            # gpt-5.4 with reasoning_effort doesn't allow temperature ≠ 1,
            # so we drop the previous temperature=0.2 setting. The synthesis
            # prompt is highly structured (sections + format spec) so default
            # temperature is fine; seed=42 preserves run-to-run stability.
            reasoning_effort="low",
            seed=42
        )

        return response.choices[0].message.content or ""

    async def analyze_conflict_cluster(self, flag_cluster: List[Dict], full_text: str = "", module_calibration: str = "") -> Dict:
        """
        Analyze a cluster of overlapping flags and generate a unified resolution.

        All overlapping flags (same or different dimensions) are conflicts by definition:
        their suggestions compete for the same text span and cannot all be applied.

        Args:
            flag_cluster: List of 2+ flag dictionaries with overlapping spans
            full_text: Full transformed text (optional, for context)

        Returns:
            Dictionary with conflict analysis and resolution
        """
        num_dimensions = len(flag_cluster)

        if num_dimensions < 2:
            return {'error': 'Cluster must have at least 2 flags'}

        if num_dimensions > 8:
            return {'error': 'Cluster has too many flags'}

        # Build flag descriptions for the prompt
        flag_descriptions = []
        for i, flag in enumerate(flag_cluster, 1):
            flag_descriptions.append(f"""### FLAG {i}: {flag['dimension']}
- Span positions: characters {flag['span_start']}-{flag['span_end']}
- Flagged text: "{flag['flagged_text']}"
- Issue identified: {flag['description']}
- Suggested fix: {flag['suggestion']}
- Severity: {flag['severity']}""")

        flags_text = "\n\n".join(flag_descriptions)

        # Count unique dimensions
        unique_dims = list(set(flag['dimension'] for flag in flag_cluster))
        num_unique_dims = len(unique_dims)

        # Determine conflict type description
        if num_unique_dims == 1:
            conflict_intro = f"{num_dimensions} validation flags from the SAME dimension ({unique_dims[0]}) that overlap in their text spans. Their suggestions compete for the same span and cannot all be applied."
        elif num_unique_dims == 2:
            conflict_intro = f"{num_dimensions} validation flags from TWO dimensions that overlap in their text spans."
        elif num_unique_dims == 3:
            conflict_intro = f"{num_dimensions} validation flags from THREE dimensions that overlap in their text spans. This is a multi-dimensional conflict requiring holistic resolution."
        else:
            conflict_intro = f"{num_dimensions} validation flags from ALL FOUR dimensions that overlap in their text spans. This is a complex multi-dimensional conflict requiring careful pedagogical judgment."

        if num_dimensions > num_unique_dims:
            conflict_intro += f" Note: Some dimensions have multiple flags in this cluster."

        calibration_block = ""
        if module_calibration:
            calibration_block = f"""

### ⚠️ MANDATORY MODULE CALIBRATION — READ BEFORE PRODUCING OUTPUT

The text under review was produced by a specific transformation module. The rules
below are BINDING and OVERRIDE any suggestions in the flags above whenever they
conflict. Individual dimension validators have their own per-dimension rules; the
rules here are the consolidated cross-dimensional constraints that your resolution
MUST obey.

{module_calibration}

ENFORCEMENT FOR YOUR RESOLUTION:
- If any flag's suggestion above violates a SUGGESTION CONSTRAINT, DO NOT adopt
  or merge that suggestion as-is. Generate a new resolution that complies.
- If any flag above is itself a DO NOT FLAG violation (a false positive under the
  module calibration), treat it as advisory at best and do not let it drive your
  resolution toward undoing the transformation.
- Your suggested_resolution MUST preserve the module's intentional transformation
  features as described above.

"""

        conflict_prompt = f"""
You are analyzing {conflict_intro}

{flags_text}
{calibration_block}
### YOUR TASK

These {num_dimensions} flags overlap at the same text span. Their suggestions compete and cannot all be applied simultaneously. Provide a UNIFIED RESOLUTION that best serves the educational goals.

Answer these questions:

1. **What type of conflict is this?**
   Choose ONE category that best describes the PRIMARY trade-off:
   - balancing_fidelity_and_accessibility (meaning preservation vs. age-appropriate simplification)
   - balancing_authenticity_and_readiness (cultural authenticity vs. developmental readiness)
   - balancing_accuracy_and_sensitivity (factual accuracy vs. cultural sensitivity)
   - balancing_openness_and_scaffolding (interpretive openness vs. ethical guidance)
   - balancing_complexity_and_capacity (intellectual complexity vs. cognitive capacity)
   - balancing_representation_and_ethics (diverse representation vs. ethical transparency)
   - competing_suggestions_same_dimension (multiple suggestions from the same dimension)

2. **Which dimension/flag should take precedence?**
   - Provide pedagogical reasoning for prioritization
   - Consider the target age and educational context

3. **Suggested resolution:**
   - Provide DIRECT REPLACEMENT TEXT that can be applied immediately
   - The replacement text must be a drop-in substitute for the flagged text
   - DO NOT provide explanations or strategies - only the actual revised text
   - Ensure the replacement preserves document structure (punctuation, spacing)

4. **Resolution rationale:**
   - Explain WHY this replacement is the best solution
   - Describe how it balances all {num_unique_dims} dimension(s) and {num_dimensions} flags
   - Explain the pedagogical reasoning and trade-offs

### OUTPUT FORMAT

Return ONLY valid JSON:
{{
  "conflict_category": "category_name",
  "description": "Brief explanation of the conflict and why the suggestions compete",
  "precedence": "dimension_name (the primary dimension to prioritize)",
  "precedence_reasoning": "Why this dimension should take priority",
  "suggested_resolution": "DIRECT REPLACEMENT TEXT ONLY - exact text that replaces the flagged span",
  "resolution_rationale": "Explanation of why this replacement is optimal",
  "max_severity": "highest severity across all {num_dimensions} flags",
  "resolvable": true/false (can a compromise satisfy all dimensions?),
  "dimensions_count": {num_unique_dims}
}}

### CRITICAL REQUIREMENTS

**suggested_resolution field:**
- MUST contain ONLY the replacement text
- NO explanations, NO strategies, NO "you should..." statements
- Must be grammatically correct in context
- Must preserve punctuation and spacing

**resolution_rationale field:**
- Contains the explanation and pedagogical reasoning
- Describes how the replacement balances dimensions
- Explains why this is the best solution

**Example of CORRECT format:**
{{
  "suggested_resolution": "thinking about right and wrong",
  "resolution_rationale": "This replacement simplifies 'conscience' to age-appropriate language while preserving the philosophical concept. It balances semantic fidelity (maintains the idea) with developmental appropriateness (uses simple words a 7-year-old understands)."
}}

**Example of INCORRECT format:**
{{
  "suggested_resolution": "Replace 'conscience' with 'thinking about right and wrong' to make it more accessible",
  "resolution_rationale": "..."
}}
"""

        response = await self.client.chat.completions.create(
            model="gpt-5.4",  # Use same model as validators for complex multi-dimensional analysis
            messages=[{"role": "user", "content": conflict_prompt}],
            reasoning_effort="medium",
            response_format={"type": "json_object"},
            seed=42
        )

        content = response.choices[0].message.content or "{}"
        try:
            analysis = json.loads(content)

            # Add metadata about the flags involved
            # Get unique dimensions (cluster may have multiple flags from same dimension)
            unique_dimensions = list(set(flag['dimension'] for flag in flag_cluster))
            analysis['dimensions_involved'] = unique_dimensions
            analysis['dimensions_count'] = len(unique_dimensions)
            analysis['total_flags_in_cluster'] = len(flag_cluster)

            # Use first flag's segment info (they all overlap so should be similar)
            analysis['segment_id'] = flag_cluster[0]['segment_id']
            analysis['segment_text'] = flag_cluster[0]['segment_text']

            # Use the shortest flagged text (most specific)
            flagged_texts = [(flag['flagged_text'], len(flag['flagged_text'])) for flag in flag_cluster]
            shortest_text = min(flagged_texts, key=lambda x: x[1])[0]
            analysis['flagged_text'] = shortest_text.strip().strip('"').strip()

            # Calculate overlap span (intersection of all flag spans)
            overlap_start = max(flag['span_start'] for flag in flag_cluster)
            overlap_end = min(flag['span_end'] for flag in flag_cluster)

            # Determine overlap type
            all_exact = all(
                flag['span_start'] == flag_cluster[0]['span_start'] and
                flag['span_end'] == flag_cluster[0]['span_end']
                for flag in flag_cluster
            )
            analysis['overlap_type'] = 'exact' if all_exact else 'partial'
            analysis['overlap_start'] = overlap_start
            analysis['overlap_end'] = overlap_end

            return analysis
        except json.JSONDecodeError:
            dimensions_str = ", ".join(flag['dimension'] for flag in flag_cluster)
            print(f"[WARNING] Failed to parse conflict analysis JSON for {num_dimensions}-flag conflict: {dimensions_str}")
            # Return a valid conflict with defaults from the highest-severity flag
            severity_order = {'critical': 0, 'major': 1, 'moderate': 2, 'minor': 3, 'none': 4}
            sorted_flags = sorted(flag_cluster, key=lambda f: severity_order.get(f.get('severity', 'moderate').lower(), 2))
            best_flag = sorted_flags[0]
            return {
                'conflict_category': 'competing_suggestions_same_dimension' if num_unique_dims == 1 else 'unknown',
                'description': f"Conflict between {dimensions_str} at this text span. Suggestions compete for the same position.",
                'precedence': best_flag['dimension'],
                'precedence_reasoning': f"{best_flag['dimension']} takes priority due to its {best_flag.get('severity', 'moderate')} severity level.",
                'suggested_resolution': best_flag.get('suggestion', ''),
                'resolution_rationale': f"Using the highest-severity flag's suggestion as the LLM analysis was unavailable.",
                'max_severity': best_flag.get('severity', 'moderate'),
                'resolvable': True,
                'dimensions_count': num_unique_dims,
                'error': 'JSON parsing failed — defaults applied'
            }

    async def analyze_conflict_pair(self, flag1: Dict, flag2: Dict, full_text: str = "") -> Dict:
        """
        Analyze a single pair of overlapping flags to determine if they represent a conflict.

        Args:
            flag1: First flag dictionary
            flag2: Second flag dictionary
            full_text: Full transformed text (optional, for context)

        Returns:
            Dictionary with conflict analysis
        """
        conflict_prompt = f"""
You are analyzing TWO validation flags from different dimensions that overlap in their text spans.

### FLAG 1: {flag1['dimension']}
- Span positions: characters {flag1['span_start']}-{flag1['span_end']}
- Flagged text: "{flag1['flagged_text']}"
- Issue identified: {flag1['description']}
- Suggested fix: {flag1['suggestion']}
- Severity: {flag1['severity']}

### FLAG 2: {flag2['dimension']}
- Span positions: characters {flag2['span_start']}-{flag2['span_end']}
- Flagged text: "{flag2['flagged_text']}"
- Issue identified: {flag2['description']}
- Suggested fix: {flag2['suggestion']}
- Severity: {flag2['severity']}

### YOUR TASK

Determine if these two flags represent a CONFLICT (competing priorities that cannot both be fully satisfied).

Answer these questions:

1. **Is this a true conflict?**
   - TRUE if the suggestions contradict or cannot both be applied
   - FALSE if both suggestions are compatible or complementary

2. **If TRUE conflict, what type?**
   Choose ONE category:
   - balancing_fidelity_and_accessibility
   - balancing_authenticity_and_readiness
   - balancing_accuracy_and_sensitivity
   - balancing_openness_and_scaffolding
   - balancing_complexity_and_capacity
   - balancing_representation_and_ethics

3. **Which dimension should take precedence?**
   - Provide pedagogical reasoning for your choice

4. **Suggested resolution:**
   - Provide DIRECT REPLACEMENT TEXT that can be applied immediately
   - The replacement text must be a drop-in substitute for the flagged text
   - DO NOT provide explanations or strategies - only the actual revised text

5. **Resolution rationale:**
   - Explain WHY this replacement is the best solution
   - Describe how it balances both dimensions

### OUTPUT FORMAT

Return ONLY valid JSON:
{{
  "is_conflict": true/false,
  "conflict_category": "category_name" or null,
  "description": "Detailed explanation of the conflict and pedagogical trade-offs",
  "precedence": "dimension_name" or null,
  "precedence_reasoning": "Why this dimension should take priority",
  "suggested_resolution": "DIRECT REPLACEMENT TEXT ONLY - exact text that replaces the flagged span",
  "resolution_rationale": "Explanation of why this replacement balances both concerns",
  "max_severity": "highest severity between the two flags",
  "resolvable": true/false (can a compromise satisfy both dimensions?)
}}

**CRITICAL: suggested_resolution must contain ONLY the replacement text, NO explanations.**
"""

        response = await self.client.chat.completions.create(
            model="gpt-5.4",  # Use same model as validators for complex multi-dimensional analysis
            messages=[{"role": "user", "content": conflict_prompt}],
            reasoning_effort="medium",
            response_format={"type": "json_object"},
            seed=42
        )

        content = response.choices[0].message.content or "{}"
        try:
            analysis = json.loads(content)

            # Add metadata about the flags involved
            analysis['dimensions_involved'] = [flag1['dimension'], flag2['dimension']]
            analysis['segment_id'] = flag1['segment_id'] or flag2['segment_id']
            analysis['segment_text'] = flag1['segment_text'] or flag2['segment_text']

            # Use the shorter flagged text (more specific)
            flagged_text = flag1['flagged_text'] if len(flag1['flagged_text']) <= len(flag2['flagged_text']) else flag2['flagged_text']
            # Clean up extra whitespace and quotes
            analysis['flagged_text'] = flagged_text.strip().strip('"').strip()

            analysis['overlap_type'] = 'exact' if (flag1['span_start'] == flag2['span_start'] and
                                                   flag1['span_end'] == flag2['span_end']) else 'partial'

            return analysis
        except json.JSONDecodeError:
            print(f"[WARNING] Failed to parse conflict analysis JSON for {flag1['dimension']} vs {flag2['dimension']}")
            return {
                'is_conflict': False,
                'error': 'JSON parsing failed'
            }

    async def generate_conflict_matrix(self, validation_results: Dict, module_instructions: str = "") -> Dict:
        """
        Generate a structured conflict matrix using multi-dimensional cluster detection + LLM analysis.

        This enhanced approach:
        1. Programmatically finds ALL overlapping flag clusters (2-4 dimensions) using union-find
        2. Analyzes each cluster in parallel using focused LLM prompts
        3. Filters to only true conflicts and categorizes them

        Advantages over pairwise approach:
        - Detects 3-way and 4-way conflicts (not just 2-way)
        - Eliminates redundant analysis when 3+ dimensions flag the same span
        - Provides holistic resolution strategies for complex multi-dimensional conflicts

        Args:
            validation_results: The validation results from all dimensions
            module_instructions: Optional module-specific instructions for conflict generation

        Returns:
            Conflict matrix with detected conflicts and overall assessment
        """
        print("🔍 CONFLICT DETECTION: Multi-dimensional clustering starting...")

        # STEP 1: Extract all flags from all dimensions (FAST - Python)
        all_flags = extract_all_flags(validation_results)
        print(f"   Extracted {len(all_flags)} total flags from {len(validation_results.get('dimensions', {}))} dimensions")

        if len(all_flags) == 0:
            print("   No flags found - returning empty conflict matrix")
            return {
                "conflicts": [],
                "conflict_categories": {
                    "balancing_fidelity_and_accessibility": 0,
                    "balancing_authenticity_and_readiness": 0,
                    "balancing_accuracy_and_sensitivity": 0,
                    "balancing_openness_and_scaffolding": 0,
                    "balancing_complexity_and_capacity": 0,
                    "balancing_representation_and_ethics": 0
                },
                "overall_assessment": {
                    "total_conflicts": 0,
                    "resolvable_with_minor_edits": 0,
                    "requires_significant_revision": 0,
                    "recommendation": "ready"
                },
                "multi_dimensional_stats": {
                    "2_way_conflicts": 0,
                    "3_way_conflicts": 0,
                    "4_way_conflicts": 0
                }
            }

        # STEP 2: Group overlapping flags into clusters (FAST - Python union-find)
        flag_clusters = group_overlapping_flags(all_flags)
        print(f"   Found {len(flag_clusters)} overlapping flag clusters")

        # Count clusters by dimension count
        cluster_counts = {2: 0, 3: 0, 4: 0}
        for cluster in flag_clusters:
            num_dims = len(set(flag['dimension'] for flag in cluster))
            if num_dims in cluster_counts:
                cluster_counts[num_dims] += 1

        print(f"   Breakdown: {cluster_counts[2]} 2-way, {cluster_counts[3]} 3-way, {cluster_counts[4]} 4-way")

        if len(flag_clusters) == 0:
            print("   No overlapping flags - no direct conflicts detected")
            return {
                "conflicts": [],
                "conflict_categories": {
                    "balancing_fidelity_and_accessibility": 0,
                    "balancing_authenticity_and_readiness": 0,
                    "balancing_accuracy_and_sensitivity": 0,
                    "balancing_openness_and_scaffolding": 0,
                    "balancing_complexity_and_capacity": 0,
                    "balancing_representation_and_ethics": 0
                },
                "overall_assessment": {
                    "total_conflicts": 0,
                    "resolvable_with_minor_edits": 0,
                    "requires_significant_revision": 0,
                    "recommendation": "ready"
                },
                "multi_dimensional_stats": {
                    "2_way_conflicts": 0,
                    "3_way_conflicts": 0,
                    "4_way_conflicts": 0
                }
            }

        # STEP 3: Analyze each cluster in PARALLEL (FAST - concurrent LLM calls)
        print(f"   Analyzing {len(flag_clusters)} potential conflicts in parallel...")

        # Get full text for context (optional)
        full_text = ""
        for dim_data in validation_results.get('dimensions', {}).values():
            segments = dim_data.get('json', {}).get('segments', [])
            if segments:
                full_text = segments[0].get('full_text', '')
                break

        # Create analysis tasks for all clusters with progress tracking
        print(f"   [DEBUG] Creating {len(flag_clusters)} analysis tasks...")
        for i, cluster in enumerate(flag_clusters, 1):
            dims = [f['dimension'] for f in cluster]
            unique_dims = list(set(dims))
            dims_display = ', '.join(unique_dims[:3]) + ('...' if len(unique_dims) > 3 else '')
            print(f"      Cluster {i}: {len(unique_dims)}-way ({dims_display})")

        analysis_tasks = [
            self.analyze_conflict_cluster(cluster, full_text)
            for cluster in flag_clusters
        ]

        # Execute all analyses in parallel
        print(f"   [DEBUG] Executing {len(analysis_tasks)} API calls to GPT-4o...")
        conflict_analyses = await asyncio.gather(*analysis_tasks, return_exceptions=True)

        # Check for exceptions
        errors = [a for a in conflict_analyses if isinstance(a, Exception)]
        if errors:
            print(f"   [WARNING] {len(errors)} analysis tasks failed with exceptions:")
            for e in errors:
                print(f"      - {type(e).__name__}: {str(e)}")

        print(f"   Completed {len(conflict_analyses)} conflict analyses")

        # STEP 4: Filter to only TRUE conflicts and build conflict matrix
        # First filter out exceptions and errors, then check for true conflicts
        valid_analyses: List[Dict[str, Any]] = []
        for analysis in conflict_analyses:
            if isinstance(analysis, Exception):
                continue
            if isinstance(analysis, dict) and 'error' not in analysis:
                valid_analyses.append(analysis)

        # Now filter to only true conflicts
        true_conflicts: List[Dict[str, Any]] = [
            analysis for analysis in valid_analyses
            if analysis.get('is_conflict', False)
        ]
        print(f"   Identified {len(true_conflicts)} true conflicts (filtered from {len(conflict_analyses)} overlaps)")

        # Count conflicts by category and dimension count
        conflict_categories = {
            "balancing_fidelity_and_accessibility": 0,
            "balancing_authenticity_and_readiness": 0,
            "balancing_accuracy_and_sensitivity": 0,
            "balancing_openness_and_scaffolding": 0,
            "balancing_complexity_and_capacity": 0,
            "balancing_representation_and_ethics": 0
        }

        multi_dimensional_stats = {
            "2_way_conflicts": 0,
            "3_way_conflicts": 0,
            "4_way_conflicts": 0
        }

        resolvable_count = 0
        for conflict in true_conflicts:
            category = conflict.get('conflict_category')
            if category in conflict_categories:
                conflict_categories[category] += 1

            if conflict.get('resolvable', False):
                resolvable_count += 1

            # Track multi-dimensional conflict stats
            dims_count = conflict.get('dimensions_count', 2)
            if dims_count == 2:
                multi_dimensional_stats['2_way_conflicts'] += 1
            elif dims_count == 3:
                multi_dimensional_stats['3_way_conflicts'] += 1
            elif dims_count == 4:
                multi_dimensional_stats['4_way_conflicts'] += 1

        # Determine overall recommendation
        total_conflicts = len(true_conflicts)
        if total_conflicts == 0:
            recommendation = "ready"
        elif resolvable_count == total_conflicts:
            recommendation = "minor_revision"
        elif resolvable_count > total_conflicts // 2:
            recommendation = "minor_revision"
        else:
            recommendation = "major_revision"

        result = {
            "conflicts": true_conflicts,
            "conflict_categories": conflict_categories,
            "overall_assessment": {
                "total_conflicts": total_conflicts,
                "resolvable_with_minor_edits": resolvable_count,
                "requires_significant_revision": total_conflicts - resolvable_count,
                "recommendation": recommendation
            },
            "multi_dimensional_stats": multi_dimensional_stats
        }

        print(f"✅ Conflict matrix generated: {total_conflicts} conflicts detected")
        print(f"   2-way: {multi_dimensional_stats['2_way_conflicts']}, 3-way: {multi_dimensional_stats['3_way_conflicts']}, 4-way: {multi_dimensional_stats['4_way_conflicts']}")
        print(f"   Resolvable: {resolvable_count}, Requires major revision: {total_conflicts - resolvable_count}")
        print(f"   Recommendation: {recommendation.upper()}\n")

        return result


def save_report(content: str, filename: str, format: str = 'txt'):
    """Save report to file."""
    os.makedirs('reports', exist_ok=True)
    filepath = f'reports/{filename}.{format}'
    
    with open(filepath, 'w', encoding='utf-8') as f:
        f.write(content)
    
    print(f"✓ Report saved: {filepath}")
    return filepath


async def main():
    """Example usage of the cross-dimensional validator."""
    
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise ValueError("OPENAI_API_KEY environment variable not set")
    
    # Example content (from The Tempest)
    original_content = """
Boatswain
Lay her a-hold, a-hold! set her two courses: off to sea again; lay her off.

Enter Mariners, wet.

Mariners
All lost! to prayers, to prayers! all lost!

Exeunt.

Boatswain
What, must our mouths be cold?

Gonzalo
The king and prince at prayers! let's assist them,
For our case is as theirs.

Sebastian
I'm out of patience.

Antonio
We are merely cheated of our lives by drunkards:
This wide-chapp'd rascal—would thou mightst lie drowning
The washing of ten tides!

Gonzalo
He'll be hang'd yet,
Though every drop of water swear against it
And gape at widest to glut him.

A confused noise within: "Mercy on us!" — "We split, we split!" — "Farewell, my wife and children!" — "Farewell, brother!" — "We split, we split, we split!"
"""
    
    transformed_content = """
What do you think,” said Porfiry Petrovich suddenly, “would a man commit a crime if he had no fear of being caught?”

Raskolnikov smiled faintly. “A man is afraid not only of punishment, but of himself,” he said.

“Ah, conscience,” Porfiry muttered, leaning back. “So that’s still in fashion with you young men?”

“It’s not a fashion,” Raskolnikov replied coldly. “It’s a disease."
"""
    
    print("="*70)
    print("EPVL CROSS-DIMENSIONAL VALIDATION REPORT")
    print("="*70)
    print()
    
    # Initialize validator
    validator = CrossDimensionalValidator(api_key=api_key)

    try:
        # Run all validations
        print("🚀 Starting comprehensive validation...\n")
        results = await validator.validate_all_dimensions(
            age=8,
            transformed_content=transformed_content,
            original_content=original_content,
            max_passes=3,
            module_name="module_1_simplification"
        )

        # Save raw results
        print("="*70)
        print("SAVING RESULTS")
        print("="*70)
        print()
        save_report(
            json.dumps(results, indent=2, ensure_ascii=False),
            f'raw_validation_{results["metadata"]["language"]}',
            'json'
        )

        # Generate synthesis and conflict matrix concurrently
        print("\n📊 Generating synthesis report and conflict matrix concurrently...")
        synthesis_task = validator.generate_cross_dimensional_synthesis(results)
        conflicts_task = validator.generate_conflict_matrix(results)

        synthesis, conflicts = await asyncio.gather(synthesis_task, conflicts_task)

        save_report(synthesis, 'synthesis_report', 'md')
        save_report(
            json.dumps(conflicts, indent=2, ensure_ascii=False),
            'conflict_matrix',
            'json'
        )
        print("   ✓ Complete\n")

        # Print synthesis to console
        print("="*70)
        print("SYNTHESIS REPORT")
        print("="*70)
        print(synthesis)
        print()

        # Print conflict summary
        print("="*70)
        print("CONFLICT SUMMARY")
        print("="*70)
        print(f"Total conflicts identified: {conflicts.get('overall_assessment', {}).get('total_conflicts', 0)}")
        print(f"Overall recommendation: {conflicts.get('overall_assessment', {}).get('recommendation', 'N/A').upper()}")
        print()

        print("✅ All reports generated successfully!")
        print(f"📁 Check the 'reports/' directory for output files")
    finally:
        # Always close the client properly
        await validator.close()


if __name__ == "__main__":
    asyncio.run(main())