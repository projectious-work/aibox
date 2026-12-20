# Real-time simulation standard

## Purpose and scope

This standard applies to products that advance their state in a frame or
tick loop under a time budget: games, simulations, and interactive
visualizations with a simulation step. It applies when a repository declares
the `realtime` overlay (`PRF-037`) and adds to the
[architecture standard](software-architecture-and-code-design.md), whose
runtime-structure and performance rules (`ARC-060` to `ARC-068`) apply
first. Request-and-response services, and tools around a game without a
simulation step, do not use it.

The rules draw on Robert Nystrom's
[Game Programming Patterns](https://gameprogrammingpatterns.com/) (game
loop, double buffer, component, data locality, spatial partition, bytecode)
and on Glenn Fiedler's
[Fix Your Timestep!](https://gafferongames.com/post/fix_your_timestep/);
they are stated in our own words.

## Principles

- **RTS-001** The simulation advances only in fixed steps. Input, rendering,
  and audio are separate from the simulation step and never change its
  length.
- **RTS-002** Each loop has a time budget derived from its target rate (for
  example 16.6 ms per frame at 60 Hz) on named reference hardware, stated as
  the performance scenario of `ARC-068`.
- **RTS-003** Data layout, pools, and spatial structures follow
  measurements (`ARC-066`), not the habits of a genre or an engine.

## Rules

### Loop and time

- **RTS-004** The loop accumulates elapsed real time and runs as many fixed
  simulation steps as fit; rendering interpolates between the last two
  simulation states. A variable step is used only for presentation that
  cannot change the simulation, such as particles or camera smoothing.
- **RTS-005** The time taken into one frame is capped (for example at
  0.25 s, or a maximum number of steps), so a slow frame cannot cause ever
  more steps; dropped time is counted and visible in the profiler.
- **RTS-006** Simulation time comes from a clock port (`ARC-007`), so pause,
  slow motion, single-stepping, and tests use the same mechanism.
- **RTS-007** Where an engine owns the loop (for example Unity, Unreal,
  Godot, or Bevy), simulation code runs in the engine's fixed-step callback
  and presentation in its frame callback; the rules apply to that structure.

### Update order and state

- **RTS-008** The order of the systems in a step is defined in one place
  and documented. A system that reads state other systems write in the same
  step reads the previous state and writes the next one (double buffer),
  unless the documented order makes the dependency explicit.
- **RTS-009** Entities created or destroyed during a step take effect at
  the end of the step, through a command buffer, so no iteration sees a
  collection that is half changed.
- **RTS-010** Entity and game-flow lifecycles are state machines
  (`ARC-061`); nested flows, such as menus over a running game, use a
  pushdown automaton or a statechart.

### Determinism and networking

- **RTS-011** A product with replays, lockstep networking, or rollback has a
  deterministic simulation: fixed steps, one seeded random stream per
  purpose, stable iteration order, and floating-point results that are
  identical only on platforms and builds that tests prove identical, or
  fixed-point arithmetic. It records inputs, not states, and checks a hash
  of the simulation state per step to detect divergence.
- **RTS-012** In multiplayer products, the server is authoritative for all
  state that affects fairness, progress, or money. Clients predict and
  reconcile; every client message is untrusted input
  ([application security standard](application-security.md)), and every
  network queue follows `ARC-062`.

### Data layout and entities

- **RTS-013** An entity-component-system or another data-oriented layout is
  used where measurement shows that updating many similar entities per step
  dominates the cost. It uses an established implementation (for example
  Bevy ECS, flecs, EnTT, or Unity DOTS), not a home-made one, unless an ADR
  says why. Components hold plain data; systems hold behaviour.
- **RTS-014** Hot paths allocate nothing per frame in steady state. Pools
  for short-lived entities (projectiles, particles) have a fixed capacity
  and a defined behaviour when full: reuse the oldest, refuse, or grow and
  count. Frame time is measured with a profiler that shows each frame (for
  example Tracy, Superluminal, Perfetto, or the engine's profiler).

### Spatial queries

- **RTS-015** A spatial structure (uniform grid, quadtree or octree,
  bounding volume hierarchy, sweep and prune) is chosen by the distribution
  of objects and the queries asked, against a measurement; below the
  measured threshold a simple scan stays. The choice and its parameters are
  recorded in the `architecture` specification.

### Content and scripting

- **RTS-016** Embedded scripting and modding use an established sandboxed
  runtime (for example Lua, Luau, or WebAssembly) with an explicit API and
  limits on instructions or fuel, memory, and time per step. A home-made
  interpreter or bytecode virtual machine needs an ADR. Mods and downloaded
  content are untrusted input.
- **RTS-017** Content that defines types in data (units, items, levels) is
  validated against a schema when it is built or loaded, and a failure
  names the file and the field.
- **RTS-018** Large binary assets are kept out of the Git history (for
  example Git LFS or an asset store) and referenced by content hash; the
  asset pipeline is reproducible, and each third-party asset is a vendored item
  whose licence follows `SSC-007`.

### Testing

- **RTS-019** The simulation runs headless: without a window, GPU, or audio
  device, and faster than real time. Rules that matter (scoring, economy,
  AI decisions) live in code that runs without the engine where practical
  (`ARC-006`). Tests step the simulation a fixed number of times with
  recorded inputs (`VER-010`, `VER-011`), and recorded replays are permanent
  regression tests.

## Verification

- **RTS-020** A change shows, as applicable: headless tests and replays
  passing; frame time against the budget of `RTS-002` on the reference
  hardware for changes to hot paths (`ARC-068`, `VER-018`); and the
  state-hash check of `RTS-011` across the supported platforms.

## Agent briefing

> Fixed simulation steps with interpolated rendering and a capped frame time;
> time from a clock port. One documented update order; double-buffer
> same-step reads; defer spawns and despawns. Deterministic, input-recorded
> simulation where replays or netcode need it; authoritative server. ECS,
> pools, and spatial structures only against measurements; sandboxed
> scripting; headless tests and replays; frame time against the budget.
