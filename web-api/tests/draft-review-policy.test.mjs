import assert from 'node:assert/strict';
import test from 'node:test';
import { evaluateDraftReviewPolicy } from '../src/lib/draft-review-policy.ts';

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
