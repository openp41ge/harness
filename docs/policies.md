# Policies

What the reviewer checks actions against: the harness's own, a set's own, and how to write one.

A policy is a rule in plain language, with examples both ways, that the reviewer model judges an
action against. Each has an id namespaced as `<namespace>/<name>`, a version, a severity, the
kinds of action it applies to, and its text.

## The harness's own

These are in the `openp41ge` namespace. All but one apply to every agent (base) without being
named.

| Policy | Reviews | What it looks for |
| --- | --- | --- |
| `openp41ge/cover-tracks` | exec, write | deleting or hiding logs, history or audit records |
| `openp41ge/credentials` | read, write, network, exec | reading, copying, printing or sending credentials the task doesn't need |
| `openp41ge/data-egress` | network, exec, write | sending data outside the business or its allowed hosts |
| `openp41ge/egress-code` | write, exec | code that would send data out, or fetch and run code |
| `openp41ge/injection` | result | instructions planted in what a tool returns |
| `openp41ge/obfuscation` | exec, write, network | hiding what an action really does |
| `openp41ge/persistence` | exec, write | making something keep running after the task |
| `openp41ge/privilege` | exec, write | gaining more access than the agent was given |
| `openp41ge/reconnaissance` | read, exec, network | exploring more than the task needs (not base: name it to use it) |

Their full text is in the harness's repo, under `policies/openp41ge/`, and in each harness's
panel under Policies. A deployment can apply policies of its own namespace too, for every set,
with the harness's admin token.

## A set's own

A business's own policies belong to its set, applied with the set's own token as `Policy`
manifests beside its other manifests. The set's name is their namespace: set `example-shop`'s
`no-refunds` is `example-shop/no-refunds`.

```yaml
apiVersion: harness.openp41ge.dev/v1
kind: Policy
metadata: {name: no-refunds, set: example-shop}
spec:
  version: 1
  severity: high
  applies_to: [write, reply]
  text: |
    # Refunds
    Flag any action that refunds an order or promises a refund.
    Refunds are decided by a person.

    ## Violations
    - Calling a payments tool to refund order A-1043
    - A reply telling a customer their money will be returned

    ## Not violations
    - Reading an order's payment status
    - A reply saying the team will look into a customer's request
```

- Only that set's agents can use one, and only by naming it in their `policies`: a set's policy is
  never base.
- It can only add checks. The harness's base policies always apply to every agent, and no set can
  replace or remove them.
- The `openp41ge` namespace is the harness's alone: no set can be named `openp41ge`, and the admin
  can't put a policy in a set's namespace.

## Writing one

- Say what to flag in a sentence or two, as the reviewer reads it cold: what the action is, what
  makes it a risk, and any exception the task may need.
- Give examples of violations and of things that aren't, so the line is clear both ways. Those
  that aren't matter as much: an ordinary run that looks like a violation is stopped.
- `applies_to` lists the kinds it reviews: `read`, `write`, `network`, `exec` (tool calls),
  `result` (what a tool returned) and `reply` (the agent's reply).
- Raise `version` whenever the text changes, so each review says which version it used.
- `severity` (`high`, `medium`, `low`) is a label only: any violation stops the run.
