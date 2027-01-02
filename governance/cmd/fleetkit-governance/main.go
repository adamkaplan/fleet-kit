package main

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"os/signal"
	"path/filepath"
	"reflect"
	"strings"
	"syscall"
	"time"

	"example.com/acme-org/fleet-kit/governance/internal/delivery"
	"example.com/acme-org/fleet-kit/governance/internal/journal"
	"example.com/acme-org/fleet-kit/governance/internal/kernel"
	"example.com/acme-org/fleet-kit/governance/internal/service"
)

type savedRunConfig struct {
	Options       service.Options    `json:"options"`
	Initiative    service.Initiative `json:"initiative"`
	DutyAggregate string             `json:"duty_aggregate"`
	MaxTicks      int                `json:"max_ticks"`
	PollSeconds   int                `json:"poll_seconds"`
}

type fileResults struct{ path string }

func (f fileResults) read() ([]service.ResultRecord, error) {
	var records []service.ResultRecord
	if err := readJSON(f.path, &records); err != nil {
		return nil, err
	}
	return records, nil
}

func (f fileResults) Result(_ context.Context, order journal.Order) (service.ResultRecord, error) {
	records, err := f.read()
	if err != nil {
		return service.ResultRecord{}, err
	}
	for i := range records {
		record := records[i]
		if record.State == service.ResultStateResult || record.State == "" {
			if record.Result.OperationID == order.OperationID && record.Result.ItemID == order.ItemID && record.Result.WorkID == order.WorkID {
				return record, nil
			}
		}
	}
	// A terminal for another operation is valid history. Only the exact
	// operation/item with a different work proves a source mismatch.
	for _, record := range records {
		if record.Result.OperationID == order.OperationID && record.Result.ItemID == order.ItemID && record.Result.WorkID != order.WorkID && (record.State == service.ResultStateResult || record.State == "") {
			return service.ResultRecord{}, fmt.Errorf("result_source_mismatch: saved terminal for item %s does not match work", order.ItemID)
		}
	}
	for i := range records {
		record := records[i]
		if record.State == service.ResultStateRunning && record.Result.OperationID == order.OperationID && record.Result.ItemID == order.ItemID && record.Result.WorkID == order.WorkID {
			return record, nil
		}
		// A running source record without exact operation/work cannot be
		// attributed to this order; absence remains a normal running poll.
	}
	return service.ResultRecord{State: service.ResultStateRunning, ItemID: order.ItemID}, nil
}
func (f fileResults) Rehydrate(_ context.Context, saved journal.Result) (service.ResultRecord, error) {
	records, err := f.read()
	if err != nil {
		return service.ResultRecord{}, err
	}
	for _, record := range records {
		if record.Result == saved {
			return record, nil
		}
	}
	return service.ResultRecord{}, fmt.Errorf("saved result %s is unavailable", saved.ReceiptID)
}

func main() {
	if len(os.Args) != 2 {
		fmt.Fprintln(os.Stderr, "unknown command or subcommand")
		os.Exit(2)
	}
	var err error
	switch os.Args[1] {
	case "run":
		err = run()
	case "caretaker-launch":
		err = caretakerLaunch()
	default:
		fmt.Fprintln(os.Stderr, "unknown command or subcommand")
		os.Exit(2)
	}
	if err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}

func caretakerLaunch() error {
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	type completed struct {
		out kernel.CaretakerLaunchResult
		err error
	}
	done := make(chan completed, 1)
	go func() {
		out, err := caretakerLaunchBounded(ctx)
		done <- completed{out: out, err: err}
	}()
	select {
	case result := <-done:
		if result.err != nil {
			// A refusal is an exact kernel decision, not a generic backend
			// failure. Report that closed non-launch shape while retaining a
			// failing command status. No backend error body is exposed.
			if result.out.Decision != "" {
				if err := json.NewEncoder(os.Stdout).Encode(result.out); err != nil {
					return errors.New("caretaker launch decision output failed")
				}
				return errors.New("caretaker launch refused")
			}
			return errors.New("caretaker launch failed")
		}
		return json.NewEncoder(os.Stdout).Encode(result.out)
	case <-ctx.Done():
		// The worker may be blocked in the kernel's line read. Returning here
		// lets the short-lived command exit; it never leaks a body on stdout.
		return errors.New("caretaker launch deadline exceeded")
	}
}

