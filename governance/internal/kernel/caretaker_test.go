package kernel

import "testing"

func TestCaretakerResultRejectsUnknownMissingAndTrailingShape(t *testing.T) {
	keys := []string{"decision", "generation", "registration_id", "status", "error_code"}
	valid := `{"decision":"launched","generation":1,"registration_id":"r","status":"live","error_code":""}`
	if _, err := strictResult[CaretakerLaunchResult]([]byte(valid), keys); err != nil {
		t.Fatal(err)
	}
	for _, raw := range []string{
		`{"decision":"launched","generation":1,"registration_id":"r","status":"live"}`,
		`{"decision":"launched","generation":1,"registration_id":"r","status":"live","error_code":"","extra":true}`,
		`{"decision":"launched","decision":"launched","generation":1,"registration_id":"r","status":"live","error_code":""}`,
		`{"decision":null,"generation":1,"registration_id":"r","status":"live","error_code":""}`,
		`{"decision":"launched","generation":"1","registration_id":"r","status":"live","error_code":""}`,
		`{"decision":"launched","generation":0,"registration_id":"r","status":"live","error_code":""}`,
		valid + `{}`,
	} {
		if _, err := strictResult[CaretakerLaunchResult]([]byte(raw), keys); err == nil {
			t.Fatalf("accepted invalid result %s", raw)
		}
	}
}

func TestCaretakerRunningPlanHasClosedSuccessAndRefusalShapes(t *testing.T) {
	for _, raw := range []string{`{"decision":"continue"}`, `{"decision":"mutate"}`} {
		if _, err := strictRunningPlanResult([]byte(raw)); err != nil {
			t.Fatal(err)
		}
	}
	if _, err := strictRunningPlanResult([]byte(`{"decision":"refused","error_code":"plan_changed_while_running"}`)); err != nil {
		t.Fatal(err)
	}
	for _, raw := range []string{`{"decision":"continue","error_code":""}`, `{"decision":"refused"}`} {
		if _, err := strictRunningPlanResult([]byte(raw)); err == nil {
			t.Fatalf("accepted invalid shape %s", raw)
		}
	}
}
