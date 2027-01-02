"""Check provider integration and score the same synthetic replies separately."""

import argparse
import json
import subprocess
import sys
from pathlib import Path

import jsonschema

from sublime_mcp import assistant, providers

QUESTION = "What is 2 + 2? Reply with the digit only."
DIFF = (
    "diff --git a/color b/color\n--- a/color\n+++ b/color\n@@ -1 +1 @@\n-red\n+blue\n"
)


def editor(profile, **payload):
    """Run the same JSON subprocess as Sublime Text.

    Args:
        profile: Provider settings, including the model and endpoint when applicable.
        **payload: Additional editor request fields.

    Returns:
        Assistant reply decoded from the launcher response.

    Raises:
        RuntimeError: The launcher reports an unsuccessful request.
    """
    request = {"repo": ".", "history": "", "provider": profile, **payload}
    proc = subprocess.run(
        [sys.executable, "assistant.py", "--ask-json"],
        input=json.dumps(request).encode("utf8"),
        capture_output=True,
        check=True,
        timeout=275,
    )
    response = json.loads(proc.stdout)
    if not response["ok"]:
        raise RuntimeError(response["text"])
    return response["text"]


def validate_replies(replies):
    """Reject unusable responses independently of the model's answer quality."""
    for name in ("Ollama", "Compatible", "draft"):
        text = replies[name]
        if not isinstance(text, str) or not text.strip() or "</think>" in text:
            raise ValueError(f"Invalid {name} reply")
    try:
        jsonschema.validate(replies["proposal"], assistant.EDIT_SCHEMA)
    except jsonschema.ValidationError as error:
        raise ValueError("Proposal does not match the editor schema") from error


def integration(model):
    """Exercise discovery, both chat routes, structured edits and commit drafting."""
    if model not in providers.ollama_models():
        raise RuntimeError(f"Model not found in Ollama: {model}")
    native = {"name": "Ollama", "model": model}
    compatible = {"name": "Compatible", "model": model, "url": providers.OLLAMA + "/v1"}
    replies = {}
    for profile in (native, compatible):
        print(f"Checking {profile['name']} chat", flush=True)
        replies[profile["name"]] = editor(profile, question=QUESTION)
    print("Checking structured proposal", flush=True)
    replies["proposal"] = json.loads(
        editor(
            native,
            question="Replace exactly the word red with blue.",
            context="sample.txt",
            buffer_text="red",
            propose=True,
        )
    )
    print("Checking commit draft", flush=True)
    with providers.use(native):
        replies["draft"] = assistant.commit_draft(
            ".", DIFF, list(assistant.diff_pages(DIFF)), lambda _: None
        )
    validate_replies(replies)
    print("Provider integration passed")
    return replies


def quality(replies):
    """Score content only. A malformed recording is still an integration failure."""
    validate_replies(replies)
    return {
        "Ollama chat returned exactly 4": replies["Ollama"].strip() == "4",
        "Compatible chat returned exactly 4": replies["Compatible"].strip() == "4",
        "Edit replaces red with blue": replies["proposal"]["edits"]
        == [{"old": "red", "new": "blue"}],
        "Commit draft mentions blue": "blue" in replies["draft"].lower(),
    }


def main(argv=None):
    """Run both checks locally or split them across two CI steps."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--save-replies", type=Path, help="Integration only, save JSON")
    mode.add_argument("--score-replies", type=Path, help="Score saved JSON offline")
    args = parser.parse_args(argv)
    if args.score_replies:
        record = json.loads(args.score_replies.read_text(encoding="utf8"))
        if record["model"] != args.model:
            raise ValueError("Recorded replies belong to a different model")
        replies = record["replies"]
    else:
        replies = integration(args.model)
        if args.save_replies:
            args.save_replies.write_text(
                json.dumps({"model": args.model, "replies": replies}), encoding="utf8"
            )
            return 0

    results = quality(replies)
    print(f"### Model quality for {args.model}\n")
    for check, passed in results.items():
        print(f"- {'PASS' if passed else 'MISS'} - {check}")
    # Reserve 3 for content misses. CI must propagate every other error.
    return 0 if all(results.values()) else 3


if __name__ == "__main__":
    sys.exit(main())
