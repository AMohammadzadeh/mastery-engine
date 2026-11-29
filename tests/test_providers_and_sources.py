import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from contracts.schemas import GoalRequest
from mastery_engine.providers import (
    ClaudeCLIDelegationAdapter,
    GeminiCLIDelegationAdapter,
    MockAdapter,
    ProviderError,
    request_json,
)
from mastery_engine.sources import ingest_sources

GOAL = {"title": "Example", "domain": "Systems", "target_outcome": "Explain the mechanism."}


@pytest.mark.parametrize("provider_name", ["claude", "gemini"])
def test_cli_response_and_workspace_isolation(
    monkeypatch: pytest.MonkeyPatch, provider_name: str,
) -> None:
    workdirs: list[Path] = []
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-only")
    monkeypatch.setenv("GOOGLE_API_KEY", "test-only")

    def run(command: list[str], **options: Any) -> subprocess.CompletedProcess[str]:
        directory = Path(options["cwd"])
        workdirs.append(directory)
        assert list(directory.iterdir()) == []
        assert command[0] == provider_name
        if provider_name == "claude":
            assert "--disable-slash-commands" in command
            assert "ANTHROPIC_API_KEY" not in options["env"]
            assert json.loads(command[command.index("--json-schema") + 1]) == GoalRequest.model_json_schema()
            response = json.dumps({"result": "other text", "structured_output": GOAL})
        else:
            assert command[command.index("-e") + 1] == "none"
            assert "--sandbox" not in command
            assert "GOOGLE_API_KEY" not in options["env"]
            response = f"Here is the object:\n```json\n{json.dumps(GOAL)}\n```"
        return subprocess.CompletedProcess(command, 0, stdout=response)

    monkeypatch.setattr("mastery_engine.providers.subprocess.run", run)
    provider = (
        ClaudeCLIDelegationAdapter() if provider_name == "claude" else GeminiCLIDelegationAdapter()
    )
    assert request_json(provider, GoalRequest, "Return a goal.", {}).model_dump() == GOAL
    assert len(workdirs) == 1
    assert not workdirs[0].exists()


def test_markdown_normalization_preserves_validation() -> None:
    invalid = 'Here is JSON:\n```json\n{"title":1,"domain":"Systems","target_outcome":"Example"}\n```'
    with pytest.raises(ProviderError, match="invalid GoalRequest twice"):
        request_json(MockAdapter(lambda _: invalid), GoalRequest, "Return a goal.", {})


def test_pdf_page_range_uses_selected_pdf_pages(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    pdf = tmp_path / "textbook.pdf"
    pdf.write_bytes(b"test PDF bytes")
    page_args: list[list[str]] = []

    def run(command: list[str], **options: Any) -> subprocess.CompletedProcess[bytes]:
        page_args.append(command)
        assert options["input"] == pdf.read_bytes()
        return subprocess.CompletedProcess(command, 0, stdout=b"Selected text")

    monkeypatch.setattr("mastery_engine.sources.subprocess.run", run)
    location = "textbook.pdf#pages=220-260"
    source, = ingest_sources([location], tmp_path)
    assert source.location == location
    assert source.title == "textbook.pdf"
    assert source.text == "Selected text"
    assert page_args == [["pdftotext", "-f", "220", "-l", "260", "-", "-"]]
    with pytest.raises(ValueError, match="up to 60 pages"):
        ingest_sources(["textbook.pdf#pages=220-320"], tmp_path)
