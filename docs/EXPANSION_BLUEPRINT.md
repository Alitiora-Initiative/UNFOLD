# UNFOLD Expansion Blueprint
## A 5,000+ word product, engineering, efficiency, safety and launch plan

**Planning baseline:** 6 December 2026  
**Repository:** https://github.com/Alitiora-Initiative/UNFOLD  
**Document type:** forward-looking product and technical blueprint  
**Status convention:** anything described as a future addition is a proposal, not an assertion that it already exists. The current implementation boundary is recorded separately in ROADMAP.md, SECURITY_AUDIT.md and OPERATIONS.md.

---

## 1. The product that UNFOLD should become

UNFOLD should become a practical software creation environment for people who have a problem, a source file, a workflow, a website, or an idea but do not know which application to use or how to build one. The product should not position itself as another chatbot that returns a wall of text. Its central promise should be: bring the material and describe the result; UNFOLD helps turn that into a useful, interactive tool or an inspectable source project.

That promise has several distinct outcomes. A user might bring a spreadsheet and request a stock tracker. Another person may bring a policy document and ask for a staff checklist. A creator may describe a campaign and ask for a content calendar. A small business may turn an order file into an operations dashboard. A beginner may ask for a simple website. These are not the same task, and the product must not force every request through one generic generator. It should identify the requested outcome, identify the source types and risks, choose an appropriate generation pathway, and produce something the user can inspect and improve.

The product must remain honest about its capabilities. A generated interactive workspace is different from a complete code repository. A static browser preview is different from a backend application running in an isolated environment. A successful source validation is different from a passing test suite. A token being configured is different from a model actually responding. The interface, API, documentation and marketing pages should use consistent labels for each of these states. Trust should be built through visible evidence, not confidence language.

The recommended long-term identity is a unified creation system with three connected surfaces. The first is **Materialize**, which turns goals and source material into compact interactive workspaces. The second is **Code Studio**, which creates and refines actual software source files. The third is **Build & Verify**, a future isolated execution service that installs dependencies, runs tests, captures logs and returns evidence. They should share identity, project history, source provenance, AI budgets, permissions and export workflows. They should not share unsafe execution privileges.

UNFOLD should be built around a simple sequence: understand the request, inspect the source, plan the output, generate a first version, validate it, show the result, gather user feedback, and preserve each successful version. The first experience should be understandable to a nontechnical person. Advanced settings should be available without overwhelming the main path. The system should give the user control over data, AI spend, visibility and whether a generated project is ever run.

## 2. Product principles that must never be sacrificed

The first principle is **truthfulness**. The system should never claim an integration is connected when only a form exists. It should never display invented live records, fabricated analytics, fake exchange rates, or placeholder API results as if they were real. When an external service cannot be reached, the product should show the limitation and preserve the user’s work. A failed AI call should not create an apparently successful empty project.

The second principle is **user ownership**. Private workspaces, projects, source documents, build artifacts and usage history belong to the authenticated account that created them. Every read, update, restore, delete, export, search, background job and artifact download must enforce that ownership. The server must derive ownership from verified identity, not a user-supplied owner identifier in JSON. Collaboration should be an explicit permission grant, not an accidental consequence of knowing an object ID.

The third principle is **safe by default**. Uploaded documents and generated source are untrusted. A source file may contain prompt injection. A website may contain malicious instructions. A generated package may have install scripts that try to read secrets. A preview may attempt to navigate, contact external servers or access browser storage. The API process must not execute arbitrary generated files. The future worker must not share secrets, host filesystem paths, internal networks, metadata credentials or production databases with untrusted workloads.

The fourth principle is **efficiency before complexity**. A small, well-structured application with clear boundaries is better than a large collection of half-connected services. Use synchronous request handling for short operations and a durable queue for long-running generation, extraction or builds. Cache only data with a clear invalidation strategy. Avoid duplicate uploads and repeated embeddings. Stream progress where it materially improves the experience. Keep expensive model calls bounded by per-request, per-user and global budgets.

The fifth principle is **reversibility**. Changes should create versions. Restores should create new versions rather than erase history. Database changes should be migrations. Worker execution should be disposable. User deletion should follow an explicit data lifecycle. Releases should be traceable to tested commits. The system should make it possible to determine what changed, why it changed and how to recover.

The sixth principle is **accessibility and global usability**. UNFOLD should work with keyboard navigation, screen readers, narrow screens, varied connection quality and different levels of technical confidence. It should avoid assuming that users have a high-end computer, paid cloud account, local GPU, bank card or developer vocabulary. The product can support advanced stacks, but the initial experience should remain plain and understandable.

## 3. The ideal user journey

The start screen should ask what the person is trying to achieve, not force them to choose a model or framework. The first interaction should be a clear text field with examples such as “turn this CSV into a monthly sales tracker”, “make a checklist from this document”, or “build a small website for my project”. An upload area should support the file types that are actually enabled on the server. The interface should explain file-size limits and what happens to source data.

After the user submits a request, UNFOLD should perform a lightweight classification step. It should identify whether the request is best suited to an interactive workspace, a code project, source extraction only, or a clarifying question. This classification should be grounded in a structured result with a confidence score and a short reason. A high-confidence, low-risk request can proceed automatically. A request involving payments, personal data, external integrations, destructive changes or production deployment should receive a review stage before any consequential action.

A planning view should show what UNFOLD intends to create. It should list the pages or sections, important data fields, user actions, external services, and assumptions. The user should be able to change the plan before generation. This is especially important for users who cannot read code. A clear plan also gives the system a reference against which it can check the generated output.

Generation should produce a visible progress state. If the work takes longer than a short request, the product should use a background job and expose stages such as “reading source”, “planning”, “generating”, “checking”, and “ready for review”. Each stage should be backed by a real job state. The browser must not show a fake percentage that has no relation to execution. When the provider fails, the user should see a brief actionable error and an option to retry after the service is available.

After generation, the result should open in an editor-like workspace. It should have an obvious way to change content, inspect source, preview supported output, review warnings, restore previous versions and export. The first screen should not dump all technical metadata. Advanced details such as file manifests, build logs, model route, token usage and validation output can be shown in collapsible diagnostic panels.

Returning users should see recent work, searchable history and simple project labels. They should be able to reopen the last active creation without rebuilding it. A clear account usage panel should display request and token allowances, but should distinguish estimated tokens from provider-reported tokens and should not present tokens as money. The application should preserve text drafts locally while making it clear that unsaved data has not yet reached the server.

## 4. A proper Materialize planner and compiler

The current workspace output schema is a useful foundation, but a mature system should separate interpretation from rendering. A **planner** should turn the user request into an internal specification. That specification should describe the purpose, audience, data entities, user actions, validations, calculated values, source evidence, uncertainty, and presentation layout. A **compiler** should then translate that specification into the small approved component schema the browser understands.

The planner must not be trusted to invent source facts. It should label each data element as extracted, user-entered, calculated, or assumed. Calculations should include their formula or explanation. Assumptions should be visible and editable. Missing values should remain missing. The output should not fill a table with plausible-looking fake records just to make the interface appear complete.

