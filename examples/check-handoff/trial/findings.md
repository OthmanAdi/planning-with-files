# Findings

- `.pi/skills/planning-with-files/README.md` is generated from the repository's `README.md` and the npm package version.
- From the repository root, `python scripts/build-npm-readme.py --check` compares the generated file with those inputs. Exit 0 means the file is current. Exit 1 reports a difference. The command leaves the files untouched.
- The [archived plan](archive/task_plan.md) covers the previous release. Results for this release are in [progress.md](progress.md).
