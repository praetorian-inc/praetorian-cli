# Changelog

# 2.7.4
- [New] `user remove --force` in the Aegis console also removes a Linux account the Aegis v2 endpoint has no ownership record for

# 2.7.3
- [Update] `update asset -s` now applies the status to the asset's whole application group, as the web UI does; add `--no-cascade` to change only the given asset

# 2.7.2
- [Update] Updated the credential API shape

# 2.7.1
- [Bug fix] `--credential` on `run tool` and `add job` now selects a saved web-auth login when the target is a web application or webpage, instead of failing the job at credential retrieval
- [Update] Added `-c/--command` to `guard vm ssh` to run a command on an Engineer VM instead of opening a shell

# 2.7.0
- [New Feature] Added `guard agent mcp headers` so Claude Code can connect to Guard's hosted MCP server with a Guard API key. See `docs/mcp.md`

# 2.6.3
- [New Feature] Added `guard bounty programs` and `guard bounty findings`: a cross-tenant, CLI-queryable feed of bug bounty findings ranked by severity and proof level, with HackerOne submission state and filters by program, state, proof, and submission status (Praetorian engineers only)
- [Update] `add risk` now creates through `POST /risk`; `update risk` and `delete risk` address one risk by its exact key

# 2.6.2
- [Update] Added `--praetorian` to `get file`, `list files`, and `delete file` so those commands can target the Praetorian-only partition

# 2.6.0
- [New Feature] Added Aegis v2 endpoint inventory, enrollment approval, capability execution, lifecycle status and cancellation, Linux user management, Cloudflare tunnel management and runtime diagnostics, and verified artifact downloads
- [New Feature] Added External, Internal, Cloud, Web Application, and LLM Application Hunts with interactive target selection, run-scoped credentials, safety controls, and endpoint-only execution for Internal Hunts
- [New Feature] Added the unified `guard hunt open <hunt-id>` interface for overview metrics, vulnerabilities, workflow iterations, finalized logs, memory, chat, and HITL approvals
- [New Feature] Added Hunt findings/evidence, memory CRUD, workflow visualization, live chat and steering, interaction watching, projected cost, lifecycle controls, and exact workflow-to-conversation navigation
- [New Feature] Added operator-controlled Marcus Agent mode with delegated-agent navigation, targeted guidance, branch cancellation, endpoint approvals, and ephemeral credential or MFA responses
- [New Feature] Added Aegis v2 host egress policy management, including built-in protections and custom IPv4/IPv6/CIDR deny rules with optional TCP-port scopes
- [New Feature] Added secret-safe Active Directory credential creation and endpoint authorization for Internal Hunts
- [Update] Expanded the public SDK for Hunts, conversations, interactions, Aegis v2 endpoint execution, verified files, entity resolution, and endpoint network policy
- [Performance] Added cached Hunt views and a shared cancellable HTTP transport so fullscreen Hunt operations remain responsive without periodic polling
- [Bug fix] Added `add file --praetorian` so explicitly named and automatically placed uploads can target the Praetorian-only partition
- [Bug fix] Isolated legacy and Aegis v2 inventory failures so healthy agents remain visible, with partial-load warnings and distinct failed/empty states in single- and multi-account views
- [Bug fix] Routed `guard list aegis` through the current agent formatter and removed unsupported pagination options

# 2.5.0
- [New Feature] Added the `vm` command group for ad-hoc Engineer VM cloud workspaces (Praetorian engineers only): `launch`, `list`, `status`, `pause`, `resume`, `extend`, `archive`, `revive`, plus `ssh` and `code-server` access

# 2.4.9
- [New Feature] Added retest command
- [New Feature] Added additional metadata to the `list accounts --details` result
- [Performance] Reuse HTTP Request Sessions for paginated queries and cache auth tokens between commands

# 2.4.8
- [Update] Improved support for file uploads

# 2.4.7
- [Update] Added an `aws_endpoint_url` keychain profile option 

# 2.4.6
- [New Feature] Added the `guard list conversations` and `guard get conversation` commands
- [New Feature] Added a new `guard query` command to build custom queries against the API
- [New Feature] Enriched the evidence available from `guard get risk`
- [New Feature] Added Web Application authentication setup support to `guard add credential webauth`

# 2.4.5
- [Bug fix] Improved the `guard console` completion menu to use a compact multi-column grid with a smaller idle gap below the prompt

# 2.4.4
- [Bug fix] Updated to new API requirements for credential retrieval, see `guard get credential`

# 2.4.3
- [New Feature] Added static token credentials for Web Applications, see `guard add credential webauth`

# 2.4.2
- [New Feature] Added automatic cloud credential refresh to the `guard access` command
- [Update] Updated the customer onboard to new API standard
 
# 2.4.1
- [Bug fix] Improve the intutiveness of the `guard run list` command

