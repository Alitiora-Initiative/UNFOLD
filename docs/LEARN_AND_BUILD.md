# Learn & Build

## Purpose

Learn & Build is the beginner-friendly entry point for UNFOLD. It connects practical project briefs to the existing Code Studio workflow for students, self-taught learners, hobbyists, creators and developers exploring a new toolchain.

It is a project catalogue, not a course-management system, social network or guarantee of working generated code.

## Using the catalogue

1. Open `/static/learn.html` from the UNFOLD workspace sidebar.
2. Choose a starter card and open it in Code Studio.
3. Review and edit the prefilled brief.
4. Submit the generation request. A configured model provider is required.
5. Inspect generated files and the README; refine the project when needed.
6. Run isolated checks only when the PostgreSQL queue and a separate worker are configured.
7. Download the project ZIP and keep its README, manifest and checksum list with the source.

The page passes the selected stack and brief in the URL, then the workspace removes those values from the address bar after loading. Do not add private prompts or secrets to public starter links.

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
