# UNFOLD product strategy, user research and growth roadmap

**Research snapshot:** 8 December 2026  
**Document type:** product strategy and engineering priorities  
**Status:** proposal for staged validation; not a statement that planned features are already shipped

## 1. Product thesis

UNFOLD should become a **portable software materialization and verification workspace**: a place where a person brings a problem, document, data set, image, idea or existing codebase; turns it into a useful software project; checks that project in a constrained environment; preserves the evidence and history; and exports it in formats that can move to another machine.

The product should not compete by being another general-purpose chat window, another social feed, or a promise to support every programming language immediately. Its defensible promise is the connected lifecycle:

**Understand the source → create a real project → run bounded checks → explain the result → preserve a verifiable version → export or deliberately share it.**

The core should remain useful offline and on a user's own computer. Hosted models, accounts, shared compute and public community features should be optional layers, not mandatory dependencies for basic local work.

## 2. Who the product should serve

| Segment | Job to be done | Product response |
|---|---|---|
| Students, teens and self-taught learners | Learn by making something real without being embarrassed to ask basic questions | Guided starter projects, visible explanations, private drafts, small challenges and beginner-friendly review |
| Independent makers and solo developers | Turn rough ideas and mixed source material into working utilities quickly | Materialization, Code Studio, repeatable checks, source history and clean exports |
| Open-source contributors | Understand an unfamiliar project and contribute safely | Repository context, architecture notes, reproducible checks, issue-sized tasks and reviewable patch proposals |
| Small teams and educators | Give people a consistent, explainable development environment | Versioned templates, team workspaces, permission controls and instructor-managed challenge spaces |
| Security and systems learners | Experiment with systems, cryptography and build mechanics without putting the host machine at risk | Offline runner profiles, explicit capabilities, isolated sandboxes and honest failure reports |
| Game creators | Build and share game prototypes and tooling without losing asset licences or project provenance | A later game-development template and asset catalogue with source and licence metadata |

The first release should focus on solo builders, students and open-source contributors. Teams, educators, game creators and public events should be added after the core workflow has real usage evidence.

## 3. What the current product can credibly promise

The repository already contains a FastAPI application, a structured workspace renderer, Code Studio, immutable project snapshots, owner-scoped storage paths, optional Supabase authentication, model routing, usage controls, a Docker-based Build & Verify worker, extension scaffolding and a Tauri desktop foundation.

The existing runner set is deliberately smaller than the long-term language catalogue. In the current development branches, runner profiles cover Python/JavaScript checks, C/C++, Go, .NET, Rust, TypeScript and Solidity. That does **not** mean 100 languages are implemented. The 100-language catalogue is a roadmap and capability inventory; entries must be counted as implemented only when a real runner or subsystem, tests and operational documentation exist.

The shared native Rust core adds a daemon, local IPC, PTY management, a typed shell path, content-addressed snapshots and platform sandbox implementations. The optional Build & Verify core-daemon transport is present in the development branch, but Docker remains the default. Real privileged-host sandbox testing and full Tauri daemon packaging are still release gates.

Use these states in all public communication:

- **Available in repository:** code and tests are present; the README explains setup and limits.
- **CI-verified:** a named CI workflow passed on a named commit.
- **Host-verified:** the operation was exercised on a real target host with evidence.
- **Operational:** the service is configured, monitored and recoverable in its intended deployment.
- **Planned:** design work only. Never describe planned work as live.

## 4. Market position and legitimate opportunity gaps

The opportunity is not to bypass competitors' rules or exploit security weaknesses. It is to serve needs that are poorly connected across existing tools.

### 4.1 Project context that survives the whole workflow

The Stack Overflow Developer Survey 2026 reports that 63.2% of respondents cite incomplete information as a work-context barrier, 60.9% cite knowledge held in people's heads, 56.5% cite outdated information and 53.4% cite information spread across too many tools. The product opportunity is to preserve project intent and technical decisions beside the source, tests, versions and build receipts instead of scattering them across disconnected chats and files.

**Build:** a versioned project brief, source provenance, architecture decisions, linked requirements, test evidence and change summaries. Every generated or refined project should show which inputs and decisions produced it.

