import sqlite3

import pytest
from typer.testing import CliRunner

from conftest import FakeEmbedder
from repointel import cli, index
from repointel.embedding import LocalEmbedder
from repointel.index import Index, words
from repointel.search import search


def names(hits):
    return [hit.chunk.name for hit in hits]


def test_F002_AC1_second_run_does_no_work(write, monkeypatch):
    root = write({"a.py": "def a(): pass\n", "b.py": "def b(): pass\n"})
    embedder = FakeEmbedder()
    with Index(root) as idx:
        first = idx.update(embedder)
        assert (first.changed, first.removed, first.embedded) == (2, 0, 2)
        monkeypatch.setattr(index, "chunk_file", lambda *_: pytest.fail("parsed again"))
        second = idx.update(embedder)
        assert (second.changed, second.removed, second.embedded) == (0, 0, 0)
    assert len(embedder.embedded) == 2


def test_F002_AC1_only_changes_are_processed_and_deletions_vanish(write):
    root = write({"a.py": "def alpha(): pass\n", "b.py": "def beta(): pass\n", "c.py": "x = 1\n"})
    embedder = FakeEmbedder()
    with Index(root) as idx:
        idx.update(embedder)
        write({"a.py": "def gamma(): pass\n"})
        (root / "b.py").unlink()
        update = idx.update(embedder)
        assert (update.changed, update.removed, update.embedded) == (1, 1, 1)
        found = names(search(idx, "alpha beta gamma", embedder))
        assert "gamma" in found
        assert not {"alpha", "beta"} & set(found)
        assert names(search(idx, "alpha beta")) == []


def test_F002_AC2_words_split_identifiers():
    assert words("getCartTotal") == ["getcarttotal", "get", "cart", "total"]
    assert words("cart_total") == ["cart_total", "cart", "total"]
    assert words("HTTPServer2") == ["httpserver2", "http", "server", "2"]
    assert words("größe") == ["größe"]


def test_F002_AC2_partial_and_exact_identifiers(write):
    root = write(
        {
            "a.js": "function getCartTotal() { return 1; }\n",
            "b.py": "def cart_total():\n    return 1\n",
            "c.py": "def caller():\n    return cart_total() + cart_total() + cart_total()\n",
            "d.py": "def unrelated():\n    return 0\n",
        }
    )
    with Index(root) as idx:
        idx.update()
        found = names(search(idx, "cart total"))
        assert {"getCartTotal", "cart_total"} <= set(found)
        assert "unrelated" not in found
        assert names(search(idx, "cart_total"))[0] == "cart_total"
        assert names(search(idx, "getCartTotal"))[0] == "getCartTotal"


def long_function(name):
    return f"def {name}(x):\n" + "".join(f"    step{i} = x + {i}\n" for i in range(40))


@pytest.mark.parametrize("hybrid", [False, True])
@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("parse", "parse"),
        ("cart_total", "cart_total"),
        ("where is cart_total computed", "cart_total"),
        ("PARSE", "parse"),
        ("Shop.checkout", "Shop"),
        ("run", "run"),
    ],
)
def test_F002_AC2_long_definition_beats_short_callers_and_similar_names(
    write, hybrid, query, expected
):
    root = write(
        {
            "a.py": "def parse_line(): return parse(parse(1))\n\ndef use(): return parse(2)\n",
            "b.py": "def test_cart_total():\n    cart_total(1)\n\ndef caller(): return cart_total(2)\n",
            "c.py": "class Shop:\n    def checkout(self): pass\n",
            "d.py": "def checkout(): return Shop().checkout()\n",
            "e.py": "def run_all(): run(); run()\n",
            "y.py": long_function("run"),
            "z.py": long_function("parse") + "\n" + long_function("cart_total"),
        }
    )
    embedder = FakeEmbedder({"parse_line": 1, "parse": 1, "caller": 2, "cart_total": 2})
    with Index(root) as idx:
        idx.update(embedder)
        assert names(search(idx, query, embedder if hybrid else None))[0] == expected


def test_F002_AC2_ordinary_words_do_not_count_as_names(write):
    root = write(
        {"a.py": "def update(): pass\n", "b.py": "def tax():\n    pass  # update tax rate\n"}
    )
    with Index(root) as idx:
        idx.update()
        assert names(search(idx, "update the tax rate"))[0] == "tax"


