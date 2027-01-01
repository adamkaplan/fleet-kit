package journal

import "testing"

// RED step-2 boundary: these vectors intentionally require the journal implementation.
func TestCompletionV3Journal01CaretakerDoneDoesNotCloseOpenItems(t *testing.T) {
	assertJournalCompletionVector(t, "01_caretaker_done_does_not_complete_open_items")
}
func TestCompletionV3Journal02NeverStartedIsEligible(t *testing.T) {
	assertJournalCompletionVector(t, "02_never_started_is_eligible")
}
func TestCompletionV3Journal03RepairSatisfiesFailedItem(t *testing.T) {
	assertJournalCompletionVector(t, "03_repair_satisfies_failed_item")
}
func TestCompletionV3Journal04NoAccessBlockIsOwned(t *testing.T) {
	assertJournalCompletionVector(t, "04_model_no_access_block_is_owned")
}
func TestCompletionV3Journal05ForbiddenBlockWordsRefused(t *testing.T) {
	assertJournalCompletionVector(t, "05_forbidden_block_words_are_refused")
}
func TestCompletionV3Journal06HolderDoesNotDuplicateOperation(t *testing.T) {
	assertJournalCompletionVector(t, "06_new_holder_does_not_duplicate_running_operation")
}
func TestCompletionV3Journal07SettlementAcceptedOnce(t *testing.T) {
	assertJournalCompletionVector(t, "07_settlement_is_accepted_once")
}
func TestCompletionV3Journal08RemovedLandingReopens(t *testing.T) {
	assertJournalCompletionVector(t, "08_removed_landing_reopens_item")
}
func TestCompletionV3Journal09JudgedNeedsAllAnswers(t *testing.T) {
	assertJournalCompletionVector(t, "09_judged_requires_all_answers_and_independent_acceptance")
}
func TestCompletionV3Journal10ResearchSelfAcceptanceRefused(t *testing.T) {
	assertJournalCompletionVector(t, "10_research_self_acceptance_refused")
}
func TestCompletionV3Journal11JudgementCannotCloseCode(t *testing.T) {
	assertJournalCompletionVector(t, "11_judgement_cannot_close_code")
}
func TestCompletionV3Journal12SecondFailureNeedsChangedFact(t *testing.T) {
	assertJournalCompletionVector(t, "12_second_failure_needs_changed_fact")
}
func TestCompletionV3Journal13OneCommonBase(t *testing.T) {
	assertJournalCompletionVector(t, "13_predecessors_need_one_common_base")
}
func TestCompletionV3Journal14BaseMoveRefusesOldDuty(t *testing.T) {
	assertJournalCompletionVector(t, "14_base_move_between_claim_and_order_refuses_only_old_duty")
}
func TestCompletionV3Journal15RolesKeepAllResults(t *testing.T) {
	assertJournalCompletionVector(t, "15_role_results_are_kept_but_count_one_delivery")
}
func TestCompletionV3Journal16InterleavedOperationsRouteExactly(t *testing.T) {
	assertJournalCompletionVector(t, "16_interleaved_results_route_by_operation_key")
}
func TestCompletionV3Journal17SameFactsDoNotRetry(t *testing.T) {
	assertJournalCompletionVector(t, "17_same_failure_with_new_job_text_and_day_is_same_fact")
}
func TestCompletionV3Journal18ChangedFactWakeIsIdempotent(t *testing.T) {
	assertJournalCompletionVector(t, "18_changed_fact_and_duplicate_wake_yields_one_attempt")
}