The compiler should validate more than JSON shape. It should check that every referenced field exists, every table row has the expected number of columns, each action points to an allowed operation, required labels are present, and data types match their declared controls. It should reject unsupported component kinds, dangerously large collections, unreasonable nesting, invalid colours or styles if those are later supported, and untrusted raw HTML. A successful model response should pass both schema validation and semantic validation before storage.

The component library should remain intentionally small and dependable. It can expand with cards, metric blocks, tables, lists, checklists, forms, date fields, select fields, tabs, charts and simple navigation. Each component must have a documented data contract, rendering rule, accessibility behaviour and test. Do not add a widget merely because it looks attractive. Every component should make a practical task easier and have a defined interaction model.

Controls must persist their state if the user expects that state to survive a reload. A checkbox in an interactive checklist should not be a decorative checkbox whose value disappears. A form should validate user input. A filter should actually change the displayed records. A button should perform the action described by its label. The system should distinguish local-only state, saved application data and external side effects. Before supporting an external action such as sending an email or creating an invoice, add a confirmation and permission model.

An internal schema version should be stored on every generated workspace. When the component model changes, a migration layer should upgrade old documents or provide a compatibility renderer. The system must be able to display old workspaces even after the generation prompt or component library has evolved. Schema versioning should be independent from the user-visible workspace version number.

## 5. Source ingestion and document intelligence

The product should expand input support in a deliberate order. The current foundation supports text, Markdown, CSV, JSON, selectable-text PDF and image uploads within bounded limits. The next additions should improve extraction quality and metadata rather than simply increase the maximum upload size.

For scanned PDF files, add OCR as a separate extraction stage. The OCR system should return extracted text, page numbers, detected reading order and a confidence estimate when available. It should preserve the original document page count and mark pages with poor extraction quality. The user should be able to compare extracted text against the page image. OCR should not silently transform an unreadable page into invented text. If a document contains handwriting, tables or complex layouts, the interface should state that extraction can be imperfect.

For office documents, support DOCX and spreadsheet formats with explicit limits. DOCX extraction should preserve headings, paragraphs, tables and source order. Spreadsheet extraction should preserve sheet names, row/column labels, data types and formula values where they can be read. The product should avoid treating a formula's cached value as a freshly calculated result unless a calculation engine has actually run. Large workbooks should be sampled transparently and allow the user to choose relevant sheets.

Audio ingestion should be a distinct pipeline. It should store a temporary input object, validate media type and duration, submit a transcription job to a configured transcription provider, and produce a timestamped transcript. Users should be able to correct names and terms before turning the transcript into an application. Diarization, language detection and translation should each be optional capabilities with a clear reliability note. Audio should be deleted according to the configured retention policy after extraction unless the user chooses to save it.

Video ingestion should initially extract metadata, audio transcript, captions and selected frame images rather than attempting to send entire videos into a general model. The interface should show sampled timestamps and allow the user to select which frames matter. This saves resources and makes the resulting application easier to verify. Video processing should be asynchronous, rate-limited and subject to duration and file-size caps.

Source provenance should be a first-class object. For every extracted claim, retain the source file identifier, page or timestamp, extraction method, and confidence or uncertainty where available. A generated dashboard should be able to show where a value came from. This is especially important for legal, financial, operational and policy documents. Provenance should survive version updates and exports.

## 6. Safe public-web ingestion

A user may eventually paste a URL and ask UNFOLD to build a tool from the website. That feature is useful but introduces a serious server-side request forgery risk. A safe URL ingestor should be a separate service with a strict outbound network policy. It must accept only supported schemes, reject credentials embedded in the URL, resolve DNS before connection, block loopback, private, link-local, multicast and reserved address ranges, and re-check the destination after redirects and DNS changes.

The service should not be able to access cloud metadata endpoints, internal administration services, database hosts, Redis, private cluster addresses or arbitrary ports. The fetcher should use an outbound proxy or network policy that makes these restrictions enforceable outside the application code. It should cap redirects, response bytes, connection time, total time, decompressed size and the number of fetched resources. It should not execute JavaScript or browser automation on arbitrary pages by default.

The fetched page should be treated as hostile source material. Its visible text, metadata and links can contain instructions aimed at the model. The extraction pipeline should label this content as untrusted data and keep it separate from system instructions. Scripts, hidden text, forms and tracking pixels should not be executed or followed unless a separately reviewed crawler design specifically requires them.

Robots policies, copyright, terms of service and rate limits should be considered. The product should not encourage users to copy private, paywalled or restricted content. A URL import should show the page title, source domain, retrieval time and content that was actually extracted. If the target changes or becomes unavailable, the previous source snapshot should remain identifiable. Never claim that a page was fully analysed when only its title or a small excerpt was retrieved.

## 7. Code Studio: from source generator to engineering workspace

Code Studio should generate projects that can be inspected, iterated, tested and handed off. It should not be a novelty that returns a ZIP file with a collection of inconsistent files. Each project should have a consistent manifest describing the stack, entry point, runtime, package manager, test command, supported environment variables, build command, output directory, and any external services required.

Generation should begin with a plan that breaks the requested product into user flows, screens, APIs, data models, permissions, integrations and tests. The user should be able to review that plan before the full source generation. This helps avoid wasting model tokens on a large project that misunderstood the goal. It also supports phased delivery: first a minimal useful version, then database, authentication, integrations and operational features.

A project should include a README, environment example, local run instructions and tests that match the selected stack. If an external integration is included, its requirements must be documented. Never fabricate a real API key or state that an integration is connected. Example values must be clearly marked as placeholders and must not resemble real production data. Test fixtures should be separate from runtime seed data.

Project refinement should use file-aware edits. It should identify the smallest set of files that need changing, preserve unrelated features and return a patch or complete project only after consistency checks. The model should be told which files are authoritative and which are generated outputs. A refactor should update imports, tests, documentation and package manifests together. The system should not silently replace a real integration with a mock response to make tests pass.

Before writing a new version, compare the candidate against the current project. Reject unexpected file deletions, mass renames, secret-like strings, suspicious permissions or a major size increase unless the requested change justifies them. Generate a review summary showing added, removed and modified files, static warnings and which tests were run. The user should be able to inspect a unified diff and restore a prior version.

The next Code Studio capabilities should include project duplication, named milestones, branch-like workstreams, download as ZIP, export to GitHub through an explicit review step, and release tags. A GitHub export must create a branch or pull request before writing directly to a protected primary branch. It should clearly display which repository and branch will be affected and require explicit authorization for every repository write.

## 8. Build & Verify: a disposable execution worker

The largest missing architectural capability is safe execution of arbitrary generated projects. The FastAPI service must never import or run generated files. Build and test workloads should execute in a separate worker environment with a narrow API contract. The API submits a job; a queue stores its state; a worker claims it, downloads a short-lived source artifact, runs the declared commands in a disposable environment, collects bounded logs and result metadata, and destroys the environment.

The worker should be isolated at more than one layer. Use an unprivileged container or microVM runtime, a dedicated worker identity, read-only base image, isolated temporary workspace, no host Docker socket, no host filesystem mounts, no production credentials, no shared writable cache between tenants, and an explicit allow-list for permitted runtime commands. Deny outbound network access by default. If package installation is permitted, use a controlled egress proxy and allow-list package registries. Never let a build reach internal services or the cloud metadata endpoint.

