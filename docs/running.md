# Running a harness

Deploying a harness of your own: what it needs, its settings, and keeping it running.

The harness assumes no particular install and no particular model. One deployment is one host,
with its settings and any config of its own kept in a repo of the deployment's own, never in the
harness's.

## What it needs

- **A Linux host with Docker** for the manager, the panel, the egress relay, the reviewer's
  container, and the agents' and tool servers' containers, which the manager starts.
- **A model server** for the agents' model: vLLM, or any OpenAI-compatible server, on the host or
  elsewhere on its network.
- **A reviewer model**, served in a container on the host, that judges an action against a policy
  in plain language and answers in JSON. Choose one suited to judging policies, such as a
  safety-tuned model.
- **A computer to deploy from**, which can reach the host over ssh, with the harness's repo
  checked out.

## Settings

A deployment's settings file (the harness's `deploy/settings.example.env` describes each):

| Setting | What |
| --- | --- |
| `HARNESS_SSH_HOST`, `HARNESS_HOME`, `HARNESS_UID`, `HARNESS_DOCKER_GID` | the host, the harness's folder on it, and the user and Docker group it runs as |
| `HARNESS_MODEL_URL`, `HARNESS_MODEL` | the agents' model server and model, which every agent runs on |
| `HARNESS_REVIEWER_CONTAINER`, `HARNESS_REVIEWER_URL`, `HARNESS_REVIEWER_MODEL` | the reviewer's container, address and model |
| `PANEL_HOSTS`, `PANEL_ADDRESS` | the names and addresses the panel's certificate is for, and the address it listens on |
| `HARNESS_PANEL_URL` | the panel's address as people reach it, for links in run reports (optional) |
| `HARNESS_CONFIG_DIR` | the deployment's own sets, if any (optional) |
| `HARNESS_POLICY_DIRS` | folders of policies to apply: `default` is the harness's own (optional) |
| `HARNESS_DRAIN_SECONDS` | how long a deploy waits for live runs to finish: 1800 unless set |
| `HARNESS_RUN_LOG_DAYS` | how many days the run log keeps each run: 30 unless set, 0 for none |

## Deploying

```sh
deploy/deploy.sh <settings file>
```

It copies the harness to the host, builds its image, runs its tests in the image (and stops if
they fail), drains the manager (live runs finish, nothing new starts), starts the new containers,
and applies the policies and the deployment's own sets. If runs are still going when the drain's
time runs out, the deploy stops and the harness carries on, unless it's given `--force`.

The first time, the panel writes a one-time setup code to its own log (`docker logs harness-panel`), which sets its password. The
panel makes its own certificate: trust it on the computers that use the panel, and pin its key in
push scripts.

## Businesses

A deployment doesn't hold businesses' config. Make each business's set in the panel's **Sets**
section, and a token for it; the business applies its own set with that token, from its own repo
([The config API and tokens](config-api.html)). When its agents go live is the business's call.

## On the host

```
$HARNESS_HOME/app       the harness, copied by each deploy
$HARNESS_HOME/config    the applied config: a git repo, each apply committed
$HARNESS_HOME/run       one folder per live run, holding its socket
$HARNESS_HOME/secrets   <set>/<credential>, for that set's tool servers only
$HARNESS_HOME/api       the admin token, and the hashes of sets' tokens
$HARNESS_HOME/state     the manager's own running state, and the run log
$HARNESS_HOME/panel     the password's hash and the panel's certificate
```

If the config is lost, applying each set again puts every agent back.