# 2.4.0
- [New Feature] Interactive operator console (`guard console`) with Metasploit-style workflow — `use <tool>`, `show targets`, `set target`, `run`
- [New Feature] Marcus Aurelius AI integration — inline queries (`guard ask`), multi-turn conversation (`guard marcus`), file analysis and ingestion
- [New Feature] Local security tool execution — install Praetorian binaries (`guard run install brutus`), run locally with auto-upload to Guard
- [New Feature] All 141 backend capabilities accessible via `use <name>` or `use <#>` in console
- [New Feature] Engagement management, fulltext search (`find`), evidence hydration, live job tracking, and report generation

# 2.3.5
- [New Feature] Added the export report command

# 2.3.4
- [New Feature] Added `--tag`/`-g` flag to `add risk` and `update risk` CLI commands for tagging risks
- [New Feature] Added required `--role`/`-r` option (`admin`, `analyst`, `readonly`) to the `link account` CLI command for RBAC-aware collaborator account creation
- [Bug Fix] Fixed tags in risk add/update being double-nested, which caused 400 errors from the API

# 2.3.3
- [New Feature] Updated to allow for the new Full-text search field in Guard queries.

# 2.3.2
- [Bug fix] Change the authentication headers

# 2.3.1
- [New Feature] Added capability schedule support
  - See the SDK's `Schedule` 
  - The `guard list schedules` and `get schedules` work as well.
    - Updating and creating schedules is reserved for the SDK.

# 2.3.0
- [New Feature] Rebranded to the Guard platform
  - `guard` is a direct replacement to `praetorian chariot`
  - The SDK's `Chariot` and `praetorian chariot` remain for backwards compatibility

# 2.2.17
- [New Feature] Add comments to seeds and presseds via the SDK

# 2.2.16
- [Bug fix] Expand what is considered a note for removal from risks.

# 2.2.15
- [New Feature] Added support for removing notes from risks.
  - See `praetorian chariot update risk --help` for more information.
  - The value used is the index of the note to remove. i.e. 0 for first. -1 for latest. 

# 2.2.14
- [New Feature] Added support for the encrypted file store partition.

# 2.2.13
- [New Feature] Add credential IDs to aegis jobs

# 2.2.12
- [Bug fix] Updated the risk's affected assets query to handle ports and webpages.

# 2.2.11
- [Bug fix] Updated Aegis TUI to not set offline agents

# 2.2.10
- [Update] Updated the aegis agent endpoint

# 2.2.9
- [Bug fix] Optimized a risk query

# 2.2.8
- [Bug fix] Improved large file downloads
- [Bug fix] Fixed credential retrieval operations
- [Bug fix] Fixed a web application test case

# 2.2.7
- [Bug fix] Fixed offset support for risk list

# 2.2.6
- [New Feature] Better risk list filtering
  - Now risk list supports a `contains` filter.

# 2.2.5
- [New Feature] Interactive conversation with Chariot AI assistant
  - See `praetorian chariot agent conversation`
- [New Feature] Expanded configuration options

# 2.2.4

- [New Feature] Webpage and Webapplication support
  - See `sdk.webpage` 

# 2.2.3

- [Bug fix] Fixed adding assets of different type than `asset`
- [New feature] Added ability to query the live Chariot schema
  - See `praetorian chariot get schema`

# 2.2.2

- [New feature] Integreation with Chariot's Aegis 
  - See `praetorian chariot aegis` to load a new TUI for operators to interact with Aegis instances
  - See `praetorian chariot aegis --help` to see new CLI commands
- [New feature] Ability to query for scanners 
  - Scanners are useful for determining the last time an IP address was used by Chariot

# 2.2.1

- [Bug fix] Fixed an issue for filtering by an asset's attack surface

# 2.2.0

- [New feature] Chariot MCP server
- [New feature] Inline documentation for entities in the SDK


# 2.1.5

- [New feature] Added support for new Asset types like Repositories
- [New feature] Added support for proxying all cli traffic
  - Define a `proxy` entry in your keychain file.

## 2.1.4

- [Bug fix] Fixed `list credentials` argument error

## 2.1.3

- [New Feature] API Key authentication is now the primary authentication
  - `praetorian configure` now prompts for API key authentication by default
- [Bug fix] Fixed a bug with API key authentication

## 2.1.2

- [New Feature] Added support for accessing Chariot credentials 
  - See `chariot list credentials` and `chariot get credentials`
  - Note: credentials are related to Chariot's Access Broker, not Chariot authentication.

## 2.1.1

- [New Feature] Added preliminary support for listing Chariot capabilities
- [New Feature] Added preliminary support for API Keys
- [Bug fix] Fixed an unhandled exception (`NameError: name 'chariot' is
  not defined`) that occurred when getting a non-200 HTTP response from
  Chariot

## 2.1.0

- [New Feature] Add job now supports an inline JSON with the `--config` option
- [New Feature] Configurations now support multiple `--entry` key-value pairs instead of `--value`

## 2.0.9

- [New Feature] Added support for running the my() function with a raw JSON graph query.

## 2.0.8

- [New Feature] Added support for settings and configurations.
- [Bug fix] Corrected the bug when `--offset` is used.

## 2.0.7

- [New Feature] Preseeds can now be added or updated
  - See `chariot add preseed` and `chariot update preseed`
