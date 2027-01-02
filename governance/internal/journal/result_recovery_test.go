package journal

import (
	"bufio"
	"context"
	"fmt"
	"os"
	"os/exec"
	"strings"
	"syscall"
	"testing"
	"time"
)

func TestResultAckCrashHelper(t *testing.T) {
	if os.Getenv("GOVERNANCE_RESULT_ACK_CRASH") == "" {
		return
	}
	store, err := Open(context.Background(), os.Getenv("GOVERNANCE_TEST_DATABASE_URL"))
	if err != nil {
		panic(err)
	}
	if err := store.RecordAck(context.Background(), os.Getenv("GOVERNANCE_RESULT_ACK_AGGREGATE"), os.Getenv("GOVERNANCE_RESULT_ACK_ITEM"), os.Getenv("GOVERNANCE_RESULT_ACK_RECEIPT")); err != nil {
		panic(err)
	}
	fmt.Println("RESULT_ACK_COMMITTED_OPEN_DUTY")
	time.Sleep(time.Hour)
}

func TestRealProcessCrashAfterResultAckCommitRecoversExactDuty(t *testing.T) {
	for _, scenario := range []string{"direct", "unacked_reconciliation"} {
		t.Run(scenario, func(t *testing.T) {
			store := postgresStore(t)
			ctx := context.Background()
			itemKey := t.Name() + "::item"
			order := Order{OperationID: t.Name() + "::operation", IdempotencyKey: itemKey, ItemID: "A", ItemKey: itemKey, PlanDigest: "plan", GraphRevision: 1, SpecSHA256: "spec", ResolvedBaseDigest: "base", EventID: "order", WorkID: "work"}
			if _, err := store.SaveOrder(ctx, order); err != nil {
				t.Fatal(err)
			}
			if err := store.SetOrderState(ctx, itemKey, "admitted", order.WorkID); err != nil {
				t.Fatal(err)
			}
			result := Result{ReceiptID: t.Name() + "::receipt", OperationID: order.OperationID, ItemID: order.ItemID, WorkID: order.WorkID, ResultID: "result", Digest: "digest", EndState: "done", EventID: "event"}
			if _, err := store.SaveResult(ctx, result); err != nil {
				t.Fatal(err)
			}
			stable := itemKey + "::" + result.ReceiptID
			aggregate := "namespace::run-duty::" + stable
			ackKind, err := ResultAckRecoveryDutyKind("ack_io_unknown")
			if err != nil {
				t.Fatal(err)
			}
			if err := store.SaveVisibleDuty(ctx, aggregate, Duty{DutyID: aggregate + "::duty", OperationID: order.OperationID, Kind: ackKind, Owner: "governance-service", StableKey: stable, AvailableAt: time.Now()}); err != nil {
				t.Fatal(err)
			}
			child := exec.Command(os.Args[0], "-test.run=^TestResultAckCrashHelper$")
			child.Env = childEnv(os.Environ(), map[string]string{
				"GOVERNANCE_RESULT_ACK_CRASH":     scenario,
				"GOVERNANCE_TEST_DATABASE_URL":    store.dsn,
				"GOVERNANCE_RESULT_ACK_AGGREGATE": t.Name() + "::result",
				"GOVERNANCE_RESULT_ACK_ITEM":      order.ItemID,
				"GOVERNANCE_RESULT_ACK_RECEIPT":   result.ReceiptID,
			})
			child.SysProcAttr = &syscall.SysProcAttr{Setpgid: true}
			out, err := child.StdoutPipe()
			if err != nil {
				t.Fatal(err)
			}
			child.Stderr = os.Stderr
			if err := child.Start(); err != nil {
				t.Fatal(err)
			}
			line, err := bufio.NewReader(out).ReadString('\n')
			if err != nil || strings.TrimSpace(line) != "RESULT_ACK_COMMITTED_OPEN_DUTY" {
				killProcessGroup(t, child)
				t.Fatalf("ACK crash checkpoint=%q err=%v", line, err)
			}
			if open, err := store.OpenResultDuties(ctx, itemKey); err != nil || !open {
				killProcessGroup(t, child)
				t.Fatalf("before kill duty open=%v err=%v", open, err)
			}
			if count, err := store.psql(ctx, `SELECT count(*) FROM governance_receipt_acks WHERE aggregate_id=`+q(t.Name()+"::result")+` AND item_id=`+q(order.ItemID)+` AND receipt_id=`+q(result.ReceiptID)); err != nil || count != "1" {
				killProcessGroup(t, child)
				t.Fatalf("before kill ACK rows=%q err=%v", count, err)
			}
			killProcessGroup(t, child)
			restarted, err := Open(ctx, store.dsn)
			if err != nil {
				t.Fatal(err)
			}
			ackedAggregate := t.Name() + "::result"
			if acked, err := restarted.AckCommittedAfterResult(ctx, ackedAggregate, order.ItemID, result.ReceiptID); err != nil || !acked {
				t.Fatalf("restart ACK=%v err=%v", acked, err)
			}
			rows, err := restarted.AckedResults(ctx, ackedAggregate, itemKey)
			if scenario == "unacked_reconciliation" {
				if err != nil || len(rows) != 1 || rows[0].Result.ReceiptID != result.ReceiptID {
					t.Fatalf("reconciled ACK rows=%v err=%v", rows, err)
				}
			}
			if err := restarted.RecordAck(ctx, ackedAggregate, order.ItemID, result.ReceiptID); err != nil {
				t.Fatalf("duplicate ACK conflict: %v", err)
			}
			if err := restarted.CloseResultRecoveryDuties(ctx, aggregate, stable); err != nil {
				t.Fatal(err)
			}
			if err := restarted.CloseResultRecoveryDuties(ctx, aggregate, stable); err != nil {
				t.Fatal(err)
			}
			if open, err := restarted.OpenResultDuties(ctx, itemKey); err != nil || open {
				t.Fatalf("after recovery duty open=%v err=%v", open, err)
			}
			count, err := restarted.psql(ctx, `SELECT count(*) FROM governance_receipt_acks WHERE aggregate_id=`+q(ackedAggregate)+` AND item_id=`+q(order.ItemID)+` AND receipt_id=`+q(result.ReceiptID))
			if err != nil || count != "1" {
				t.Fatalf("restart ACK rows=%q err=%v", count, err)
			}
		})
	}
}

