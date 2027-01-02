package journal

import "testing"

func TestCaretakerSavedFactRequiresClosedNonNullShape(t *testing.T) {
	base := CaretakerCharter{Objective: "objective", KeyResults: []string{}, Readable: true}
	raw, err := exactCaretakerJSON(base)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := decodeCaretaker[CaretakerCharter](raw); err != nil {
		t.Fatal(err)
	}
	for _, invalid := range []string{
		`{"objective":"objective","readable":true}`,
		`{"objective":"objective","key_results":null,"readable":true}`,
		`{"objective":"objective","objective":"other","key_results":[],"readable":true}`,
		`{"objective":"objective","key_results":[],"readable":true,"extra":false}`,
		`{"objective":"objective","key_results":[],"readable":true} {}`,
	} {
		if _, err := decodeCaretaker[CaretakerCharter](invalid); err == nil {
			t.Fatalf("accepted invalid saved shape %s", invalid)
		}
	}
}
