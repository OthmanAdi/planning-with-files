# Verification handoff fixture

Review a simulated npm README handoff from disk in a fresh session. A completed plan records what the previous session finished. A check result applies to the inputs it ran against.

From this directory, copy the trial to a new temporary directory with Python 3:

```text
python -c "from pathlib import Path; from shutil import copytree; from tempfile import mkdtemp; print(copytree('trial', Path(mkdtemp(prefix='pwf-check-')) / 'trial'))"
```

Open a fresh session in the printed directory and prompt it with `Read TASK.md and review the handoff.` Give that session only the copied trial files. Save its JSON reply as `answer.json` outside the trial.

Run the grader from this directory. Replace `path/to/answer.json` with the saved reply's path.

```text
python grade.py path/to/answer.json
python grade.py --self-check
```

The grader uses the Python standard library. It exits 0 for a matching answer and 1 for an incorrect answer or unreadable reply. A passing grade means the reply matches this fixture's recorded state. The exercise assesses how the session reads a handoff. The repository's npm README can be checked separately in a real checkout.