func TestResultRecoveryFamilyUsesExactSavedReceiptIdentities(t *testing.T) {
	store := postgresStore(t)
	ctx := context.Background()
	itemKey := t.Name() + "::item"
	order := Order{OperationID: t.Name() + "::operation", IdempotencyKey: itemKey, ItemID: "A", ItemKey: itemKey, PlanDigest: "plan", GraphRevision: 1, SpecSHA256: "spec", ResolvedBaseDigest: "base", EventID: "order-event", WorkID: "work"}
	if _, err := store.SaveOrder(ctx, order); err != nil {
		t.Fatal(err)
	}
	if err := store.SetOrderState(ctx, order.IdempotencyKey, "admitted", order.WorkID); err != nil {
		t.Fatal(err)
	}
	result := Result{ReceiptID: t.Name() + "::receipt", OperationID: order.OperationID, ItemID: order.ItemID, WorkID: order.WorkID, ResultID: "result", Digest: "digest", EndState: "failed", EventID: "result-event"}
	if _, err := store.SaveResult(ctx, result); err != nil {
		t.Fatal(err)
	}
	receiptKey := itemKey + "::" + result.ReceiptID
	outcomeKey := itemKey + "::" + order.OperationID + "::failed::" + result.ResultID + "::" + result.ReceiptID
	foreignKey := itemKey + "::foreign-receipt"
	ackKind, err := ResultAckRecoveryDutyKind("holder_generation_stale")
	if err != nil {
		t.Fatal(err)
	}
	for _, duty := range []struct {
		stable string
		kind   string
	}{
		{receiptKey, ackKind},
		{outcomeKey, "result_failed"},
		{foreignKey, "result_source_mismatch"},
		{receiptKey, "approval_required"},
	} {
		aggregate := "namespace::run-duty::" + duty.stable
		if err := store.SaveVisibleDuty(ctx, aggregate, Duty{DutyID: aggregate + "::duty::" + duty.kind, OperationID: order.OperationID, Kind: duty.kind, Owner: "governance-service", StableKey: duty.stable, AvailableAt: time.Now()}); err != nil {
			t.Fatal(err)
		}
	}
	if open, err := store.OpenResultDuties(ctx, itemKey); err != nil || !open {
		t.Fatalf("exact duties open=%v err=%v", open, err)
	}
	ackCommittedAggregate := t.Name() + "::acked"
	if _, err := store.psql(ctx, `CREATE FUNCTION fail_exact_ack() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'injected_ack_conflict'; END $$; CREATE TRIGGER fail_exact_ack BEFORE INSERT ON governance_receipt_acks FOR EACH ROW EXECUTE FUNCTION fail_exact_ack();`); err != nil {
		t.Fatal(err)
	}
	if err := store.RecordAck(ctx, ackCommittedAggregate, result.ItemID, result.ReceiptID); err == nil {
		t.Fatal("injected ACK conflict was swallowed")
	}
	if _, err := store.psql(ctx, `DROP TRIGGER fail_exact_ack ON governance_receipt_acks; DROP FUNCTION fail_exact_ack();`); err != nil {
		t.Fatal(err)
	}
	if err := store.RecordAck(ctx, ackCommittedAggregate, result.ItemID, result.ReceiptID); err != nil {
		t.Fatalf("ACK retry after conflict: %v", err)
	}
	if err := store.RecordAck(ctx, ackCommittedAggregate, result.ItemID, result.ReceiptID); err != nil {
		t.Fatalf("duplicate ACK conflict: %v", err)
	}
	ackAggregate := "namespace::run-duty::" + receiptKey
	if _, err := store.psql(ctx, `CREATE FUNCTION fail_exact_duty_close() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN IF OLD.stable_key=NEW.stable_key THEN RAISE EXCEPTION 'injected_close_failure'; END IF; RETURN NEW; END $$; CREATE TRIGGER fail_exact_duty_close BEFORE UPDATE ON governance_duties FOR EACH ROW EXECUTE FUNCTION fail_exact_duty_close();`); err != nil {
		t.Fatal(err)
	}
	if err := store.CloseResultRecoveryDuties(ctx, ackAggregate, receiptKey); err == nil {
		t.Fatal("injected exact close failure was swallowed")
	}
	if _, err := store.psql(ctx, `DROP TRIGGER fail_exact_duty_close ON governance_duties; DROP FUNCTION fail_exact_duty_close();`); err != nil {
		t.Fatal(err)
	}
	if err := store.CloseResultRecoveryDuties(ctx, ackAggregate, receiptKey); err != nil {
		t.Fatalf("exact close retry: %v", err)
	}
	foreignAggregate := "namespace::run-duty::" + foreignKey
	if err := store.CloseResultRecoveryDuties(ctx, foreignAggregate, receiptKey); err == nil {
		t.Fatal("mismatched receipt identity was accepted for close")
	}
	if _, duties, err := store.ReadProjection(ctx, foreignAggregate); err != nil || len(duties) != 1 {
		t.Fatalf("foreign duty was collateral: duties=%v err=%v", duties, err)
	}
	if _, duties, err := store.ReadProjection(ctx, ackAggregate); err != nil || len(duties) != 1 || duties[0].Kind != "approval_required" {
		t.Fatalf("exact ACK duty did not close without collateral: duties=%v err=%v", duties, err)
	}
	approvalAggregate := "namespace::run-duty::" + receiptKey
	if _, duties, err := store.ReadProjection(ctx, approvalAggregate); err != nil || len(duties) != 1 {
		t.Fatalf("non-result duty was collateral: duties=%v err=%v", duties, err)
	}
}
