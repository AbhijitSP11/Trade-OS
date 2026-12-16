"""Deep research: company documents you download yourself (annual report, earnings call transcripts,
investor presentation, credit rating report), cut down to the sections that matter, then read by
Gemini next to the numbers Trade OS already has, which writes a verdict with page citations.

  pdftext.py   text out of a PDF, what kind of document it is, and which pages to keep
  store.py     the documents and reports for each stock (PDFs stay on your computer, never in git)
  analyze.py   the prompt, the Gemini call, and the checks on its answer (citations, statuses)
"""
