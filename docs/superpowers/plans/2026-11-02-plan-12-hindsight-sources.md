# Plan 12: Hindsight — volle Metadaten und Herkunft — Implementierungsplan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Memory-Items tragen `context`, `until` und `mentioned`; `hindsight_recall` und `hindsight_reflect` liefern mit `sources=true` die Memories, aus denen eine Observation bzw. eine Antwort entstand.

**Architecture:** Ein neues Modul `sources/hindsight/memories.py` übernimmt `memory_item` aus `capabilities.py` und bekommt zwei Abbildungen: `linked_items` (Recall-Ergebnisse plus Quellfakten, verknüpft über `meta.sources`/`meta.source_of`) und `evidence_items` (Reflects `based_on` → Items). `capabilities.py` verdrahtet nur die neuen Parameter; Core, Envelope, Render, Lock und `USED_BY` bleiben.

**Tech Stack:** Python 3.13, FastMCP (Client und Fake-Server), pydantic, pytest.

**Spec:** `docs/superpowers/specs/2026-11-02-hindsight-sources-design.md` (Formen der Upstream-Daten in §3, Entscheidungen in §8a).

## Global Constraints

- Git immer als `/usr/bin/git`; Tests mit `rtk proxy uv run pytest -q`; Tests nur gegen Fakes; keine Probe, die Keys oder Tokens ausgibt.
- Code, Kommentare, Commit-Messages, README Englisch; Spec und Plan Deutsch.
- Hindsight 1.1.0: `contract.lock.json` und `USED_BY` bleiben unverändert.
- Nicht in `meta`: Hindsights `scores`, `chunk_id`, `entities`, `metadata`, `trace`, `usage`; keine leeren Werte (Spec §2).
- Jeder `meta`-Wert ist ein String (der Textblock zeigt nur Skalare; Listen kommagetrennt mit `", "`).
- `sources` ist `False` per Default; ohne `sources` geht kein `include_source_facts`, `max_source_facts_tokens` oder `include_based_on` upstream (auch nicht als `false`).
- `sources_max_tokens` Default 4096; `hindsight_recall` sendet weiter `prefer_observations=False`, auch mit `sources`.
- Basis: 760 Tests grün. Merge und Push nur auf Wort des Users.

## Review Focus

1. Eine Observation nennt Quell-IDs, Hindsight liefert die Fakten aber nicht (abgeschnitten, `source_facts` `null`, kein Dict, Eintrag kein Dict): `meta.sources` behält alle IDs, es entstehen keine Items, nichts stürzt ab. → Task 2, `test_linked_items_without_returned_facts_keep_the_ids`.
2. Ein Quellfakt ist zugleich Recall-Ergebnis: Er erscheint einmal, als Ergebnis, mit `source_of`. → Task 2, `test_linked_items_link_observations_and_their_facts`.
3. `based_on` mit fehlenden, `null`- oder unbekannten Gruppen, Einträgen ohne `id` und derselben ID in zwei Gruppen: Unbekannte faktförmige Gruppen werden abgebildet, Doppelte und `directives` nie. → Task 3, `test_evidence_items_map_every_memory_but_directives`, `test_evidence_items_tolerate_odd_shapes`.
4. `explore`, `memory_search_all` (`search_hits`) und Smoke bitten nie um Quellen und Belege: Ihre Upstream-Aufrufe bleiben wie heute. → Task 2, `test_explore_never_asks_for_sources`; Task 3, Assertion in `test_explore_sends_the_orientation_request`.
5. Die neuen Felder kommen auch über `memory_search_all` an (Weg über `search_hits`). → Task 1, `test_search_hits_carry_the_new_memory_fields`.

---

### Task 1: Memory-Items mit `context`, `until`, `mentioned`

