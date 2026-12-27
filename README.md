# Homework Handwriter

Turns your own Word or PDF answers into pages in **your own handwriting**. It learns your letters from a photo of a printed sheet and runs offline on Windows. No account, no API key, nothing uploaded.

**Website:** [akeshi02.github.io/homework-handwriter](https://akeshi02.github.io/homework-handwriter/)

![A typed page with a table and a graph, next to the same page written and drawn by hand](docs/before-and-after.png)

*Left: a typed PDF. Right: the page the program made from it, in the built-in "Neat print" style.*

## Download

1. Get `Homework-Handwriter-1.0-Windows.zip` from the [Releases page](../../releases).
2. Unzip the whole folder, then open **Homework Handwriter.exe**.

It needs 64-bit Windows 10 or 11. Windows may say "Windows protected your PC", because the program is not signed with a paid certificate. If you trust the download, choose **More info**, then **Run anyway**. You can also [run it from the source code](#run-it-from-the-source-code).

## Use your own handwriting

![Page 1 of the handwriting sheet, with three boxes for each letter and number](docs/handwriting-sheet.png)

1. Click **Add my own handwriting** and save the sheet as a PDF. Print it on A4 at 100%.
2. Fill in page 1 with a dark, thin pen. Pages 2 to 4 are optional: punctuation and maths, Greek, and engineering signs.
3. Photograph each page with all four corner squares in view, and add the photos.
4. Check the letters it found, leave out any bad ones, and give the handwriting a name.

The program traces your pen lines and measures your word spacing. It also warns you when two of your letters look alike, such as `5` and `S`.

**Use it only for your own handwriting, or one you have permission to use.**

## What it can do

- Reads Word (`.docx`) files and PDFs with real text
- Writes headings, lists, tables, fractions, roots, integrals, sums, matrices, Greek letters and engineering signs
- Redraws PDF graphs by hand, in colour or with one pen, with optional shading and uneven dashes
- Shows your PDF beside the text it read, so you can correct mistakes first
- Writes on ruled or plain A4 paper in blue or black, with an optional real-paper photo look, and saves a PDF
- Varies every letter a little, so repeated letters are not exact copies
- Adds small mistakes if you want them: a word crossed out with a pen line and written again, a slip of the pen, or a misspelled word. All three are off until you turn them on, and never touch numbers, formulas, headings or tables
- Lists what it could not write by hand, and what you should compare with your file

## What it can't do

- **Joined-up handwriting.** It places separate letters next to each other.
- **Scanned PDFs or photos of pages** as answers. They contain no text to read.
- **Word charts and drawn shapes.** They become an empty box, and the report tells you. Paste them into Word as PNG pictures instead.
- **Redraw photos and image files.** They stay as they are.
- **Guarantee every PDF formula.** Formulas in PDFs are rebuilt from where each character sits on the page, so always compare them with your file. Word files are more reliable.

The sheet reader has so far been tested with simulated photos only. If your sheet is read badly, please open an issue and describe what went wrong. Don't attach your handwriting unless you are happy for it to be public.

## Please use it honestly

It is meant for notes, neat copies and work where typing is allowed. If your course asks for work written by hand, ask first whether this is acceptable.

The small mistakes are there for letters, props and notes that should look relaxed. Don't use them to pass typed work off as written by hand.

## Your privacy

Everything happens on your computer. Your handwriting, your settings and the last pages you wrote are kept in the `work` folder next to the program. Anyone who has that folder can write in your handwriting, so don't share it.

## Run it from the source code

You need Python 3.11 or newer on Windows.

```
pip install -r requirements.txt
python app.py
```

To build the program yourself:

```
pip install pyinstaller
python build.py
```

The finished program is in `dist\Homework Handwriter`.

| File | What it does |
|---|---|
| `app.py` | The window and everything behind its buttons |
| `ui/` | How the window looks |
| `engine/readers.py` | Reads Word files and PDFs, including tables, formulas and graphs |
| `engine/writer.py` | Lays out the pages, writes the letters and draws the graphs |
| `engine/slips.py` | Chooses the optional small mistakes |
| `engine/paperlook.py` | Adds the optional real-paper photo look to finished pages |
| `engine/sheet.py` | Makes the handwriting sheet and reads photos of it |
| `engine/symbols.py` | Pen strokes for Greek, maths and engineering signs |

## Credits and licence

- The "Neat print" and "Slanted" styles are written with [PenGPT](https://github.com/greydanus/pengpt) by Sam Greydanus (Apache 2.0). Its model file is included.
- PDFs are read and made with [PyMuPDF](https://github.com/pymupdf/PyMuPDF) (GNU AGPL 3.0).
- The window uses [pywebview](https://github.com/r0x0r/pywebview), and photos are read with [OpenCV](https://opencv.org).

This project is released under the GNU AGPL 3.0. If you share a changed version, you must share its source code too.
