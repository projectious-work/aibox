// Command sdkclient is the V1-09 acceptance suite's Go SDK client (OI-177). It uses the client of the pinned
// github.com/modelcontextprotocol/go-sdk module (the module of this repository) to connect to `aibox mcp serve`,
// list tools and resources, call one tool and read one resource, and prints one JSON object with what it saw.
// It makes no judgement: tests/acceptance/v1-09 checks the object. Exit 0 whenever the object was printed.
//
// Usage: go run ./tests/acceptance/v1-09/sdkclient -bin PATH [-call TOOL -args JSON] [-read URI] -- serve-args...
package main

import (
	"context"
	"encoding/json"
	"flag"
	"fmt"
	"os"
	"os/exec"
	"sort"
	"time"

	"github.com/modelcontextprotocol/go-sdk/mcp"
)

type report struct {
	Connected       bool           `json:"connected"`
	ServerName      string         `json:"serverName,omitempty"`
	ServerVersion   string         `json:"serverVersion,omitempty"`
	ProtocolVersion string         `json:"protocolVersion,omitempty"`
	Instructions    string         `json:"instructions,omitempty"`
	Tools           []string       `json:"tools,omitempty"`
	Resources       []string       `json:"resources,omitempty"`
	Call            *callReport    `json:"call,omitempty"`
	Read            *readReport    `json:"read,omitempty"`
	Errors          []string       `json:"errors"`
	Closed          bool           `json:"closed"`
	Extra           map[string]any `json:"extra,omitempty"`
}

type callReport struct {
	Tool       string `json:"tool"`
	IsError    bool   `json:"isError"`
	Structured any    `json:"structuredContent"`
	Text       string `json:"text,omitempty"`
}

type readReport struct {
	URI      string `json:"uri"`
	MIMEType string `json:"mimeType"`
	Text     string `json:"text"`
}

func main() {
	bin := flag.String("bin", "", "the aibox binary")
	call := flag.String("call", "", "a tool to call")
	args := flag.String("args", "{}", "the tool arguments, a JSON object")
	read := flag.String("read", "", "a resource URI to read")
	timeout := flag.Duration("timeout", 60*time.Second, "the whole run")
	flag.Parse()
	rep := &report{Errors: []string{}}
	defer func() {
		_ = json.NewEncoder(os.Stdout).Encode(rep)
	}()
	if *bin == "" {
		rep.Errors = append(rep.Errors, "missing -bin")
		return
	}
	ctx, cancel := context.WithTimeout(context.Background(), *timeout)
	defer cancel()

	cmd := exec.Command(*bin, append([]string{"mcp", "serve"}, flag.Args()...)...)
	cmd.Stderr = nil
	client := mcp.NewClient(&mcp.Implementation{Name: "aibox-v109-sdkclient", Version: "1"}, nil)
	cs, err := client.Connect(ctx, &mcp.CommandTransport{Command: cmd}, nil)
	if err != nil {
		rep.Errors = append(rep.Errors, "connect: "+err.Error())
		return
	}
	rep.Connected = true
	if ir := cs.InitializeResult(); ir != nil {
		rep.ProtocolVersion = ir.ProtocolVersion
		rep.Instructions = ir.Instructions
		if ir.ServerInfo != nil {
			rep.ServerName, rep.ServerVersion = ir.ServerInfo.Name, ir.ServerInfo.Version
		}
	}
	if lt, err := cs.ListTools(ctx, nil); err != nil {
		rep.Errors = append(rep.Errors, "list tools: "+err.Error())
	} else {
		for _, t := range lt.Tools {
			rep.Tools = append(rep.Tools, t.Name)
		}
		sort.Strings(rep.Tools)
	}
	if lr, err := cs.ListResources(ctx, nil); err != nil {
		rep.Errors = append(rep.Errors, "list resources: "+err.Error())
	} else {
		for _, r := range lr.Resources {
			rep.Resources = append(rep.Resources, r.URI)
		}
		sort.Strings(rep.Resources)
	}
	if *call != "" {
		var a map[string]any
		if err := json.Unmarshal([]byte(*args), &a); err != nil {
			rep.Errors = append(rep.Errors, "args: "+err.Error())
		} else if res, err := cs.CallTool(ctx, &mcp.CallToolParams{Name: *call, Arguments: a}); err != nil {
			rep.Errors = append(rep.Errors, "call "+*call+": "+err.Error())
		} else {
			c := &callReport{Tool: *call, IsError: res.IsError, Structured: res.StructuredContent}
			if len(res.Content) > 0 {
				if tc, ok := res.Content[0].(*mcp.TextContent); ok {
					c.Text = tc.Text
				}
			}
			rep.Call = c
		}
	}
	if *read != "" {
		if res, err := cs.ReadResource(ctx, &mcp.ReadResourceParams{URI: *read}); err != nil {
			rep.Errors = append(rep.Errors, "read "+*read+": "+err.Error())
		} else if len(res.Contents) == 0 {
			rep.Errors = append(rep.Errors, "read "+*read+": no contents")
		} else {
			c := res.Contents[0]
			rep.Read = &readReport{URI: c.URI, MIMEType: c.MIMEType, Text: c.Text}
		}
	}
	if err := cs.Close(); err != nil {
		rep.Errors = append(rep.Errors, "close: "+fmt.Sprint(err))
	} else {
		rep.Closed = true
	}
}
