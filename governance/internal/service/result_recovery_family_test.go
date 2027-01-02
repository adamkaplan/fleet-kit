package service

import (
	"go/ast"
	"go/parser"
	"go/token"
	"strconv"
	"testing"

	"example.com/acme-org/fleet-kit/governance/internal/journal"
)

// This is a source-level completeness control: a new result-path emission must
// either be a member of the shared family or use the typed ACK constructor.
func TestEveryResultDutyEmissionBelongsToRecoveryFamily(t *testing.T) {
	file, err := parser.ParseFile(token.NewFileSet(), "run.go", nil, 0)
	if err != nil {
		t.Fatal(err)
	}
	resultFunctions := map[string]bool{
		"deliverPending": true, "readAndSaveResult": true,
		"visibleResultDuty": true, "visibleAckRecoveryDuty": true,
		"resultOutcomeDutyKind": true, "closeResultDuties": true,
		"reconcileUnackedResultsWithHook": true,
	}
	checked := 0
	for _, decl := range file.Decls {
		fn, ok := decl.(*ast.FuncDecl)
		if !ok || !resultFunctions[fn.Name.Name] || fn.Body == nil {
			continue
		}
		ast.Inspect(fn.Body, func(node ast.Node) bool {
			call, ok := node.(*ast.CallExpr)
			if !ok {
				return true
			}
			sel, ok := call.Fun.(*ast.SelectorExpr)
			if !ok {
				return true
			}
			if sel.Sel.Name == "visibleDuty" {
				if fn.Name.Name != "visibleResultDuty" && fn.Name.Name != "visibleAckRecoveryDuty" {
					t.Errorf("direct visible duty emission in result function %s", fn.Name.Name)
				}
				return true
			}
			if sel.Sel.Name != "ResultAckRecoveryDutyKind" {
				return true
			}
			checked++
			return true
		})
		ast.Inspect(fn.Body, func(node ast.Node) bool {
			call, ok := node.(*ast.CallExpr)
			if !ok {
				return true
			}
			ident, ok := call.Fun.(*ast.Ident)
			if !ok || ident.Name != "visibleResultDuty" || len(call.Args) < 5 {
				return true
			}
			literal, ok := call.Args[3].(*ast.BasicLit)
			if !ok {
				outcome, callOK := call.Args[3].(*ast.CallExpr)
				outcomeIdent, identOK := func() (*ast.Ident, bool) {
					if !callOK {
						return nil, false
					}
					ident, ok := outcome.Fun.(*ast.Ident)
					return ident, ok
				}()
				if !identOK || outcomeIdent.Name != "resultOutcomeDutyKind" {
					t.Errorf("dynamic result duty kind bypasses the closed-family mapper in %s", fn.Name.Name)
				}
				return true
			}
			kind, err := strconv.Unquote(literal.Value)
			if err != nil || !journal.IsResultRecoveryDutyKind(kind) {
				t.Errorf("result duty kind %q is absent from recovery family", literal.Value)
			}
			checked++
			return true
		})
		if fn.Name.Name == "resultOutcomeDutyKind" {
			ast.Inspect(fn.Body, func(node ast.Node) bool {
				ret, ok := node.(*ast.ReturnStmt)
				if !ok || len(ret.Results) != 1 {
					return true
				}
				literal, ok := ret.Results[0].(*ast.BasicLit)
				if !ok {
					return true
				}
				kind, err := strconv.Unquote(literal.Value)
				if err != nil || !journal.IsResultRecoveryDutyKind(kind) {
					t.Errorf("outcome result duty %q is absent from recovery family", literal.Value)
				}
				checked++
				return true
			})
		}
	}
	if checked == 0 {
		t.Fatal("result recovery completeness control saw no production emissions")
	}
	kind, err := journal.ResultAckRecoveryDutyKind("holder_generation_stale")
	if err != nil || !journal.IsResultRecoveryDutyKind(kind) {
		t.Fatalf("typed ACK kind=%q err=%v", kind, err)
	}
	if _, err := journal.ResultAckRecoveryDutyKind("not-a-code"); err == nil {
		t.Fatal("untyped ACK code entered the recovery family")
	}
}