### 4.2 Trustworthy execution rather than a green check with no evidence

The survey reports that 82.7% use online search tools and 69.9% ask AI agents when finding answers. UNFOLD should help them verify whether a generated project actually builds and what was tested.

**Build:** deterministic runner profiles, explicit toolchain versions, structured test results, bounded logs, source snapshot digests, build-result digests and eventually a signed build receipt, SBOM and dependency provenance. A successful syntax check must not be labelled a production build.

### 4.3 Local-first portability

Cloud development environments make it easier to launch a configured environment, but they also introduce hosted compute, account, storage and spending dependencies. UNFOLD can differentiate through a usable local mode, portable project bundles and the option to use hosted services only when wanted.

**Build:** one-click local start, a cross-platform desktop host, reproducible environment manifests, offline-capable runner profiles, clean ZIP exports and import on another machine. Hosted execution can be offered later with clear metering and hard spending caps.

### 4.4 Privacy that is a product capability

People need a place to work on unfinished, sensitive or commercially private material without accidentally publishing it. A hidden UI panel alone is not privacy.

**Build:** explicit visibility states, local-first defaults, a protected credential store, safe share previews, audit history for sharing and clear delete/export controls. Keep private work out of public discovery and public search indexes unless the owner opts in.

### 4.5 A better path from learning to contribution

The 2026 Stack Overflow survey shows a large read-only audience: 78.0% read discussions, while 41.8% comment/react, 33.7% answer questions, 31.2% ask questions, 28.1% contribute to open source and 21.0% attend events. Reported barriers include usually finding answers without posting (65.1%), AI tools being sufficient (44.7%), lack of time (35.8%), fear of judgement (21.1%) and low confidence asking publicly (20.1%).

**Build:** make it possible to learn by reading first, then take a tiny safe action: reproduce a bug, run a test, improve a README, translate a short guide, review a small patch or join a time-boxed challenge. Give beginners a structured path from private practice to optional public contribution.

## 5. Product architecture: layers, not a feature pile

1. **Local workspace layer:** source ingestion, project files, editing, immutable versions, search, import and export.
2. **Materialization and planning layer:** model/provider adapters, structured source extraction, project briefs, architecture decisions and bounded refinement.
3. **Build and verification layer:** trusted runner catalogue, reproducible toolchains, isolated execution, resource controls, test reports and provenance.
4. **Native operating-system layer:** Rust core daemon, PTY, shell operations, snapshots and OS-specific sandbox adapters.
5. **Privacy and identity layer:** local account boundaries, optional cloud identity, workspace visibility, credential storage, access checks and retention.
6. **Extension layer:** reviewed declarative commands, formulas, templates and mechanics. Community code must not get arbitrary Docker, host or network privileges.
7. **Community layer:** public project catalogue, questions, peer review, learning tracks and events. This layer must not weaken private workspace isolation.

The API process must never execute untrusted generated project source. Runner profiles must be chosen by trusted server configuration and validated manifests, not by arbitrary user-supplied image names, shell commands, mounts or environment variables.

## 6. Private workspaces and confidential storage

Implement privacy as a clear, testable model:

| Visibility | Meaning | Default |
|---|---|---|
| Local private | Data stays in the local user's app-data area; no public sharing | Default for local desktop projects |
| Account private | Stored in the user's authenticated cloud workspace and visible only to that owner | Default for cloud projects |
| Invite-only | Access is granted to specific accounts with explicit roles and revocation | Opt-in |
| Public | Project metadata and selected files are discoverable by anyone | Explicit publish action only |

### Private Space and Vault

A future **Private Space** should separate confidential drafts from anything public-facing. It should support lock-on-idle, visible sharing status, local archive/hide controls, and explicit export/deletion. For credentials, use OS keychain/credential-manager integration where available; do not treat a project folder or browser local storage as a secret vault.

Security requirements before shipping a managed cloud vault:

- encrypt stored data in transit and at rest using reviewed platform controls;
- keep encryption keys separate from stored ciphertext and use managed key rotation;
- never put secret values into prompts, telemetry, crash reports or ordinary build logs;
- make share links scoped, expiring and revocable;
- run owner-isolation and authorization tests on every read, write, search, preview, download and restore route;
- document retention, deletion, backups and recovery limits.

End-to-end encryption is a separate, higher-complexity design decision. Do not claim it from ordinary database encryption. A user-facing “hide” control is not a substitute for access control or encryption.

## 7. Downloadable software and game-development sourcing

Downloads should become evidence-bearing artefacts, not just loose archives.

**Available now on the development branch:** Code Studio ZIP downloads preserve the owner-scoped source snapshot and include a versioned `UNFOLD_EXPORT_MANIFEST.json`, per-file SHA-256 values, and a `UNFOLD_EXPORT_SHA256SUMS.txt` verification list. Export re-validates stored files, preserves user files that happen to use the metadata filenames, and writes stable ZIP metadata so the same source snapshot produces a reproducible archive. A checksum detects accidental changes; it does not authenticate the publisher or prove that the archive is signed.

**Next:** build receipts that identify the exact source snapshot, runner profile, toolchain versions, checks run, timestamps and output digest. Add SBOM and signed provenance once a signing and key-management design has been reviewed.

**Desktop releases:** Windows, macOS and Linux installers should be offered only after clean-machine installation, update, uninstall, data-preservation and security tests. A CI compile or artifact upload is not proof that an installer works.

**Game creator direction:** start with a curated game-dev workspace catalogue rather than a broad game marketplace. A first pilot could offer a Godot starter workspace, scripting examples, asset manifests and export instructions. Every asset entry must record its creator/source, licence, attribution requirements, commercial-use rights, modification rights and checksum. Do not redistribute assets until their licences permit it. Add Unity or Unreal build profiles only when toolchain size, licensing and runner requirements have been reviewed.

Possible downloadable categories:

- small utilities and generated apps;
- source project bundles and starter templates;
- reproducible build artefacts and test reports;
- approved game-development starter projects and licence-cleared assets;
- eventually signed desktop installers and offline toolchain packs.

## 8. Community, collaboration and hackathons

The community should be built around making and verifying software, not around engagement tricks.

### Community MVP

- Public project pages only for projects whose owners explicitly publish them.
- Browse-first discovery by problem, language, category, beginner level and licence.
- Readable project changelogs and verifiable build status.
- Structured question pages with a private-by-default draft and a scrubbed diagnostic bundle.
- Issue-sized tasks such as documentation fixes, reproductions, tests, translations and starter issues.
- Peer review and mentor feedback with contribution history and credit.
- Report, block, mute, moderation queue, appeals and clear community rules before public launch.

Avoid follower counts, streak pressure and vanity leaderboards as the central engagement loop. Reward useful work: verified reproductions, accepted documentation, tests added, safe reviews, maintained templates and helpful mentoring.

### Youth and teen safety

A mixed-age developer community needs a formal safety model before accounts or public interaction open to minors. Start with supervised, moderated project rooms and group events. Do not launch unrestricted one-to-one direct messages, public location sharing or unmoderated file exchange for minors. Provide reporting and blocking, age-appropriate defaults, transparent moderation, abuse escalation, data minimisation and a review of applicable child-safety and privacy requirements in each launch region. Obtain qualified legal and safeguarding advice before operating a public teen programme.

### Hackathon MVP

Start with a small online micro-hackathon before attempting a large platform:

1. Publish one clear theme, rules, eligibility, judging rubric and prize terms.
2. Give each team a private project space with named collaborators and role-based access.
3. Set milestones: idea, working slice, tests/evidence, final demo.
4. Require source links and reproducible submission instructions.
5. Judge usefulness, originality, accessibility, reliability, security and documentation—not token volume or social reach.
6. Publish only submissions whose creators consent; document judges' conflicts and appeals.
7. Add mentor office hours and beginner-friendly tracks.

A first event can be a 48-hour build sprint or a week-long challenge with a narrow deliverable. Keep prizes and sponsorship optional until moderation and operations are ready.

## 9. Business model without damaging trust

Keep the local open-source core and ordinary source export available without a subscription. Possible revenue, only after product demand is proven:

