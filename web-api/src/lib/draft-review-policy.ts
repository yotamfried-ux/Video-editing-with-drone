export type DraftReviewPolicyInput = {
  name?: string | null;
  /** The pipeline recorded a pass for exactly this file. A draft keeps its first name, so a QA label in the name may
   *  describe an earlier render and only counts when there is no such record. */
  file_passed_final_qa?: boolean;
  review_required?: boolean | null;
  qa_review_required?: boolean | null;
  qa_gate?: Record<string, unknown> | null;
  diagnostic_artifact?: Record<string, unknown> | null;
  approval_blocked_reasons?: unknown;
};

type PublishabilityEvidence = {
  publishable: boolean;
  qa_evidence_recorded: boolean;
  qa_verdict: string | null;
  technical_issues: string[];
  approval_blocked_reasons: string[];
};

// The same open question in two situations: clips from different videos, and several rides in one video that the
// tracker could not connect.
const SAME_ATHLETE_ISSUES = [
  'qualification:identity_identity_gate_kept_together_unconfirmed',
  'qualification:identity_several_people_in_one_source_reel',
];
const isSameAthleteIssue = (issue: string) => SAME_ATHLETE_ISSUES.includes(issue);

/**
 * True when final QA passed and the one open question is whether every clip shows the same athlete. The pipeline never
 * answers that by itself for clips it could not connect (it once matched two different surfers), so a person who
 * watched the reel does. Any other finding keeps the reel blocked.
 */
export function needsOnlyAthleteConfirmation(evidence: PublishabilityEvidence | null | undefined): boolean {
  if (!evidence || evidence.publishable || !evidence.qa_evidence_recorded || evidence.qa_verdict !== 'PASS') return false;
  const issues = evidence.technical_issues;
  if (!issues.some(isSameAthleteIssue)) return false;
  if (!issues.every((issue) => isSameAthleteIssue(issue) || issue === 'qa_gate_review_required')) return false;
  return evidence.approval_blocked_reasons.every((reason) => (
    reason.startsWith('qa_gate:IDENTITY_UNCONFIRMED:')
      || reason.startsWith('qa_gate_review_required:')
      || SAME_ATHLETE_ISSUES.some((issue) => reason.startsWith(`${issue}:`))
      // Notes that final QA itself did not count against the reel.
      || reason.startsWith('qa_minor:')
      || reason.startsWith('qa_info:')
  ));
}

export type DraftReviewPolicy = {
  review_required: boolean;
  approval_blocked: boolean;
  approval_blocked_reasons: string[];
  approval_policy_version: 'qa-review-gate-v1';
};

function asRecord(value: unknown): Record<string, unknown> | null {
  return value && typeof value === 'object' && !Array.isArray(value) ? value as Record<string, unknown> : null;
}

function hasBlockingDefect(defects: unknown): boolean {
  return Array.isArray(defects) && defects.some((item) => {
    const d = asRecord(item);
    if (!d) return false;
    return d.blocking === true || String(d.severity ?? '').toLowerCase() === 'critical';
  });
}

function collectExistingReasons(value: unknown): string[] {
  if (!Array.isArray(value)) return [];
  return value.map((item) => String(item).trim()).filter(Boolean);
}

export function evaluateDraftReviewPolicy(input: DraftReviewPolicyInput): DraftReviewPolicy {
  const reasons: string[] = [];
  const name = String(input.name ?? '');
  const upperName = name.toUpperCase();
  const qaGate = asRecord(input.qa_gate);
  const artifact = asRecord(input.diagnostic_artifact);
  const artifactQa = asRecord(artifact?.qa);

  if (!input.file_passed_final_qa && (upperName.includes('QA-FLAGGED') || upperName.includes('QA-BLOCKED'))) {
    reasons.push('Draft is marked by QA and must be sent to re-edit or manually reviewed before approval.');
  }
  if (input.review_required === true || input.qa_review_required === true) {
    reasons.push('Draft metadata requires operator review before approval.');
  }
  if (qaGate?.qa_review_required === true || artifactQa?.qa_review_required === true) {
    reasons.push('QA gate requires review before approval.');
  }
  if (String(qaGate?.final_verdict ?? artifactQa?.final_verdict ?? '').toUpperCase() === 'FAIL') {
    reasons.push('QA final verdict is FAIL.');
  }
  if (hasBlockingDefect(qaGate?.defects) || hasBlockingDefect(artifactQa?.defects)) {
    reasons.push('Draft has blocking QA defects.');
  }
  for (const existing of collectExistingReasons(input.approval_blocked_reasons)) {
    reasons.push(existing);
  }

  const unique = [...new Set(reasons)];
  return {
    review_required: unique.length > 0,
    approval_blocked: unique.length > 0,
    approval_blocked_reasons: unique,
    approval_policy_version: 'qa-review-gate-v1',
  };
}