**Files:**
- Create: `src/knowledge_proxy/sources/hindsight/memories.py`
- Modify: `src/knowledge_proxy/sources/hindsight/capabilities.py` (`memory_item` wandert nach `memories.py`; `capabilities.py` importiert es von dort)
- Modify: `src/knowledge_proxy/core/search_all.py:288-290` (Datumssatz der Beschreibung)
- Test: Create `tests/sources/hindsight/test_memories.py`; Modify `tests/sources/hindsight/test_capabilities.py`, `tests/sources/hindsight/test_source.py`
- Docs: `src/knowledge_proxy/sources/hindsight/README.md` (Zeile `<name>_recall`), `docs/superpowers/specs/2026-10-05-knowledge-proxy-design.md` §8 (die Feldliste `{"results": [{id, text, …}]}`, die Tabellenzeile `hindsight_recall(` und der Absatz „Zeitfelder“)

**Interfaces:**
- Produces: `memory_item(memory: dict[str, Any]) -> Item` in `knowledge_proxy.sources.hindsight.memories`, `meta`-Schlüssel `type`, `date`, `until`, `mentioned`, `updated`, `tags`, `document`, `context`. Bleibt über `knowledge_proxy.sources.hindsight.capabilities` importierbar.

- [ ] **Step 1: `memory_item` verschieben, ohne Verhalten zu ändern.** Funktion samt Kommentar nach `memories.py` (Docstring wie `pages.py`: `"""Hindsight memories: upstream results -> envelope items."""`), in `capabilities.py` `from knowledge_proxy.sources.hindsight.memories import memory_item`. Die vier reinen `memory_item`-Tests (`test_memory_item_maps_fields`, `test_memory_item_shows_when_an_observation_was_last_updated`, `test_memory_item_tolerates_odd_values`, `test_memory_item_prefers_occurred_start`) ziehen nach `test_memories.py` und importieren aus `memories`.

Run: `rtk proxy uv run pytest -q tests/sources/hindsight`
Expected: alle grün (91 passed).

- [ ] **Step 2: Failing Tests schreiben** (`test_memories.py`)

```python
def test_memory_item_adds_until_mentioned_and_context():
    item = memory_item(
        {
            "id": "f",
            "text": "t",
            "fact_type": "world",
            "occurred_start": "2026-07-01T00:00:00+00:00",
            "occurred_end": "2026-10-14T00:00:00+00:00",
            "mentioned_at": "2026-07-09T12:00:00+00:00",
            "context": "  LiteLLM test  ",
            "document_id": "claude-chat:abc",
        }
    )
    assert item.meta == {
        "type": "world",
        "date": "2026-07-01",
        "until": "2026-10-14",
        "mentioned": "2026-07-09",
        "document": "claude-chat:abc",
        "context": "LiteLLM test",
    }


@pytest.mark.parametrize(
    ("memory", "absent"),
    [
        ({"fact_type": "world", "mentioned_at": "2026-07-09T00:00:00Z"}, "mentioned"),  # date is the mention already
        ({"fact_type": "world", "occurred_start": "2026-07-09T08:00:00Z", "mentioned_at": "2026-07-09T20:00:00Z"}, "mentioned"),
        ({"fact_type": "observation", "occurred_start": "2026-05-17T00:00:00Z", "mentioned_at": "2026-07-06T00:00:00Z"}, "mentioned"),
        ({"fact_type": "world", "context": "   "}, "context"),
        ({"fact_type": "world", "occurred_end": None}, "until"),
    ],
    ids=["no-event-date", "same-day", "observation-has-updated", "blank-context", "no-end"],
)
def test_memory_item_leaves_out_what_says_nothing(memory, absent):
    assert absent not in memory_item({"id": "x", "text": "t", **memory}).meta
```

`test_source.py`:

```python
async def test_search_hits_carry_the_new_memory_fields(hindsight_server, tmp_path):
    memory = {
        "id": "m", "text": "t", "fact_type": "world", "occurred_start": "2026-07-01T00:00:00Z",
        "occurred_end": "2026-10-14T00:00:00Z", "mentioned_at": "2026-07-09T00:00:00Z", "context": "a test",
    }
    url, _ = await hindsight_server(memories=lambda q: [memory])
    meta = (await make_source(url, tmp_path).search_hits("q")).items[0].meta
    assert (meta["until"], meta["mentioned"], meta["context"]) == ("2026-10-14", "2026-07-09", "a test")
```

