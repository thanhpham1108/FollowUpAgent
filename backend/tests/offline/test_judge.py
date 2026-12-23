"""Judge prompts and requests use synthetic data and an in-process HTTP transport."""

import json

import httpx
import pytest

from eval import judge, ollama_judge, prompts


@pytest.mark.parametrize(
    "content,expected",
    [
        (
            '{"hallucination_score": 4, "logic_score": 5, "critique": "ok"}',
            {"hallucination_score": 4, "logic_score": 5, "critique": "ok"},
        ),
        ('{"logic_score": 3}', None),
        ("invalid", None),
    ],
)
def test_judge_scores_without_receiving_the_reference_label(monkeypatch, content, expected):
    calls = []

    def respond(request):
        calls.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    client_cls = httpx.Client
    monkeypatch.setattr(
        ollama_judge.httpx,
        "Client",
        lambda **kwargs: client_cls(transport=httpx.MockTransport(respond), **kwargs),
    )
    model = judge.LLMJudge("https://example.invalid/v1", "judge-stub")
    output = {"reason_code": "KHACH_BAN"}
    assert model.evaluate("Synthetic", output) == expected
    assert calls == [
        {
            "model": "judge-stub",
            "temperature": 0.0,
            "max_tokens": 800,
            "messages": [
                {"role": "system", "content": prompts.JUDGE_SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": prompts.JUDGE_USER_PROMPT_TEMPLATE.format(
                        transcript="Synthetic",
                        ai_output=json.dumps(output, ensure_ascii=False, indent=2),
                    ),
                },
            ],
        }
    ]
