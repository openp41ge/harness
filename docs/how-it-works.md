# How it works

What runs where, what a run is, and what the harness keeps.

## What runs where

A harness is a few containers on one Linux host with Docker:

- **The manager** starts runs, holds each run's conversation, calls the model, has every action
  reviewed, and hands each event to the business's record tool. It has no way out of the host
  of its own: it reaches the agents' model server through a relay fixed to that one address.
- **The admin panel** is a web page on the local network (HTTPS, port 8443), signed in with a
  password. It shows the config, runs, policies and sets, starts an agent by hand, and makes sets
  and their tokens. It also serves the config API.
- **The reviewer** is a model of the deployment's choice that judges each action against each
  policy that applies. It runs in its own container, which the manager reaches over a review
  network.
- **Agents** run in sealed containers, one per run: no network at all, a read-only file system,
  no capabilities, small memory and process limits. An agent's container only drives the loop;
  it talks to the manager over a Unix socket, and the manager does everything else.
- **Tool servers** are a business's own images, which give its agents their tools over MCP. They
  start when a run needs them and stop when no live run uses them.
- **The egress relay** is a tool server's only way out, to the hosts its config lists.

Agents run on one model, named in the deployment's settings (any OpenAI-compatible server, such as
vLLM). No agent names a model.

## Credential sets

Everything belongs to a credential set: a boundary around one business's (or one person's) tool
servers, agents, policies and credentials. A set's token reaches that set alone. An agent's tools
come only from its own set's tool servers, and its credentials are mounted only into those.

## A run

Nobody prompts an agent: the harness is for automation. An agent does one thing, said once in its
instructions, and runs when its trigger fires.

1. Its trigger fires: its schedule (a cron expression, in its set's time zone), a catch-up of a
   missed run, a restart, or Run now in the panel.
2. The manager starts the agent's tool servers that aren't running, and waits for each one's
   healthcheck.
3. It starts the agent's container. The run opens with a line from the harness saying what
   started it and when.
4. The agent's loop asks the manager for the model's next step. The manager calls the model with
   the conversation and the agent's tools.
5. Each tool call is reviewed before it runs. What the tool returns is reviewed before the agent
   reads it. The agent's reply is reviewed before it's posted.
6. Every event goes to the business's record tool before the run goes on.
7. The run ends once the agent replies, or stops at the first finding, or fails. The agent's
   container goes, and tool servers no live run uses stop.

An agent runs one at a time unless its config says otherwise: a start while one of its runs is
live is refused, and a scheduled one is skipped.

## What the harness keeps

The harness keeps no business's or person's data: no agent's state, no model response, no tool
call. It holds a run in memory while it goes on, and briefly after so the panel can show how it
ended. Everything a run read and said goes to the business's own record tool.

It does keep its own running state: its config (a git repo, each apply committed), what's live,
when schedules fired, and a run log of each ended run's who, what and when (agent, trigger,
times, status, counts, and what stopped it), for 30 days unless the deployment says otherwise.

## Deploys and restarts

A deploy drains the manager first: it starts nothing new, holds schedules that come due, and
waits for live runs to finish. When it starts again it catches up: held runs start, runs a crash
cut off are recorded as interrupted and start again, and a schedule missed while it was down runs
once if it came due within its catch-up window.
