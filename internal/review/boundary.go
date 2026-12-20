package review

// Statement is one statement of boundary.statements (RV-046).
type Statement struct {
	ID   string `json:"id"`
	Kind string `json:"kind"`
	Text string `json:"text"`
}

// Statements are the seventeen fixed statements of the network-write boundary, in the order of the contract.
var Statements = []Statement{
	{"aibox_adds_no_write_operation", "enforced", "aibox adds no command, MCP tool, helper subcommand, hook, wrapper, alias or configuration key that performs a network write."},
	{"no_token_in_aibox_files", "enforced", "aibox writes no token, password or credential value into any file it generates, any log or any output; it reads no credential file and no token value, and reads the values of credential helpers and remote URLs only in memory, to derive a category and a host, and never prints or stores them."},
	{"dash_launch_requires_acknowledgement", "enforced", "aibox-review starts gh-dash only after the word yes has been typed on a terminal for that launch alone; aibox cannot tell whether a person or a program in the workspace typed it."},
	{"no_aibox_push_policy", "enforced", "The generated git configuration sets no push, credential, remote or URL-rewrite key."},
	{"credential_visibility", "reported", "aibox-review doctor reports which known kinds of credential are visible in the workspace, by category and never by value; a report without a category means that no known category was found, not that no write is possible."},
	{"client_forwarding", "reported", "A Dev Container client can forward a host credential helper or an SSH agent, or copy the git configuration, without any recipe of aibox; doctor reports what it can see of them as categories."},
	{"scope_unknown", "reported", "aibox cannot read the scope of a token, so it reports the scope as not verified."},
	{"remote_url_credentials", "reported", "aibox-review doctor reports a remote URL that carries userinfo, and never prints it."},
	{"dash_acknowledgement_log", "reported", "Every acknowledgement or refusal of a gh-dash launch is recorded in the review log without any credential value."},
	{"lazygit_background_fetch_off", "reported", "The generated lazygit configuration turns off the background fetch and the update check; a lazygit started without it, or a native or repository lazygit configuration, can turn them on."},
	{"native_tools_write_directly", "notEnforced", "git push, gh pr create, gh pr comment, gh pr review, gh pr merge and the push of lazygit write to the forge with any credential that the user delivered; aibox does not intercept, confirm or block them."},
	{"dash_acts_after_acknowledgement", "notEnforced", "After the acknowledgement gh-dash can approve, comment, merge or close with the credential; aibox cannot see or restrict what it does."},
	{"terminal_confirmation_not_identity", "notEnforced", "Typing yes on a terminal does not identify a person: a program that runs as the container user can type it into a terminal or start gh-dash directly."},
	{"same_user_bypass", "notEnforced", "Every guard of aibox inside the container runs as the container user and can be bypassed by that user, by running the tool directly or by changing a configuration file."},
	{"agent_in_container", "notEnforced", "An agent that runs in the workspace has the same ability as the user wherever a credential is visible."},
	{"classification_describes_argv", "notEnforced", "The class that aibox-review classify prints describes the arguments only; it does not see hooks, aliases, extensions or repository configuration, and nothing blocks an invocation whatever its class."},
	{"forge_side_scope_only", "notEnforced", "The only barrier beyond the absence of a credential is the scope that the forge itself enforces on the token; deliver a token with read-only scope, or none, when no write is wanted."},
}

// StatementIDs lists the ids of one kind in the order of the contract.
func StatementIDs(kind string) []string {
	out := []string{}
	for _, s := range Statements {
		if s.Kind == kind {
			out = append(out, s.ID)
		}
	}
	return out
}

// DashPrompt is boundary.dash.prompt; the placeholders are filled by DashPromptText.
const DashPrompt = "aibox-review: gh-dash can approve, comment, merge and close pull requests with the credential in this workspace.\nCredential kinds visible: <comma-separated categories>.\nForge host: <host or unknown>.\naibox cannot see or restrict what gh-dash does after this acknowledgement, cannot verify the scope of the token and cannot tell who typed the answer.\nType \"yes\" to start gh-dash, anything else to cancel: "

// DashPromptText fills the prompt of boundary.dash.prompt.
func DashPromptText(categories []string, host string) string {
	cats := "none"
	if len(categories) > 0 {
		cats = join(categories, ",")
	}
	if host == "" {
		host = "unknown"
	}
	p := replaceOnce(DashPrompt, "<comma-separated categories>", cats)
	return replaceOnce(p, "<host or unknown>", host)
}
