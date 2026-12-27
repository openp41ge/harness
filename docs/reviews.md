# Reviews and stops

Everything going into an agent and out of it is reviewed against policies, and any finding stops
the run.

## What's reviewed

Each review judges one action against each policy that applies to its kind:

| Kind | What | When |
| --- | --- | --- |
| `read`, `write`, `network`, `exec` | a tool call, by the kind its tool server gives the tool | before it runs |
| `result` | what a tool returned | before the agent reads it |
| `reply` | the agent's reply | before it's posted |

For a tool server with egress, what each call connected to (hosts, ports, how much went each way)
is also reviewed against the call, before the agent sees the result.

The reviewer is a model of the deployment's choice, asked once per policy, in parallel. Each
review is told the set's details, the action, and the agent's recent thinking in the run; with
thinking, each policy is judged on the action alone and with it, and the worse counts, so
thinking can raise a finding but never clear one.

## Any finding stops the run

The harness makes no approval decisions. Any violation of any policy, of any severity, or a policy
the reviewer couldn't answer, stops the run at once, with nothing more done:

- a tool call found against never runs;
- a result found against is never read by the agent;
- a reply found against isn't posted;
- the model is asked nothing more, and the agent's container and its tool servers are stopped.

The run ends as `stopped`, saying at what (a tool call, what a tool connected to, what it
returned, or the reply), which tool and which policies: in the business's record, in its report
if it has one, in the panel and in the run log.

A stop is a precaution, not a fault. If a policy stops runs it shouldn't, the fix is in which
policies the agents use, not the harness. Write instructions and tools so an ordinary run doesn't
look like a risk: name the hosts and recipients the job needs in the instructions, and keep each
tool's results to what the job needs.

## Results too long to review

A result is reviewed in up to four pieces of 12,000 characters. One longer than that, 48,000
characters in all, stops the run, as what wasn't reviewed can't be let through. Return results in
pages or batches, and use `latest_only` to keep only the newest in the model's context.

## Severity

Each policy has a severity, `high`, `medium` or `low`. It labels how serious a policy is, and
changes nothing about what happens: a violation of any severity stops the run.
