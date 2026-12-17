---
description: "Starte Manus-artige Dateiplanung. Erstelle task_plan.md, findings.md, progress.md für komplexe Aufgaben."
---

Lies den deutschen Skill-Text aus dem ersten dieser Pfade, der existiert, und folge ihm genau:

- `$HOME/.claude/skills/planning-with-files-de/SKILL.md`
- `${CLAUDE_PLUGIN_ROOT}/skills/i18n/planning-with-files-de/SKILL.md`

Existiert keiner der beiden Pfade, rufe die planning-with-files:planning-with-files Skill auf und arbeite auf Deutsch weiter.

Erst wiederherstellen, dann erstellen. Ist `PWF_PLAN_ROOT` gesetzt, prüfe, dass es ein absoluter, existierender Projektstamm ist; lehne einen ungültigen Stamm-Pin ab, bevor du Dateien liest oder erstellst. Andernfalls ist der Projektstamm das aktuelle Verzeichnis. Löse die ausgewählte Aufgabe mit `sh "${CLAUDE_PLUGIN_ROOT}/scripts/resolve-plan-dir.sh"` auf (PowerShell: `& "$env:CLAUDE_PLUGIN_ROOT\scripts\resolve-plan-dir.ps1"`):
- Ein ausgegebenes Verzeichnis ist die ausgewählte Aufgabe. Setze sie fort: Lies ihre `task_plan.md`, `findings.md` und `progress.md` und bewahre sie; überschreibe niemals vorhandene Planungsdateien.
- Leere Ausgabe bei nicht leerer `PLAN_ID` bedeutet, dass der Plan-Selektor abgelehnt wurde. Halte an und bitte den Benutzer, den Pin zu korrigieren. Weiche nicht auf den Stamm oder einen anderen Plan aus.
- Leere Ausgabe, bei der `resolve-plan-dir.sh --check-ambiguity` (PowerShell: `-CheckAmbiguity`) `PWF_PLAN_AMBIGUOUS_V1` ausgibt, bedeutet, dass mehrere Pläne ohne Selektor existieren. Halte an und bitte den Benutzer, `PLAN_ID=<slug>` zu setzen.
- Sonst ist leere Ausgabe die alte Konvention (legacy) mit Plan im Projektstamm: Setze `task_plan.md` aus dem geprüften Projektstamm fort (`PWF_PLAN_ROOT`, falls gesetzt), sofern sie existiert. Ein gültiger Stamm-Pin allein lehnt einen alten Stamm-Plan nicht ab.

Nur für eine neue Aufgabe führe den Initialisierer aus dem geprüften Projektstamm aus, auch wenn `PWF_PLAN_ROOT` auf ein anderes Verzeichnis als das cwd des Hosts zeigt: `sh "${CLAUDE_PLUGIN_ROOT}/scripts/init-session.sh"` (PowerShell: `init-session.ps1`). Übergib einen Aufgabennamen für einen isolierten Plan unter `.planning/<id>/` und pinne den Host mit der ausgegebenen `PLAN_ID`. `.planning/.active_plan` ist nur ein gemeinsamer Standard; es bindet keine parallele Sitzung.
- task_plan.md — für Phasen, Fortschritt und Entscheidungen
- findings.md — für Forschung und Erkenntnisse
- progress.md — für Sitzungsprotokolle

Diese Routing-Regeln haben Vorrang, falls der geladene Skill andere Vorlagen oder Helfer vorgibt. Für einen neuen Plan verwende ausschließlich die kanonische Vorlage und den oben genannten kanonischen Initialisierer; übersetze den Inhalt, aber nicht die Struktur. Jede Phase behält `### Phase N: Name` und genau eine `**Status:**`-Zeile, etwa `**Status:** complete`. Die Werte `pending`, `in_progress` und `complete` bleiben unverändert.

Bestimme bei einem vorhandenen Plan zuerst anhand seiner tatsächlichen Phasenüberschriften und Statusfelder den Dialekt. Für das kanonische Format validiere den ausdrücklichen Planpfad mit `sh "${CLAUDE_PLUGIN_ROOT}/scripts/check-complete.sh" --validate "path/to/task_plan.md"` (PowerShell: `check-complete.ps1 -Validate -PlanFile "path/to/task_plan.md"`). Das deutsche Format verwendet dieselben Strukturmarken; sein eigener Prüfer ist ebenfalls möglich. Für einen anderen erkannten Sprachdialekt verwende ausschließlich den zugehörigen Sprachprüfer; bei unbekanntem, gemischtem oder nicht verfügbarem Dialekt melde das Problem und halte an. Schreibe vorhandene Pläne nicht um.

Der Sprachprüfer liegt neben der zuerst gefundenen übersetzten SKILL.md unter `scripts/check-complete.sh --validate` beziehungsweise `scripts/check-complete.ps1 -Validate -PlanFile`; verwende für einen anderen Dialekt dessen eigene installierte oder Plugin-Skill-Datei, nicht den deutschen Prüfer. Übergib immer den ausdrücklichen Planpfad. Fehlt der passende Prüfer, melde dies. Arbeite sonst auf Deutsch weiter.
