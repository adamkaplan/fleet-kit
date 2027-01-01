package kernel

import (
	"bufio"
	"context"
	"encoding/json"
	"errors"
	"io"
	"os/exec"
	"sync"
)

type Client struct {
	cmd  *exec.Cmd
	in   io.WriteCloser
	out  *bufio.Reader
	mu   sync.Mutex
	next int
}

type response struct {
	Result json.RawMessage `json:"result"`
	Error  *struct {
		Message string `json:"message"`
		Data    string `json:"data"`
	} `json:"error"`
}

func NewClient(path string) (*Client, error) {
	if path == "" {
		return nil, errors.New("kernel path is empty")
	}
	cmd := exec.Command(path)
	stdin, err := cmd.StdinPipe()
	if err != nil {
		return nil, err
	}
	stdout, err := cmd.StdoutPipe()
	if err != nil {
		return nil, err
	}
	if err := cmd.Start(); err != nil {
		return nil, err
	}
	return &Client{cmd: cmd, in: stdin, out: bufio.NewReader(stdout), next: 1}, nil
}
func (c *Client) Call(ctx context.Context, method string, params json.RawMessage) (json.RawMessage, error) {
	c.mu.Lock()
	defer c.mu.Unlock()
	id := c.next
	c.next++
	req, err := json.Marshal(map[string]any{"jsonrpc": "2.0", "id": id, "method": method, "params": params})
	if err != nil {
		return nil, err
	}
	if _, err = c.in.Write(append(req, '\n')); err != nil {
		return nil, err
	}
	type resultCh struct {
		b   []byte
		err error
	}
	ch := make(chan resultCh, 1)
	go func() { b, err := c.out.ReadBytes('\n'); ch <- resultCh{b, err} }()
	var got resultCh
	select {
	case <-ctx.Done():
		return nil, ctx.Err()
	case got = <-ch:
	}
	if got.err != nil {
		return nil, got.err
	}
	var r response
	if err = json.Unmarshal(got.b, &r); err != nil {
		return nil, err
	}
	if r.Error != nil {
		if r.Error.Data != "" {
			return nil, errors.New(r.Error.Message + ": " + r.Error.Data)
		}
		return nil, errors.New(r.Error.Message)
	}
	return r.Result, nil
}
func (c *Client) Close() error {
	c.mu.Lock()
	defer c.mu.Unlock()
	if c.in != nil {
		_ = c.in.Close()
	}
	return c.cmd.Wait()
}
