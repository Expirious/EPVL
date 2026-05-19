import yaml

def parse_policy(yaml_file_path, dimension="developmental_appropriateness"):
    """Parse UNESCO policy YAML file and extract rules for the specified dimension to JSON format"""
    with open(yaml_file_path, 'r', encoding='utf-8') as file:
        policy_data = yaml.safe_load(file)

    if policy_data is None:
        print(f"Warning: Could not parse YAML file {yaml_file_path}")
        return []

    parsed_rules = []

    # Find the specified dimension
    for dim in policy_data.get('dimensions', []):
        if dim.get('dimension') == dimension:
            # Extract rules from this dimension
            for rule in dim.get('rules', []):
                parsed_rule = {
                    "id": rule.get('id'),
                    "name": rule.get('name'),
                    "description": (rule.get('description') or '').strip(),
                    "source_principle": rule.get('source_principle'),
                    "dimension": dimension,
                    "applies_to_ages": rule.get('applies_to_ages', []),
                    "type": rule.get('type'),
                    "params": rule.get('params', {}),
                    "flag_label": rule.get('action', '').replace('flag:', '') if rule.get('action', '').startswith('flag:') else rule.get('action'),
                    "severity": rule.get('severity'),
                    "rationale": rule.get('rationale'),
                    "origin": {
                        "kind": "policy",
                        "policy_id": policy_data.get('policy_id'),
                        "version": policy_data.get('version'),
                        "rule_id": rule.get('id')
                    }
                }
                parsed_rules.append(parsed_rule)

    return parsed_rules


def parse_policies_directory(policies_dir=None, dimension="developmental_appropriateness"):
    """Parse all YAML files in the policies directory and extract the exact rules"""
    import os

    all_rules = []

    # If no path provided, auto-detect based on context
    if policies_dir is None:
        current_file_dir = os.path.dirname(os.path.abspath(__file__))

        # Check if running from Server/ (Flask app) - policies would be at ./policies
        if os.path.exists(os.path.join(os.getcwd(), 'policies')):
            policies_dir = './policies'
        # Otherwise running from Server/dimensions/ - policies at ../../policies
        else:
            policies_dir = os.path.join(current_file_dir, '..', '..', 'policies')

    # Debug: print current working directory and absolute path
    abs_path = os.path.abspath(policies_dir)
    print(f"[Policy Loader] Looking for policies in: {abs_path}")
    print(f"[Policy Loader] Current working directory: {os.getcwd()}")

    if not os.path.exists(policies_dir):
        print(f"Warning: Policies directory '{policies_dir}' does not exist")
        return []

    for filename in os.listdir(policies_dir):
        if filename.endswith('.yaml') or filename.endswith('.yml'):
            file_path = os.path.join(policies_dir, filename)
            print(f"Parsing policy file: {filename}")
            rules = parse_policy(file_path, dimension=dimension)
            print(f"  Found {len(rules)} rules for dimension '{dimension}'")
            all_rules.extend(rules)

    print(f"[Policy Loader] Total rules loaded: {len(all_rules)}")

    # Debug: Print loaded policies summary
    if all_rules:
        print(f"\n[DEBUG] Loaded {len(all_rules)} policy rules:")
        for policy in all_rules[:3]:  # Show first 3 as sample
            print(f"  - ID: {policy.get('id')}, Type: {policy.get('type')}, Severity: {policy.get('severity')}")
        if len(all_rules) > 3:
            print(f"  ... and {len(all_rules) - 3} more")
    else:
        print("\n[DEBUG] No policies loaded - will use default validation")

    return all_rules