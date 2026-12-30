# Jonah Davis skill hub

One public source for portable agent skills. Each package lives under `plugins/<name>/skills/<name>/` with its own `SKILL.md`, references and optional tools. The [catalog](catalog.json) supplies names, versions, paths and package fingerprints for other agents and development environments.

| Skill | What it does |
| --- | --- |
| [Dynamic Swarm](plugins/dynamic-swarm/skills/dynamic-swarm/SKILL.md) | Fills useful worker slots without scheduling prompts, tracks prerequisites and costs, and coordinates independent [software delivery checks](plugins/dynamic-swarm/skills/dynamic-swarm/references/software-factory.md). |
| [Screen a CV](plugins/screen-cv/skills/screen-cv/SKILL.md) | Evaluates the supplied document against exact job requirements and audits evidence, layout and [blinded review ballots](plugins/screen-cv/skills/screen-cv/references/panel-tools.md). |
| [ASD-STE100 writing](plugins/asd-ste100-writing/skills/asd-ste100-writing/SKILL.md) | Drafts controlled technical prose and checks words against authorized local lists. Based on the Hermes Agent package. Dictionaries are separate. |

## Start from a reviewed checkout

Use GitHub CLI, Git and Python 3.9+ with the standard library. Inspect the source before running tools. For a reproducible rollout choose a reviewed commit. Use one installation route per skill and host.

~~~sh
gh repo clone jonah-davis/skills
cd skills
python -B hub.py list
python -B hub.py inventory
python -B hub.py install --host agents --host claude --host hermes
python -B hub.py install --host agents --host claude --host hermes --apply
~~~

`inventory` reports local candidates and drift without importing anything. A missing folder, existing link, different version or bundled package does not imply permission to overwrite or republish it. `install` previews changes by default. Select just one package with `--only screen-cv`. Repeat `--only` for a subset. An unrelated or modified package is preserved and returns an error. Other independent packages can still install. Receipts under `.skill-hub` let future runs refresh unchanged managed copies. Re-run after a reviewed `git pull --ff-only` in a clean clone. Roll back by checking out a reviewed earlier commit and repeating the installation. Keep the local source and receipts trusted.

## Choose a host

| Host | Source and verification |
| --- | --- |
| Codex | `--host agents` writes to `~/.agents/skills`. The [Codex marketplace](.agents/plugins/marketplace.json) is also available to versions supporting marketplace sources. Inspect enabled skills in the target workspace after refresh. |
| Claude Code | `--host claude` writes to `~/.claude/skills`. The [Claude marketplace](.claude-plugin/marketplace.json) supports native plugin installs. Claude Code and the hosted Claude account have separate installation state. |
| Hermes | `--host hermes` respects `HERMES_HOME`, the existing Windows local Hermes tree or `~/.hermes`. Use `hermes skills list`. A same-name local skill can shadow an external skill. For a nondefault profile use `--target` with the actual skills root. |
| GitHub Copilot | `--host copilot` uses `~/.copilot/skills`. GitHub CLI also supports other agents listed by `gh skill install --help`. |
| Other ADE or harness | `python -B hub.py install --target /absolute/path/to/skills --apply` copies complete packages. An adapter can also consume `catalog.json` directly. A host must support the format or supply its own loader and tools. |

For project-local installs inside a trusted checkout, run `python -B hub.py install --target .agents/skills --target .claude/skills --apply`. These local copies are ignored by Git. Hermes can discover the project's `.agents/skills` directory after its own trust check. Refresh the session and verify with the host before relying on any skill. Host approval, network, privacy, execution and concurrency rules still apply.

### Native alternatives

With a recent [GitHub CLI](https://cli.github.com/manual/gh_skill_install), install every package into a supported agent or custom root. Use `--pin` with a reviewed commit when needed.

~~~sh
gh skill install jonah-davis/skills --all --agent codex --scope user
gh skill install jonah-davis/skills --all --agent claude-code --scope user
gh skill install jonah-davis/skills --all --dir /absolute/path/to/skills
~~~

For [Claude Code](https://code.claude.com/docs/en/plugins/install) use the marketplace in a supported CLI.

~~~sh
claude plugin marketplace add jonah-davis/skills
claude plugin install dynamic-swarm@jonah-davis
claude plugin install screen-cv@jonah-davis
claude plugin install asd-ste100-writing@jonah-davis
claude plugin list
~~~

For [Hermes](https://hermesagent.com/docs/user-guide/features/skills), a direct GitHub path avoids the default tap's top-level `skills/` assumption. Alternatively add the absolute path of a reviewed checkout's `plugins` folder to `skills.external_dirs` and verify discovery on the installed version. Review any edits made in place before syncing.

~~~sh
hermes skills install jonah-davis/skills/plugins/dynamic-swarm/skills/dynamic-swarm
hermes skills install jonah-davis/skills/plugins/screen-cv/skills/screen-cv
hermes skills install jonah-davis/skills/plugins/asd-ste100-writing/skills/asd-ste100-writing
hermes skills list
~~~

## Bring a new skill back to the hub

Keep one canonical source per personally distributable skill. For a new package authored in another harness, point `add` at the specific clean directory. Review the listed files, license, instructions, scripts, publication scope and actual text. Rerun with the returned SHA-256 to bind the import to the reviewed bytes. For an existing package, reconcile edits directly in its canonical folder and bump its plugin version. Never import a whole profile.

~~~sh
python -B hub.py add /path/to/my-skill
python -B hub.py add /path/to/my-skill --reviewed-sha256 DIGEST
python -B hub.py build
python -B hub.py check
python -B -m unittest discover -s tests -v
gh skill publish . --dry-run
git diff --check
~~~

The importer accepts a conservative text subset of [Agent Skills](https://agentskills.io/specification) with a one-line description and at most 1 MiB per file. It rejects links, private-key markers and several common token formats. Manual review is still essential. Package hashes cover sorted relative paths and the SHA-256 of each file, encoded by `hub.py`. CI checks generated files, package structure and offline behavior. See the [test record](docs/validation.md) for the independent agent exercises.

Use [the contributor instructions](AGENTS.md) for publication. Keep private or organization-owned skills in their authorized repositories. Never commit application files, transcripts, customer or employer data, credentials, run journals, caches or live review logs. Publication and host installation are separate operations. The hub does not run a background upload service.
