"""The probes saved under wip/ belong to their own worktrees and scratch folders: a run of the repository's tests from its
root (GitHub's workflow) never collects them. This folder is not in the release tree."""
collect_ignore_glob = ["*"]
