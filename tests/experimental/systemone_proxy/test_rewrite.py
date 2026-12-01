import pytest

from thalamus.experimental.systemone_proxy.rewrite import flatten_instructions, flatten_questions, merge, split


def test_object_instructions_become_fields_then_the_task_as_question():
    instructions = {"task": "Memory B is a repeat of Memory A.", "memory_a": "A", "memory_b": "B"}
    assert flatten_instructions(instructions) == (
        "Memory A: A\nMemory B: B\nIs this statement true: Memory B is a repeat of Memory A?"
    )


def test_fields_keep_their_order_and_labels():
    instructions = {"source_text": "S", "task": "T", "memory_b": "B", "memory_a": "A"}
    assert flatten_instructions(instructions) == "Source Text: S\nMemory B: B\nMemory A: A\nIs this statement true: T?"


def test_a_task_that_is_a_question_stays():
    assert flatten_instructions({"memory_a": "A", "task": "Is A a fact? "}) == "Memory A: A\nIs A a fact?"


def test_nested_values_are_json_without_ascii_escapes():
    instructions = {"task": "Both agree.", "memory_a": {"text": "Grüße", "tags": ["ä", 1]}, "count": 2}
    assert flatten_instructions(instructions) == (
        'Memory A: {"text": "Grüße", "tags": ["ä", 1]}\nCount: 2\nIs this statement true: Both agree?'
    )


def test_string_instructions_and_other_keys_stay_untouched():
    questions = {
        "q1": {"instructions": "Is this a fact?", "answer": "yes_no"},
        "q2": {"instructions": {"task": "A is B.", "memory_a": "x"}, "answer": "yes_no"},
        "q3": "not even an object",
    }
    flattened, count = flatten_questions(questions)
    assert count == 1
    assert list(flattened) == ["q1", "q2", "q3"]
    assert flattened["q1"] == questions["q1"] and flattened["q3"] == "not even an object"
    assert flattened["q2"] == {"instructions": "Memory A: x\nIs this statement true: A is B?", "answer": "yes_no"}
    assert isinstance(questions["q2"]["instructions"], dict)  # the input is not changed


def test_split_keeps_order_in_chunks_of_at_most_size():
    questions = {f"q{i}": i for i in range(155)}
    chunks = split(questions, 60)
    assert [len(chunk) for chunk in chunks] == [60, 60, 35]
    assert [name for chunk in chunks for name in chunk] == list(questions)
    assert split({}, 60) == [{}]
    assert split({"a": 1}, 60) == [{"a": 1}]


def test_merge_unites_answers_and_sums_input_tokens():
    merged = merge(
        [
            {"model": "decision-model", "answers": {"a": 1}, "usage": {"input_tokens": 10, "other": 5}, "id": "first"},
            {"model": "decision-model", "answers": {"b": 2}, "usage": {"input_tokens": 7}, "id": "second"},
        ]
    )
    assert merged == {
        "model": "decision-model",
        "answers": {"a": 1, "b": 2},
        "usage": {"input_tokens": 17, "other": 5},
        "id": "first",
    }


@pytest.mark.parametrize("answers", [[], [{"answers": {}}, ["no", "dict"]], [{"answers": "no"}]])
def test_merge_refuses_what_is_no_system_one_answer(answers):
    with pytest.raises(ValueError):
        merge(answers)


def test_labels_keep_the_rest_of_each_word():
    assert flatten_instructions({"memory_2nd": "x", "memoryID": "y", "task": "T?"}) == "Memory 2nd: x\nMemoryID: y\nT?"


@pytest.mark.parametrize(
    ("usages", "expected"),
    [
        ([None, {"input_tokens": 2}], {}),  # the first chunk's count unknown: no sum
        ([{"input_tokens": 1, "x": 9}, {}], {"x": 9}),  # a chunk without a count: no sum, the rest kept
        ([{"input_tokens": True}, {"input_tokens": 2}], {}),  # a bool is no count
        ([{"input_tokens": 1}, {"input_tokens": 2}], {"input_tokens": 3}),
    ],
)
def test_merge_sums_input_tokens_only_when_every_chunk_has_one(usages, expected):
    answers = [{"answers": {str(i): i}, "usage": usage} for i, usage in enumerate(usages)]
    assert merge(answers)["usage"] == expected


def test_merge_without_any_usage_adds_none():
    assert merge([{"answers": {"a": 1}}, {"answers": {"b": 2}}]) == {"answers": {"a": 1, "b": 2}}
