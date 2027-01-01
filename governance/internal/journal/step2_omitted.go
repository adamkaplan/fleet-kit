package journal

import (
	"context"
	"errors"
	"time"
)

// The step-1b slice intentionally leaves the step-2 journal service unimplemented.
// This surface keeps fixed tests compilable and fails at the missing implementation boundary.
var (
	ErrDigestConflict   = errors.New("step-2 journal omitted: digest conflict")
	ErrOrderConflict    = errors.New("step-2 journal omitted: order conflict")
	ErrResultConflict   = errors.New("step-2 journal omitted: result conflict")
	ErrRevisionConflict = errors.New("step-2 journal omitted: revision conflict")
)

type Store struct{}

func Open(context.Context, string) (*Store, error) { return nil, errors.New("step-2 journal omitted") }
func (*Store) Close() error                        { return nil }

type Claim struct {
	ItemKey, ItemID, PlanDigest, HolderID string
	GraphRevision, HolderGen              int
	OperationID                           string
}
type ClaimResult struct {
	Granted, Takeover bool
	HolderGen         int
	Err               error
}

func (*Store) SaveClaim(context.Context, Claim) (ClaimResult, error) {
	return ClaimResult{}, errors.New("step-2 journal omitted")
}
func (*Store) ActiveClaim(context.Context, string) (ClaimResult, error) {
	return ClaimResult{}, errors.New("step-2 journal omitted")
}

type Order struct {
	OperationID, IdempotencyKey, ItemID, ItemKey, PlanDigest, SpecSHA256, ResolvedBaseDigest, EventID string
	GraphRevision, ExpectedRev                                                                        int
}
type OrderResult struct {
	Inserted, Idempotent bool
	OperationID          string
}

func (*Store) SaveOrder(context.Context, Order) (OrderResult, error) {
	return OrderResult{}, errors.New("step-2 journal omitted")
}
func (*Store) CountOrders(context.Context, string) (int, error) {
	return 0, errors.New("step-2 journal omitted")
}

type Result struct {
	ReceiptID, OperationID, ItemID, WorkID, ResultID, Digest, EndState, EventID string
	ProofSatisfied                                                              bool
	ExpectedRev                                                                 int
}
type ResultOutcome struct{ Inserted, Idempotent, ProofSatisfied bool }

func (*Store) SaveResult(context.Context, Result) (ResultOutcome, error) {
	return ResultOutcome{}, errors.New("step-2 journal omitted")
}

type Duty struct {
	DutyID, OperationID, Kind string
	AvailableAt               time.Time
}
type Transition struct {
	EventID, AggregateID, FactKey string
	ExpectedRevision              int
	Fact                          []byte
	NextDuty                      *Duty
}

func (*Store) ApplyTransition(context.Context, Transition) (int, error) {
	return 0, errors.New("step-2 journal omitted")
}
func (*Store) ReadProjection(context.Context, string) ([][]byte, []Duty, error) {
	return nil, nil, errors.New("step-2 journal omitted")
}
func (*Store) ResultIDsByItem(context.Context, string) (map[string][]string, error) {
	return nil, errors.New("step-2 journal omitted")
}
func (*Store) ResultSaveCount(context.Context, string, string) (int, error) {
	return 0, errors.New("step-2 journal omitted")
}
func (*Store) AckCommittedAfterResult(context.Context, string, string) (bool, error) {
	return false, errors.New("step-2 journal omitted")
}