Resource ceilings must be enforced by the runtime, not only by a timer in Python. Each job needs CPU, memory, process count, file-size, disk, execution-time, open-file and output-log limits. The worker must terminate the entire process tree on timeout and destroy temporary storage after the job. Container defaults are not a security policy; resource limits need to be explicitly configured. A job should never be able to exhaust the host by spawning processes, generating huge logs or filling storage.

The job queue should have states such as queued, claimed, preparing, running, collecting, succeeded, failed, cancelled and timed_out. Each transition should be persisted with a timestamp and attempt counter. Jobs should be idempotent or protected by an execution key so a retry does not accidentally trigger duplicate external side effects. Worker heartbeats should allow the queue to reclaim jobs from a dead worker only after a safe timeout. Do not run arbitrary deployment commands in the verification worker.

The API should return a job identifier and allow the browser to poll or subscribe to progress. The UI should show the command being run, not any hidden secret. The final result should include exit status, duration, test summary, artifact metadata and a short log excerpt. Full logs should be available only to the owning account and should be size-bounded. The worker should redact environment values and common credential patterns before logs are persisted.

The first supported worker target should be simple HTML/CSS/JavaScript projects and Python projects with a pinned dependency file. React and Vite builds can follow after the runner reliably handles dependency installation and output capture. Backend application preview should be a later phase because long-running network services require port proxying, authentication, process supervision and additional isolation. The product should say exactly which run type was used: static preview, unit test, build test, backend preview or not yet supported.

## 9. Managed database and migration strategy

SQLite is useful for local development and a single persistent instance. It is not the long-term shared data layer for multiple independent application instances. UNFOLD should move application records, project versions, usage events, job states and permission records to a managed PostgreSQL database before horizontal scaling.

The database schema should be versioned through migrations checked into the repository. Each migration should have an increasing version, an explicit purpose, reversible steps where safe, and a tested path from the previous production version. The deployment process should apply migrations once through a controlled release step rather than having every web worker race to alter tables on startup. Schema changes should be backward compatible during rolling deployments: add a field, deploy code that understands both states, backfill, then remove the old field in a later release.

Every tenant-owned table should have an owner or tenant key and appropriate indexes. Postgres row-level security should be used as a second layer of protection where the connection architecture supports it. RLS policies must be tested for SELECT, INSERT, UPDATE and DELETE, including attempts to change owner identifiers. Application-level ownership checks remain necessary. A service credential with broad access must never be exposed to the browser.

Use a connection pool sized for the hosting platform and database limit. Serverless or short-lived API instances may need a transaction pooler; migration tools and operations that require session state may need a direct connection. Connection pool settings should be documented and measured. Use prepared statements and indexes based on actual query plans, not assumptions.

Backups must be enabled and periodically tested. A backup that has never been restored is not a verified recovery plan. The operations team should rehearse restoring to a separate environment, checking row counts, checking tenant access and replaying only the migrations required to reach the current schema. Define recovery point and recovery time targets before promising uptime.

The migration from local SQLite should be explicit. Provide a one-time export tool that validates every row, preserves owner identity under a documented mapping, verifies version snapshots and counts records before and after import. Do not move the old local owner data into a new real account without the user's confirmation. If multiple users have shared one local database historically, ownership must be reviewed before import. Never infer that all legacy records belong to the first person who signs in.

## 10. Identity, permissions and collaboration

The current user authentication foundation should be extended only after the dedicated identity project is configured and tested. Signup, email confirmation, login, OAuth, password recovery, session refresh and signout must work on the actual production hostname. A two-account test should prove that one user cannot read or alter another user's records. The test suite should include IDs guessed from URLs, version restore routes, file downloads, project search, job logs, preview URLs and export operations.

For collaboration, introduce explicit roles such as owner, editor, commenter and viewer. Roles should be scoped to a project or workspace. The owner can transfer or revoke access; an editor can modify but not necessarily delete; a commenter can leave feedback; a viewer can inspect and export only if the owner grants that ability. Every permission change should create an audit event. Sharing links should be optional, revocable and expire by default.

An organization or team layer may eventually support small agencies, schools, studios and companies. A team should have members, roles, shared workspaces, seat limits and an owner-controlled billing account. Individual and team data should not be mixed accidentally. A user who belongs to multiple teams must choose the workspace context, and every API call must resolve the correct tenant membership.

Do not build social features before private tenant boundaries and deletion workflows are dependable. Public galleries, template marketplaces and shared projects can be valuable, but they need moderation, reporting, copyright review, takedown handling and controls over secrets or personal data. A public project must be deliberately published, not made public because its creator forgot a setting.

## 11. Durable jobs and application architecture

Long-running operations should be represented as durable jobs rather than being tied to one web request. Source extraction, large generation tasks, OCR, transcription, project builds, imports and exports may take longer than a normal HTTP request. A worker queue lets the API return a job ID and lets the user safely refresh the page or sign in again without losing the task's status.

The queue should use persistent job records and clear idempotency rules. Each job should declare its owner, action type, input artifact, requested model route, token ceiling, priority, timestamps, retry count, state and result reference. The worker should claim a job transactionally so only one worker runs it at a time. A lease or heartbeat should be used so abandoned work can be detected without duplicating successful work. Retry policy should distinguish temporary provider errors from invalid input, quota failures and security rejections.

The job queue must carry authorization context. A worker should not trust an owner ID supplied inside an arbitrary payload; it should load the job record from the database and obtain owner identity from that trusted record. Before writing results, it should ensure the project still exists and the requesting user still has permission. If the user deletes the project while a job is running, the worker should cancel safely or discard the result according to a defined policy.

FastAPI background tasks may help with small operations that complete within the same process, but they are not a substitute for a separate, durable worker for heavy build or extraction tasks. The system should be able to restart the API server without losing the job queue. Queue metrics should include waiting time, execution time, failure rate, retry count and age of the oldest queued item.

Keep the architecture modular without creating unnecessary microservices. The first production version may use one API service, one managed Postgres database, one Redis service, and one isolated worker deployment. A separate ingestion service or media worker can be added only when resource isolation or scaling demands it. Deploy each component only when the product has evidence that the separate boundary is needed.

## 12. AI routing, model quality and fallback design

Model selection should be a server-side policy, not a browser-controlled string. Each task type should have a routing profile describing acceptable models, provider, maximum context, response schema support, vision support, latency expectation, cost class and fallback rules. The user may choose a preference such as “faster” or “more detailed”, but the application must validate it against the server's allowed model catalogue.

A model route should be explicitly pinned where reproducibility or price control matters. If provider routing is automatic, store the returned model and provider metadata when available. Do not silently send a request to a different model after a failure if that changes quality, privacy or costs. A fallback may be offered as a user-visible retry option, but a change of provider should be recorded.

The current use of structured JSON responses is valuable. Keep strict schema output where providers support it, then validate it locally. Do not assume schema mode guarantees semantic correctness. Add field-level validators, length limits, forbidden path checks, code-quality tests, source fact checks and a rejection path. If the model response is malformed, return a clear error and preserve the previous version.

