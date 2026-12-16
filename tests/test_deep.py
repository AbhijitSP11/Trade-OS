import pytest

from tradeos.config import load_settings
from tradeos.deep import analyze, pdftext, store


def make_pdf(pages: list[str]) -> bytes:
    """A minimal valid PDF with one line of Helvetica text per entry (enough for pypdf to read back)."""
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", None, "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for text in pages:
        safe = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        lines = " ".join(f"({ln}) Tj 0 -14 Td" for ln in safe.split("\n"))
        stream = f"BT /F1 11 Tf 40 780 Td {lines} ET"
        objs.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
        content = len(objs)
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 3 0 R >> >> /Contents {content} 0 R >>")
        kids.append(len(objs))
    objs[1] = f"<< /Type /Pages /Kids [{' '.join(f'{k} 0 R' for k in kids)}] /Count {len(kids)} >>"
    out, offsets = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n".encode("latin-1")
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += "".join(f"{o:010d} 00000 n \n" for o in offsets).encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return out


FILLER = "The company continued to focus on operations across its plants and markets during the year. " * 3


def annual_pages() -> list[str]:
    p = [f"Page {i}\n{FILLER}" for i in range(1, 121)]
    p[0] = "Acme Industries Limited\nAnnual Report 2025-26\n" + FILLER
    p[1] = ("Contents\nChairman's Message 6\nManagement Discussion and Analysis 20\nIndependent Auditor's Report 80\n"
            "Related Party Transactions 95\nSegment Information 100\n")
    p[5] = "Chairman's Message\nDear Shareholders, we expect revenue growth of 15% in FY27 and margins of 18%.\n" + FILLER
    p[6] = "We will commission the new plant by Q3 FY27.\n" + FILLER
    for i in range(19, 27):
        p[i] = (f"Management Discussion and Analysis\nDemand outlook page {i}\n" if i == 19 else f"MD&A continued {i}\n") + FILLER
    p[27] = "Board's Report\nYour directors present the report.\n" + FILLER
    p[79] = "Independent Auditor's Report\nTo the members. Emphasis of Matter: we draw attention to note 42.\n" + FILLER
    p[94] = "Note 38 Related party transactions with promoter entities: purchases Rs 120 crore\n" + FILLER
    p[99] = "Note 40 Segment information: Chemicals and Pharma\n" + FILLER
    p[101] = "Note 41 Contingent liabilities not provided for: Rs 300 crore tax demand\n" + FILLER
    return p


def test_pick_pages_annual_report():
    pk = pdftext.pick_pages(annual_pages(), "annual_report")
    secs = {s["key"]: s["pages"] for s in pk.sections}
    assert secs["letter"][0] == 6 and 7 in secs["letter"]
    assert secs["mdna"] == list(range(20, 28))           # stops at the Board's Report on page 28
    assert 2 not in pk.pages                              # the contents page is not a section start
    assert 95 in secs["rpt"] and 100 in secs["segment"] and 102 in secs["contingent"]
    assert 80 in secs["auditor"]
    assert any(f["text"] == "emphasis of matter" and f["page"] == 80 for f in pk.flags)
    assert len(pk.pages) <= pdftext.MAX_PAGES["annual_report"]


def test_pick_pages_short_docs_kept_whole():
    pk = pdftext.pick_pages(["Moderator: Ladies and gentlemen"] * 10, "transcript")
    assert pk.pages == list(range(1, 11))


def test_guesses():
    assert pdftext.guess_kind(annual_pages()) == "annual_report"
    assert pdftext.guess_kind(["Ladies and gentlemen, good day and welcome to the Q2 FY27 earnings conference call. Moderator:"]) == "transcript"
    assert pdftext.guess_kind(["CRISIL Ratings press release. Rating Rationale. Rating reaffirmed."]) == "rating"
    assert pdftext.guess_period(["Q2 FY27 earnings conference call"]) == "Q2 FY27"
    assert pdftext.guess_period(annual_pages()) == "FY26"
    assert pdftext.guess_period([""], "Acme_Q4FY26_transcript.pdf") == "Q4 FY26"
    assert pdftext.period_key("Q2 FY27") > pdftext.period_key("FY26") > pdftext.period_key("Q3 FY26")


@pytest.fixture()
def st(tmp_path, monkeypatch):
    st = load_settings()
    st.raw["paths"] = {"data_dir": str(tmp_path / "data"), "reports_dir": str(tmp_path / "reports")}
    object.__setattr__(st, "root", tmp_path)
    monkeypatch.setenv("GEMINI_API_KEY", "gm-test")
    return st


def add_docs(st):
    ar = store.add(st, "ACME", make_pdf(annual_pages()), "acme-annual-report.pdf")
    tr = store.add(st, "acme", make_pdf(["Q1 FY27 earnings conference call\nModerator: welcome",
                                         "CFO: revenue grew 9% and margin was 16%. Plant delayed to Q1 FY28."]), "acme_q1fy27_transcript.pdf")
    return ar, tr


