// Exercise the upstream Ollama Go client unchanged. Only the test socket
// opener changes when the caller provides preconnected descriptors.
package main

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net"
	"net/http"
	"net/url"
	"os"
	"runtime"
	"strconv"
	"strings"
	"sync"
	"sync/atomic"
	"time"

	"github.com/ollama/ollama/api"
)

func fail(err error) {
	if err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}

func open(base *url.URL, fd string) *api.Client {
	transport := &http.Transport{MaxConnsPerHost: 1}
	if fd != "" {
		number, err := strconv.Atoi(fd)
		fail(err)
		var used atomic.Bool
		transport.DialContext = func(ctx context.Context, network, addr string) (net.Conn, error) {
			if !used.CompareAndSwap(false, true) {
				return nil, fmt.Errorf("unexpected reconnect")
			}
			file := os.NewFile(uintptr(number), "connected")
			if file == nil {
				return nil, fmt.Errorf("missing descriptor")
			}
			defer file.Close()
			return net.FileConn(file)
		}
	}
	client := &http.Client{Transport: transport, Timeout: 180 * time.Second}
	return api.NewClient(base, client)
}

func query(ctx context.Context, c *api.Client, i int, pair [2]string, streaming bool) (string, error) {
	cue, want := pair[0]+":", pair[1]
	var text strings.Builder
	parts, complete := 0, false
	var stream *bool
	if !streaming || i%4 >= 2 {
		stream = &streaming
	}
	// Omit options on half the requests so the SDK emits the nil map.
	var options map[string]any
	if i%4 >= 2 {
		options = map[string]any{"num_predict": 12, "temperature": 0}
	}
	accept := func(model, part, reason string, stamp time.Time, metrics api.Metrics, done bool) error {
		if complete || model != "convoy" || stamp.IsZero() {
			return fmt.Errorf("invalid stream event for %s", cue)
		}
		parts++
		text.WriteString(part)
		if done {
			complete = true
			if reason != "stop" || metrics.EvalCount != len(want) || metrics.PromptEvalCount < 1 || metrics.TotalDuration <= 0 {
				return fmt.Errorf("invalid final counters for %s", cue)
			}
		}
		return nil
	}
	var err error
	if i%2 == 0 {
		req := &api.GenerateRequest{Model: "convoy", Raw: true, Prompt: cue, Stream: stream, Options: options}
		err = c.Generate(ctx, req, func(r api.GenerateResponse) error {
			return accept(r.Model, r.Response, r.DoneReason, r.CreatedAt, r.Metrics, r.Done)
		})
	} else {
		req := &api.ChatRequest{Model: "convoy", Messages: []api.Message{{Role: "user", Content: cue}}, Stream: stream, Options: options}
		err = c.Chat(ctx, req, func(r api.ChatResponse) error {
			if r.Message.Role != "assistant" {
				return fmt.Errorf("incorrect role")
			}
			return accept(r.Model, r.Message.Content, r.DoneReason, r.CreatedAt, r.Metrics, r.Done)
		})
	}
	if err != nil {
		return "", err
	}
	if !complete || text.String() != want || (streaming && parts < 2) || (!streaming && parts != 1) {
		return "", fmt.Errorf("wrong response for %s", cue)
	}
	return text.String(), nil
}

func main() {
	if len(os.Args) < 3 {
		fail(fmt.Errorf("expected base URL and lane count"))
	}
	base, err := url.Parse(os.Args[1])
	fail(err)
	if base.Scheme != "http" || (base.Hostname() != "127.0.0.1" && base.Hostname() != "localhost" && base.Hostname() != "::1") {
		fail(fmt.Errorf("use a loopback URL"))
	}
	n, err := strconv.Atoi(os.Args[2])
	fail(err)
	fds := os.Args[3:]
	if n < 2 || n > 16 || len(fds) > 0 && len(fds) != n+2 {
		fail(fmt.Errorf("invalid lane or descriptor count"))
	}
	var cues [][2]string
	fail(json.NewDecoder(os.Stdin).Decode(&cues))
	if len(cues) != n {
		fail(fmt.Errorf("expected one example per lane"))
	}
	clients := make([]*api.Client, n+2)
	for i := range clients {
		fd := ""
		if len(fds) != 0 {
			fd = fds[i]
		}
		clients[i] = open(base, fd)
	}
	c := clients[0]
	ctx, cancel := context.WithTimeout(context.Background(), 300*time.Second)
	defer cancel()
	version, err := c.Version(ctx)
	fail(err)
	tags, err := c.List(ctx)
	fail(err)
	running, err := c.ListRunning(ctx)
	fail(err)
	if version == "" || len(tags.Models) != 1 || tags.Models[0].Model != "convoy" || len(running.Models) != 1 || running.Models[0].Model != "convoy" || running.Models[0].SizeVRAM != 0 || running.Models[0].ContextLength <= 0 || running.Models[0].Size != tags.Models[0].Size {
		fail(fmt.Errorf("unexpected model catalog"))
	}
	for _, req := range []*api.ShowRequest{{Model: "convoy"}, {Name: "convoy:latest"}} {
		info, err := c.Show(ctx, req)
		fail(err)
		if info.Details.Family != "qwen3moe" {
			fail(fmt.Errorf("incorrect family"))
		}
	}
	load := false
	fail(c.Chat(ctx, &api.ChatRequest{Model: "convoy"}, func(r api.ChatResponse) error {
		load = r.Done && r.DoneReason == "load"
		return nil
	}))
	if !load {
		fail(fmt.Errorf("missing load reply"))
	}
	answers := make([]string, n)
	errs := make([]error, n)
	var wg sync.WaitGroup
	start := make(chan struct{})
	for i := range n {
		wg.Add(1)
		go func() {
			defer wg.Done()
			<-start
			answers[i], errs[i] = query(ctx, clients[i], i, cues[i], true)
		}()
	}
	close(start)
	wg.Wait()
	for _, err := range errs {
		fail(err)
	}
	for i := 0; i < 2; i++ {
		_, err := query(ctx, clients[i], i, cues[i], false)
		fail(err)
	}
	for i, req := range []*api.GenerateRequest{{Model: "convoy", Prompt: "France:", Suffix: "override"}, {Model: "unknown", Prompt: "France:"}} {
		err := clients[n+i].Generate(ctx, req, func(api.GenerateResponse) error { return nil })
		var status api.StatusError
		if !errors.As(err, &status) || status.StatusCode != []int{400, 404}[i] {
			fail(fmt.Errorf("unexpected error %v", err))
		}
	}
	transport := "tcp"
	if len(fds) > 0 {
		transport = "inherited"
	}
	fail(json.NewEncoder(os.Stdout).Encode(map[string]any{
		"client": "ollama-go", "version": "0.40.22", "runtime": runtime.Version(), "transport": transport,
		"api":     []string{"Version", "List", "Show", "ListRunning", "Chat", "Generate"},
		"streams": n, "answers": answers, "nonstreamed": 2, "error_codes": []int{400, 404},
	}))
}
