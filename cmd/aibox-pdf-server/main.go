// Command aibox-pdf-server serves the PDFs that aibox-tex lists, read-only, over HTTP (workspace-preview@v1).
package main

import (
	"fmt"
	"io"
	"net"
	"net/http"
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

func healthcheck(port int) int {
	req, _ := http.NewRequest("GET", "http://"+net.JoinHostPort("127.0.0.1", strconv.Itoa(port))+"/health", nil)
	req.Host = "localhost"
	resp, err := (&http.Client{Timeout: 3 * time.Second}).Do(req)
	if err != nil {
		return 1
	}
	defer resp.Body.Close()
	if resp.StatusCode != 200 {
		return 1
	}
	return 0
}