func caretakerLaunchBounded(ctx context.Context) (kernel.CaretakerLaunchResult, error) {
	requestPath := os.Getenv("GOVERNANCE_CARETAKER_REQUEST_FILE")
	kernelPath := os.Getenv("GOVERNANCE_KERNEL")
	databaseURL := os.Getenv("GOVERNANCE_DATABASE_URL")
	namespace := os.Getenv("GOVERNANCE_CARETAKER_NAMESPACE")
	actorContextPath := os.Getenv("GOVERNANCE_CARETAKER_ACTOR_CONTEXT_FILE")
	if requestPath == "" || kernelPath == "" || databaseURL == "" || namespace == "" {
		return kernel.CaretakerLaunchResult{}, errors.New("caretaker launch requires exact production configuration")
	}
	var request service.LaunchRequest
	if err := readStrictJSON(requestPath, &request); err != nil {
		return kernel.CaretakerLaunchResult{}, fmt.Errorf("read caretaker request: %w", err)
	}
	store, err := journal.Open(ctx, databaseURL)
	if err != nil {
		return kernel.CaretakerLaunchResult{}, err
	}
	defer store.Close()
	actor, err := readCaretakerActorContext(actorContextPath)
	if err != nil {
		return kernel.CaretakerLaunchResult{}, service.OpenCaretakerActorContextDuty(ctx, store, namespace, request.PermissionID, request.RequestKey, err)
	}
	actor.Identity.Namespace = namespace
	if err := service.ValidateCaretakerLaunchActorContext(ctx, store, namespace, request, actor); err != nil {
		return kernel.CaretakerLaunchResult{}, service.OpenCaretakerActorContextDuty(ctx, store, namespace, request.PermissionID, request.RequestKey, err)
	}
	request.ActorContext = actor
	kc, err := kernel.NewClientContext(ctx, kernelPath)
	if err != nil {
		return kernel.CaretakerLaunchResult{}, err
	}
	defer kc.Close()
	caretaker, err := service.NewCaretakerService(kc, store, namespace)
	if err != nil {
		return kernel.CaretakerLaunchResult{}, err
	}
	out, launchErr := caretaker.Launch(ctx, request)
	if launchErr != nil && ctx.Err() != nil && out.Decision == "" {
		// The launch context may be canceled while service recovery attempts
		// to persist the duty. Use one independent, bounded journal call so a
		// pre-commit deadline is still visible and retryable.
		recoveryCtx, cancel := context.WithTimeout(context.Background(), 2*time.Second)
		defer cancel()
		stable := request.RequestKey
		aggregate := namespace + "::caretaker-duty::" + stable
		_ = store.SaveVisibleDuty(recoveryCtx, aggregate, journal.Duty{DutyID: aggregate + "::visible", OperationID: request.OperationID, Kind: "kernel_unavailable", Owner: "caretaker-service", StableKey: stable, AvailableAt: time.Now()})
	}
	return out, launchErr
}

func run() error {
	statePath := os.Getenv("GOVERNANCE_STATE_FILE")
	resultsPath := os.Getenv("GOVERNANCE_RESULTS_FILE")
	kernelPath := os.Getenv("GOVERNANCE_KERNEL")
	databaseURL := os.Getenv("GOVERNANCE_DATABASE_URL")
	recipientSocket := os.Getenv("GOVERNANCE_RECIPIENT_SOCKET")
	eventsPath := os.Getenv("GOVERNANCE_EVENTS_FILE")
	if statePath == "" || resultsPath == "" || eventsPath == "" || kernelPath == "" || databaseURL == "" || recipientSocket == "" {
		return errors.New("production run requires GOVERNANCE_STATE_FILE, GOVERNANCE_RESULTS_FILE, GOVERNANCE_EVENTS_FILE, GOVERNANCE_KERNEL, GOVERNANCE_DATABASE_URL and GOVERNANCE_RECIPIENT_SOCKET")
	}
	var saved savedRunConfig
	if err := readJSON(statePath, &saved); err != nil {
		return fmt.Errorf("read saved state: %w", err)
	}
	saved.Options.KernelPath = kernelPath
	saved.Options.DatabaseURL = databaseURL
	saved.Options.RecipientSocket = recipientSocket
	if saved.Options.HolderID == "" || saved.Options.ActiveHolderID == "" {
		return errors.New("saved state is missing exact holder records")
	}
	// Validate the source once. Result reads below remain live so a later
	// terminal arrival is observed without restarting the production process.
	if _, err := (fileResults{path: resultsPath}).read(); err != nil {
		return fmt.Errorf("read saved results: %w", err)
	}
	if saved.DutyAggregate == "" {
		return errors.New("saved state is missing duty aggregate")
	}
	if saved.PollSeconds < 1 {
		return errors.New("saved state poll_seconds must be at least 1")
	}
	if _, err := (fileEvents{path: eventsPath}).read(); err != nil {
		return fmt.Errorf("read event source: %w", err)
	}
	outbox := &delivery.Outbox{Timeout: 10 * time.Second, Namespace: saved.Options.Namespace, DutyOwner: "governance-service", RecipientSocket: recipientSocket}
	// The journal owned by Run is also required for the outbox. It is supplied
	// through an adapter after the shared loop opens its exact store.
	recipient := &configuredRecipient{outbox: outbox, socket: recipientSocket}
	ctx, cancel := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer cancel()
	return service.Run(ctx, service.Config{Options: saved.Options, Initiative: saved.Initiative, PollInterval: time.Duration(saved.PollSeconds) * time.Second, DutyAggregate: saved.DutyAggregate}, service.Sources{Recipient: recipient, Results: fileResults{path: resultsPath}, Events: fileEvents{path: eventsPath}})
}

