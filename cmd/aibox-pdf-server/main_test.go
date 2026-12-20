package main

import (
	"io"
	"net"
	"testing"
)

func TestHealthcheckExitCodes(t *testing.T) {
	l, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	port := l.Addr().(*net.TCPAddr).Port
	go func() {
		for {
			c, err := l.Accept()
			if err != nil {
				return
			}
			_, _ = io.WriteString(c, "HTTP/1.1 200 OK\r\nContent-Length: 15\r\n\r\n{\"status\":\"ok\"}")
			_ = c.Close()
		}
	}()
	if got := healthcheck(port); got != 0 {
		t.Fatalf("healthy: %d", got)
	}
	_ = l.Close()
	if got := healthcheck(port); got != 1 {
		t.Fatalf("closed port: %d", got)
	}
}
