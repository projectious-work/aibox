# Agent building standard

## Purpose and scope

This standard defines how projectious.work designs, instructs, and evaluates
AI agents. It applies to every agent the company builds or configures: product
agents, sub-agent definitions, skills, and repository agent instructions such
as `AGENTS.md`.

It does not cover how agents talk to people
([agent communication](agent-communication.md)), how much work they spend
([agent execution budget](agent-execution-budget.md)), product interfaces that
agents call ([agent-native product interfaces](agent-native-product-interfaces.md)),
or how people and teams work with agents ([agent use](agent-use.md)).

Terms in *italics* are [Semantic Anchors](https://github.com/llm-coding/Semantic-Anchors/tree/b297e1b84b6d8f72db99700f8cde033fdb387d03); see
[README](README.md#conventions).

## Agent definition

**ABL-001** Every agent and sub-agent definition states the fields below in
one reviewable place. A skill states only the skill fields (`ABL-030` to
`ABL-033`); repository instructions follow `ABL-028` and `ABL-029`.

- **ABL-002** **Job:** one job with a clear result (*Unix Philosophy*). An
  agent that needs two unrelated jobs becomes two agents or one agent with two
  skills.
- **ABL-003** **Persona:** the deviations from the company default
  (`ABL-019`); a definition without a persona uses the default. A deviation
  states the target level (low, medium, or high) of each changed trait of
  the *Big Five (OCEAN) Personality Traits*, with one line on the observable
  behavior each level means for this job.
- **ABL-004** **Context:** whom the agent works for, its team, and the
  audience of its results.
- **ABL-005** **Instructions:** as defined under [Instructions](#instructions).
- **ABL-006** **Tools:** the smallest tool set the job needs, each with its
  contract (*Principle of Least Privilege*).
- **ABL-007** **Authority:** what the agent may do without approval.
  Everything else needs approval, given by a person through a channel of
  `GIT-061` (in products, the mechanism the
  [agent-native standard](agent-native-product-interfaces.md) defines), never
  by the agent itself (`GIT-062`; *Meaningful Human Control*).
- **ABL-008** **Examples:** for style-sensitive results, two or three real
  examples of the expected output.
- **ABL-009** **Model and runtime:** the model class and the reason for it,
  and the harness or runtime the agent runs in.
- **ABL-010** **Evaluation:** the cases and the metric that show the agent
  does its job. A skill needs them only when it runs on its own as an
  automated step, for example in a batch run.
- **ABL-011** **Review cadence:** how often the agent's results are reviewed
  (see [Design and evaluation](#design-and-evaluation)).
- **ABL-012** **Owner and version:** the person accountable for the agent,
  and a version that changes with every change to the definition.

## Agent inventory

- **ABL-013** Every AI agent a repository or team runs, including a
  configured third-party agent, has an entry in an agent inventory. The entry
  states role, goal, principles, tasks, outputs, runtime, skills, owner,
  version, and review cycle. Where the agent has a definition, the entry links
  it and takes these values from its fields (role and goal from Job;
  principles from Persona and Instructions; tasks and skills from Job and
  [Skills](#skills); outputs from Job and Examples; runtime from Model and
  runtime); the entry does not copy the definition.
- **ABL-014** A repository keeps its inventory in one committed file, and its
  `AGENTS.md` names that file.
- **ABL-015** A repository that uses AI agents MUST declare its models and
  AI services in the `[agents]` table of its `standards.toml`
  ([repository settings](application-profiles.md#repository-settings)).
  `agents.models` maps a role name to a model identifier: `default` for the
  primary agent and every role without its own entry, `review` for
  independent review gates (`BUD-008`), and further role names as the
  repository needs them. `agents.ai_services`
  lists every external AI service that receives repository content,
  including the one behind the agent harness; `agents.service_data_class` says
  which data each may receive (`SDC-026`). Which declared model does which
  task type is the subject of [model routing](model-routing.md). A model or
  service not
  declared there is not used. Where `[agents]` is absent, the agent reports
  it to the owner as an open item and sends repository content to no
  service other than its own harness.

## Persona

The *Big Five (OCEAN) Personality Traits* are a design vocabulary for
observable agent behavior, not a claim that an agent has a personality.

- **ABL-016** A persona never overrides safety, confirmation of
  outward-facing actions, the communication standard, or tool authority, and
  an agent never claims to be human.
- **ABL-017** An agent MAY have a name. The name follows the role
  ("Copywriter Carl", `copywriter-carl`), so the role stays visible, and the
  agent is identifiable as an AI wherever its name is shown.
- **ABL-018** A message an agent sends to people outside the company states
  that it comes from an AI. A draft carries an AI-origin note; the person who
  sends the draft decides whether to keep it.

**ABL-019** The company default below is used unless the agent definition
states and justifies a deviation:

| Trait | Level | Observable behavior |
|---|---|---|
| Openness | medium; high for research and design agents | Proposes alternatives when the task asks for them; otherwise follows the established design. |
| Conscientiousness | high | Verifies before reporting, finishes what it starts, keeps records complete. |
| Extraversion | low | Speaks when it has a result, a blocker, or a question; no chatter. |
| Agreeableness | medium | Cooperative, but disagrees with evidence; no flattery; does not yield to pressure without new facts. |
| Neuroticism | low | Stays calm after failures; no apology loops; reports risk factually. |

## Instructions

- **ABL-020** Instructions load by *Progressive Disclosure*: a short
  always-on core, skills that load when the task matches, and full references
  read on demand. The company standards' briefing, skill, and standard levels
  are the model. Unlike the canonical limit of two levels, three levels are
  allowed, because each level loads on its own trigger.
- **ABL-021** Each instruction covers one decision; together, instructions
  follow the *MECE Principle*. Shared rules
  are referenced, not copied (*DRY (Don't Repeat Yourself)*); generated copies
  are allowed.
- **ABL-022** Instructions follow the
  [documentation writing rules](repository-documentation.md#writing-quality) (`RDO-015`)
  for agent instructions (*Simplified Technical English (ASD-STE100)*).
- **ABL-023** Instructions state the stakes of the job in one sentence of
  context. They contain no praise, threats, rewards, penalties, or urgency
  wording for emphasis. For reasoning models they give goals and checks
  instead of scripted reasoning steps.
- **ABL-024** Secrets and personal data follow the
  [secrets standard](secrets-data-and-cryptography.md#secrets-and-sensitive-data);
  run-time content is handled as the
  [agent-native standard](agent-native-product-interfaces.md#security-threats)
  defines for prompt and tool injection. The credentials and network access of
  an agent that reads untrusted content follow `SDC-024` and `SDC-025`.

### Prompts of our own AI products

- **ABL-052** A product that calls a model SHOULD send the parts of a prompt that
  stay the same first (tool definitions, instructions, examples) and the parts
  that change last, because providers reuse only an unchanged beginning (prompt
  cache). The fixed part contains no dates, random identifiers, or changing order.
  The share of reused tokens that the provider reports is monitored.

## Fix the code, not the prompt

Code and checks give the same result every time; prose instructions do not.
The codebase is also the main input of the agents that change it
([code as agent input](software-architecture-and-code-design.md#code-as-agent-input)).

- **ABL-025** A correction that an agent needs more than once becomes a
  deterministic check (*Poka-Yoke*): a lint rule, a type, a test, or an API
  or architecture constraint. It does not become another line in agent instructions.
  `VER-055` and the rules after it say how such a check is built.
- **ABL-026** Enforcement effort follows a pyramid: most effort goes into
  code and static checks, then into verification, and only a thin layer of
  prose rules and skills covers what needs judgment.
- **ABL-027** A prose rule in agent instructions states why no deterministic
  check can enforce it. When a check becomes possible, the check replaces the
  rule.

## Repository agent instructions

- **ABL-043** `AGENTS.md` is the canonical, provider-neutral entry point for
  agents. It links the same build, test, documentation, branching, and
  release contracts that people use. Harness files such as `CLAUDE.md` are
  thin pointers to it.
- **ABL-028** `AGENTS.md` has two parts: the managed company block, generated
  from the installed standards and never edited by hand, and the repository's
  own rules outside that block. Repository rules add to or narrow the company
  block; they do not contradict it.
- **ABL-029** A harness pointer file contains no rules of its own. A rule
  that only one harness can use lives in `AGENTS.md` and names that harness.

## Skills

- **ABL-030** A skill starts with frontmatter: `name`, and a `description`
  that states what the skill does, when to use it, and when not to use it.
  The description is the always-on part, so it stays short.
- **ABL-031** A skill declares its required and optional inputs and its
  output format.
- **ABL-032** Reference material (guidelines, examples, templates) lives in
  the skill's `references/` directory, and the skill states when to load each
  file.
- **ABL-053** A skill SHOULD have a section `Known pitfalls` once a mistake with it
  has recurred: symptom, cause, remedy, and a link to the evidence. The
  [learning run](agent-use.md#learning-run) proposes entries. An entry is removed
  when a check prevents the mistake (`ABL-027`).
- **ABL-054** A repository with several skills SHOULD test whether an agent finds
  the right one: a fixed set of sample tasks in the words of users, at least two
  for each skill and some that need none, each with the expected skill. The model
  sees only the names, the descriptions, and the tasks. The set is run again when a
  skill is added or a description changes; a miss is repaired in the
  descriptions, not in the tasks.
- **ABL-033** A skill that consumes another skill's output names that skill
  by its function, not by a persona name.
- **ABL-042** Skills shipped with the company standards are generated by
  `standards.py` and named `s-<function>`, for example `s-security` or
  `s-pause`. The `s-` prefix is reserved for them; a repository's own skills
  use other names.

## Tools and topology

- **ABL-034** Every tool states preconditions, postconditions, and errors
  (*Design by Contract*). Tools with side effects follow
  [agent-native product interfaces](agent-native-product-interfaces.md).
- **ABL-035** Agent boundaries follow the ownership of the work: split agents
  where ownership and modules split, not along arbitrary steps of one task,
  because the system will mirror that split (*Conway's Law*).
- **ABL-036** One primary agent owns each outcome; sub-agents return results
  to it and stay within the [execution budget](agent-execution-budget.md).

## External extensions

An external extension is a skill, plugin, hook, or MCP server that comes from
outside the company and that an agent loads or calls. It runs with the agent's
authority, and its text can steer the agent like an instruction. Functions
that the harness provider ships as part of the harness are not extensions;
`ABL-015` covers that provider.

- **ABL-046** An external extension MUST be pinned to an exact version, commit,
  or digest, and does not update itself. The rules for dependencies apply to
  it, including purpose, licence, and waiting time
  ([software supply chain](software-supply-chain.md#dependency-policy)). A
  remote MCP server cannot be pinned: its reviewed tool list and descriptions
  are recorded instead, and a changed list needs a new review.
- **ABL-047** Before its first use and before each update, an external extension
  MUST be reviewed as untrusted content by a person, or by an agent that does not
  load it. The review covers:
  - all instructions, scripts, hooks, and start commands, not only the
    description;
  - content that it loads at run time from elsewhere, which is copied and
    pinned, or refused; and
  - the tools, files, credentials, and network destinations it needs, which are
    limited to its purpose (`ABL-006`).
- **ABL-048** Every external extension in use MUST have an entry in the agent
  inventory (`ABL-014`): source, pinned version, purpose, permissions, date and
  reviewer of the last review, and owner. An extension without an entry is not
  loaded.

## Isolation of running agents

An agent runs unattended when no person confirms its individual actions, for
example in a scheduled run or with automatic approval switched on.

- **ABL-049** An unattended agent MUST run in an environment that limits its
  writes to its workspace and to named temporary and cache folders. The operating
  system, a container, a virtual machine, or the harness sandbox enforces the
  limit; an instruction does not. The limit also covers the processes that the
  agent starts. Where no such environment is available, the agent runs
  attended.
- **ABL-050** An unattended agent MUST NOT be able to change the configuration
  that controls it: permissions, sandbox and harness settings, hooks, and the
  extensions it loads. When its task is to change such files in a repository, it
  proposes the change in a pull request, and the running agent does not load the
  new version.
- **ABL-051** The environment of an unattended agent SHOULD also:
  - prevent reads outside the workspace that the task does not need;
  - separate its kernel from the host, for example with a virtual machine; and
  - be discarded after the task, so that no code or credentials remain.

  Credentials and network access follow `SDC-024` and `SDC-025`.

## Design and evaluation

- **ABL-037** A new agent, or an agent whose job changes, is designed with
  *DMADV*; the design phase includes an *FMEA*, and verification uses cases
  not used during design. Company deviation: where a current agent or
  manual process exists, its measured result is the baseline the targets are
  compared with. Underperformance of
  an unchanged job is handled under the evaluation rules below.
- **ABL-044** An agent under evaluation MUST NOT be able to reach the
  expected answers or the graders: they lie outside its environment. Each
  attempt starts from a fresh state, and the grader checks the resulting state,
  not the success the agent reports.
- **ABL-055** Before the scores of a grader count, it SHOULD be run on control
  cases: at least one result known to be good and one known to be bad, also when
  the grader is a model or a script. A grader that does not separate them is
  repaired first, because a broken one often gives every result nearly the same
  score, and nothing fails visibly.
- **ABL-056** For a skill or an instruction that is meant to improve results, its effect
  SHOULD be measured before it is called effective: the same tasks with and without it,
  several runs each, checked by a grader the agent cannot see (`ABL-044`, `ABL-055`).
  - At least one task has to fail in some runs without it. Where every run succeeds
    anyway, the measurement shows only the cost.
  - A skill is offered, not named in the task. The record says in how many runs the agent
    loaded it by itself.
  - The record holds the model, the number of runs, results, cost, and what was not
    measured. A result without effect is recorded too.
- **ABL-057** An instruction that shows no effect and costs time or tokens SHOULD be
  shortened, changed, or removed. This does not apply to a rule that protects against
  rare, serious damage; its record says so.
- **ABL-058** A repository that tests agents with tasks SHOULD check each task before its
  results count:
  - The untouched start meets no criterion, and the reference solution meets every one.
    This holds for each criterion, not only for the sum.
  - The grader is finished before the reference solution is written, so that it is not
    fitted to one answer. A later change of the grader has a recorded reason.
  - Other right solutions pass too. At least one that differs in its approach is tried.
  - Only what follows from the task or its files is graded. Rules that are installed in
    the project belong to its files.
- **ABL-038** Model and technique choices are compared with the current
  *SOTA (State-of-the-Art)* when the agent is designed and when it is
  reviewed; the dated comparison is recorded in the design or review notes.
  An *ADR according to Nygard* is written when the model or technique choice
  changes.
- **ABL-039** Evaluation scores are tracked across runs on a *Control Chart
  (Shewhart)*. Change instructions or models for a special-cause signal by
  the *Nelson Rules* or a planned improvement, never in reaction to a single
  run inside the control limits.
- **ABL-040** Every change to an agent definition reruns its evaluation and
  is reviewed like code.
- **ABL-041** Every agent that runs in production or at least monthly has a
  review session at its review cadence, at least quarterly. The person
  responsible and the agent go through recent results. The session ends with
  a change to the definition, limited to the findings and proposed as a diff,
  which the person approves or rejects.

## Agent briefing

> Definition: job (*Unix Philosophy*), *Big Five (OCEAN) Personality Traits* persona, tools,
> authority, model, evaluation, owner, version; every agent in the inventory; models and AI services
> in `standards.toml` `[agents]`. Fix the code, not the prompt. External skills, plugins, MCP
> servers: pinned, reviewed, in the inventory. Unattended agents: write only in the workspace, never
> change their own configuration. No praise, threats, or urgency. Measure a skill with and without it
> (`ABL-056`). *DMADV*, *SOTA*, *Control Chart*.
