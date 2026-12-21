# Phase 2 — Sample Application & Containerization

Depends on: Phase 1 complete and approved.

## Goal

Build the small sample application that will actually be built, deployed, and health-checked by the rest of the pipeline, and containerize it. This becomes the artifact Jenkins builds in Phase 4 (private) and Phase 5 (AWS).

## Scope

In scope: `sample-app/` code, Dockerfile, `.dockerignore`, local build/run verification, tests for the app's own health route.
Out of scope: anything about Jenkins, Terraform, or deployment targets — this phase only proves the app and its image work locally.

## Implementation Tasks

1. Choose a minimal stack for the sample app (e.g. a small Python/Flask or Node/Express service) exposing `GET /health` (returns `200` with status/uptime) and `GET /` (returns the app name/version so a demo audience can visually confirm which build is running).
2. Add a `Dockerfile`: small base image (e.g. `python:3.12-slim` or `node:20-alpine`), non-root user, multi-stage build if it meaningfully reduces image size, and an explicit `EXPOSE` of the app port.
3. Add `.dockerignore` (exclude test files, local caches, `.git`).
4. Add a small test suite for the app's own routes (pytest or supertest, whichever matches the chosen stack).
5. Document the image naming/tagging convention Jenkins will use later, e.g. `sample-app:<git-short-sha>`, in `sample-app/README.md`.
6. Build and run the image locally; confirm the health route from outside the container.

## Deliverables

- `sample-app/` with application code, `Dockerfile`, `.dockerignore`, tests, and a short README.

## Verification Criteria

- `docker build -t sample-app:dev sample-app/` succeeds.
- `docker run -p 8080:8080 sample-app:dev` starts, and `curl localhost:8080/health` returns `200`.
- The container process runs as a non-root user (`docker exec <container> whoami` is not `root`).
- The app's own test suite passes locally (outside the container) and the image builds without needing those test files baked in.

## Manual Actions Required From Project Owner

- None beyond confirming Docker builds and runs correctly on your machine (resource/tooling confirmation only — no credentials, no cloud resources).

**Do not start Phase 3 until the above is confirmed and the project owner has explicitly approved moving on.**
