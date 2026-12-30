"""Compare argparse's live command tree with the offline v0.9.1 contract."""

from __future__ import annotations

import argparse

import pytest

from endurancepy import _cli


def _reference() -> argparse.ArgumentParser:
    """Frozen from v0.9.1, without help text or a particular version number."""
    root = argparse.ArgumentParser(prog="endurancepy")
    root.add_argument("--version", action="version")
    report = root.add_subparsers(required=True).add_parser("report")
    report.add_argument("year")
    report.add_argument("series")
    report.add_argument("event", type=_nonempty)
    report.add_argument("--session", type=_nonempty, default="Race")
    report.add_argument("-o", "--output", type=_nonempty)
    report.add_argument(
        "--sections",
        action="extend",
        type=lambda text: [_nonempty(s.strip()) for s in text.split(",")],
    )
    report.add_argument("--season", type=_nonempty)
    report.add_argument("--cache", type=_nonempty)
    report.add_argument("--overwrite", action="store_true")
    return root


def _nonempty(value: str) -> str:
    if not value.strip():
        raise argparse.ArgumentTypeError("empty")
    return value


def _conversion(action: argparse.Action, text: str) -> object:
    # Compare converter behaviour, including the anonymous CSV converter.
    if action.type is None:
        return None
    assert callable(action.type)
    try:
        value = action.type(text)
    except (argparse.ArgumentTypeError, ValueError, TypeError) as error:
        return type(error)
    return type(value), value


def _check(old: argparse.ArgumentParser, new: argparse.ArgumentParser) -> None:
    assert new.prog == old.prog
    assert not any(group.required for group in new._mutually_exclusive_groups)
    positional = iter(a for a in new._actions if not a.option_strings)
    options = {name: a for a in new._actions for name in a.option_strings}
    matched = set()
    for before in old._actions:
        if before.option_strings:
            assert set(before.option_strings) <= options.keys()
            after = options[before.option_strings[0]]
            assert all(options[name] is after for name in before.option_strings)
        else:
            position = next(positional, None)
            assert position is not None, before.dest
            after = position
        matched.add(after)
        assert after.dest == before.dest
        assert type(after) is type(before), before.dest
        assert after.required == before.required, before.dest
        assert after.nargs == before.nargs, before.dest
        assert type(after.default) is type(before.default), before.dest
        assert after.default == before.default, before.dest
        assert after.const == before.const, before.dest
        for text in ("123", "results, pace", " "):
            assert _conversion(after, text) == _conversion(before, text), before.dest
        if isinstance(before, argparse._SubParsersAction):
            assert isinstance(after, argparse._SubParsersAction)
            for name, child in before.choices.items():
                assert name in after.choices
                _check(child, after.choices[name])
        elif after.choices is not None:
            assert before.choices is not None, before.dest
            assert set(before.choices) <= set(after.choices), before.dest
    for extra in set(new._actions) - matched:
        assert not extra.required, extra.dest
    # All published options in this baseline could be combined freely.
    for group in new._mutually_exclusive_groups:
        assert len(matched.intersection(group._group_actions)) <= 1


def test_cli_keeps_091_contract():
    root, _ = _cli._parser()
    _check(_reference(), root)


def test_optional_additions_and_more_choices_are_compatible():
    old, new = _reference(), _reference()
    old.add_argument("--format", choices=["html"])
    new.add_argument("--format", choices=["html", "text"])
    _check(old, new)
    with pytest.raises(AssertionError):
        _check(new, old)
    new.add_argument("--extra")
    _check(old, new)


@pytest.mark.parametrize(
    ("dest", "changes"),
    [
        ("output", {"option_strings": ["--output"]}),
        ("session", {"required": True}),
        ("session", {"choices": ["Race"]}),
        ("event", {"type": str}),
        ("year", {"type": int}),
        ("sections", {"nargs": "+"}),
        ("overwrite", {"default": 0}),
        ("output", {"default": False}),
    ],
)
def test_changed_argument_breaks_contract(dest, changes):
    root, report = _cli._parser()
    action = next(a for a in report._actions if a.dest == dest)
    vars(action).update(changes)
    with pytest.raises(AssertionError):
        _check(_reference(), root)


def test_reordered_positionals_break_contract():
    root, report = _cli._parser()
    year = next(a for a in report._actions if a.dest == "year")
    report._actions.remove(year)
    report._actions.append(year)
    with pytest.raises(AssertionError):
        _check(_reference(), root)


@pytest.mark.parametrize("name", ["--extra", "extra"])
def test_new_required_argument_breaks_contract(name):
    root, report = _cli._parser()
    if name.startswith("-"):
        report.add_argument(name, required=True)
    else:
        report.add_argument(name)
    with pytest.raises(AssertionError):
        _check(_reference(), root)


def test_existing_options_must_still_work_together():
    root, report = _cli._parser()
    group = report.add_mutually_exclusive_group()
    group._group_actions.extend(
        a for a in report._actions if a.dest in {"output", "overwrite"}
    )
    with pytest.raises(AssertionError):
        _check(_reference(), root)