- opt-in hosted model inference with transparent token/cost reporting and per-user and global spending ceilings;
- hosted build minutes and artifact retention for teams that want managed compute;
- team collaboration and organisation controls;
- sponsored learning tracks and hackathons;
- a reviewed template/asset catalogue with licence and publisher checks.

Users must be able to leave with their source and project history. Never create artificial lock-in by withholding source exports or making private project data unreadable without a subscription. Do not sell private workspace contents or train on private source by default.

## 10. Prioritised roadmap

| Priority | Workstream | Why it comes first | Definition of done |
|---|---|---|---|
| P0 | Stabilise the current branch and CI | A platform cannot scale on failing verification | General CI and native CI pass on the same commit; failures are reproducible and documented |
| P0 | Verify the native sandbox on real hosts | Cross-platform compilation is not runtime certification | Dedicated Linux runner escape/resource/cancellation tests; Windows and macOS smoke tests for their adapters |
| P0 | Complete desktop-core lifecycle integration | The downloadable app must own and stop its processes safely | Tauri provisions daemon, authenticates IPC, starts/stops it and preserves user data across upgrade/uninstall |
| P1 | Build evidence and reproducible exports | Gives users a concrete trust advantage | Download includes source manifest, checksums, runner/toolchain identity and accurate test report |
| P1 | Private Space and credential vault | Privacy is a core adoption requirement | Explicit visibility, OS credential store, lock/idle behavior, share revocation and tenant-isolation tests |
| P1 | Improve source/context lineage | Prevents project intent and assumptions disappearing | Requirements, source provenance, decisions and code changes are linked to immutable versions |
| P2 | Community alpha | Turns tool use into learning and contribution | Public project opt-in, browse-first pages, structured questions, moderation and anti-abuse operations |
| P2 | Learning paths and small challenges | Makes first contribution less intimidating | Beginner tasks have setup steps, expected results, hints, review and safe completion criteria |
| P2 | Micro-hackathon system | Creates recurring reasons to build and collaborate | Team spaces, submissions, rules, judging, reporting and event runbook are tested |
| P3 | Game development starter catalogue | Reaches a creative developer segment without broadening the core too early | One licence-cleared Godot starter, tested export workflow and asset provenance manifest |
| P3 | Expand language/toolchain profiles by demand | Avoids 100 shallow or insecure integrations | Each new profile has pinned toolchain, offline/approved dependency policy, fixtures, security review and documented limits |

### Explicitly defer

Do not start with unrestricted plugin execution, public package uploads that run on host machines, anonymous public code execution, uncontrolled terminal networking, automatic deployment of generated software, speculative 100-language implementation, a large social feed, or an asset marketplace without licence review. These features multiply moderation, security and support costs before the main workflow is proven.

## 11. Product metrics

Measure whether UNFOLD creates reliable work, not simply clicks:

- time from import/prompt to first verified project;
- percentage of projects with a successful reproducible check;
- failure rate by runner profile and toolchain version;
- build reproducibility across two clean environments;
- percentage of projects exported successfully and reopened on another machine;
- private-to-public sharing mistakes (target: zero);
- owner-isolation and sandbox regression results;
- cost per successful materialization/build and budget-limit incidents;
- beginner task completion and first meaningful contribution;
- accepted reviews, reproduced bugs and maintained community templates;
- hackathon project completion and post-event project maintenance.

Keep telemetry opt-in where appropriate, minimise identifiers and never collect private source text just to improve engagement analytics.

## 12. Research notes and sources

The following research was reviewed on 8 December 2026. Survey data describes respondents, not every developer. Community posts are qualitative signals, not representative statistics.