def test_store_add_update_remove(st):
    ar, tr = add_docs(st)
    assert ar["kind"] == "annual_report" and ar["period"] == "FY26" and ar["pages"] == 120 and not ar["scanned"]
    assert tr["kind"] == "transcript" and tr["period"] == "Q1 FY27"
    assert [d["id"] for d in store.docs(st, "ACME")] == [tr["id"], ar["id"]]     # newest period first
    again = store.add(st, "ACME", make_pdf(annual_pages()), "renamed.pdf")
    assert again["id"] == ar["id"] and len(store.docs(st, "ACME")) == 2
    up = store.update(st, "ACME", tr["id"], kind="other", period="Q1 FY27")
    assert up["kind"] == "other"
    with pytest.raises(store.DeepError):
        store.add(st, "ACME", b"hello", "x.pdf")
    assert store.remove(st, "ACME", tr["id"]) and len(store.docs(st, "ACME")) == 1


class FakeGemini:
    def __init__(self, answer):
        self.answer, self.prompts = answer, []

    def __call__(self, parts, key, model, http=None, on_retry=None):
        self.prompts.append(parts[0]["text"])
        return self.answer, {"promptTokenCount": 1000, "candidatesTokenCount": 200}


ANSWER = {
    "verdict": "Hold", "confidence": "medium", "one_line": "Growth slower than promised; wait for the plant.",
    "summary": "Revenue grew 9% against 15% guided.",
    "for": [{"point": "Margins steady", "cite": "D2 p.2"}],
    "against": [{"point": "Plant delayed", "cite": "D2 p.2; D1 p.7"}],
    "guidance": [{"metric": "Revenue growth", "target": "15%", "period": "FY27", "said_in": "D1", "cite": "D1 p.6"}],
    "promises": [{"promise": "Plant by Q3 FY27", "made_in": "D1", "due": "Q3 FY27", "status": "missed",
                  "evidence": "Delayed to Q1 FY28", "cite": "D2 p.2"},
                 {"promise": "15% growth", "made_in": "D1", "due": "FY27", "status": "too early", "evidence": "", "cite": "D2 p.2"}],
    "red_flags": [{"area": "related party", "severity": "medium", "detail": "Rs 120 crore purchases from promoter firms", "cite": "D1 p.95"},
                  {"area": "auditor", "severity": "low", "detail": "Emphasis of matter", "cite": "D1 p.300"}],
    "numbers_vs_words": [], "segments": [], "outlook": {"demand": "steady"},
    "tone": {"label": "cautious", "evidence": "hedged answers", "cite": "D2 p.2"},
    "catalysts": [], "risks": [{"risk": "Tax demand", "cite": "D1 p.102"}], "watch_next": ["Plant date"], "missing": [],
}


def test_run_checks_cites_and_records_promises(st, monkeypatch):
    add_docs(st)
    fake = FakeGemini(ANSWER)
    monkeypatch.setattr(analyze.sources, "gemini_json", fake)
    r = analyze.run(st, "ACME")
    assert r["verdict"] == "hold" and r["confidence"] == "medium"
    assert [d["kind"] for d in r["docs"]] == ["annual_report", "transcript"]     # oldest first: D1 annual, D2 call
    assert "[p.6]" in fake.prompts[0] and "D1 p.6" not in fake.prompts[0].split("=== NUM")[1]
    assert r["red_flags"][0]["area"] == "related_party"
    assert r["unchecked_cites"] == 1                                               # p.300 was never sent
    assert r["promises"][1]["status"] == "too_early"
    assert r["promise_score"]["judged"] == 1 and r["promise_score"]["kept_pct"] == 0
    assert store.latest(st, "ACME")["id"] == r["id"]
    # A second run passes the recorded guidance on as EARLIER, so promises survive deleted PDFs.
    analyze.run(st, "ACME")
    assert "Revenue growth" in fake.prompts[1].split("=== EARLIER ===")[1].split("===")[0]
    assert analyze.brief(st, "ACME")["verdict"] == "hold"


def test_run_needs_key_and_docs(st, monkeypatch):
    with pytest.raises(store.DeepError, match="no documents"):
        analyze.run(st, "ACME")
    monkeypatch.delenv("GEMINI_API_KEY")
    with pytest.raises(store.DeepError, match="GEMINI_API_KEY"):
        analyze.run(st, "ACME")


def test_api_flow(st, monkeypatch):
    from fastapi.testclient import TestClient
    from tradeos.api import create_app
    monkeypatch.setattr(analyze.sources, "gemini_json", FakeGemini(ANSWER))
    c = TestClient(create_app(st))
    r = c.post("/api/deep/ACME/docs", files={"file": ("ar.pdf", make_pdf(annual_pages()), "application/pdf")}, data={"period": "FY26"})
    assert r.status_code == 200, r.text
    doc = r.json()
    assert c.get(f"/api/deep/ACME/docs/{doc['id']}/file").headers["content-type"] == "application/pdf"
    home = c.get("/api/deep").json()
    assert home["gemini_key"] and home["stocks"][0]["symbol"] == "ACME"
    s = c.get("/api/deep/ACME").json()
    assert s["plan"]["docs"][0]["label"] == "D1" and s["latest"] is None
    rep = c.post("/api/deep/ACME/run").json()
    assert c.get(f"/api/deep/ACME/reports/{rep['id']}").json()["verdict"] == "hold"
    assert c.post(f"/api/deep/ACME/docs/{doc['id']}", json={"period": "FY25"}).json()["period"] == "FY25"
    assert c.delete(f"/api/deep/ACME/docs/{doc['id']}").status_code == 200
    assert c.get("/api/deep/bad sym!").status_code == 400