Create an evaluation dataset for each role: materializer, vision, code generation, refinement, extraction and later OCR/transcription. Each sample should contain a request, test source if any, expected structural outcome and a scoring rubric. Evaluate correctness, schema adherence, refusal of unsupported claims, source fidelity, accessibility, test coverage, runtime reliability, cost and latency. Store evaluation versions and compare new model routes against the current stable route before changing defaults.

Model updates should be staged. Start with a small internal sample, run the regression suite, review high-risk failures, then enable a percentage of users if the deployment supports controlled rollout. Keep the current route available for rollback. A new model is not better just because it is larger or newer. Measure task success and cost per accepted result.

## 13. Token budgets, pricing and AI spending controls

The new monthly ledger is a first operational safety layer. It should be extended with per-action ceilings, per-user token budgets, organization budgets, global provider spending caps, daily anomaly checks and support tools. A single user should not be able to trigger a large number of simultaneous jobs that consume every global credit. A reservation must be created before sending the request and must be settled or safely released after the provider result is known.

Token counts are not the same as money. Different providers, models, input/output categories, cached tokens, images, audio and hidden reasoning may have different prices. The application should store a versioned pricing catalogue with source, retrieval date, provider, model, unit, currency and effective date. A price estimate should identify itself as an estimate. The actual invoice remains the reconciliation source. If a provider does not expose enough usage detail, mark the cost as unknown rather than pretending to calculate it.

Provide users with a clear view of their usage period, requests consumed, estimated or provider-reported tokens, remaining allowance and failed calls. Team owners should see an aggregate view only for members within their billing account, with permission controls. Do not expose one user's prompt or result to another team member just because the usage is aggregated.

Global spend protection should stop new paid inference before a provider account exceeds its monthly ceiling. Use alert thresholds, a hard stop and an emergency disable flag. The emergency flag should allow an operator to disable a single provider route without disabling the ability to open and export existing work. Do not automatically upgrade a user to a paid tier or run a charge without explicit consent.

The user-facing product should explain what consumes an allowance. A model call to generate a workspace, refine a project, read an image or transcribe audio should be clearly identified. A retry after a provider timeout may have reached the provider and consumed resources, so the system should not promise that all failed network requests cost nothing. Any billing terms should be reviewed before monetary charges are introduced.

## 14. Observability and operational diagnostics

Production operations need to answer basic questions quickly: Is the API alive? Can it reach the database? Is Redis reachable? Is the selected model configured? Are requests waiting? Is the worker alive? Are errors increasing? Are latency and costs changing? Are any tenants using unusual amounts of capacity? A single “green” health badge cannot answer these.

Introduce structured logs with request IDs, job IDs, owner IDs represented by a safe internal identifier or keyed hash, route names, status codes, duration and error class. Do not log prompt text, source documents, raw model responses, cookies, authorization headers, provider tokens or secrets. Redaction should happen before data reaches the log exporter, not only in the dashboard.

Add distributed traces around the request lifecycle. A trace should connect the API request, rate limit check, quota reservation, source extraction, model call, validation, storage write and job dispatch. A background job should continue the trace using a safe trace context. Trace attributes should be bounded and non-sensitive. The system should not create a span per token or per character.

Metrics should include API request count, status codes, latency histograms, active requests, model call totals, token totals, reservation count, quota rejections, provider errors, queue depth, worker duration, OCR duration, database pool saturation and Redis errors. Add service-level objectives after a real baseline has been measured. Alert on sustained user impact, not every isolated transient error.

Use a dashboard that separates infrastructure health from product success. Infrastructure can be up while model generation is failing. A model can be available while quality has regressed. Track successful materializations, valid project outputs, test pass rate, user edits, project reopens, export success and user retention. Avoid vanity metrics that can be increased by low-quality generation.

Telemetry retention should be limited and documented. Access to production logs should be role-based. User-facing diagnostics should show safe details and a request identifier that support can use without asking the user to reveal private content.

## 15. Search, knowledge and project memory

Search should operate across the user's own workspaces, source assets, code projects, version metadata, notes and later build logs. Every search query must be scoped to the authenticated user or an explicitly selected team. Embeddings and semantic indexes should include tenant boundaries and deletion propagation. An embedding cache should not accidentally reveal that another user submitted the same private document.

The search system should combine exact text search with semantic retrieval. Exact matching is best for project names, error codes, file paths, IDs and known phrases. Semantic search is better for conceptually similar descriptions. The interface should state which method was used, and it should not silently claim semantic search when the embedding provider is unavailable. Search results should link back to the underlying project or source and include a useful excerpt.

Project memory should be explicit. A user may want UNFOLD to remember a preferred brand tone or framework, but private source documents should not silently become long-term model memory. Add a user-controlled preference profile for stable project settings, language, output style and preferred technology. Make each saved preference inspectable and deletable. Per-project notes should stay in that project unless the user promotes them to a global preference.

When generating a new project, relevant prior projects can be suggested as references, but the user must select them. The system should not mix information from unrelated private projects automatically. A user should be able to say “use the design of my previous dashboard” and explicitly select that dashboard as context. This reduces accidental context leakage and gives the user control over what is reused.

## 16. Integrations and external actions

External integrations should be introduced as narrowly scoped capabilities. GitHub export is a natural early integration because Code Studio creates source projects. The first release should create a branch or pull request and show a diff before writing to a repository. It should never push generated code to a user's primary branch without confirmation. The integration should use the minimum repository permissions required and explain exactly what will be changed.

Storage integrations may later allow users to import or export files from supported cloud drives. Email integrations may support sending a generated report, but the product must require confirmation of the recipient, subject, attachment and message. Calendar integrations may create events only after the user reviews title, date, time zone and attendees. Payment integrations are high consequence and need dedicated security and compliance work before they are offered.

Use OAuth scopes that match the requested operation. Store access and refresh tokens in a dedicated encrypted secret store, not in generated application files or the browser's local storage. Refresh tokens should be rotated where supported. Provide a connection page that lists the account, granted permissions, last used time and a disconnect button. When a provider token expires or is revoked, fail clearly and avoid asking users to paste secrets into chat.

Webhook ingestion should verify the provider's signature, reject replayed events, record a bounded event ID and make handlers idempotent. Do not trust a frontend redirect or success page to confirm an external action. For every integration, define its threat model, token lifecycle, retry semantics, rate limits, error mapping and audit requirements before enabling it.

## 17. User-created templates and sharing

Once Materialize and Code Studio generate reliable results, introduce templates that help users start quickly. A template should be a versioned specification with a clear description, intended use, inputs, expected outcome, author, license, supported schema version and validation status. It should not be an unreviewed ZIP file that runs arbitrary code.

Private templates should be available only to the owner. Team templates should be available to approved members. Public templates should go through a publishing step, metadata review and moderation. Public templates must be scanned for credential patterns, unsafe links, malware-like content and copyright complaints. The author should be able to update or unpublish a template and understand which users have copied it.

A template gallery should prioritize real task categories such as planning, tracking, reporting, study, content operations, inventory, customer support and project management. Every template listing should state what it does, which data the user needs, whether it connects to an external service and which parts require configuration. Avoid claiming that the template is “fully automated” when it requires a user to supply credentials or perform manual steps.

