package service

import "testing"

func TestDecodeKernelTerminalResultRequiresExactShape(t *testing.T) {
	valid := []struct {
		raw      string
		terminal bool
		state    string
	}{
		{`{"terminal":true,"terminal_state":"done"}`, true, "done"},
		{`{"terminal":true,"terminal_state":"failed"}`, true, "failed"},
		{`{"terminal":true,"terminal_state":"cancelled"}`, true, "cancelled"},
		{`{"terminal":true,"terminal_state":"indeterminate"}`, true, "indeterminate"},
		{`{"terminal":false,"terminal_state":"unknown"}`, false, "unknown"},
	}
	for _, tc := range valid {
		terminal, state, err := decodeKernelTerminalResult([]byte(tc.raw))
		if err != nil || terminal != tc.terminal || state != tc.state {
			t.Fatalf("decode %s: terminal=%v state=%q err=%v", tc.raw, terminal, state, err)
		}
	}
	for _, raw := range []string{
		`{"terminal":true}`,
		`{"terminal_state":"done"}`,
		`{"terminal":true,"terminal_state":""}`,
		`{"terminal":true,"terminal_state":"future"}`,
		`{"terminal":false,"terminal_state":"done"}`,
		`{"terminal":true,"terminal_state":"unknown"}`,
	} {
		if _, _, err := decodeKernelTerminalResult([]byte(raw)); err == nil {
			t.Fatalf("accepted invalid terminal decision %s", raw)
		}
	}
}

func TestDecodeKernelAckAuthorityRequiresBothExactFields(t *testing.T) {
	if d, err := decodeKernelAckAuthority([]byte(`{"allow_ack":true,"error_code":""}`)); err != nil || !d.AllowAck {
		t.Fatalf("valid allow decision=%+v err=%v", d, err)
	}
	if d, err := decodeKernelAckAuthority([]byte(`{"allow_ack":false,"error_code":"holder_lease_expired"}`)); err != nil || d.ErrorCode != "holder_lease_expired" {
		t.Fatalf("valid refuse decision=%+v err=%v", d, err)
	}
	for _, raw := range []string{
		`{"allow_ack":true}`,
		`{"error_code":""}`,
		`{"allow_ack":true,"error_code":"holder_lease_expired"}`,
		`{"allow_ack":false,"error_code":""}`,
	} {
		if _, err := decodeKernelAckAuthority([]byte(raw)); err == nil {
			t.Fatalf("accepted invalid ACK decision %s", raw)
		}
	}
}
