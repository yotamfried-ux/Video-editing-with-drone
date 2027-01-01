import assert from 'node:assert/strict';
import test from 'node:test';
import { evaluateDraftReviewPolicy, operatorQuestions } from '../src/lib/draft-review-policy.ts';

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
  assert.deepEqual(operatorQuestions(oneAthleteQuestion), ['same_athlete']);
});

test('the operator answer never covers another finding', () => {
  const change = (patch) => operatorQuestions({ ...oneAthleteQuestion, ...patch });
  assert.deepEqual(operatorQuestions(null), []);
  assert.deepEqual(change({ publishable: true }), []);
  assert.deepEqual(change({ qa_verdict: 'FAIL' }), []);
  assert.deepEqual(change({ qa_evidence_recorded: false }), []);
  assert.deepEqual(change({ technical_issues: ['qa_gate_review_required'] }), []);
  assert.deepEqual(change({ technical_issues: [...oneAthleteQuestion.technical_issues, 'final_qa_failed'] }), []);
  for (const reason of ['qa_gate:PRIMARY_ACTOR_UNCLEAR: x', 'qa_critical:DUPLICATE_MOMENT: x', 'review_object_replaced']) {
    assert.deepEqual(change({ approval_blocked_reasons: [...oneAthleteQuestion.approval_blocked_reasons, reason] }), []);
  }
});

test('two rides in one video that the tracker could not connect are the same question', () => {
  const issue = 'qualification:identity_several_people_in_one_source_reel';
  const oneVideo = {
    ...oneAthleteQuestion,
    technical_issues: [issue],
    approval_blocked_reasons: [`${issue}:MULTI_a.mp4`],
  };
  assert.deepEqual(operatorQuestions(oneVideo), ['same_athlete']);
  // The mixed reel a real run withheld: QA saw another surfer, so an answer must not release it.
  assert.deepEqual(operatorQuestions({ ...oneVideo, qa_verdict: 'FAIL', technical_issues: [issue, 'final_qa_failed'] }), []);
  assert.deepEqual(operatorQuestions({
    ...oneVideo, approval_blocked_reasons: [...oneVideo.approval_blocked_reasons, 'qa_gate:IDENTITY_MISMATCH: x'],
  }), []);
});

test('a ride in which the tracker lost the athlete and found someone again is the same question', () => {
  // The row a real run wrote for a correct reel of a parent and child on one board.
  const issue = 'qualification:track_gap_identity_continuity_unproven:ev2_1';
  const gap = { ...oneAthleteQuestion, technical_issues: [issue], approval_blocked_reasons: [`${issue}:MULTI_a.mp4`] };
  assert.deepEqual(operatorQuestions(gap), ['same_athlete']);
  assert.deepEqual(operatorQuestions({ ...gap, qa_verdict: 'FAIL' }), []);
});

test('a correct ride the tracker lost for a moment can be settled by the operator', () => {
  // The rows a real run wrote for correct reels of clips 0220 and 0225.
  const lead = 'qualification:lead_before_verified_actor';
  const evidence = (issues) => ({
    ...oneAthleteQuestion, technical_issues: issues.map((issue) => `${issue}:ev2_1`),
    approval_blocked_reasons: issues.map((issue) => `${issue}:ev2_1:MULTI_a.mp4`),
  });
  assert.deepEqual(operatorQuestions(evidence([lead])), ['footage']);
  assert.deepEqual(operatorQuestions(evidence([lead, 'qualification:action_uncertain'])), ['footage']);
  // Measured not to be a ride, or refused by final QA: no answer releases it.
  assert.deepEqual(operatorQuestions(evidence([lead, 'qualification:action_invalid_action'])), []);
  assert.deepEqual(operatorQuestions({ ...evidence([lead]), qa_verdict: 'FAIL' }), []);
  // The QA gate stopped it for a reason of its own (0232: cut before the ride ended).
  const gated = evidence([lead]);
  gated.technical_issues.push('qa_gate_review_required');
  assert.deepEqual(operatorQuestions(gated), []);
});

test('a reel can have both questions, and both are asked', () => {
  const extra = 'qualification:tail_beyond_verified_actor:ev2_1';
  assert.deepEqual(operatorQuestions({
    ...oneAthleteQuestion,
    technical_issues: [...oneAthleteQuestion.technical_issues, extra],
    approval_blocked_reasons: [...oneAthleteQuestion.approval_blocked_reasons, `${extra}:MULTI_a.mp4`],
  }), ['same_athlete', 'footage']);
});