def test_F002_AC3_both_rankings_contribute(write):
    filler = {f"f{i:02}.py": f"def other{i}(): pass\n" for i in range(20)}
    root = write(
        filler
        | {
            "b.py": "def signin():\n    pass  # meaning\n",
            "c.py": "def session():\n    pass  # meaning login\n",
            "z.py": "def login():\n    pass\n",
        }
    )
    embedder = FakeEmbedder({"meaning": 1, "login query": 1})
    with Index(root) as idx:
        idx.update(embedder)
        hits = search(idx, "login query", embedder)
        keyword_only = names(search(idx, "login query"))
    by_name = {hit.chunk.name: hit for hit in hits}
    assert keyword_only[0] == "login"  # best by keyword, far away by meaning
    assert by_name["signin"].keyword_rank is None  # found by meaning alone
    assert "login" in by_name
    assert hits[0].chunk.name == "session"  # good at both


@pytest.mark.parametrize(
    "query", ['"', "a AND OR NOT", 'x" OR "y', "name:*", "NEAR(", "()", "", "🙂"]
)
def test_F002_AC4_any_query_is_safe(write, query):
    root = write({"a.py": "def f(): pass\n"})
    embedder = FakeEmbedder()
    with Index(root) as idx:
        idx.update(embedder)
        search(idx, query, embedder)
        search(idx, query)


def test_F002_AC4_query_without_words_finds_nothing(write):
    embedder = FakeEmbedder()
    with Index(write({"a.py": "def f(): pass\n"})) as idx:
        idx.update(embedder)
        assert search(idx, "!!!", embedder) == []


def test_F002_AC4_results_by_meaning_only_are_labelled(write, monkeypatch):
    monkeypatch.setattr(cli, "LocalEmbedder", FakeEmbedder)
    root = str(write({"a.py": "def f(): pass\n"}))
    label = "similar meaning, no shared words"
    assert label in CliRunner().invoke(cli.app, ["search", root, "zebra"]).stdout
    assert label not in CliRunner().invoke(cli.app, ["search", root, "f"]).stdout


def test_F002_AC4_label_is_right_when_many_chunks_match(write):
    # Short functions lead the keyword ranking and long ones the ranking by meaning, so many
    # chunks that do contain the word are missing from the keyword ranking's best 50.
    short = {f"a{i}.py": f"def command{i}(): pass\n" for i in range(40)}
    long = {f"b{i}.py": f"def command{i}(): return 1 + 2 + 3 + 4 + 5\n" for i in range(40)}
    root = write(short | long | {"z.py": "x = 1\n"})
    embedder = FakeEmbedder({"pass": 3})
    with Index(root) as idx:
        idx.update(embedder)
        hits = search(idx, "command", embedder, limit=81)
    assert len([h for h in hits if h.keyword_rank is None]) > 20
    assert {h.chunk.path for h in hits if not h.shares_words} == {"z.py"}


def test_F002_AC4_very_long_query(write):
    with Index(write({"a.py": "def f(): pass\n"})) as idx:
        idx.update()
        search(idx, "a." * 50_000 + "f")


def test_F002_AC4_no_matches_is_reported(write):
    root = write({"a.py": "def f(): pass\n"})
    result = CliRunner().invoke(cli.app, ["search", str(root), "zebra", "--no-vectors"])
    assert result.exit_code == 0
    assert "No matches" in result.output


def test_F002_AC5_interrupted_embedding_resumes(write, monkeypatch):
    monkeypatch.setattr(index, "EMBED_BATCH", 2)
    root = write({f"f{i}.py": f"def f{i}(): pass\n" for i in range(6)})
    embedder = FakeEmbedder()
    embedder.fail_after = 4
    with Index(root) as idx, pytest.raises(KeyboardInterrupt):
        idx.update(embedder)
    embedder.fail_after = None
    with Index(root) as idx:
        assert idx.update(embedder).embedded == 2
    assert len(embedder.embedded) == len(set(embedder.embedded)) == 6


def test_F002_AC5_new_model_re_embeds_everything(write):
    root = write({"a.py": "def a(): pass\n", "b.py": "def b(): pass\n"})
    with Index(root) as idx:
        idx.update(FakeEmbedder(name="one"))
        update = idx.update(FakeEmbedder(name="two"))
        assert (update.changed, update.embedded) == (0, 2)


def test_F002_AC9_waits_for_another_writer(write):
    root = write({"a.py": "def a(): pass\n"})
    with Index(root) as first, Index(root) as second:
        first.db.execute("BEGIN IMMEDIATE")
        # Longer than SQLite's own 5 seconds would make the test slow; the setting is what counts.
        assert second.db.execute("PRAGMA busy_timeout").fetchone() == (60_000,)
        first.db.rollback()
        assert second.update().changed == 1


