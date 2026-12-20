"""The checks every project starts with: one-shot prompts that keep a project clean."""

from __future__ import annotations

DEFAULT_CHECKS = [
    {
        "id": "cleanup",
        "name": "Cleanup pass",
        "prompt": "Do a code hygiene pass on what changed in the last few weeks. Remove dead code and unused files, fix unclear names, collapse duplication, and make structure match the rest of the codebase. Keep behavior identical and keep each change small. Summarize what you changed and anything you left alone on purpose.",
    },
    {
        "id": "tests",
        "name": "Test pass",
        "prompt": "Run this project's tests and build. Fix what fails. Then look at recent changes that have no test coverage and add focused tests for the riskiest paths. Tell me what is still untested and why.",
    },
    {
        "id": "deps",
        "name": "Dependencies and licenses",
        "prompt": "Audit this project's dependencies. Flag anything unmaintained, duplicated, far out of date, or with a license that could be a problem for commercial use. Suggest what to upgrade, replace or remove, and do the safe upgrades.",
    },
    {
        "id": "ship",
        "name": "Ready to ship",
        "prompt": "Get the current work ready for review. Make sure nothing debug-only, commented-out or secret is left in. Write a clear PR description: what changed, why, how it was tested, and what reviewers should look at first.",
    },
    {
        "id": "docs",
        "name": "Docs pass",
        "prompt": "Check that the README and setup docs match how this project actually works today: install, run, test, deploy and configuration. Fix anything out of date and keep it short.",
    },
]

# what one of these said before, by its id: a run of those words is still a run of it, and a saved copy nobody edited says
# today's (yourchecks.list_check_wordings, yourchecks.update_check_words). "ship"'s earlier words asked for a smaller
# diff even with the PR size block off
EARLIER = {
    "ship": "Get the current work ready for review. Check the diff size and split it into smaller, reviewable pieces if it is large. Make sure nothing debug-only, commented-out or secret is left in. Write a clear PR description: what changed, why, how it was tested, and what reviewers should look at first.",
}