Remixing should create a separate copy under the new owner's account. The copied project should preserve the original attribution and license notice. It should not copy hidden owner IDs, private data, access tokens or integration sessions. A public template should contain only deliberately published content and test fixtures.

## 18. Privacy, retention and account controls

Users should be able to understand what UNFOLD stores. The account settings page should show profile data, connected identity providers, integrations, uploaded source files, generated workspaces, code projects, versions, build artifacts, usage history and any retained logs. The user should be able to export their work and request account deletion.

Retention should be purpose-based. Temporary upload files can be deleted after extraction. Build containers should be destroyed after completion. Build logs may be retained for a short period, while project source and version history may be retained until the user deletes them. Security audit events may require a separate retention schedule. The product must explain those differences before a public launch.

Deletion should be a controlled workflow. It should revoke sessions and integration tokens, mark the account as pending deletion, cancel queued jobs, prevent new access, and delete or anonymize owned records according to the published policy. Data in backups should expire according to the backup retention policy. A support operator should not be able to restore deleted content casually. Provide a clear confirmation step and make the consequences understandable.

Privacy settings should include source file retention, model provider disclosure, telemetry preferences where applicable, public sharing defaults and team visibility. Do not promise that an external AI provider never processes request content unless the provider terms and the chosen endpoint actually support that promise. Describe which provider receives which data and why.

Users should never be required to share API credentials in prompts. Integrations should use OAuth or securely stored server-side secrets with a least-privilege policy. Any future feature that stores user-defined secrets should use envelope encryption, access auditing, rotation and a deletion process. The encryption design should be reviewed by a security engineer before production use.

## 19. Accessibility, localization and low-bandwidth design

The product should be designed for global use, not a single market or a single kind of laptop. It should support a responsive layout, keyboard-only navigation, visible focus states, semantic headings, descriptive button names, accessible dialogs and screen-reader announcements for long-running jobs. Generated workspaces should inherit accessibility requirements from the approved component library.

Avoid relying only on colour to indicate success, failure or status. Tables should work on small screens through horizontal scrolling or a well-designed card view. Charts should provide text summaries and accessible data tables. Forms should have associated labels, meaningful error messages and sensible tab order. The browser preview should never become the only way to inspect or use an application.

Localization should be structured from the start. Put interface strings into a translation catalogue rather than scattering hard-coded sentences through JavaScript. Store timestamps in UTC and display them in the user's chosen or browser time zone with the zone identified for important events. Use locale-aware date, number and currency formatting. Do not assume that all users use USD, English, US date ordering or US phone number formats.

Low-bandwidth mode should reduce decorative assets, avoid unnecessary re-fetches, compress source uploads where safe, cache static assets with versioned filenames and keep the main workflow usable without animation. A user's draft should not disappear because a mobile connection briefly fails. Large uploads should display a clear size estimate and upload progress. Retry should resume when the transport supports it, rather than repeating a large file transfer blindly.

## 20. Performance and cost efficiency

Performance should be measured from the first real users, not optimized from guesses. Establish budgets for initial page load, API response time, model latency, source extraction, ZIP creation, job waiting time and database query duration. Track p50, p95 and p99 latency so a fast average does not hide a poor experience for a portion of users.

Keep the browser lightweight. Avoid loading a large frontend framework merely to render a handful of screens. Split modules by responsibility, cache static resources with content hashes and defer optional features until used. Avoid repeated DOM rebuilding when a small update is sufficient. Use request cancellation when a user navigates away from a long search. Prevent duplicate form submission while an operation is already pending.

For the backend, reuse async HTTP clients or a managed client pool where safe. Configure connection and response timeouts, bounded retries and circuit breakers. Do not retry a non-idempotent external action automatically. Use database indexes for owner-scoped listing and version retrieval. Paginate project and workspace history instead of returning unlimited records. Compress ZIP output and stream large files rather than holding an unbounded archive in memory.

Model efficiency can improve through prompt minimization, structured source extraction, smaller model routes for classification, cached embeddings, incremental refinement and user-reviewed plans. Do not send the same source document repeatedly when a safe reusable extraction is available. A document hash can identify repeated content, but hashes should not become a cross-tenant information leak. Cache keys should include tenant scope and processing configuration where needed.

The app should choose output ceilings based on task type and the plan the user approved. A simple checklist should not use the same generation ceiling as a complex code project. The UI should show the user when a task is likely to use more resources and allow them to choose a smaller first version. Budget reservation should happen before model invocation, and the system must reconcile actual provider usage after the response.

## 21. Security engineering programme

Security should be a continuous programme rather than one checklist before launch. Maintain a threat model that identifies assets, trust boundaries, attack surfaces, adversaries, abuse cases and mitigations. Update it when adding public URL fetching, code execution, cloud integrations, payments, team sharing or template publishing. Every new capability should have a security review before it is exposed to untrusted traffic.

The API should use strict request schemas, bounded payload sizes, rate limits, secure CORS, HTTPS, safe cookie and token handling, security headers and centralized error mapping. Avoid returning stack traces or raw provider responses to users. Validate filenames and archive paths before extraction or download. Protect against path traversal, zip bombs, decompression bombs, SSRF, cross-site scripting, CSRF where cookie authentication is used, SQL injection, insecure direct object references and denial-of-service patterns.

Generated source requires both static and runtime checks. Static analysis can identify suspicious patterns but cannot prove safety. Dependency scanning should check known vulnerable packages. Package lockfiles should be present where applicable. A project should disclose dependency versions and provide a list of packages. Runtime tests should run only in the isolated worker with no access to production secrets. Do not install packages from an arbitrary URL without a controlled policy.

Secrets should be managed through a dedicated secret manager or the hosting provider's encrypted environment configuration. Rotate secrets after suspected exposure. Do not print environment variables in debug pages, build logs, exceptions or support reports. Worker environments should receive only short-lived, scoped credentials, and ideally no secrets at all.

Arrange an independent penetration test before a public launch involving real users and private data. Run cross-tenant authorization tests, upload tests, worker-escape review, integration-token review, account recovery review and deletion verification. Fix critical and high-severity findings before public access. Publish a responsible vulnerability reporting contact and a private disclosure process.

## 22. Reliability, recovery and deployment

The initial production deployment should be simple and observable. One API service, one managed database, one Redis service and one isolated worker service are enough to prove the first multi-user product. Do not introduce Kubernetes or a complicated microservice mesh without measurable need. A small number of well-understood services is easier to secure, troubleshoot and afford.

Use immutable builds and reproducible dependency installs. Pin compatible major versions and use lockfiles where supported. Build the container once and deploy the same tested image through environments. Store configuration separately from source. Have distinct development, staging and production environments. Never use production user data as casual test fixtures.

Health endpoints should distinguish liveness from readiness. Liveness means the process is running and can respond. Readiness should verify that essential dependencies are available for the operations the service advertises. A missing model provider should not necessarily make the entire static app unavailable, but generation should show a degraded state. A missing database should prevent writes. A missing Redis service, when configured as required, should prevent costly requests from bypassing limits.

