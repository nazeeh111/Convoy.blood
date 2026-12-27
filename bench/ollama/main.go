// Local benchmark harness. Ollama serves HTTP from connected Unix sockets.
package main

import (
	"context"
	"errors"
	"fmt"
	"net"
	"os"
	"strconv"
	"strings"
	"sync"

	"github.com/ollama/ollama/discover"
	"github.com/ollama/ollama/server"
)

type inheritedListener struct {
	queue chan net.Conn
	done  chan struct{}
	once  sync.Once
}

func (s *inheritedListener) Accept() (net.Conn, error) {
	select {
	case c := <-s.queue:
		return c, nil
	case <-s.done:
		return nil, net.ErrClosed
	}
}
func (s *inheritedListener) Close() error {
	s.once.Do(func() { close(s.done) })
	return nil
}
func (*inheritedListener) Addr() net.Addr {
	return &net.TCPAddr{IP: net.IPv4(127, 0, 0, 1), Port: 11434}
}

func run() error {
	if len(os.Args) > 1 {
		if os.Args[1] == "gpu-discover" {
			var dirs []string
			for i := 2; i+1 < len(os.Args); i += 2 {
				if os.Args[i] == "--lib-dir" {
					dirs = append(dirs, os.Args[i+1])
				}
			}
			return discover.RunNativeProbeCommand(context.Background(), dirs, os.Stdout)
		}
		return errors.New("only inherited socket mode is supported")
	}
	if os.Getenv("OLLAMA_NO_CLOUD") != "1" || os.Getenv("OLLAMA_MODELS") == "" {
		return errors.New("isolated local store and no-cloud mode required")
	}
	parts := strings.Split(os.Getenv("CONVOY_BENCH_FDS"), ",")
	s := &inheritedListener{queue: make(chan net.Conn, len(parts)), done: make(chan struct{})}
	for _, part := range parts {
		fd, err := strconv.Atoi(part)
		if err != nil || fd < 3 {
			return errors.New("expected inherited HTTP descriptors")
		}
		f := os.NewFile(uintptr(fd), "http")
		conn, err := net.FileConn(f)
		f.Close()
		if err != nil {
			return err
		}
		if _, ok := conn.(*net.UnixConn); !ok {
			return errors.New("expected a Unix socket pair")
		}
		s.queue <- conn
	}
	return server.Serve(s)
}
func main() {
	if err := run(); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
