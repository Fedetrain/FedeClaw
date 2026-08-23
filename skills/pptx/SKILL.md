---
name: pptx
description: Use this skill any time a .pptx file is involved in any way — as input, output, or both. This includes creating slide decks, pitch decks, or presentations; reading, parsing, or extracting text from any .pptx file; editing, modifying, or updating existing presentations. Use whenever the user mentions "deck," "slides," "presentation," or references a .pptx filename.
---

# PPTX Skill (PowerPoint Generation)

Questa skill abilita la generazione e manipolazione di presentazioni PowerPoint (.pptx) tramite codice Python. Copiata dalla repository ufficiale Anthropic Skills.

## Quando usare questa skill
- L'utente chiede di creare una presentazione da zero.
- L'utente chiede di convertire un testo in slide.
- L'utente vuole aggiungere slide a un file esistente.
- L'utente menziona "deck", "slides", "presentazione" o file .pptx.

## Quick Reference
| Azione | Comando/Metodo |
| --- | --- |
| Leggi/analizza contenuto | `python -m markitdown presentation.pptx` |
| Crea da zero | Usa `python-pptx` via `run_python_experiment` |

## Dipendenze richieste
- `python-pptx` (per creazione/editing)
- `markitdown` (per estrazione testo)

## Istruzioni operative
1. Se devi creare un PowerPoint, usa `python_experiment_tools.run_python_experiment`.
2. Assicurati di includere `["python-pptx", "markitdown"]` nei `requirements_json`.
3. Salva il file finale nella cartella `file temporanei` del progetto.
4. Dopo la creazione, offri all'utente di inviargli il file usando `send_file_to_telegram`.

## Design Ideas & Guidelines (Anthropic Style)
- **Palette colori**: Evita il blu generico. Scegli colori informati dal contenuto (es. Midnight Executive, Forest & Moss, Coral Energy).
- **Contrasto**: Usa sfondi scuri per titoli e conclusioni, chiari per il contenuto ("sandwich structure").
- **Layout**: Ogni slide deve avere un elemento visivo (immagine, grafico, icona). Evita slide di solo testo.
- **Tipografia**: Titoli 36-44pt bold, testo corpo 14-16pt. Margini minimi 0.5".

## QA (Verifica)
- Usa `markitdown` per verificare che non ci siano placeholder (es. "lorem ipsum" o "XXXX").
- Controlla l'ordine delle slide e i refusi.

## Esempio di codice Snippet
Referenzia [references/PPTX_GUIDE.md](references/PPTX_GUIDE.md) per esempi di implementazione.
