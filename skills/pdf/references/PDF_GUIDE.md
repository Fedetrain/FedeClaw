# PDF Guide

## Librerie Python consigliate

- pypdf: lettura PDF, merge/split, metadati
- pdfplumber: estrazione testo con layout e tabelle
- reportlab: generazione PDF
- pdf2image + pytesseract: OCR per PDF scansionati

## Pattern estrazione testo (digitale)

1. Apri PDF con pypdf o pdfplumber.
2. Itera pagine e concatena testo.
3. Se risultato quasi vuoto, passa a OCR.

## Pattern OCR (scansioni)

1. Converti pagine PDF in immagini.
2. Esegui OCR su ogni immagine.
3. Unisci risultati per pagina e ripulisci output.

## Output consigliato verso utente

- Riassunto in 5-10 righe
- Bullet con punti chiave
- Eventuali dati tabellari
- Eventuali incertezze (OCR rumoroso, pagine illeggibili)

## Quando salvare file output

Salva output se utente chiede esplicitamente:
- trascrizione completa
- tabella CSV
- JSON strutturato

Usa path relativi alla base directory dei tool.