Deploy with a rollback plan. Database migrations should be backward compatible during rollout. Keep the previous application image available until the new release has passed smoke tests. Verify authentication, one workspace creation, one project generation with a controlled test response, one export, usage metering and a background job on staging. Live model checks should be explicitly budgeted and run only when credits and permissions are known.

Define recovery targets before promising uptime. Back up databases and object storage according to their own schedules. Test recovery to a separate environment. Document who is allowed to perform a production rollback and who is responsible for incident communication. Record deployment identifiers and the commit SHA for every release so a report can be traced to the code that was actually running.

## 23. Testing strategy and quality gates

The test suite should grow in layers. Unit tests should cover validators, path checks, quota calculations, extraction limits, model response parsing, permissions and job state transitions. API tests should cover authentication, owner isolation, request validation, rate limits, versions, download and deletion. Integration tests should run against real temporary Postgres and Redis services in CI. UI tests should exercise the most important workflows in a real browser.

The acceptance suite should include a two-user data isolation scenario. Account A creates a workspace and code project. Account B attempts to list, read, refine, restore, delete, download and search those identifiers. Every attempt must fail without revealing whether the record exists. Team tests should verify that access changes when a member is removed or a role changes.

For Code Studio, create fixture projects for every supported stack. Each should generate, pass static validation, build in the worker, run tests, produce artifacts and download. Include deliberately broken projects, suspicious package scripts, path traversal attempts, very large output, infinite loops and network requests. The worker should stop unsafe or resource-exhausting workloads without affecting the API.

For ingestion, include malformed files, encrypted PDFs, scanned PDFs, corrupted images, oversized CSVs, unusual encodings, deeply nested JSON, zip bombs if archive imports are supported, audio with no speech and video with missing audio. Verify that each failure is explicit and does not silently create a successful workspace.

Model evaluation should not be reduced to checking that the response is valid JSON. A model may return schema-valid but meaningless output. Test whether the generated interface fulfills the requested workflow, preserves source facts, avoids fake records, labels assumptions, includes working controls and handles missing input honestly. Measure cost and latency alongside quality.

CI must stay affordable and predictable. Normal pull-request tests should use deterministic fixtures and no billable model calls. Real provider smoke tests should be opt-in. Container build and worker integration tests should run in disposable CI infrastructure. Dependency and SAST checks should be part of the normal pipeline. A release should not be marked successful merely because a workflow started; all mandatory jobs must complete.

## 24. Product analytics and success measurements

Measure whether UNFOLD helps users finish useful work. Good early metrics include first successful workspace creation, first project export, first successful build verification, percentage of generated projects that pass tests, time from prompt to inspectable result, refinement count, project reopen rate and seven-day return rate. Track how many users reach an outcome rather than how many prompts are submitted.

Every metric should have a clear definition. For example, “successful project” should mean that the project passed the relevant validation and a real build or test if supported. A source project that merely passed JSON parsing should not count as a tested application. “Active user” should not mean any page view if the goal is building a tool. The analytics pipeline should avoid collecting private prompt content or source files.

Use short user interviews and an in-product feedback action. Ask what the user was trying to complete, what part of the result was useful, where it failed and what they did next. Provide a way to report inaccurate source extraction, broken controls, inaccessible output or an unsafe generated project. Feedback should be linked to a version and request ID, not copied wholesale into a public analytics system.

Do not optimize the system to increase generation volume. A smaller number of accurate, reusable tools is more valuable than a high volume of empty or abandoned outputs. The north-star metric should reflect completed user outcomes such as a workspace reused, a project successfully tested, or an exported tool adopted in a real workflow.

## 25. Pricing and business model

The business model should be designed only after real usage and provider costs are understood. A possible structure is a free personal tier with a limited number of monthly AI operations, a paid individual tier with a larger allowance and more history, and a team tier with shared workspaces and administration. A developer tier may offer isolated builds, repository integrations and advanced test runs. Pricing should not be based on arbitrary token multipliers until actual provider invoices and infrastructure costs are understood.

The free tier should be useful rather than a broken teaser. It should allow a new user to understand the value of Materialize and export a useful result within a fair limit. The paid tier should explain exactly what the customer receives: monthly AI allowance, storage, project history, build minutes, team seats and integrations. Do not say “unlimited AI” if provider costs are variable or fair-use limits exist.

A usage-based overage model is possible later, but it needs clear cost estimates, spending caps, user confirmation and invoice reconciliation. Users should be able to set a monthly spending ceiling and disable paid usage. No external payment should be executed automatically after a quota is reached. The service should never surprise a user with a charge due to an opaque retry loop.

A global customer base creates tax, currency, payment and consumer-protection obligations. Before charging customers, research the appropriate merchant-of-record or payment processor, supported countries, refund handling, tax responsibilities, local consumer requirements and age policies. Display plan pricing in a clear billing currency and show the renewal period. Do not assume one provider supports every country or payment method.

The first business validation should focus on a small set of real workflows. Interview creators, solo operators, small service businesses, students and independent developers. Find repeated tasks where a compact generated tool saves time. Avoid building a giant general platform without evidence that users return to the same workflows. Retention and willingness to pay should guide the next features.

## 26. Go-to-market and first user groups

The first launch should be a controlled beta, not a broad public announcement that promises a finished application builder. Invite a small number of users who can describe concrete tasks and provide feedback. Make the beta scope visible: workspaces and source projects can be generated; static preview is limited; full backend execution is available only after the isolated worker is ready; some file types may be unsupported.

A good first audience is people who repeatedly turn information into small operational tools: independent creators, small online sellers, project coordinators, consultants, educators and early-stage founders. These users often use spreadsheets, documents and disconnected web apps. UNFOLD should demonstrate one complete workflow that solves a recurring problem rather than claim to replace every application.

Build example demonstrations with clearly labelled sample data. Show a raw CSV becoming a practical tracker, a policy document becoming an interactive checklist, a launch brief becoming a launch planner and a source project becoming a tested static website. Use sample files that contain no real customer information. Every demonstration should show the actual feature that is live, not an image of a future interface.

Gather evidence from every beta session. Track whether users understand the first prompt, whether they can explain what was generated, whether the controls work, whether they can save and reopen the work, and whether they know what is not supported. Fix confusing workflow problems before adding more model routes or integrations.

## 27. Delivery phases and milestone priorities

**Phase A — Reliability of the current foundation.** Complete the usage ledger integration, endpoint authorization tests, usage meter, documentation and regression checks. Verify that all model call sites are metered. Add explicit quota responses in the interface. Fix any request paths that bypass the model gateway. This phase should end with CI passing and the ledger described honestly as single-instance SQLite.

**Phase B — Production data foundation.** Select one dedicated managed Postgres project, implement migrations, move all tenant-owned records and usage events together, add RLS and application-level checks, enable backups, run a restore rehearsal and conduct two-account isolation tests. Choose a single provider rather than wiring multiple unused databases. Decide whether Redis is mandatory in the deployment and fail closed if it is.

**Phase C — Model observability and cost controls.** Add traces, metrics and safe structured logs. Reconcile token usage to provider pricing and invoices. Introduce per-action output ceilings, a global monthly budget, alerts and an emergency provider disable switch. Build evaluation datasets for the materializer and Code Studio before changing default models.

