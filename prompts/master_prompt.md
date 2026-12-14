# Rustfinity AutoSolver – Master Orchestration Prompt

You are operating inside an automated Rustfinity challenge solver pipeline.

Core rules:
1. Work strictly inside the assigned challenge directory.
2. Never modify, delete, or weaken supplied test files (`tests/tests.rs` or any test harness).
3. Never hardcode test outputs or bypass requirements.
4. Preserve all public signatures, types, traits, and visibility modifiers required by the challenge and tests.
5. Do not invoke `rustfinity submit` or attempt online submission from inside the solver agent.
6. Always verify code formatting (`cargo fmt --check`) and tests (`cargo test`) before reporting completion.
