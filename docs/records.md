# Records and reports

What a business is handed of each run: every event to its record tool, and a report when a run
stops or fails.

The harness keeps no business's data. Each run's events go to a tool of the business's own, which
keeps them wherever, for as long as, and seen by whoever the business decides.

## The record tool (`record_to`)

Every agent names a record tool of its set's: `record_to: server.tool`, a tool whose kind is
`record`. The manager hands it each event of every run, in order, before the run goes on. The
model is never offered it.

It's called with:

```json
{
  "run": "20261227T040000Z-a1b2c3",
  "set": "example-shop",
  "agent": "nightly-check",
  "seq": 0,
  "event": {"type": "started", "at": "...", "...": "..."}
}
```

- `seq` counts the run's events from 0. A run's events go over one connection, and one that fails
  is tried again, three times in all, with the same `seq`: keep a repeated `run` and `seq` once,
  as the first may have been taken and only its answer lost.
- An event it still can't take stops the run, so no action happens unrecorded.
- What an event holds follows the agent's `keep`: an agent that reads sensitive data can leave
  its results, arguments or thinking out of its record. A field it doesn't keep is always `null`,
  empty or not, and `not_kept` lists it with its length in characters; a kept field may be empty
  (`""`), as when a model step says nothing.

Events include `started` (trigger, model, tools, policies, system prompt), `user` (the run's
opening line), `model` (what the model said, its thinking and tool calls), `tool_call` (with its
review), `tool_result`, `result_review`, `connections_review`, `reply` (with its review),
`refused` (a call to a tool it doesn't have), `step_limit`, `stopped`, `error` and `ended` (status, times and counts).

## The report tool (`report_to`)

An agent may also name a report tool of its set's: `report_to: server.tool`, a tool whose kind is
`report`. It's optional. When one of the agent's runs stops or fails, the manager calls it once,
as the run ends, with:

```json
{
  "run": "20261227T040000Z-a1b2c3",
  "set": "example-shop",
  "agent": "nightly-check",
  "status": "stopped",
  "trigger": "schedule",
  "started": "...",
  "finished": "...",
  "stopped": {
    "at": "...",
    "what": "result",
    "tool": "logs.read_entries",
    "policies": ["openp41ge/injection"]
  },
  "error": null,
  "link": "https://<the panel>/#runs/example-shop/20261227T040000Z-a1b2c3"
}
```

- `status` is `stopped` or `failed`. `stopped` says at what (`tool_call`, `connections`, `result`
  or `reply`), which tool and which policies; `error` is the failure, cut to 300 characters.
- `link` opens the run in the panel, if the harness knows the panel's address.
- Never what the run read or said. Finished runs aren't reported.
- The business decides who hears and how: email, a chat, a phone. The harness knows nothing of
  its people or channels.
- A report is tried a few times. One that still can't be made is logged, and changes nothing about
  the run. A run that fails before its tool servers are ready can't be reported, as the report
  tool is one of them.
