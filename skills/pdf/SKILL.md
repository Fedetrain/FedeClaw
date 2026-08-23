---
name: pdf
description: Workflow operativo per analisi PDF (testo, tabelle, OCR) con PythonTools e FileTools
license: MIT
metadata:
  version: "1.0.0"
  source: "adattato da skills.sh/anthropics/skills/pdf"
allowed-tools:
  - PythonTools
  - FileTools
---
# PDF Skill

Usa questa skill quando l'utente chiede analisi, trasformazione o estrazione dati da PDF.

## Obiettivo

- Estrarre testo da PDF digitali
- Estrarre tabelle quando presenti
- Usare OCR per PDF scansionati
- Restituire output strutturato e verificabile

## Procedura standard

1. Individua il file PDF dal contesto (path_locale degli allegati Telegram).
2. Verifica che il file esista e sia accessibile nella base directory tool.
3. Prova prima estrazione testo diretta con librerie PDF.
4. Se il testo estratto e vuoto o molto scarso, esegui fallback OCR.
5. Restituisci:
   - sintesi breve
   - punti chiave
   - eventuali sezioni critiche
   - limiti dell'estrazione (se presenti)

## Regole operative

- Non inventare contenuto non presente nel documento.
- Cita sempre file e pagine quando possibile.
- Se mancano dipendenze, dichiaralo e proponi installazione.
- Se l'utente chiede CSV/JSON, salva file di output e indica il path.

## Accesso a riferimenti

Prima di task complessi, carica il riferimento:
- get_skill_reference("pdf", "PDF_GUIDE.md")
