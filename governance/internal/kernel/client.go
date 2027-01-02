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
	"time"
)

const (
	maxKernelRequest  = 256 << 10
	maxKernelResponse = 4 << 20
	maxKernelStderr   = 64 << 10
)

// Client is a serialized newline-delimited JSON-RPC session.
type Client struct {
	cmd    *exec.Cmd
	stdin  io.WriteCloser
	stdout *bufio.Reader
	mu     sync.Mutex
	nextID atomic.Uint64
	closed bool
	done   chan struct{}
	waitMu sync.Mutex
	wait   error
	stderr boundedBuffer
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

// NewClient starts and verifies the binary using kernel.hello. The context
// variant should be used by production startup paths; this compatibility
// wrapper still supplies a finite bound rather than waiting forever.
func NewClient(binary string) (*Client, error) {
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	return NewClientContext(ctx, binary)
}

// NewClientContext starts one kernel process, verifies the protocol, and owns
// process termination/reaping for every startup failure and cancellation.
func NewClientContext(ctx context.Context, binary string) (*Client, error) {
	if ctx == nil {
		ctx = context.Background()
	}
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
	c := &Client{cmd: cmd, stdin: stdin, stdout: bufio.NewReaderSize(stdout, 64<<10), done: make(chan struct{})}
	cmd.Stderr = &c.stderr
	if err := cmd.Start(); err != nil {
		return nil, fmt.Errorf("start kernel: %w", err)
	}
	go func() {
		err := cmd.Wait()
		c.waitMu.Lock()
		c.wait = err
		c.waitMu.Unlock()
		close(c.done)
	}()
	if _, err = c.Call(ctx, "kernel.hello", json.RawMessage(`{}`)); err != nil {
		c.terminate()
		return nil, fmt.Errorf("verify kernel.hello: %w", err)
	}
	return c, nil
}

// boundedBuffer intentionally retains only a small diagnostic suffix-shaped
// prefix and always reports the original write as consumed. A flooding child
// can therefore neither deadlock on stderr nor grow process memory.
type boundedBuffer struct {
	mu sync.Mutex
	b  []byte
}

func (b *boundedBuffer) Write(p []byte) (int, error) {
	written := len(p)
	b.mu.Lock()
	defer b.mu.Unlock()
	if remaining := maxKernelStderr - len(b.b); remaining > 0 {
		if len(p) > remaining {
			p = p[:remaining]
		}
		b.b = append(b.b, p...)
	}
	return written, nil
}

// Call executes one request. Writes and line reads are cancellation-aware;
// cancellation terminates and reaps the owned child before returning.
func (c *Client) Call(ctx context.Context, method string, params json.RawMessage) (json.RawMessage, error) {
	if ctx == nil {
		ctx = context.Background()
	}
	c.mu.Lock()
	defer c.mu.Unlock()
	if c.closed {
		return nil, errors.New("kernel is closed")
	}
	if err := ctx.Err(); err != nil {
		return nil, err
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
	if len(req) > maxKernelRequest {
		return nil, errors.New("kernel request exceeds 256 KiB")
	}
	written := make(chan error, 1)
	go func() {
		_, writeErr := c.stdin.Write(req)
		written <- writeErr
	}()
	select {
	case err := <-written:
		if err != nil {
			return nil, fmt.Errorf("write kernel request: %w", err)
		}
	case <-ctx.Done():
		c.terminateLocked()
		return nil, fmt.Errorf("kernel request bounded: %w", ctx.Err())
	case <-c.done:
		return nil, errors.New("kernel exited while writing request")
	}

	read := make(chan readResult, 1)
	go func() {
		line, readErr := readBoundedLine(c.stdout, maxKernelResponse)
		read <- readResult{line, readErr}
	}()
	var got readResult
	select {
	case got = <-read:
	case <-ctx.Done():
		c.terminateLocked()
		return nil, fmt.Errorf("kernel response bounded: %w", ctx.Err())
	case <-c.done:
		return nil, errors.New("kernel exited before responding")
	}
	if got.err != nil {
		c.terminateLocked()
		return nil, fmt.Errorf("read kernel response: %w", got.err)
	}
	var resp rpcResponse
	if err := json.Unmarshal(got.line, &resp); err != nil {
		c.terminateLocked()
		return nil, fmt.Errorf("malformed kernel response: %w", err)
	}
	var gotID uint64
	if len(resp.ID) != 0 {
		_ = json.Unmarshal(resp.ID, &gotID)
	}
	if gotID != id {
		c.terminateLocked()
		return nil, fmt.Errorf("kernel response id %s, want %d", resp.ID, id)
	}
	if resp.Error != nil {
		return nil, fmt.Errorf("kernel error %d: %s: %s", resp.Error.Code, resp.Error.Message, resp.Error.Data)
	}
	return resp.Result, nil
}

type readResult struct {
	line []byte
	err  error
}

func readBoundedLine(r *bufio.Reader, limit int) ([]byte, error) {
	var line []byte
	for {
		part, err := r.ReadSlice('\n')
		if len(part) > limit-len(line) {
			return nil, errors.New("kernel response exceeds 4 MiB")
		}
		line = append(line, part...)
		if err == nil {
			return line, nil
		}
		if err == bufio.ErrBufferFull {
			continue
		}
		return nil, err
	}
}

func (c *Client) terminate() {
	c.mu.Lock()
	defer c.mu.Unlock()
	c.terminateLocked()
}

func (c *Client) terminateLocked() {
	if c.closed {
		return
	}
	c.closed = true
	_ = c.stdin.Close()
	if c.cmd.Process != nil {
		_ = c.cmd.Process.Kill()
	}
	select {
	case <-c.done:
	case <-time.After(2 * time.Second):
	}
}

// Close shuts down the process without allowing a stuck child to make cleanup
// relabel an exact committed result as a command failure.
func (c *Client) Close() error {
	c.mu.Lock()
	defer c.mu.Unlock()
	if c.closed {
		<-c.done
		c.waitMu.Lock()
		defer c.waitMu.Unlock()
		return c.wait
	}
	c.closed = true
	writeDone := make(chan struct{})
	go func() {
		_, _ = c.stdin.Write([]byte(`{"jsonrpc":"2.0","id":0,"method":"kernel.shutdown","params":{}}` + "\n"))
		_ = c.stdin.Close()
		close(writeDone)
	}()
	select {
	case <-writeDone:
	case <-time.After(250 * time.Millisecond):
		_ = c.stdin.Close()
	}
	select {
	case <-c.done:
	case <-time.After(2 * time.Second):
		if c.cmd.Process != nil {
			_ = c.cmd.Process.Kill()
		}
		<-c.done
	}
	c.waitMu.Lock()
	defer c.waitMu.Unlock()
	return c.wait
}
