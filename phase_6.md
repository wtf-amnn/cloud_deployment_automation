# Phase 6 — Frontend Integration, End-to-End Verification & Demo Packaging

Depends on: Phases 1–5 complete and approved (Phase 4's private target may be "documented as blocked" rather than a real integration, and that's acceptable here).

## Goal

Finish wiring every remaining dashboard screen to live data, run the complete test suite, perform one full rehearsal demo covering both targets, finalize all documentation, and clean up every billable test resource.

## Scope

In scope: final frontend polish, full regression test pass, documentation set, live demo rehearsal, resource teardown, and a secrets scan.
Out of scope: any new infrastructure or provider capability — this phase integrates and verifies what Phases 1–5 built.

## Implementation Tasks

1. Finish the Overview page: real deployment counts (total/succeeded/failed), recent activity feed, and live private/AWS "connection status" using the real `test` endpoints.
2. Polish the New Deployment wizard: show only fields relevant to the selected target, add a review step before submission, and a clear cost warning when AWS is selected (no warning needed for the private target unless the owner's hypervisor itself has a cost).
3. Finish Deployment Detail: live Jenkins build number/link, live stage status, a safe log excerpt viewer, resource info (IP/endpoint), and health-check result — for both targets.
4. Finish History: filtering by status and target, linking into Detail.
5. Run two full, real end-to-end demos: a private-hypervisor deployment (if Phase 4 produced a real integration) and an AWS deployment start to finish, the latter including its Lambda invocation and one live Security Group rule change.
6. Run the complete automated test suite — backend pytest, frontend tests, `terraform fmt`/`validate` — and record the actual results in `progress.md`.
7. Finalize documentation: `docs/architecture.md` (component diagram + flow), `docs/setup-local.md`, `docs/setup-private-hypervisor.md` (from Phase 4), `docs/setup-aws.md` (IAM permissions actually used, cost warning, cleanup steps), `docs/security.md` (including an explicit note on the no-login design and why the dashboard must stay localhost-only), `docs/demo-script.md` (step-by-step for the college presentation, covering both targets).
8. Tear down every remaining AWS test resource (EC2, Lambda, DynamoDB/S3, Security Groups) and any private test VM; confirm nothing billable is left running.
9. Scan the repository for anything that looks like a committed secret (grep for key-shaped strings, check `git log` history) before calling the project done.

## Deliverables

- Fully live dashboard with no remaining stubs, for both the private and AWS targets.
- Complete, accurate documentation set under `docs/`.
- A passing full test suite, recorded in `progress.md`.
- A clean AWS and private environment with no leftover billable resources.

## Verification Criteria

- Both rehearsed demos run start to finish without improvisation, matching `docs/demo-script.md` exactly.
- The AWS console shows no leftover resources from this project (or any resource intentionally left running is explicitly documented with its ongoing cost); the private hypervisor shows no leftover test VMs.
- A plain-text scan of the repository finds no credential-shaped strings, and confirms (again) no auth/login code exists anywhere.
- All automated tests pass in one run.

## Manual Actions Required From Project Owner

- Sit through one full rehearsal of both live demos with the agent, to confirm the narration in `docs/demo-script.md` matches what the running system actually does.
- Give an explicit final confirmation to tear down any AWS (and private, if applicable) resources still running.
- A day after final teardown, check your AWS billing dashboard yourself to confirm no unexpected charges — this is informational and isn't something the agent can verify on your behalf.

**This is the final phase — once it's approved, the project is considered complete per `agent.md` §1.**