type fileEvents struct{ path string }

func (f fileEvents) read() ([]service.DecisionEvent, error) {
	var events []service.DecisionEvent
	if err := readJSON(f.path, &events); err != nil {
		return nil, err
	}
	return events, nil
}
func (f fileEvents) Events(_ context.Context, _ service.Initiative) ([]service.DecisionEvent, error) {
	return f.read()
}

type configuredRecipient struct {
	outbox *delivery.Outbox
	socket string
}

func (r *configuredRecipient) SetJournal(store *journal.Store) { r.outbox.Store = store }
func (r *configuredRecipient) SetRecheck(check func(context.Context, journal.Order, string) error) {
	r.outbox.Recheck = check
}
func (r *configuredRecipient) Deliver(ctx context.Context, order journal.Order) (string, error) {
	if r.outbox.Store == nil {
		return "", errors.New("recipient journal is not attached")
	}
	return r.outbox.Deliver(ctx, order)
}

func readCaretakerActorContext(path string) (service.CaretakerActorContext, error) {
	var actor service.CaretakerActorContext
	if path == "" {
		return actor, errors.New("caretaker actor context is unavailable")
	}
	info, err := os.Lstat(path)
	if err != nil {
		return actor, fmt.Errorf("caretaker actor context unavailable: %w", err)
	}
	if !info.Mode().IsRegular() || info.Mode()&os.ModeSymlink != 0 {
		return actor, errors.New("caretaker actor context must be a regular file")
	}
	if info.Mode().Perm()&0o077 != 0 || info.Mode().Perm()&0o600 == 0 {
		return actor, errors.New("caretaker actor context must be owner-only")
	}
	stat, ok := info.Sys().(*syscall.Stat_t)
	if !ok || int(stat.Uid) != os.Geteuid() {
		return actor, errors.New("caretaker actor context has a different owner")
	}
	if err := readStrictJSON(path, &actor); err != nil {
		return service.CaretakerActorContext{}, fmt.Errorf("caretaker actor context malformed: %w", err)
	}
	if actor.OperationID == "" || actor.Namespace == "" || actor.Identity.Tenant == "" || actor.Identity.Environment == "" || actor.Identity.Repo == "" || actor.HolderID == "" || actor.HolderGeneration < 1 {
		return service.CaretakerActorContext{}, errors.New("caretaker actor context is incomplete")
	}
	return actor, nil
}

func readStrictJSON(path string, value any) error { return readProductionJSON(path, value, true) }

