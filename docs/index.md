# The openp41ge harness

Business agents on your own hardware, with local models: each agent sealed in a container, its
every action checked by a reviewer model against policies in plain language, and the run stopped
at the first finding.

The harness runs agents for businesses and personal tasks on hardware you control. An agent does
one job, written once as its instructions, and runs when its trigger fires (a schedule, or by hand
from the admin panel). It reaches the world only through tool servers its business provides, and
everything going into it and out of it is reviewed before it happens. The harness keeps no
business's data: each run's record goes to a tool of the business's own.

It's open source (MIT) at [github.com/openp41ge/harness](https://github.com/openp41ge/harness).

## These docs

- [How it works](how-it-works.html): what runs where, and what a run is.
- [Sets, tool servers and agents](manifests.html): the manifests a business applies.
- [Reviews and stops](reviews.html): what's reviewed, and why any finding stops the run.
- [Policies](policies.html): the harness's own, a set's own, and how to write one.
- [Records and reports](records.html): what a business is handed of each run.
- [Writing a tool server](tool-servers.html): MCP, healthchecks, credentials and egress.
- [The config API and tokens](config-api.html): applying a set, its secrets and its tokens.
- [The compatibility package](compat-package.html): checking manifests and tool servers first.
- [Running a harness](running.html): deploying one of your own.

Each page is also served as Markdown, at the same address ending `.md`, for tools and AI agents
to read. The manifests' JSON Schemas are at
[openp41ge.dev/harness/schemas/v1/](https://openp41ge.dev/harness/schemas/v1/manifest.schema.json).
