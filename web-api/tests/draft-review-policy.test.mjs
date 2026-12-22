import assert from 'node:assert/strict';
import test from 'node:test';
import { evaluateDraftReviewPolicy, needsOnlyAthleteConfirmation } from '../src/lib/draft-review-policy.ts';

const name = 'DRAFT_surfer QA-FLAGGED_20261222.mp4';

test('a QA label in the name blocks when the pipeline recorded no pass for the file', () => {
  assert.equal(evaluateDraftReviewPolicy({ name }).approval_blocked, true);
  assert.equal(evaluateDraftReviewPolicy({ name, file_passed_final_qa: false }).approval_blocked, true);
});

test('a later render that passed is not held back by the label of the first one', () => {
  assert.equal(evaluateDraftReviewPolicy({ name, file_passed_final_qa: true }).approval_blocked, false);
});

test('an open re-edit task or a blocking defect still blocks a file that passed', () => {
  assert.equal(evaluateDraftReviewPolicy({ name, file_passed_final_qa: true, review_required: true }).approval_blocked, true);
  assert.equal(evaluateDraftReviewPolicy({ name, file_passed_final_qa: true, qa_gate: { defects: [{ blocking: true }] } }).approval_blocked, true);
});

// The row a real run wrote for a correct four-ride reel of one surfer.
const oneAthleteQuestion = {
  publishable: false,
  qa_evidence_recorded: true,
  qa_verdict: 'PASS',
  technical_issues: ['qualification:identity_identity_gate_kept_together_unconfirmed', 'qa_gate_review_required'],
  approval_blocked_reasons: [
    'qa_gate:IDENTITY_UNCONFIRMED: the same athlete across these sources was not independently confirmed (visual_consensus_requires_operator_review)',
    'qa_gate_review_required:MULTI_a.mp4',
    'qualification:identity_identity_gate_kept_together_unconfirmed:MULTI_a.mp4',
  ],
};

test('a reel that passed QA and only waits for "is it one athlete" can be settled by the operator', () => {
  assert.equal(needsOnlyAthleteConfirmation(oneAthleteQuestion), true);
});

test('the operator answer never covers another finding', () => {
  const change = (patch) => needsOnlyAthleteConfirmation({ ...oneAthleteQuestion, ...patch });
  assert.equal(needsOnlyAthleteConfirmation(null), false);
  assert.equal(change({ publishable: true }), false);
  assert.equal(change({ qa_verdict: 'FAIL' }), false);
  assert.equal(change({ qa_evidence_recorded: false }), false);
  assert.equal(change({ technical_issues: ['qa_gate_review_required'] }), false);
  assert.equal(change({ technical_issues: [...oneAthleteQuestion.technical_issues, 'final_qa_failed'] }), false);
  for (const reason of ['qa_gate:PRIMARY_ACTOR_UNCLEAR: x', 'qa_critical:DUPLICATE_MOMENT: x', 'review_object_replaced']) {
    assert.equal(change({ approval_blocked_reasons: [...oneAthleteQuestion.approval_blocked_reasons, reason] }), false);
  }
});

test('two rides in one video that the tracker could not connect are the same question', () => {
  const issue = 'qualification:identity_several_people_in_one_source_reel';
  const oneVideo = {
    ...oneAthleteQuestion,
    technical_issues: [issue],
    approval_blocked_reasons: [`${issue}:MULTI_a.mp4`],
  };
  assert.equal(needsOnlyAthleteConfirmation(oneVideo), true);
  // The mixed reel a real run withheld: QA saw another surfer, so an answer must not release it.
  assert.equal(needsOnlyAthleteConfirmation({ ...oneVideo, qa_verdict: 'FAIL', technical_issues: [issue, 'final_qa_failed'] }), false);
  assert.equal(needsOnlyAthleteConfirmation({
    ...oneVideo, approval_blocked_reasons: [...oneVideo.approval_blocked_reasons, 'qa_gate:IDENTITY_MISMATCH: x'],
  }), false);
});
