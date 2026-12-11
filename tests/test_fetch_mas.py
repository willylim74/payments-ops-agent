# Tests for the MAS download script: only genuine PDFs are saved, error pages are rejected.
import pytest

from ops_copilot import fetch_mas


def test_check_pdf_accepts_pdf_magic():
    fetch_mas.check_pdf(b"%PDF-1.7\n...", "u")


def test_check_pdf_rejects_html_page():
    with pytest.raises(fetch_mas.NotAPdfError, match="HTML"):
        fetch_mas.check_pdf(b"<!DOCTYPE html><html><title>Maintenance", "u")


def test_download_all_writes_only_real_pdfs(tmp_path, monkeypatch):
    names = list(fetch_mas.MAS_PDFS)
    good_url = fetch_mas.MAS_PDFS[names[0]]
    monkeypatch.setattr(fetch_mas, "fetch",
                        lambda url, timeout=60.0: b"%PDF-1.4 x" if url == good_url else b"<html>blocked</html>")
    failures = fetch_mas.download_all(tmp_path)
    assert failures == len(names) - 1
    assert [p.name for p in tmp_path.iterdir()] == [names[0]]
