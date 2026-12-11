# Tests for document chunking, offline and Pinecone search, and the cost arithmetic.
from ops_copilot.cost import usage_from_response
from ops_copilot.retrieval import Chunk, PineconeRetriever, chunk_markdown, load_corpus, search_docs

from types import SimpleNamespace


def test_chunks_carry_title_section_and_ids():
    md = "# Title\n\nIntro text.\n\n## First\n\n" + "word " * 1000 + "\n\n## Second\n\nshort"
    chunks = chunk_markdown("doc.md", md, chunk_tokens=500, overlap_tokens=50)
    assert chunks[0].section == "Overview"
    first = [c for c in chunks if c.section == "First"]
    assert len(first) >= 3  # 1000 words at ~375 words per chunk with overlap
    assert all(c.text.startswith("Title > First") for c in first)
    assert len({c.id for c in chunks}) == len(chunks)


def test_corpus_covers_all_docs(test_config):
    sources = {c.source for c in load_corpus(test_config)}
    assert len(sources) >= 12
    assert "withdrawal-holds.md" in sources


def test_search_docs_local():
    r = search_docs("second approver four-eyes release")
    assert r["results"][0]["source"] == "withdrawal-holds.md"
    assert len(r["results"]) <= 5


# A fake Pinecone index: checks we send plain text and read its results correctly, without a real account.
def test_pinecone_retriever_maps_hits(test_config):
    hit = SimpleNamespace(id="travel-rule.md::0", score=0.81,
                          fields={"chunk_text": "S$1,500", "source": "travel-rule.md", "section": "Requirement", "page": 0})
    calls = []

    class FakeIndex:
        def search(self, **kw):
            calls.append(kw)
            return SimpleNamespace(result=SimpleNamespace(hits=[hit]))

    r = PineconeRetriever(test_config, index=FakeIndex())
    out = r.search("travel rule", 5, "all")
    assert out[0].citation == "travel-rule.md § Requirement"
    assert {c["namespace"] for c in calls} == {"procedures", "mas"}
    assert calls[0]["inputs"] == {"text": "travel rule"}  # text in: Pinecone embeds the query


# 1M input tokens ($2) + 0.1M output ($1) + 1M cached ($0.10) should cost exactly $3.10.
def test_cost_math(test_config):
    u = usage_from_response("claude-sonnet-5-5", SimpleNamespace(
        input_tokens=1_000_000, output_tokens=100_000, cache_read_input_tokens=1_000_000,
        cache_creation_input_tokens=0), test_config)
    assert round(u.cost_usd, 4) == round(2.00 + 1.00 + 0.10, 4)
    assert u.cache_hit_rate == 0.5