- [ ] **Step 3: Tests laufen lassen, sie scheitern**

Run: `rtk proxy uv run pytest -q tests/sources/hindsight/test_memories.py tests/sources/hindsight/test_source.py`
Expected: FAIL (`KeyError`/fehlende Schlüssel `until`, `mentioned`, `context`).

- [ ] **Step 4: `memory_item` erweitern.** Regeln aus Spec §4: `until` = `occurred_end[:10]`; `mentioned` = `mentioned_at[:10]` nur wenn `occurred_start` gesetzt und `fact_type != "observation"`, entfällt wenn gleich `date`; `context` = `str(context).strip()`. Leere Werte fallen weg wie bisher.

- [ ] **Step 5: Beschreibung von `memory_search_all`.** Im Satz „Dates keep their source's meaning: …“ nach `date (when a memory happened or was mentioned)` ergänzen: `until (when a memory's period ended), mentioned (when a memory dated by its event was said)`. Ohne das wäre die Aufzählung der Daten, die ein Agent dort liest, unvollständig (Spec §5, letzter Absatz).

- [ ] **Step 6: Doku.** README-Zeile `<name>_recall`: die drei Felder mit Herkunft (`occurred_end`, `mentioned_at`, `context`). Haupt-Spec §8: `occurred_end`, `context` in die Feldliste; Tabellenzeile `hindsight_recall(` die drei Felder; Absatz „Zeitfelder“ ein Satz zu `until`/`mentioned`.

- [ ] **Step 7: Volle Suite, Commit**

Run: `rtk proxy uv run pytest -q`
Expected: 767 passed (760 + 7).

```bash
/usr/bin/git add src/knowledge_proxy/sources/hindsight src/knowledge_proxy/core/search_all.py tests/sources/hindsight docs/superpowers/specs/2026-10-05-knowledge-proxy-design.md
/usr/bin/git commit -m "feat(hindsight): memory items carry context, until and mentioned"
```

---

### Task 2: `hindsight_recall(…, sources=true)`

**Files:**
- Modify: `src/knowledge_proxy/sources/hindsight/memories.py` (`linked_items`), `capabilities.py` (`_recall_data`, `_recall`, Capability `recall`, Beschreibung), `config.py` (`sources_max_tokens`)
- Modify: `tests/sources/hindsight/conftest.py` (Fake-`recall`), `test_memories.py`, `test_capabilities.py`
- Docs: `sources/hindsight/README.md` (Tabelle, „Needs Hindsight“), `config.example.toml` (Abschnitt `[sources.hindsight]`), Haupt-Spec §8 (Tabellenzeile `hindsight_recall(`)

**Interfaces:**
- Consumes: `memory_item` (Task 1).
- Produces: `linked_items(results: list[Any], facts: Any) -> list[Item]` in `memories.py`; `HindsightConfig.sources_max_tokens: int = Field(4096, ge=1)`; `HindsightTools._recall_data(query: str, budget: str, max_tokens: int | None = None, prefer_observations: bool = False, sources: bool = False) -> dict[str, Any]`; Capability `recall(query, budget="mid", max_tokens=None, sources: bool = False)`. Fake: Optionen `source_facts` (Dict oder `query -> Dict`) und `sources_truncated: bool = False`, `state["source_args"]` mit `(include_source_facts, max_source_facts_tokens)` je Recall.

- [ ] **Step 1: Fake erweitern.** Fake-`recall` bekommt `include_source_facts: bool | None = None, max_source_facts_tokens: int | None = None` (`None` heißt „nicht gesendet“; echte Hindsight-Defaults sind `false`/4096), hängt das Paar an `state["source_args"]` und antwortet wie Hindsight 1.1.0 immer mit `source_facts` und `source_facts_truncated`: bei `include_source_facts` die Option `source_facts` (aufgerufen mit der Query, falls callable) und `sources_truncated`, sonst beide `None`.

- [ ] **Step 2: Failing Tests schreiben** (`test_memories.py`)

```python
OBS_A = {"id": "o-a", "text": "A", "fact_type": "observation", "source_fact_ids": ["f-1", "f-2"]}
OBS_B = {"id": "o-b", "text": "B", "fact_type": "observation", "source_fact_ids": ["f-2", "w-1", "f-gone"]}
WORLD = {"id": "w-1", "text": "W", "fact_type": "world"}
FACTS = {
    "f-1": {"id": "f-1", "text": "one", "fact_type": "world", "document_id": "claude-code:x"},
    "f-2": {"id": "f-2", "text": "two", "fact_type": "experience"},
    "w-1": {"id": "w-1", "text": "W", "fact_type": "world"},
}


def test_linked_items_link_observations_and_their_facts():
    items = linked_items([OBS_A, OBS_B, WORLD], FACTS)
    assert [i.ref for i in items] == ["o-a", "o-b", "w-1", "f-1", "f-2"]
    meta = {i.ref: i.meta for i in items}
    assert meta["o-a"]["sources"] == "f-1, f-2"
    assert meta["o-b"]["sources"] == "f-2, w-1, f-gone"  # every id Hindsight names, also one it did not return
    assert (meta["f-1"]["source_of"], meta["f-2"]["source_of"]) == ("o-a", "o-a, o-b")
    assert meta["w-1"]["source_of"] == "o-b"  # also a result: shown once, as the result
    assert meta["f-1"]["document"] == "claude-code:x"


@pytest.mark.parametrize("facts", [None, {}, "odd", {"f-1": "not a dict"}])
def test_linked_items_without_returned_facts_keep_the_ids(facts):
    items = linked_items([OBS_A], facts)
    assert [(i.ref, i.meta["sources"]) for i in items] == [("o-a", "f-1, f-2")]


def test_linked_items_ignore_odd_source_lists():
    items = linked_items([{**OBS_A, "source_fact_ids": None}, {**OBS_B, "source_fact_ids": "f-1"}, "junk"], FACTS)
    assert [i.ref for i in items] == ["o-a", "o-b"]
    assert not any("sources" in i.meta for i in items)
```

`test_capabilities.py`:

```python
SOURCED = [{"id": "o-1", "text": "obs", "fact_type": "observation", "source_fact_ids": ["f-1"]}]
FACT = {"f-1": {"id": "f-1", "text": "fact", "fact_type": "world", "document_id": "hermes:abc"}}


async def test_recall_without_sources_asks_for_none(hindsight_server):
    url, state = await hindsight_server()
    await tools(url)["recall"].handler(query="q")
    assert state["source_args"] == [(None, None)]


async def test_recall_with_sources_returns_the_facts_behind_observations(hindsight_server):
    url, state = await hindsight_server(memories=lambda q: SOURCED, source_facts=FACT)
    env = await tools(url, sources_max_tokens=1000)["recall"].handler(query="q", sources=True)
    assert state["source_args"] == [(True, 1000)]
    assert state["observations"] == [False]  # sources change what results bring, not which results come
    assert [(i.ref, i.meta.get("sources"), i.meta.get("source_of")) for i in env.items] == [
        ("o-1", "f-1", None),
        ("f-1", None, "o-1"),
    ]
    assert env.warnings == []


async def test_recall_warns_when_hindsight_cut_the_sources(hindsight_server):
    url, _ = await hindsight_server(memories=lambda q: SOURCED, source_facts={}, sources_truncated=True)
    env = await tools(url)["recall"].handler(query="q", sources=True)
    assert [w.code for w in env.warnings] == ["truncated"]
    assert "sources_max_tokens=4096" in env.warnings[0].message


async def test_explore_never_asks_for_sources(hindsight_server):
    url, state = await hindsight_server()
    await tools(url)["explore"].handler(question="Q?")
    assert set(state["source_args"]) == {(None, None)}
```

Dazu in `test_names_scopes_and_descriptions`: `assert "sources=true" in caps["recall"].description`.

- [ ] **Step 3: Tests laufen lassen, sie scheitern**

Run: `rtk proxy uv run pytest -q tests/sources/hindsight`
Expected: FAIL (`linked_items` fehlt, `sources` ist kein Parameter, `sources_max_tokens` unbekannt).

- [ ] **Step 4: `linked_items` implementieren.** Ergebnis-Items per `memory_item` (nur Dicts), `meta["sources"]` aus einer Liste `source_fact_ids` (sonst nichts). Quellfakten in der Reihenfolge ihrer ersten Nennung über die Observations in Ergebnisreihenfolge; eine ID, die Ergebnis ist, bekommt `source_of` am Ergebnis-Item; eine gelieferte (Dict-)Fakt-ID ein neues Item; fehlende IDs nichts. `source_of` listet die Observation-Refs ohne Doppelte in Ergebnisreihenfolge.

- [ ] **Step 5: Config und Capability.** `sources_max_tokens` in `HindsightConfig`. `_recall_data` enthält den heutigen Upstream-Aufruf samt Prüfung der Ergebnisliste und setzt bei `sources` `include_source_facts=True`, `max_source_facts_tokens=config.sources_max_tokens`; `_recall` behält Signatur und Rückgabe und nutzt `_recall_data`. Capability `recall`: ohne `sources` wie heute; mit `sources` `linked_items(data["results"], data.get("source_facts"))` und, wenn `data.get("source_facts_truncated") is True`, `Notice("truncated", f"Hindsight cut the source facts at sources_max_tokens={cfg.sources_max_tokens}: not every id in sources has an item")`.

- [ ] **Step 6: Beschreibung von `hindsight_recall`** (ersetzt die heutige):

```python
"Targeted memory search without LLM synthesis (fast). Returns stored memories with type, date and tags, and "
"where Hindsight knows them until (end of the period), mentioned (when it was said, if date is the event date), "
"context and document (the conversation it came from); observations (consolidated summaries) also carry "
"updated, their last revision. budget (low|mid|high) controls how thoroughly Hindsight searches; max_tokens "
"caps the total size of the returned memories (upstream default 4096). sources=true adds the facts each "
"observation was built from, as items after the results (an observation's sources lists their refs, each "
"fact's source_of the observations); the result gets much larger.",
```

- [ ] **Step 7: Doku.** README: Zeile `<name>_recall` um `sources` (Quellfakten, `sources_max_tokens`); „Needs Hindsight >= 0.9.2“ ergänzt um „`sources` on recall needs >= 1.1.0“. `config.example.toml`: nach `reflect_timeout` die Zeile `sources_max_tokens = 4096        # hindsight_recall(sources=true): size limit of the source facts (Hindsight's default)`; der Kommentar „Hindsight >= 0.9.2“ dort nennt 1.1.0 für `sources`. Haupt-Spec §8, Tabellenzeile `hindsight_recall(`: Signatur mit `sources=false` und ein Satz zur Verknüpfung.

- [ ] **Step 8: Volle Suite, Commit**

Run: `rtk proxy uv run pytest -q`
Expected: 777 passed (767 + 10).

```bash
/usr/bin/git add src/knowledge_proxy/sources/hindsight tests/sources/hindsight config.example.toml docs/superpowers/specs/2026-10-05-knowledge-proxy-design.md
/usr/bin/git commit -m "feat(hindsight): recall with sources returns the facts behind observations"
```

---

### Task 3: `hindsight_reflect(…, sources=true)`

**Files:**
- Modify: `src/knowledge_proxy/sources/hindsight/memories.py` (`evidence_items`), `capabilities.py` (Capability `reflect`, Beschreibung)
- Modify: `tests/sources/hindsight/conftest.py` (Fake-`reflect`), `test_memories.py`, `test_capabilities.py`
- Docs: `sources/hindsight/README.md` (Zeile `<name>_reflect`), Haupt-Spec §8 (Tabellenzeile `hindsight_reflect(`)

**Interfaces:**
- Consumes: `memory_item` (Task 1).
- Produces: `evidence_items(based_on: Any) -> list[Item]` in `memories.py`; Capability `reflect(question, budget="low", sources: bool = False)`. Fake: Parameter `include_based_on: bool | None = None`, erfasst in `state["reflect_args"][i]["include_based_on"]`; `reflect_result` darf `based_on` enthalten.

- [ ] **Step 1: Fake erweitern** wie in Interfaces beschrieben.

- [ ] **Step 2: Failing Tests schreiben** (`test_memories.py`)

```python
BASED_ON = {
    "world": [{"id": "w-1", "text": "world fact", "fact_type": "world", "document_id": "claude-chat:abc"}],
    "experience": [],
    "observation": [
        {"id": "o-1", "text": "obs", "fact_type": "observation"},
        {"id": "w-1", "text": "same id again", "fact_type": "world"},
    ],
    "mental-models": [{"id": "homelab-arch", "text": "Homelab Architecture: ## Host", "fact_type": "mental-models"}],
    "directives": [{"id": "d-1", "name": "Currency over staleness", "content": "Prefer recent facts."}],
    "future-kind": [{"id": "x-1", "text": "a later group", "fact_type": "future"}],
}


def test_evidence_items_map_every_memory_but_directives():
    items = evidence_items(BASED_ON)
    assert [(i.ref, i.synthesized) for i in items] == [
        ("w-1", False), ("o-1", False), ("homelab-arch", True), ("x-1", False),
    ]
    assert items[0].meta["document"] == "claude-chat:abc"
    assert items[2].meta["type"] == "mental-models"


@pytest.mark.parametrize("based_on", [None, "odd", {"world": None}, {"world": ["junk", {"text": "no id"}]}])
def test_evidence_items_tolerate_odd_shapes(based_on):
    assert evidence_items(based_on) == []
```

`test_capabilities.py`:

```python
async def test_reflect_without_sources_asks_for_no_evidence(hindsight_server):
    url, state = await hindsight_server(reflect_result={"text": "answer"})
    env = await tools(url)["reflect"].handler(question="Q?")
    assert state["reflect_args"][-1]["include_based_on"] is None
    assert [i.ref for i in env.items] == ["reflect"]


async def test_reflect_with_sources_lists_its_evidence_after_the_answer(hindsight_server):
    based_on = {"world": [{"id": "w-1", "text": "fact", "fact_type": "world"}],
                "directives": [{"id": "d", "name": "n", "content": "c"}]}
    url, state = await hindsight_server(reflect_result={"text": "answer", "based_on": based_on})
    env = await tools(url)["reflect"].handler(question="Q?", sources=True)
    assert state["reflect_args"][-1]["include_based_on"] is True
    assert [(i.ref, i.synthesized) for i in env.items] == [("reflect", True), ("w-1", False)]
```

Dazu: in `test_explore_sends_the_orientation_request` `assert args["include_based_on"] is None`; in `test_names_scopes_and_descriptions` `assert "sources=true" in caps["reflect"].description` und `assert "hindsight_pages_read" in caps["reflect"].description`.

- [ ] **Step 3: Tests laufen lassen, sie scheitern**

Run: `rtk proxy uv run pytest -q tests/sources/hindsight`
Expected: FAIL (`evidence_items` fehlt, `sources` ist kein Parameter von `reflect`).

- [ ] **Step 4: `evidence_items` implementieren.** Über die Gruppen in Hindsights Reihenfolge, außer `directives`; nur Listen, darin nur Dicts mit nicht leerer `id`; `memory_item` je Eintrag, `synthesized=True` für die Gruppe `mental-models`; jede Ref nur einmal (erste gewinnt).

- [ ] **Step 5: Capability `reflect`.** Mit `sources` zusätzlich `include_based_on=True`; Items = Antwort-Item wie heute, dann `evidence_items(data.get("based_on"))`. Ohne `sources` unverändert.

- [ ] **Step 6: Beschreibung von `hindsight_reflect`:** an den heutigen Text anhängen:

```python
f" sources=true adds the memories the answer is based on, as items after it; mental-model items are synthesized "
f"overviews, and their ref is not a page_id for {n}_pages_read."
```

- [ ] **Step 7: Doku.** README-Zeile `<name>_reflect`: `sources` (Belege aus `based_on`, Mental Models synthesized, Directives entfallen). Haupt-Spec §8, Tabellenzeile `hindsight_reflect(` entsprechend.

- [ ] **Step 8: Volle Suite, Commit**

Run: `rtk proxy uv run pytest -q`
Expected: 784 passed (777 + 7).

```bash
/usr/bin/git add src/knowledge_proxy/sources/hindsight tests/sources/hindsight docs/superpowers/specs/2026-10-05-knowledge-proxy-design.md
/usr/bin/git commit -m "feat(hindsight): reflect with sources lists the memories its answer is based on"
```

---

### Task 4: Live-Probe und Abschluss

**Files:**
- Probe-Skript im Scratchpad (nicht im Repo)
- Modify: `docs/superpowers/specs/2026-11-02-hindsight-sources-design.md` (Status), dieser Plan (Ergebnis)

- [ ] **Step 1: Probe schreiben.** Wie die Probe in Plan 9 (`build_sources(load_config(os.environ["KP_CONFIG"]))`, Quelle `hindsight`), aber über die Capabilities: `HindsightTools(...).capabilities()` liefert die Handler; `recall(query="Does Thimo use LiteLLM?", sources=True)` und `reflect(question="How is the knowledge proxy deployed on the Mac Mini?", sources=True)`. Ausgeben: Zahl der Items je Art (Ergebnis, Quellfakt, Beleg, Mental Model), Zeichen von `json.dumps(env.to_dict())`, Laufzeit, Warnungscodes, und für ein Ergebnis-Item die `meta`-Schlüssel. Keine Config-Werte ausgeben.

- [ ] **Step 2: Probe laufen lassen** (im Worktree, damit `knowledge_proxy` aus dem Worktree kommt)

Run: `KP_CONFIG=/Users/me/PycharmProjects/knowledge-proxy/knowledge-proxy.local.toml rtk proxy uv run python <scratchpad>/probe_plan12.py`
Expected: kein Traceback; Recall mit Observations, die `sources` tragen, und Quellfakten mit `source_of` und `document`; Reflect mit Belegen nach dem Antwort-Item, keine Directives. Weicht eine Form von Spec §3 ab, geht die Abweichung vor: Code und Fake anpassen, Tests grün, dann weiter.

- [ ] **Step 3: Ergebnis notieren.** Unter diesem Plan „Ergebnis <Datum>“ mit Größen und Laufzeiten aus Step 2; Spec-Status auf „umgesetzt (Plan 12)“.

- [ ] **Step 4: Volle Suite, Commit**

Run: `rtk proxy uv run pytest -q`
Expected: 784 passed.

```bash
/usr/bin/git add docs/superpowers
/usr/bin/git commit -m "docs(plan-12): record the live probe of recall and reflect sources"
```

- [ ] **Step 5 (User): Betrieb.** Merge und Push auf Wort des Users; Image bauen, Container `knowledge` neu starten, `kp smoke`; danach die Claude-Apps neu starten (sie cachen Tool-Schemas, Spec §7).

**Ergebnis 2026-11-02 (Tasks 1–4 erledigt, inline ausgeführt; Step 5 ist Sache des Users).** 784 Tests grün. Live-Probe
über die Capabilities gegen die Mini-Instanz (Hindsight 1.1.0, lokale Config):
- `hindsight_recall` ohne `sources` („Does Thimo use LiteLLM?“, Budget `mid`): 2,1 s, 29 Items (21 Observations,
  8 Fakten), 26,7k Zeichen; `until` an 4, `context` an 6 Items, `mentioned` an keinem (kein Fakt mit
  Ereignisdatum an einem anderen Tag in dieser Auswahl).
- Mit `sources`: 1,8 s, 71 Items: 21 Observations mit `sources`, 44 gelieferte Quellfakten mit `source_of` und
  `document` (2 davon auch Ergebnisse), 63k Zeichen, Warnung `truncated` (Limit 4096).
- `hindsight_reflect` mit `sources` („How is the knowledge proxy deployed on the Mac Mini?“, Budget `low`): 17,5 s,
  Antwort plus 32 Belege (15 Fakten, 12 Observations, 5 Mental Models als `synthesized`), keine Directives,
  46k Zeichen.
Keine Abweichung von Spec §3.