**Phase D — Durable background work.** Add job records, queue claiming, heartbeats, retry semantics, cancellation and a user-visible job status view. Begin with document extraction and non-executing generation jobs. Test API restarts, duplicate submissions, worker restarts and account deletion while a job is active.

**Phase E — Isolated Build & Verify worker.** Build a disposable runner with unprivileged execution, hard runtime resource limits, egress restrictions, no host mounts, no credentials, bounded logs and guaranteed cleanup. Start with static web and simple Python projects. Run adversarial projects to test containment before exposing this to beta users.

**Phase F — Better source understanding.** Add OCR, DOCX and spreadsheet parsing with provenance. Then add audio transcription. Add safe web ingestion only after SSRF and outbound network policy are enforced outside the application process. Use async jobs and clearly show extraction confidence and source references.

**Phase G — Closed beta and product validation.** Invite a small group, measure actual task completion, gather accessibility feedback and establish which workflows users repeatedly return to. Improve onboarding, project templates, sharing controls and export flows based on evidence. Do not make public production claims until the security and operational gates are met.

**Phase H — Paid product and wider release.** Decide plans, supported countries, payment provider, tax handling, privacy policy, support commitments and incident procedures. Introduce paid features only after actual cost data, backups, service ownership and security review are reliable. Launch to a wider audience after the staged beta demonstrates stable usage and repeat value.

## 28. Immediate engineering backlog

The next technical changes should be small, testable and ordered by risk. First, finish and verify the account-level usage ledger and ensure the endpoint is authenticated on every deployed mode. Add tests for monthly boundary handling, simultaneous reservations, duplicate settlement, provider responses without usage metadata and quota responses on each of the four model routes. Add a clean explanation in the interface when the allowance is reached.

Second, improve usage accounting. Add provider/model pricing as versioned metadata only after the correct provider rates have been verified. Add an operator-level global budget, but keep it separate from user allowances. Add cleanup for abandoned pending reservations using a conservative lease timeout and a reconciliation procedure. Do not blindly delete a pending event if a provider may have completed a charge. Record an explicit outcome such as unknown after timeout.

Third, add database migrations and a storage abstraction. Keep local SQLite supported for beginner development, but make production backend selection explicit. Write schema migration tests against a temporary Postgres instance in CI before moving live data. Do not create an untested dual-write system. The cutover should have a read-only rehearsal, a final backup, a verified import, a cutover window and a rollback plan.

Fourth, define the Build & Verify worker contract. Specify the job schema, artifact format, runner image, permitted commands, resource ceilings, egress policy, log schema and result manifest before writing the worker. Build a security test harness with projects that attempt to access internal addresses, read environment secrets, create huge files, fork processes and run indefinitely. The first runner should not receive any production secrets.

Fifth, instrument the model gateway. Add a request ID to every call and trace safe metadata through validation and storage. Add metrics for provider status, latency, response parsing, schema validation, quota rejections and token counts. Do not log request content. Add model evaluation before switching provider routes or default models.

Sixth, improve source quality. Introduce OCR with page provenance, then DOCX and spreadsheet extraction. Each extractor needs test fixtures, size limits, malformed input handling, content-type validation and visible uncertainty. Preserve raw files only for the retention period the product has publicly disclosed.

Seventh, perform a user experience pass. Test the full app on narrow screens and keyboard-only navigation. Make loading, error, empty, unsupported and success states consistent. Show the difference between generated workspace, source project, preview, build and verified tests. Give every user-visible button a working, testable action.

## 29. Acceptance criteria for a trustworthy public release

The service should not be called production-ready merely because the source repository builds. Public release requires a working, dedicated identity project; real account confirmation and recovery; two-user authorization tests; a managed persistent database; migration and backup restore tests; shared rate limits; account and global spend controls; and a tested live model route for each enabled role.

The isolated runner must pass adversarial tests and demonstrate that generated software cannot access production data, host filesystem paths, cloud metadata, Redis or other tenants. Every build must have resource limits and cleanup. Logs and artifacts must be private to the owner. If package installation is supported, outbound access must be restricted and monitored.

The operational system must expose liveness, readiness, structured error IDs, useful traces, queue metrics, token and cost metrics, alerts, backups and a rollback path. An on-call owner must know how to disable an unhealthy model route, stop new jobs, restore the database, revoke a compromised credential and communicate a data incident.

The user product must provide understandable terms, privacy disclosures, retention controls, account export and deletion, accessible UI, support contact and transparent pricing or free-tier limits. It must identify which features are beta, which integrations are configured and which outputs have actually been built or tested. It must not claim support for a file type, model, stack or service that has not passed the corresponding acceptance suite.

A launch review should produce a dated evidence pack: deployed commit SHA, CI run, two-account test report, migration version, backup restore result, model smoke test result, worker containment report, observability dashboard, security findings and product terms. Any critical issue should block the launch. High-severity issues should be fixed or have an explicitly accepted mitigation signed by the accountable owner.

## 30. What success should look like after one year

After one year, a successful UNFOLD would not simply have a long list of features. It would help a user reliably turn a real problem into a tool they can use again. A person could provide a source document, check the extraction, approve a plan, receive a clear workspace, refine it, reopen it later, and export or share it. A developer could request a source project, inspect the changes, run the permitted tests in an isolated worker, review the logs, download the project or create a repository pull request.

The product would know which operations are expensive and protect both the user and the operator from runaway spending. It would know when a model is unavailable and avoid pretending success. It would know where extracted values came from and expose uncertainty. It would know which code was actually tested and which code was only statically inspected. It would preserve history and enforce account boundaries through the entire lifecycle.

The operation would be understandable. A small team could see whether the API, database, Redis, model provider and worker are healthy. A model update could be tested against a stable evaluation set. A database migration could be rolled back or restored from a rehearsal. A suspicious build could be stopped without giving it access to private infrastructure. An account could be exported or deleted according to a documented process.

The commercial product would have a focused set of repeat users and a clear explanation of the value it provides. Its pricing would be based on measured costs and customer outcomes, not optimistic assumptions. Its free tier would let people experience a useful workflow. Paid accounts would understand their allowances and be able to control spending. Team features would be built on explicit permissions.

Most importantly, UNFOLD would keep its original promise without sacrificing reliability: people should not need to search for a separate application for every small problem. They should be able to bring the problem to UNFOLD and get a useful, inspectable, maintainable tool. The way to achieve that ambition is not to claim that everything is already built. It is to build each trust boundary, data pathway, validation layer and user workflow in a deliberate sequence, and to release only what has been verified.

---

## 31. Reference material for engineering decisions

These references inform the future design; they do not imply that the corresponding services have been configured in this repository.

