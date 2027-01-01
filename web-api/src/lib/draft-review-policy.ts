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

/** What only a person who watched the reel can settle: the pipeline is not sure, and QA found nothing wrong. */
export type OperatorQuestion = 'same_athlete' | 'footage';

// Exact issue, or the issue with the event it is about: `<issue>:<event_uid>`.
const QUESTION_ISSUES: Record<OperatorQuestion, string[]> = {
  // Clips from different videos, several rides in one video that the tracker could not connect, and a ride in which the
  // tracker lost the athlete for a moment and found someone again.
  same_athlete: [
    'qualification:identity_identity_gate_kept_together_unconfirmed',
    'qualification:identity_several_people_in_one_source_reel',
    'qualification:track_gap_identity_continuity_unproven',
  ],
  // The tracker lost the athlete for part of the clip, or could not measure whether they are really riding.
  footage: [
    'qualification:action_uncertain',
    'qualification:lead_before_verified_actor',
    'qualification:tail_beyond_verified_actor',
    'qualification:tail_after_actor_lost_to_recording_end',
  ],
};

const isAbout = (text: string, issue: string) => text === issue || text.startsWith(`${issue}:`);
const questionOf = (text: string) => (Object.keys(QUESTION_ISSUES) as OperatorQuestion[])
  .find((question) => QUESTION_ISSUES[question].some((issue) => isAbout(text, issue)));

/**
 * The questions a person has to answer before this reel may be sold, or none when watching it cannot settle it: final QA
 * did not pass, or something else is open. The pipeline never answers them by itself (it once matched two different
 * surfers).
 */
export function operatorQuestions(evidence: PublishabilityEvidence | null | undefined): OperatorQuestion[] {
  if (!evidence || evidence.publishable || !evidence.qa_evidence_recorded || evidence.qa_verdict !== 'PASS') return [];
  const asked = evidence.technical_issues.map(questionOf);
  if (!evidence.technical_issues.every((issue, i) => asked[i] || issue === 'qa_gate_review_required')) return [];
  const questions = (Object.keys(QUESTION_ISSUES) as OperatorQuestion[]).filter((question) => asked.includes(question));
  const settled = evidence.approval_blocked_reasons.every((reason) => (
    questionOf(reason)
      || (questions.includes('same_athlete') && reason.startsWith('qa_gate:IDENTITY_UNCONFIRMED:'))
      || (questions.includes('same_athlete') && reason.startsWith('qa_gate_review_required:'))
      // Notes that final QA itself did not count against the reel.
      || reason.startsWith('qa_minor:')
      || reason.startsWith('qa_info:')
  ));
  // The QA gate asks for a review for its own reasons too; only the open athlete question explains that by itself.
  if (evidence.technical_issues.includes('qa_gate_review_required') && !questions.includes('same_athlete')) return [];
  return settled ? questions : [];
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
