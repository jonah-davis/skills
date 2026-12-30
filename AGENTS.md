# Maintaining the shared skill hub

Use `jonah-davis/skills` as the source for public personal skills across Codex, Claude Code, Hermes and other harnesses. Prefer command-line tools. Use GitHub CLI for every GitHub upload. Keep private dependencies, user data, installed caches and unrelated working files out of this repository.

1. Work in `plugins/<name>/skills/<name>/`. For a new reviewed package, use `python -B hub.py add PATH` and verify all content and redistribution rights before the digest-bound import. For updates, reconcile against the canonical files first. Retain authorship and licensing.
2. Bump the affected `plugin.json` version for behavioral changes. Use `python -B hub.py build` to regenerate the catalog and marketplace manifests, then `python -B hub.py check`. Never edit generated manifests by hand.
3. Run `python -B -m unittest discover -s tests -v` and `gh skill publish . --dry-run`. Inspect the specific diff and any new files. Stage only reviewed paths. Keep synthetic regressions when behavior changes.
4. Commit locally. Check the current public main commit using `gh api repos/jonah-davis/skills/commits/main --jq .sha`. Use the release helper with an explicit reviewed base and local tree. It uses `gh api` to publish a single new commit and verify the live tree. Respect branch policies, preserve concurrent changes and never force an update. Verify CI separately.
5. Refresh managed installations from a verified checkout. Test real host discovery where available. Disclose unavailable endpoints and distinguish local checks from live publication.

This policy applies in this repository. Other hosts need their own loader or instructions to send back new work.

For a reviewed commit, obtain the full local tree with `git rev-parse "HEAD^{tree}"`. The release helper is for additions and edits against a known base. It refuses to advance the branch if the resulting remote tree differs, including when unseen remote files would be lost. Run the preview first.

~~~sh
python -B release.py --base MAIN_COMMIT_SHA --tree LOCAL_TREE_SHA
python -B release.py --base MAIN_COMMIT_SHA --tree LOCAL_TREE_SHA --publish
~~~

The GitHub commit has the public parent and its own commit ID. Compare tree IDs, then start subsequent work from the verified public commit.