def test_F002_AC9_concurrent_edit_never_gets_the_vector_of_old_text(write):
    root = write({"a.py": "def old(): pass  # alpha\n"})
    topics = {"alpha": 1, "beta": 2}

    class Interrupted(FakeEmbedder):
        def embed_documents(self, texts):
            write({"a.py": "def new(): pass  # beta\n"})
            with Index(root) as other:
                other.update()
            return super().embed_documents(texts)

    with Index(root) as idx:
        idx.update(Interrupted(topics))
        embedder = FakeEmbedder(topics)
        assert idx.update(embedder).embedded == 1
        _, matrix = idx.vectors()
        assert float(matrix[0] @ embedder.embed_query("beta")) > 0.99


def test_F002_AC9_locked_index_is_explained(write, monkeypatch):
    def locked(*_args):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(cli, "Index", locked)
    result = CliRunner().invoke(cli.app, ["index", str(write({"a.py": "x\n"})), "--no-vectors"])
    assert result.exit_code == 1
    assert "database is locked" in result.stderr


def test_F002_AC9_damaged_index_is_rebuilt(write):
    root = write({"a.py": "def a(): pass\n"})
    with Index(root) as idx:
        idx.update()
    idx.database.write_bytes(b"not a database" * 100)
    with Index(root) as idx:
        assert idx.update().changed == 1


def test_old_schema_is_rebuilt(write, monkeypatch):
    root = write({"a.py": "def a(): pass\n"})
    with Index(root) as idx:
        idx.update()
    monkeypatch.setattr(index, "SCHEMA_VERSION", "next")
    with Index(root) as idx:
        assert idx.update().changed == 1


def test_F002_AC6_no_vectors_never_loads_the_model(write, monkeypatch):
    monkeypatch.setattr(cli, "LocalEmbedder", lambda: pytest.fail("model loaded"))
    root = write({"a.py": "def cart_total(): pass\n"})
    run = CliRunner().invoke
    assert run(cli.app, ["index", str(root), "--no-vectors"]).exit_code == 0
    result = run(cli.app, ["search", str(root), "cart", "--no-vectors"])
    assert result.exit_code == 0
    assert "a.py:1-1 function cart_total" in result.stdout


def test_F002_AC6_unavailable_model_suggests_no_vectors(write, monkeypatch):
    import fastembed

    def offline(*_args, **_kwargs):
        raise ConnectionError("offline")

    monkeypatch.setattr(fastembed, "TextEmbedding", offline)
    result = CliRunner().invoke(cli.app, ["search", str(write({"a.py": "x = 1\n"})), "x"])
    assert result.exit_code == 1
    assert "--no-vectors" in result.stderr


def test_F002_AC7_repository_is_left_untouched(write, monkeypatch, isolated_home):
    monkeypatch.setattr(cli, "LocalEmbedder", FakeEmbedder)
    root = write({"a.py": "def a(): pass\n"})
    result = CliRunner().invoke(cli.app, ["index", str(root)])
    assert result.exit_code == 0, result.output
    assert [p.name for p in root.rglob("*")] == ["a.py"]
    assert list((isolated_home / "indexes").glob("*.db"))


@pytest.mark.live
def test_F002_AC8_real_model_finds_code_by_meaning(write, monkeypatch):
    monkeypatch.delenv("REPOINTEL_HOME")  # reuse the downloaded model
    embedder = LocalEmbedder()
    root = write(
        {
            "auth.py": "def verify_password(user, attempt):\n    return hash(attempt) == user.digest\n",
            "tax.py": "def add_vat(price):\n    return price * 1.2\n",
            "mail.py": "def send_newsletter(people):\n    for p in people:\n        smtp.send(p)\n",
        }
    )
    with Index(root, root.parent / "index.db") as idx:
        idx.update(embedder)
        query = "check login credentials"
        assert search(idx, query) == []
        assert names(search(idx, query, embedder))[0] == "verify_password"


def test_chunk_replaced_while_searching_is_skipped(write):
    root = write({"a.py": "def alpha(): pass\n", "b.py": "def alpha_two(): pass\n"})

    class EditsMeanwhile(FakeEmbedder):
        def embed_query(self, text):
            write({"a.py": "def other(): pass\n"})
            with Index(root) as second:
                second.update()
            return super().embed_query(text)

    with Index(root) as idx:
        idx.update(FakeEmbedder())
        assert names(search(idx, "find alpha", EditsMeanwhile())) == ["alpha_two"]
