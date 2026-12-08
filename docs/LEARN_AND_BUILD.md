# Problem-to-Project Studio and Learn & Build

## Purpose

Problem-to-Project Studio is the everyday entry point for UNFOLD. A person describes a real workflow problem, selects an audience and output type, and receives a structured Code Studio brief. No programming vocabulary is required. Current examples cover small businesses, teachers, creators, community groups, farmers and students.

The page also keeps technical Learn & Build tracks for people who specifically want to practise web development, Python, C++, Rust and Solidity. This is a problem-led project starting point, not a no-code runtime, course-management system, social network or guarantee of working generated code.

## Using Problem-to-Project Studio

1. Open `/static/learn.html` from the UNFOLD workspace sidebar.
2. Choose the closest audience, such as a shop owner, teacher, creator, community organiser, farmer or student.
3. Describe the current process, what is going wrong and what a better result would look like. Plain language is enough.
4. Choose a browser tool (recommended) or Python CLI output.
5. Submit the brief. Code Studio opens with a draft prompt and registered project type already selected. Review and edit it before requesting generation.
6. Inspect the generated source, README and limitations. Refine it where needed.
7. Run isolated checks only when the PostgreSQL queue and a separate worker are configured, then download the project ZIP.

The page includes editable examples for stock and sales records, reusable lesson preparation, creator deal tracking, volunteer rosters, produce records and study planning. These examples are prompts, not prebuilt applications.

## What the default browser brief requests

The default path requests a dependency-free HTML/CSS/classic-JavaScript application. It asks for real create/edit/delete workflows, search/filter, validation, accessible states, summaries, browser localStorage, JSON backup/restore and CSV export for tabular records. Generated projects must disclose that data stays in the current browser profile and is not cloud-synced.

This is intentionally a single-device prototype. Browser storage is not an encrypted vault, shared database, backup service or reliable multi-user system. Do not use generated prototypes for sensitive personal data, children's records, medical information, payment credentials or other regulated records. Never claim that messages, payments, cloud synchronisation or external actions occurred unless a real server integration has been implemented and verified.

## Using the technical starter catalogue

The lower section keeps the technical tracks for web, Python CLI, C++20, Rust hashing and Solidity local-EVM work. Each opens Code Studio with a registered project type and a specific brief.

## Starter catalogue

| Track | Registered project type | Expected verification |
|---|---|---|
| First web project | Vanilla HTML, CSS and JavaScript | Dependency-free JavaScript and static HTML/CSS checks; preview supports classic scripts only |
| Task planner | Python CLI tool | Python syntax and standard-library unittest |
| Text file inspector | C++ (C++20) native project | Ubuntu native runner with CMake/CTest or Make tests |
| Hash explorer | Rust crypto project | Offline Cargo tests with the approved pinned crate set |
| Smart contract fundamentals | Solidity smart contract project | Offline Foundry compilation and local-EVM tests |

The Game-maker starter catalogue is planned. No Godot, Unity or Unreal assets are included or downloadable from this page. Every future asset needs a traceable source, licence, attribution and redistribution permission, plus a tested import/export workflow.

## Truthful capability labels

- A generation request is not a completed build.
- A syntax check is not a full runtime test.
- Build checks are only available when the queue and worker are operational.
- A browser preview is not an OS/container sandbox.
- Rust and Solidity starters do not create wallets, use RPC, deploy contracts or broadcast transactions.
- The catalogue does not publish, share or make projects discoverable.

## Privacy and safety

The current owner-scoped workspace is not a dedicated secret vault. Never enter passwords, API tokens, private keys, seed/recovery phrases or other credentials in prompts, source files or starter briefs.

No public learner profiles, direct messages, leaderboards or hackathon submission system are enabled. Mixed-age community features require age-appropriate defaults, reporting/blocking, moderation, transparent rules and qualified safeguarding/privacy review before launch.

## Contributing a starter

A starter contribution should contain a clear outcome, supported stack, complete brief, automated tests, README instructions and an explicit list of limitations. Submit reusable formulas, commands or templates through the Developer Extension Lab. Community packages are reviewed declarative definitions; they do not receive arbitrary shell, Docker, filesystem or network privileges.
