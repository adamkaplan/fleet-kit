// Package kernel provides the thin JSON-RPC boundary to the compiled governance kernel.
package kernel

import (
	"bufio"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os/exec"
	"sync"
	"sync/atomic"
)

// Client is a serialized newline-delimited JSON-RPC session.
type Client struct {
	cmd    *exec.Cmd
	stdin  io.WriteCloser
	stdout *bufio.Reader
	mu     sync.Mutex
	nextID atomic.Uint64
	closed bool
}

type rpcError struct {
	Code    int             `json:"code"`
	Message string          `json:"message"`
	Data    json.RawMessage `json:"data,omitempty"`
}

type rpcResponse struct {
	Result json.RawMessage `json:"result"`
	Error  *rpcError       `json:"error"`
	ID     json.RawMessage `json:"id"`
}

// NewClient starts and verifies the binary using kernel.hello. It never falls
// back to a copied policy implementation.
func NewClient(binary string) (*Client, error) {
	if binary == "" {
		return nil, errors.New("kernel path is empty")
	}
	cmd := exec.Command(binary)
	stdin, err := cmd.StdinPipe()
	if err != nil {
		return nil, fmt.Errorf("kernel stdin: %w", err)
	}
	stdout, err := cmd.StdoutPipe()
	if err != nil {
		return nil, fmt.Errorf("kernel stdout: %w", err)
	}
	var stderr bytesBuffer
	cmd.Stderr = &stderr
	if err := cmd.Start(); err != nil {
		return nil, fmt.Errorf("start kernel: %w", err)
	}
	c := &Client{cmd: cmd, stdin: stdin, stdout: bufio.NewReaderSize(stdout, 64<<10)}
	if _, err = c.Call(context.Background(), "kernel.hello", json.RawMessage(`{}`)); err != nil {
		_ = cmd.Process.Kill()
		_ = cmd.Wait()
		return nil, fmt.Errorf("verify kernel.hello: %w (stderr: %s)", err, stderr.String())
	}
	return c, nil
}

// bytesBuffer is kept local to avoid exposing command errors as protocol data.
type bytesBuffer struct{ b []byte }

func (b *bytesBuffer) Write(p []byte) (int, error) { b.b = append(b.b, p...); return len(p), nil }
func (b *bytesBuffer) String() string              { return string(b.b) }

// Call executes one request. The kernel protocol is line-oriented, so calls are serialized.
func (c *Client) Call(ctx context.Context, method string, params json.RawMessage) (json.RawMessage, error) {
	if ctx == nil {
		ctx = context.Background()
	}
	c.mu.Lock()
	defer c.mu.Unlock()
	if c.closed {
		return nil, errors.New("kernel is closed")
	}
	select {
	case <-ctx.Done():
		return nil, ctx.Err()
	default:
	}
	id := c.nextID.Add(1)
	req, err := json.Marshal(struct {
		JSONRPC string          `json:"jsonrpc"`
		ID      uint64          `json:"id"`
		Method  string          `json:"method"`
		Params  json.RawMessage `json:"params"`
	}{"2.0", id, method, params})
	if err != nil {
		return nil, err
	}
	req = append(req, '\n')
	if _, err = c.stdin.Write(req); err != nil {
		return nil, fmt.Errorf("write kernel request: %w", err)
	}
	const maxKernelResponse = 4 << 20
	var line []byte
	for len(line) <= maxKernelResponse {
		part, readErr := c.stdout.ReadSlice('\n')
		if len(part) > maxKernelResponse-len(line) {
			return nil, errors.New("kernel response exceeds 4 MiB")
		}
		line = append(line, part...)
		if readErr == nil {
			break
		}
		if readErr == bufio.ErrBufferFull {
			continue
		}
		return nil, fmt.Errorf("read kernel response: %w", readErr)
	}
	if len(line) == 0 || len(line) > maxKernelResponse {
		return nil, errors.New("kernel response exceeds 4 MiB")
	}
	var resp rpcResponse
	if err := json.Unmarshal(line, &resp); err != nil {
		return nil, fmt.Errorf("malformed kernel response: %w", err)
	}
	var gotID uint64
	if len(resp.ID) != 0 {
		_ = json.Unmarshal(resp.ID, &gotID)
	}
	if gotID != id {
		return nil, fmt.Errorf("kernel response id %s, want %d", resp.ID, id)
	}
	if resp.Error != nil {
		return nil, fmt.Errorf("kernel error %d: %s: %s", resp.Error.Code, resp.Error.Message, resp.Error.Data)
	}
	return resp.Result, nil
}

// Close shuts down the process without masking an already failed session.
func (c *Client) Close() error {
	c.mu.Lock()
	if c.closed {
		c.mu.Unlock()
		return nil
	}
	c.closed = true
	_, _ = c.stdin.Write([]byte(`{"jsonrpc":"2.0","id":0,"method":"kernel.shutdown","params":{}}` + "\n"))
	_ = c.stdin.Close()
	c.mu.Unlock()
	return c.cmd.Wait()
}
