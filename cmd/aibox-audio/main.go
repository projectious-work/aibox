// Command aibox-audio is the helper of audio-bridge@v1. Inside the container
// `aibox-audio check` diagnoses the audio bridge; on a host `aibox-audio host
// check` reads the host's sound server and `aibox-audio host plan` prints the
// steps an operator follows. It opens no listener, dials nothing, changes no
// host state and is not an operation of operation-core@v1.
package main

import (
	"bytes"
	"encoding/json"
	"fmt"
	"io"
	"os"
	"runtime"
	"strconv"
	"strings"

	"github.com/projectious-work/aibox/internal/audiodiag"
)

// version is the version option of the audio/diagnostics Feature. It is a
// source constant, not a linker flag, so that two builds stay byte-identical
// (ownedFeature.tool.build.version).
const version = "1.0.0"

const usage = `usage:
  aibox-audio --version
  aibox-audio check [--play] [--input-test] [--seconds N] [--format json|human]
  aibox-audio host check [--route tcp|socket] [--port N] [--format json|human]
  aibox-audio host plan --target T01..T06 [--server pulseaudio|pipewire] [--route tcp|socket] [--port N] [--format json|human]
`

func main() {
	os.Exit(run(os.Args[1:], os.Environ(), os.Stdout, os.Stderr))
}

type options struct {
	format    string
	play      bool
	inputTest bool
	seconds   int
	route     string
	port      int
	target    string
	server    string
	seams     seams
}

var errUsage = fmt.Errorf("usage")

// parse reads the flags of one command. Every unknown option, including every
// --test-* flag of the shipped binary, is a usage error.
func parse(command string, args []string) (*options, error) {
	o := &options{format: "human", seconds: audiodiag.DefaultSeconds}
	for i := 0; i < len(args); i++ {
		argument := args[i]
		name, inline, hasInline := strings.Cut(argument, "=")
		if !strings.HasPrefix(argument, "--") {
			return nil, fmt.Errorf("unexpected argument %q", argument)
		}
		next := func() (string, bool) {
			if hasInline {
				return inline, true
			}
			if i+1 >= len(args) {
				return "", false
			}
			i++
			return args[i], true
		}
		if handled, err := o.seams.option(name, next); handled || err != nil {
			if err != nil {
				return nil, err
			}
			continue
		}
		value := func() (string, error) {
			v, ok := next()
			if !ok {
				return "", fmt.Errorf("%s needs a value", name)
			}
			return v, nil
		}
		var err error
		switch {
		case name == "--format":
			if o.format, err = value(); err == nil && o.format != "json" && o.format != "human" {
				err = fmt.Errorf("--format is json or human")
			}
		case name == "--play" && command == "check" && !hasInline:
			o.play = true
		case name == "--input-test" && command == "check" && !hasInline:
			o.inputTest = true
		case name == "--seconds" && command == "check":
			var v string
			if v, err = value(); err == nil {
				if o.seconds, err = strconv.Atoi(v); err != nil || o.seconds < audiodiag.MinSeconds || o.seconds > audiodiag.MaxSeconds {
					err = fmt.Errorf("--seconds is %d to %d", audiodiag.MinSeconds, audiodiag.MaxSeconds)
				}
			}
		case name == "--route" && (command == "host check" || command == "host plan"):
			if o.route, err = value(); err == nil && o.route != "tcp" && o.route != "socket" {
				err = fmt.Errorf("--route is tcp or socket")
			}
		case name == "--port" && (command == "host check" || command == "host plan"):
			var v string
			if v, err = value(); err == nil {
				if o.port, err = strconv.Atoi(v); err != nil || o.port < audiodiag.MinPort || o.port > audiodiag.MaxPort {
					err = fmt.Errorf("--port is %d to %d", audiodiag.MinPort, audiodiag.MaxPort)
				}
			}
		case name == "--target" && command == "host plan":
			o.target, err = value()
		case name == "--server" && command == "host plan":
			if o.server, err = value(); err == nil && o.server != "pulseaudio" && o.server != "pipewire" {
				err = fmt.Errorf("--server is pulseaudio or pipewire")
			}
		default:
			err = fmt.Errorf("unknown option %s", name)
		}
		if err != nil {
			return nil, err
		}
	}
	return o, nil
}

func run(args []string, env []string, stdout, stderr io.Writer) int {
	fail := func(err error) int {
		fmt.Fprintf(stderr, "aibox-audio: %v\n%s", err, usage)
		return audiodiag.ExitUsage
	}
	if len(args) == 0 {
		return fail(fmt.Errorf("a command is required"))
	}
	var command string
	var rest []string
	switch {
	case args[0] == "--version" && len(args) == 1:
		fmt.Fprintf(stdout, "aibox-audio %s\n", version)
		return audiodiag.ExitOK
	case args[0] == "--help" || args[0] == "-h":
		fmt.Fprint(stdout, usage)
		return audiodiag.ExitOK
	case args[0] == "check":
		command, rest = "check", args[1:]
	case args[0] == "host" && len(args) > 1 && (args[1] == "check" || args[1] == "plan"):
		command, rest = "host "+args[1], args[2:]
	default:
		return fail(fmt.Errorf("unknown command %q", strings.Join(args, " ")))
	}
	o, err := parse(command, rest)
	if err != nil {
		return fail(err)
	}

	switch command {
	case "host plan":
		if o.target == "" {
			return fail(fmt.Errorf("--target is required"))
		}
		plan, err := audiodiag.BuildPlan(audiodiag.PlanRequest{Target: o.target, Server: o.server, Route: o.route, Port: o.port})
		if err != nil {
			return fail(err)
		}
		if o.format == "json" {
			stdout.Write(plan.JSON())
		} else {
			fmt.Fprint(stdout, plan.Human())
		}
		return audiodiag.ExitOK
	}

	root, platform := o.seams.apply(env)
	system, err := audiodiag.NewReal(root, platform, runtime.GOOS, env)
	if err != nil {
		return fail(err)
	}
	defer system.Close()
	var doc audiodiag.Document
	if command == "check" {
		doc = audiodiag.Container(system, audiodiag.ContainerOptions{Play: o.play, InputTest: o.inputTest, Seconds: o.seconds, Notice: stderr})
	} else {
		doc = audiodiag.Host(system, audiodiag.HostOptions{Route: o.route, Port: o.port})
	}
	if o.format == "json" {
		var b bytes.Buffer
		encoder := json.NewEncoder(&b)
		encoder.SetEscapeHTML(false)
		encoder.SetIndent("", "  ")
		_ = encoder.Encode(doc)
		stdout.Write(b.Bytes())
	} else {
		fmt.Fprint(stdout, audiodiag.Human(doc))
	}
	return audiodiag.ExitCode(doc.Verdict)
}