- [New Feature] Additional Query operators, fields, and length has been added
- [Bug fix] Removed CLI enforcement of allowed `capability` on `chariot add job`
  - An error will be thrown from Chariot if a capability does not exist

## 2.0.6

- [Bug fix] Fixed the offset calculation for automatic backoffs on large queries.

## 2.0.5

- [New feature] Ability to set a manual surface on an asset and manual capability on a risk.

## 2.0.4

- [New feature] Optimized page size for graph queries with automatic backoff for large queries.

## 2.0.3

- [Bug fix] Lowered the page size for graph queries.

## 2.0.2

- [New feature] The Chariot.my() function now optimizes the search query when feasible.

## 2.0.1

- [Internal update] The backend API now expects `affiliation` as the agent name
  for asset affiliation. We have updated the CLI to match that.

## 2.0.0

- [Breaking change] The API layer has changed to work with the new my API.
  - See the changes in Chariot.my()
- [Breaking change] There are two changes in the CLI command layer:
  - When searching using terms prefixed by `status:`, `source:`, `name:`,
    and `dns:`, you will now need to provide the `--kind` argument
    to indicate the kind of records you want. Available kinds are:
    `asset`, `risk`, `attribute`, `seed`, `preseed`, and `others`.
  - Searching by the `ip:` prefix is removed.

## 1.6.5

- [New feature] Added ability to add asset with chosen status.

## 1.6.4

- [Breaking change] The `delete` function in the `Chariot` class was renamed to `delete_by_key`.
  The `delete` function is a new one that takes the more general `body` and `query` arguments.
- [New feature] The `chariot delete file` command was added.

## 1.6.3

- [Breaking change] The `agent attribution` command is renamed to `agent affiliation` command.
  - See `praetorian chariot agent affiliation --help` for new invocation syntax.
- [New feature] Added asset as an available type for the `affiliation` command.

## 1.6.2

- [New feature] keychain.ini file is now optional. Users can pass login credentials via
  in-memory environment variables.
- [Bug fix] Process AI attribution results as plain text

## 1.6.1

- [New feature] Added support for risk attribution.
- [Breaking change] Risks.delete() now takes an additional status parameter.
- [Breaking change] Risk statuses were updated. See globals.py for new values.
- [Breaking change] The file download API was updated to be easier to use:
  - Chariot.download() now returns the bytes of the file. It does not save the file.
  - Files.get() now returns the bytes of the file. It does not save the file.
  - Files.save() saves the content of Files.get() in a file.
  - Change usages of Files.get() to Files.save()
  - Change usages of Chariot.download() to Files.save()

## 1.6.0 (2025-01-29)

- [Breaking change] Asset statuses are changed to A, D, P, F. Scan level is
  now set globally for all assets in the Settings page in the Web UI.
- [New feature] Added support for listing statistics on risks, assets, jobs, and more.
- [New feature] Added support for seed approval.
- [New feature] Added support for pre-seed approval.
- [New feature] Added support for pulling detailed information on CVEs.

## 1.5.9 (2024-12-30)

- [New feature] Added support for the discovery-only scan level for attributes.

## 1.5.8 (2024-12-27)

- [New feature] Added support for the discovery-only scan level for seeds.

## 1.5.7 (2024-12-24)

- [New feature] Added support for updating attributes.

## 1.5.6 (2024-12-23)

- [New feature] Added operations for adding, updating, deleting, and retrieving seeds.
- [New feature] Added support for provide username and password using environment
  variables -- `PRAETORIAN_CLI_USERNAME`, `PRAETORIAN_CLI_PASSWORD`.

## 1.5.5 (2024-12-13)

- [New feature] Added version check. The CLI now prompts the user to upgrade if a newer
  version is available on PyPI.
- [Bug fix] Pagination when searching for `#seed` is fixed.

## 1.5.4 (2024-11-22)

- [New feature] Add the option to specify the capabilities to run when adding scan
  jobs for assets.

## 1.5.3 (2024-11-14)

- [Bug] Fixed an error with the `list` and `search` commands.
- [Misc] Additional status of 'P', 'PL' have been added for assets.

## 1.5.2 (2024-10-25)

- [Breaking change] The `D` status for risks is expanded to `DE`, DI`, `DL`, `DM`,
`DH`, and `DC`for the severity levels of exposure, info, low, medium, high, and
critical.`D` is no longer a valid status for risks
- [Misc] Improved in-app documentation, where the `--help` text includes
  more example usages.

## 1.5.1 (2024-10-15)

- [Bug fix] Fixed errors in functions related to principals in
  the Accounts class

## 1.5.0 (2024-10-15)

- [Breaking change] `username`, `password`, `client_id` instance
  attributes of the `Keychain` class are now accessed by functions
  of the same names, ie, `username()`, `password()`, and `client_id()`
- [Breaking change] `api` instance attribute of the `Keychain`
  class is now accessed by the `base_url()` function
- [Breaking change] 'T', 'I', 'R', and 'O' are no longer valid
  statuses for risks
