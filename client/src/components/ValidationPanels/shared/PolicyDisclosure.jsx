import { useState } from 'react';
import '../styles/PolicyDisclosure.css';

/**
 * Collapsible disclosure row that lists the policy rules a flag violates.
 *
 * Shape of each entry in `policies`:
 *   { rule_id, rule_name, rule_description, source_principle, policy_id, policy_name }
 *
 * Hidden entirely when `policies` is empty — callers don't need to guard.
 * Rules are grouped by parent policy (policy_name), then by source_principle
 * within each policy.
 */
export default function PolicyDisclosure({ policies, theme = 'light' }) {
  const [isOpen, setIsOpen] = useState(false);

  if (!policies || policies.length === 0) return null;

  const count = policies.length;
  const label = `${count} ${count === 1 ? 'policy' : 'policies'} violated`;

  // Group by policy_name (preserves insertion order from the backend)
  const byPolicy = new Map();
  for (const p of policies) {
    const key = p.policy_name || p.policy_id || 'Unknown policy';
    if (!byPolicy.has(key)) byPolicy.set(key, []);
    byPolicy.get(key).push(p);
  }

  return (
    <div className={`policy-disclosure ${theme}`} onClick={(e) => e.stopPropagation()}>
      <button
        type="button"
        className={`policy-disclosure-toggle ${theme}`}
        onClick={() => setIsOpen((v) => !v)}
        aria-expanded={isOpen}
      >
        <span className="policy-disclosure-icon">ⓘ</span>
        <span className="policy-disclosure-label">{label}</span>
        <span className={`policy-disclosure-chevron ${isOpen ? 'open' : ''}`}>▸</span>
      </button>

      {isOpen && (
        <div className={`policy-disclosure-body ${theme}`}>
          {[...byPolicy.entries()].map(([policyName, rules]) => {
            const byPrinciple = new Map();
            for (const r of rules) {
              const key = r.source_principle || '';
              if (!byPrinciple.has(key)) byPrinciple.set(key, []);
              byPrinciple.get(key).push(r);
            }

            return (
              <div key={policyName} className={`policy-group ${theme}`}>
                <div className={`policy-group-name ${theme}`}>{policyName}</div>
                {[...byPrinciple.entries()].map(([principle, subRules]) => (
                  <div key={principle || 'no-principle'} className="policy-principle-block">
                    {principle && (
                      <div className={`policy-principle-name ${theme}`}>{principle}</div>
                    )}
                    {subRules.map((r) => (
                      <div key={r.rule_id} className={`policy-rule-entry ${theme}`}>
                        <div className={`policy-rule-title ${theme}`}>
                          {r.rule_name}
                        </div>
                        {r.rule_description && (
                          <div className={`policy-rule-description ${theme}`}>
                            {r.rule_description}
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                ))}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