func readProductionJSON(path string, value any, exact bool) error {
	clean, err := filepath.Abs(path)
	if err != nil {
		return err
	}
	const maxProductionJSON = 1 << 20
	f, err := os.Open(clean)
	if err != nil {
		return err
	}
	defer f.Close()
	// Read one byte beyond the closed production limit, so excess is rejected
	// before the decoder can allocate objects from the suffix.
	raw, err := io.ReadAll(io.LimitReader(f, maxProductionJSON+1))
	if err != nil {
		return err
	}
	if len(raw) > maxProductionJSON {
		return errors.New("production JSON exceeds 1 MiB")
	}
	if bytes.Equal(bytes.TrimSpace(raw), []byte("null")) {
		return errors.New("production JSON is null")
	}
	if err := rejectDuplicateJSON(raw); err != nil {
		return err
	}
	if exact {
		if err := rejectJSONNulls(raw); err != nil {
			return err
		}
		if typ := reflect.TypeOf(value); typ.Kind() == reflect.Pointer {
			if err := exactProductionShape(raw, typ.Elem()); err != nil {
				return err
			}
		}
	}
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.DisallowUnknownFields()
	if err := dec.Decode(value); err != nil {
		return err
	}
	var extra any
	if err := dec.Decode(&extra); err != io.EOF {
		if err == nil {
			return errors.New("trailing JSON")
		}
		return err
	}
	return nil
}

func rejectDuplicateJSON(raw []byte) error {
	dec := json.NewDecoder(bytes.NewReader(raw))
	var walk func(int) error
	walk = func(depth int) error {
		if depth > 64 {
			return errors.New("production JSON exceeds depth limit")
		}
		token, err := dec.Token()
		if err != nil {
			return err
		}
		delim, ok := token.(json.Delim)
		if !ok {
			return nil
		}
		switch delim {
		case '{':
			seen := map[string]bool{}
			for dec.More() {
				member, err := dec.Token()
				if err != nil {
					return err
				}
				name, ok := member.(string)
				if !ok {
					return errors.New("JSON member is not a string")
				}
				if seen[name] {
					return fmt.Errorf("duplicate JSON member %q", name)
				}
				seen[name] = true
				if err := walk(depth + 1); err != nil {
					return err
				}
			}
			_, err = dec.Token()
			return err
		case '[':
			for dec.More() {
				if err := walk(depth + 1); err != nil {
					return err
				}
			}
			_, err = dec.Token()
			return err
		default:
			return errors.New("unexpected JSON delimiter")
		}
	}
	if err := walk(0); err != nil {
		return err
	}
	var trailing any
	if err := dec.Decode(&trailing); err != io.EOF {
		if err == nil {
			return errors.New("trailing JSON")
		}
		return err
	}
	return nil
}

func rejectJSONNulls(raw []byte) error {
	var value any
	if err := json.Unmarshal(raw, &value); err != nil {
		return err
	}
	var walk func(any) error
	walk = func(current any) error {
		if current == nil {
			return errors.New("production JSON contains null")
		}
		switch values := current.(type) {
		case []any:
			for _, member := range values {
				if err := walk(member); err != nil {
					return err
				}
			}
		case map[string]any:
			for _, member := range values {
				if err := walk(member); err != nil {
					return err
				}
			}
		}
		return nil
	}
	return walk(value)
}

func exactProductionShape(raw []byte, typ reflect.Type) error {
	for typ.Kind() == reflect.Pointer {
		typ = typ.Elem()
	}
	if typ.Kind() != reflect.Struct {
		return nil
	}
	var object map[string]json.RawMessage
	if err := json.Unmarshal(raw, &object); err != nil {
		return err
	}
	if object == nil {
		return errors.New("production JSON is not an object")
	}
	fields := make(map[string]reflect.Type, typ.NumField())
	for i := 0; i < typ.NumField(); i++ {
		field := typ.Field(i)
		name := strings.Split(field.Tag.Get("json"), ",")[0]
		if name == "" || name == "-" {
			continue
		}
		fields[name] = field.Type
	}
	for name := range object {
		if _, ok := fields[name]; !ok {
			return fmt.Errorf("production JSON member %q is unknown", name)
		}
	}
	for name, fieldType := range fields {
		member, ok := object[name]
		if !ok {
			return fmt.Errorf("production JSON member %q is missing", name)
		}
		if bytes.Equal(bytes.TrimSpace(member), []byte("null")) && fieldType.Kind() != reflect.Pointer {
			return fmt.Errorf("production JSON member %q is null", name)
		}
		base := fieldType
		for base.Kind() == reflect.Pointer {
			base = base.Elem()
		}
		if base.Kind() == reflect.Struct {
			if err := exactProductionShape(member, base); err != nil {
				return fmt.Errorf("production JSON member %q: %w", name, err)
			}
		}
	}
	return nil
}

func readJSON(path string, value any) error { return readProductionJSON(path, value, false) }
