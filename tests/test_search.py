import httpx
import numpy as np
from conftest import fake_embed

from luwak.config import PUBLIC
from luwak.notes import Passage
from luwak.search import Store


def note(path, text, heading="H"):
    return Passage("s", PUBLIC, path, heading, text)


def test_finds_replaces_and_forgets(tmp_path):
    st = Store(tmp_path / "a.db", PUBLIC, fake_embed)
    st.replace("s", [note("a.md", "restic backs up cellar"), note("b.md", "the vacuum is called Tingu")])
    st.fill_vectors()
    assert st.search("who is the vacuum?")[0].passage.path == "b.md"
    assert st.replace("s", [note("a.md", "restic backs up cellar")]) == {"added": 0, "removed": 1}
    st.fill_vectors()
    assert all(h.passage.path != "b.md" for h in st.search("vacuum"))
    st.drop_except(set())
    assert st.search("restic") == []


def test_only_new_passages_are_embedded_again(tmp_path):
    asked = []
    st = Store(tmp_path / "a.db", PUBLIC, lambda t: asked.extend(t) or fake_embed(t))
    st.replace("s", [note("a.md", "one")])
    st.fill_vectors()
    st.replace("s", [note("a.md", "one"), note("b.md", "two")])
    st.fill_vectors()
    assert len(asked) == 2


def test_words_still_work_when_the_embedding_worker_is_down(tmp_path):
    def down(_):
        raise httpx.ConnectError("no")
    st = Store(tmp_path / "a.db", PUBLIC, down)
    st.replace("s", [note("a.md", "restic backs up cellar")])
    assert "ConnectError" in st.fill_vectors()
    assert st.search("restic")[0].passage.path == "a.md"


def test_a_new_embedding_model_does_not_stop_it_starting(tmp_path):
    st = Store(tmp_path / "a.db", PUBLIC, fake_embed)
    st.replace("s", [note("a.md", "one"), note("b.md", "two")])
    st.fill_vectors()
    with st.db:
        st.db.execute("UPDATE p SET vec=? WHERE path='a.md'", (np.ones(8, dtype=np.float32).tobytes(),))
    again = Store(tmp_path / "a.db", PUBLIC, fake_embed)
    assert again.counts() == {"passages": 2, "with_meaning": 0}
    again.fill_vectors()
    assert again.counts()["with_meaning"] == 2


def test_odd_questions_do_not_break_search(tmp_path):
    st = Store(tmp_path / "a.db", PUBLIC, fake_embed)
    st.replace("s", [note("a.md", "one")])
    for q in ('"', "AND OR NOT", "a* NEAR(b)", "the", "मेरा नोट", ""):
        st.search(q)
