// Command aibox-pdf-server serves the PDFs that aibox-tex lists, read-only, over HTTP (workspace-preview@v3).
package main

import (
	"bytes"
	"fmt"
	"io"
	"net"
	"os"
	"os/signal"
	"strconv"
	"syscall"
	"time"

	"github.com/projectious-work/aibox/internal/pdfserver"
)

const usage = "usage: aibox-pdf-server serve --root DIR [--bind ADDR] [--port N] [--allowed-host HOST]...\n       aibox-pdf-server healthcheck [--port N]\n"

func main() { os.Exit(run(os.Args[1:], os.Stderr)) }

func run(args []string, errw io.Writer) int {
	if len(args) == 0 {
		fmt.Fprint(errw, usage)
		return 2
	}
	if args[0] == "--version" {
		fmt.Println("aibox-pdf-server 1.0.0")
		return 0
	}
	root, bind, port := "", "127.0.0.1", 8765
	var hosts []string
	for i := 1; i < len(args); i++ {
		val := func() string {
			if i+1 >= len(args) {
				fmt.Fprintf(errw, "aibox-pdf-server: %s needs a value\n", args[i])
				os.Exit(2)
			}
			i++
			return args[i]
		}
		switch args[i] {
		case "--root":
			root = val()
		case "--bind":
			bind = val()
		case "--allowed-host":
			hosts = append(hosts, val())
		case "--port":
			n, err := strconv.Atoi(val())
			if err != nil || n < 1 || n > 65535 {
				fmt.Fprintln(errw, "aibox-pdf-server: --port must be 1..65535")
				return 2
			}
			port = n
		default:
			fmt.Fprint(errw, usage)
			return 2
		}
	}
	switch args[0] {
	case "healthcheck":
		return healthcheck(port)
	case "serve":
		if root == "" {
			fmt.Fprint(errw, usage)
			return 2
		}
		fi, err := os.Stat(root)
		if err != nil || !fi.IsDir() {
			fmt.Fprintln(errw, "aibox-pdf-server: --root is not a directory")
			return 1
		}
		l, err := net.Listen("tcp", net.JoinHostPort(bind, strconv.Itoa(port)))
		if err != nil {
			fmt.Fprintln(errw, "aibox-pdf-server: cannot listen:", err)
			return 1
		}
		s := pdfserver.New(root, hosts, errw)
		sig := make(chan os.Signal, 1)
		signal.Notify(sig, syscall.SIGINT, syscall.SIGTERM)
		done := make(chan struct{})
		go func() { <-sig; s.Stop(l); close(done) }()
		if err := s.Serve(l); err != nil {
			fmt.Fprintln(errw, "aibox-pdf-server:", err)
			return 1
		}
		<-done
		return 0
	}
	fmt.Fprint(errw, usage)
	return 2
}

// healthcheck asks the server on the loopback address of the container for /health (PV-188).
func healthcheck(port int) int {
	c, err := net.DialTimeout("tcp", net.JoinHostPort("127.0.0.1", strconv.Itoa(port)), 3*time.Second)
	if err != nil {
		return 1
	}
	defer c.Close()
	_ = c.SetDeadline(time.Now().Add(3 * time.Second))
	if _, err := io.WriteString(c, "GET /health HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n"); err != nil {
		return 1
	}
	b, _ := io.ReadAll(io.LimitReader(c, 4096))
	if bytes.HasPrefix(b, []byte("HTTP/1.1 200 ")) && bytes.Contains(b, []byte(`{"status":"ok"}`)) {
		return 0
	}
	return 1
}