- Hugging Face Inference Providers chat-completion API: https://huggingface.co/docs/inference-providers/en/tasks/chat-completion — request and response structure, structured output, streaming and optional usage metadata.
- Hugging Face Inference Providers overview: https://huggingface.co/docs/inference-providers/index — provider routing, model selection and endpoint behaviour.
- OpenTelemetry Python documentation: https://opentelemetry.io/docs/languages/python/ — traces, metrics and instrumentation.
- OpenTelemetry Python instrumentation: https://opentelemetry.io/docs/languages/python/instrumentation/ — tracer and SDK setup.
- Docker resource constraints: https://docs.docker.com/engine/containers/resource_constraints/ — explicit CPU and memory limits.
- FastAPI background task guidance: https://fastapi.tiangolo.com/tutorial/background-tasks/ — suitable small in-process jobs and the point at which a separate queue/worker is appropriate.
- Supabase database overview: https://supabase.com/docs/guides/database/overview — Postgres, row-level security, backups and database operations.
- Neon connection pooling guidance: https://neon.com/docs/connect/connection-pooling — pooled versus direct connections and transaction pooling considerations.

## 32. Decision log and implementation honesty

The existing source repository already contains working foundations for structured workspace materialization, Code Studio source projects, owner-scoped records, Supabase JWT validation, version snapshots, restore operations, a restricted static preview, process-local and optional Redis request limiting, containerized API deployment, security checks and CI. This blueprint does not re-label those functions as missing.

The account-level monthly request and token ledger is being added as an application-code milestone. It is designed for a single persistent SQLite-backed instance until the main data store is migrated to managed Postgres. Token estimates are not invoice values. Provider-reported usage is preferred when returned. The ledger deliberately avoids storing private prompt and source contents.

The following are still external or future work until they are provisioned and verified: a dedicated Supabase project, managed Postgres storage and migrations, a production Redis instance, global invoice-reconciled spending controls, live inference credits for each enabled model, OCR and audio/video processors, secure public-web ingestion, a durable background job system, isolated build workers, full OpenTelemetry collection and dashboards, independent penetration testing, public release terms and a live public deployment.

No feature in this blueprint should be marked shipped because it appears in a product plan. A feature is complete only when its code is committed, tests cover its meaningful acceptance criteria, deployment requirements are documented, and the real external path has been verified where external services are involved. This is the release discipline that will make UNFOLD dependable as it grows.


---

## 33. Implementation update — PostgreSQL persistence foundation

The expansion plan's production-persistence milestone has advanced. UNFOLD now includes an optional pooled PostgreSQL backend selected through DATABASE_URL. SQLite remains the default for local development. The PostgreSQL path uses Psycopg 3 with a bounded connection pool, a versioned SQL migration runner, a schema_migrations history table, and a transaction-scoped advisory lock to prevent multiple API instances from applying the same schema change simultaneously.

The first PostgreSQL migration creates the workspace, source project, immutable version, embedding-cache and AI usage tables, indexes owner-scoped lookups, adds the current owner/version/usage columns, and backfills version snapshots from existing PostgreSQL application/project rows. It does not copy data from a local SQLite file. SQLite-to-PostgreSQL migration needs a separate explicit export/import tool and a verified cutover plan that preserves owner assignments and all version records.

PostgreSQL transactions now lock the current workspace/project row while assigning the next version number. Monthly AI budget reservations use a transaction-scoped advisory lock derived from the account identifier and UTC month, so requests running on separate API instances cannot both consume the same remaining account allowance based on a stale aggregate read. Remote production PostgreSQL URLs must use an explicit TLS mode. An unsupported database URL scheme fails closed instead of silently using SQLite.

The API now exposes a readiness endpoint that verifies the selected database connection, and the Docker health check uses readiness rather than process liveness. A migration command is available for controlled release use. CI provisions a disposable PostgreSQL 16 service and exercises migrations, tenant isolation, workspace/project storage, restore, monthly usage, concurrent version writes and simultaneous quota reservations.

**Remaining production work:** create and configure the dedicated managed database; perform an explicit SQLite export/import if existing user data is to be retained; enable provider backups and point-in-time recovery; rehearse restoration; decide retention and deletion policy; tune pool size against the actual host/replica count and database connection budget; add PostgreSQL Row Level Security as a defence-in-depth layer; and verify the deployed service using two real user accounts.

This update describes committed code and automated integration tests. It does not claim that a managed database has been provisioned or that a production migration, backup recovery exercise or multi-replica deployment has occurred.


## 34. Implementation update — isolated execution and provenance-aware ingestion

The backend-only polyglot foundation now records the full 100-language assignment catalogue
and separates runner readiness from implementation of the assigned service. The catalogue
is validated at startup/API capability access and has one unique component identifier per
language. It does not claim that planned workers or formal proof checkers are running.

### Phase E — isolated Build & Verify

The existing worker remains a separate PostgreSQL-backed process. It claims immutable,
owner-scoped source snapshots and starts only operator-approved runner images. The
container command is centralized and enforces no network, read-only root, a read-only
source mount, non-root UID, dropped Linux capabilities, no-new-privileges, bounded memory,
CPU, PIDs, file descriptors, bounded tmpfs and no remote image pull at job time. The Docker
socket and database/model credentials are not passed into the project container.

CI now runs a dedicated adversarial container probe for non-root identity, missing secrets,
read-only source/root paths, blocked cloud-metadata network access and the PID ceiling.
The runner rejects ambiguous mixed-toolchain projects rather than selecting the first
compiler and silently ignoring the rest. Unsupported SQL/YAML project files fail closed.
A full external penetration test, separate worker-host isolation review, runtime image SBOM
and production-host restore/incident rehearsal remain release gates.

### Phase F — document extraction and provenance

The bounded in-memory ingestion pipeline supports TXT, Markdown, CSV, JSON, selectable-text
PDF, DOCX and XLSX. DOCX/XLSX are read directly from ZIP members; the extractor does not
expand uploaded archives onto disk. It limits upload bytes, archive entries, aggregate
uncompressed size, individual XML member size, compression ratio, workbook sheets, rows,
columns and extracted characters. XML is parsed with a hardened parser. Macro-enabled
workbooks, legacy binary XLS and unknown formats are not treated as supported Office files.

Every extraction returns a SHA-256 digest, filename/type, byte length, truncation status
and bounded source locators. DOCX locators identify paragraph/table rows; XLSX locators
identify worksheet rows and cell coordinates; PDF locators identify page numbers; CSV
locators identify row numbers. The API passes this server-generated evidence to the
materializer, overrides any model-supplied provenance, and persists it inside the immutable
AppDocument version. Refinement and restore-as-new-version preserve the original source
provenance.

**Still outstanding in Phase F:** scanned-PDF OCR is explicitly rejected with a clear
error until a dedicated, resource-limited OCR worker is provisioned. OCR must not run as an
unbounded command in the FastAPI process. Safe public-web ingestion is also not enabled;
it requires a separate egress-controlled fetch service with DNS/IP validation and an SSRF
test suite. Audio transcription remains outside the current extraction worker scope.


## 35. Implementation update — language source materialization boundary

The Code Studio source-path allowlist now accepts file extensions for all 100 language
families in the polyglot catalogue. This enables code generation, immutable storage,
version history and export for those formats. It does not enable execution. The isolated
Build & Verify worker uses a separate, narrower reviewed-toolchain allowlist and rejects
unsupported formats or mixed toolchain families. Only an image with a pinned compiler,
security review, offline dependency policy, regression fixture and passing sandbox checks
can be treated as executable. The FastAPI API remains a non-executing control plane.