1. Stack Overflow, [2026 Developer Survey — Community data](https://survey.stackoverflow.co/2026/community/data). Reports community reading, commenting, answering, asking, open-source contribution, event attendance and participation barriers.
2. Stack Overflow, [2026 Developer Survey](https://survey.stackoverflow.co/2026). Reports context challenges, learning channels and adoption considerations for AI tools.
3. GitHub, [Introduction to dev containers](https://docs.github.com/en/codespaces/setting-up-your-project-for-codespaces/adding-a-dev-container-configuration/introduction-to-dev-containers) and [Codespaces prebuilds](https://docs.github.com/en/codespaces/prebuilding-your-codespaces/about-github-codespaces-prebuilds). These document reproducible container configuration and prebuilt hosted environments; UNFOLD should compete on local portability, project evidence and privacy rather than pretending these capabilities are new.
4. Replit Engineering, [Inside Replit's New Sandbox Engine: The Path to MicroVMs](https://frontier.replit.com/sandbox-engine-microvms-part-1/), 4 November 2026. A useful public signal that secure, portable and fast agent sandboxes are a serious infrastructure investment for competitors.
5. Reddit, [The biggest problem I've found with AI coding](https://www.reddit.com/r/ChatGPTCoding/comments/1y1p5do/the_biggest_problem_ive_found_with_ai_coding/), November 2026. One discussion describes local optimisations accumulating into wider architectural inconsistency. Treat this as an anecdotal prompt for testing project-coherence features, not market-size evidence.

### Research conclusions

- Developers already use search and AI heavily; UNFOLD should differentiate through source attribution, reproducible checks and durable project context.
- Community readers outnumber frequent contributors; provide low-friction ways to take a first useful action.
- Managed dev environments and sandboxing are competitive baselines; portability, transparent boundaries and trustworthy evidence are better strategic bets than a feature-count race.
- The 100-language ambition should remain a measured roadmap. A smaller set of dependable, secure profiles is a stronger launch product than an impressive catalogue of unverified claims.

## 13. Qualitative social signals reviewed 8 December 2026

These Reddit discussions are small, self-selected conversations. They are useful for finding product friction and language users use to describe it; votes and comments are not representative market-size evidence.

| Public discussion | Signal observed | Product response |
|---|---|---|
| [How do I actually learn programming instead of just learning theory?](https://www.reddit.com/r/learnprogramming/comments/1wmhqlr/how_do_i_actually_learn_programming_instead_of/) — 21 September 2026 | A beginner understands explanations but has difficulty starting a solution independently. | Give each starter a small first step, visible milestones, expected output, hints and a clear path from guided to independent work. |
| [How to learn starting a code from scratch](https://www.reddit.com/r/learnprogramming/comments/1wod5tb/how_to_learn_starting_a_code_from_scratch/) — 23 September 2026 | A learner can follow existing code but struggles to begin a new program. | Teach problem decomposition and project scaffolding, not only syntax or code generation. |
| [Should I just give up?](https://www.reddit.com/r/learnprogramming/comments/1vvkyjn/should_i_just_give_up/) — 22 August 2026 | The learner reports a sharp difficulty jump while practising loops and feels unable to identify the first step. | Add prerequisite labels, smaller challenge increments, plain-language explanations and tests that show one concept at a time. |
| [The biggest problem I've found with AI coding agents: Local optimization vs. global coherence](https://www.reddit.com/r/ChatGPTCoding/comments/1y1p5do/the_biggest_problem_ive_found_with_ai_coding/) — 21 November 2026 | An experienced user describes locally sensible agent edits accumulating into architectural inconsistency. | Preserve project intent, architecture decisions, changed files, test evidence and compatibility constraints across every refinement. |

### What this changes in the build plan

1. **Guided starts, then gradual independence.** The first Learn & Build catalogue provides prefilled project briefs. The next increment should break each brief into small milestones, explain why each step exists, define an observable completion check and offer hints before revealing a complete solution.
2. **Project memory as engineering data.** Add a structured project brief, requirements, architecture decisions, file map, dependency/toolchain manifest, test matrix and change log linked to immutable project versions. Do not treat an unstructured chat transcript as the source of truth.
3. **Regression-aware refinement.** Before accepting a refinement, compare its stated goals with the project brief, run the relevant tests, identify affected interfaces and show a concise change summary. A model's claim that it preserved behaviour is not proof.
4. **Private learning progress.** Track completed milestones privately and let the user export or delete that progress. Do not use public streaks, public beginner rankings or pressure-based notifications as substitutes for learning outcomes.
5. **Human review for system-level changes.** Agent-generated project changes should remain versioned and reversible. Core runtime, permission, sandbox and deployment changes require maintainer review and independent verification.

These signals strengthen the strategy already described in Sections 4 and 5: UNFOLD should connect context, safe execution, evidence and export, rather than compete on prompt length or number of supported languages.

## 14. Problem-led product expansion: serve people before they know the technology

The product should begin with the user's task, not a language selector. A shop owner should not need to know what a database is before describing an inventory problem. A teacher should not need to choose a framework before explaining a lesson-preparation workflow. Code Studio can translate a plain-language need into a reviewed source project, while the user remains in control of what is generated and exported.

### Evidence and limits

- Stack Overflow's 2026 Developer Survey reports that 77.3% of respondents who build software created small scripts/automations and 63.0% built team-level internal tools. This is evidence that practical utility software is a mainstream build category among survey respondents, not proof that every non-programmer is ready to deploy a business-critical app. Source: [2026 survey technology data](https://survey.stackoverflow.co/2026/technology/data).
- A July 2026 Zapier survey of around 800 US employees who had built or deployed software using AI tools reports that 34% had no formal programming background. It is a vendor-commissioned survey of a specific US employee sample; use it as a directional signal, not as a global prevalence estimate. Source: [Zapier — AI builders without formal training](https://zapier.com/blog/building-business-software/).
- A 2026 UNESCO report on digital content creators in Kenya describes limited formal training and gaps in media literacy and legal knowledge among surveyed creators. It is a regional signal that creator tools should include clear rights, source and safety guidance. Source: [UNESCO — Behind the Screens in Kenya](https://www.unesco.org/en/articles/unesco-releases-new-report-context-and-challenges-digital-content-creation-kenya).
- Reddit discussions are anecdotal, self-selected user reports, not representative market research. Recent examples describe volunteer records scattered across spreadsheets/paper, small wholesalers struggling to connect stock and invoices, teachers burdened by administrative lesson plans, and creators managing deal administration: [volunteer management](https://www.reddit.com/r/nonprofit/comments/1wvfzes/tips_or_tools_for_volunteer_management/), [stock and invoice workflow](https://www.reddit.com/r/Invoice/comments/1wqq0x3/i_need_invoice_and_inventory_software_before_we/), [teacher lesson planning](https://www.reddit.com/r/Teachers/comments/1x9mx8x/lesson_prep_is_pointless/) and [creator administration](https://www.reddit.com/r/CreatorEconomy/comments/1y4c24e/100k_and_the_admin_side_is_starting_to_eat_me/).

### Product response

1. **Problem-first onboarding:** let users choose their work context and describe the repeated task in ordinary language. The product prepares a project brief and exposes assumptions before generation.
2. **Local prototype as the lowest-risk first step:** prefer one-device browser tools with dependency-free source, local data and visible backup/export controls for simple workflows. State clearly that browser storage is not encrypted, synced or a production database.
3. **Templates must solve a complete small workflow:** stock-in/stock-out, lesson plan creation/export, creator deal stages, volunteer shift allocation, produce tracking or study planning. Avoid generic dashboard scaffolds with dead buttons.
4. **A path from prototype to operational software:** when people need multiple users, confidential data, payments, notifications or external integrations, require a separately designed backend, authentication, permissions, recovery, audit history and security testing. Never let a generated local demo imply those systems are connected.
5. **Trust as a growth loop:** users should be able to inspect the source, run available tests, export a portable project, share a deliberately published result and report problems. Useful outcomes should lead to referrals more reliably than engagement tricks.

### Measures of real value

- time from plain-language problem to first generated project brief;
- percentage of users who generate, inspect, verify and export a project;
- completion rate by audience and task category;
- number of projects reopened and meaningfully refined after the first session;
- user-reported time saved, collected voluntarily and with a clear method;
- accessibility and mobile task-completion results;
- privacy incidents, unsafe data entries and incorrect capability claims (target: zero known incidents).

Do not claim "life changing" outcomes from registrations, page views or AI-generated code. Measure whether users complete a real task more safely or with less effort.
