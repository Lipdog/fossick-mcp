"""Unit tests for search_repos multi-query merge and ranking.

Why this exists: `in:description` is a sharp filter but has a narrow
aperture — different repos describe themselves with different wording
and a single phrasing routinely misses popular options. The canonical
example from the session this was built in: searching
`in:description "Postgres operator"` surfaces Zalando's postgres-operator
(5k★) but completely misses CloudNativePG (8k★), which describes
itself as "Kubernetes-native PostgreSQL."

The multi-query mode in search_repos runs N phrasings in parallel,
merges by repo name, dedupes, and ranks by (match-count, stars). A
repo found by *every* phrasing is high-confidence; a repo found by
only one phrasing is a phrase-fragile find that would have been lost
without the merge. Both need to be surfaced correctly, and the order
has to be deterministic.

These tests exercise the pure `_merge_subquery_results` helper
(no network, no async) with fabricated sub-result dicts shaped like
GitHub Search API responses. The rendered-output annotations
(`matched K/N`, `Found via:`) are tested via the `_format_repo`
helper separately so single-query mode and multi-query mode stay
behaviorally distinct.
"""

from codesight.tools.search_repos import (
    _build_full_query,
    _format_repo,
    _has_qualifier,
    _merge_subquery_results,
    _partition_by_tier,
    _phrase_fragile_alerts,
)


def _repo(
    name: str,
    *,
    stars: int = 0,
    description: str = "",
    topics: list[str] | None = None,
    pushed: str = "2026-04-01T00:00:00Z",
    archived: bool = False,
    license_id: str | None = None,
    homepage: str = "",
    language: str = "Python",
) -> dict:
    """Fabricate a GitHub repo-search item matching the real API shape."""
    return {
        "full_name": name,
        "stargazers_count": stars,
        "description": description,
        "topics": topics or [],
        "pushed_at": pushed,
        "archived": archived,
        "license": ({"spdx_id": license_id} if license_id else None),
        "homepage": homepage,
        "language": language,
    }


def _sub(*items: dict) -> dict:
    """Wrap a list of items in the {items, total_count} envelope."""
    return {"items": list(items), "total_count": len(items)}


# -- merge happy paths: dedup, order, match tracking ------------------------


def test_single_query_returns_items_in_input_order_tied_by_stars():
    sub = _sub(
        _repo("a/one", stars=100),
        _repo("b/two", stars=300),
        _repo("c/three", stars=200),
    )
    ranked = _merge_subquery_results(["q1"], [sub])
    # Match-count is 1 for all three (single phrasing), so stars break
    # ties — descending.
    names = [e["item"]["full_name"] for e in ranked]
    assert names == ["b/two", "c/three", "a/one"]


def test_multi_query_dedupes_by_full_name():
    # A repo appearing in two sub-results should collapse to one entry.
    sub1 = _sub(_repo("shared/repo", stars=500))
    sub2 = _sub(_repo("shared/repo", stars=500))
    ranked = _merge_subquery_results(["q1", "q2"], [sub1, sub2])
    assert len(ranked) == 1
    assert ranked[0]["item"]["full_name"] == "shared/repo"
    # And both phrasings are recorded as having matched it.
    assert ranked[0]["matched_by"] == ["q1", "q2"]


def test_multi_query_ranks_match_count_above_stars():
    # The whole point of the merge: a repo matched by 2/2 phrasings
    # must rank above a repo matched by only 1/2 even if the latter
    # has more stars. Match count is the robustness signal.
    sub1 = _sub(
        _repo("unique/gem", stars=10_000),  # only in sub1
        _repo("shared/robust", stars=100),  # in both subs
    )
    sub2 = _sub(
        _repo("shared/robust", stars=100),
    )
    ranked = _merge_subquery_results(["q1", "q2"], [sub1, sub2])
    names = [e["item"]["full_name"] for e in ranked]
    # shared/robust matched 2/2 → ranks above unique/gem matched 1/2
    # despite the 100x star gap.
    assert names == ["shared/robust", "unique/gem"]


def test_multi_query_stars_break_ties_within_match_count():
    # Two repos with the same match count (1/2) rank by stars.
    sub1 = _sub(
        _repo("lo-star/repo", stars=100),
        _repo("hi-star/repo", stars=5_000),
    )
    sub2 = _sub()  # empty — neither matches here
    ranked = _merge_subquery_results(["q1", "q2"], [sub1, sub2])
    names = [e["item"]["full_name"] for e in ranked]
    assert names == ["hi-star/repo", "lo-star/repo"]


def test_matched_by_records_first_seen_order():
    # If a repo appears in queries q1, q2, q3 the matched_by list
    # should preserve that order so the `Found via:` annotation is
    # deterministic.
    name = "order/matters"
    subs = [_sub(_repo(name)), _sub(_repo(name)), _sub(_repo(name))]
    ranked = _merge_subquery_results(["q1", "q2", "q3"], subs)
    assert len(ranked) == 1
    assert ranked[0]["matched_by"] == ["q1", "q2", "q3"]


def test_matched_by_respects_partial_coverage():
    # Repo appears only in q1 and q3, not q2 — the matched_by list
    # should have exactly those two, in that order.
    name = "partial/coverage"
    sub1 = _sub(_repo(name))
    sub2 = _sub()
    sub3 = _sub(_repo(name))
    ranked = _merge_subquery_results(
        ["q1", "q2", "q3"], [sub1, sub2, sub3]
    )
    assert ranked[0]["matched_by"] == ["q1", "q3"]


def test_duplicate_item_within_one_subquery_does_not_double_count():
    # Defensive: if GitHub somehow returns the same repo twice in one
    # sub-result (or the same label is repeated), match_count should
    # still be 1 for that phrasing, not 2.
    sub1 = _sub(_repo("dup/repo"), _repo("dup/repo"))
    ranked = _merge_subquery_results(["q1"], [sub1])
    assert len(ranked) == 1
    assert ranked[0]["matched_by"] == ["q1"]


def test_empty_label_fallback_does_not_populate_matched_by():
    # The default-query fallback path passes an empty-string label —
    # that shouldn't show up in matched_by (or the `Found via:` line
    # would have an empty quoted string, which is ugly).
    sub1 = _sub(_repo("fallback/only"))
    ranked = _merge_subquery_results([""], [sub1])
    assert ranked[0]["matched_by"] == []


def test_item_missing_full_name_is_dropped():
    # A GitHub response item without full_name can't be merged by key,
    # so we drop it rather than crash.
    broken = {"stargazers_count": 100}  # no full_name
    good = _repo("valid/repo", stars=50)
    sub1 = _sub(broken, good)
    ranked = _merge_subquery_results(["q1"], [sub1])
    names = [e["item"]["full_name"] for e in ranked]
    assert names == ["valid/repo"]


def test_empty_inputs_yield_empty_ranking():
    assert _merge_subquery_results([], []) == []
    assert _merge_subquery_results(["q1"], [_sub()]) == []


# -- _format_repo: per-result output annotations ----------------------------


def test_format_repo_single_query_mode_has_no_match_annotation():
    # In single-query mode the `matched K/N` suffix must not appear
    # on the header and there must be no `Found via:` line — that
    # annotation is exclusive to multi-query mode.
    lines: list[str] = []
    _format_repo(
        _repo("cloudnative-pg/cloudnative-pg", stars=8400),
        lines,
    )
    block = "\n".join(lines)
    assert "matched" not in block
    assert "Found via" not in block


def test_format_repo_multi_query_mode_annotates_match_count_and_found_via():
    lines: list[str] = []
    _format_repo(
        _repo("cloudnative-pg/cloudnative-pg", stars=8400),
        lines,
        matched_by=["in:description X", "topic:postgres-operator"],
        total_queries=3,
    )
    block = "\n".join(lines)
    # Match annotation lands on the header and uses K/N form.
    assert "matched 2/3" in block
    # Found-via line names the exact phrasings.
    assert 'Found via: "in:description X", "topic:postgres-operator"' in block


def test_format_repo_surfaces_full_description_topics_license_homepage():
    lines: list[str] = []
    _format_repo(
        _repo(
            "example/repo",
            stars=1000,
            description="A full multi-sentence description that used to be truncated.",
            topics=["kubernetes", "operator", "postgres"],
            license_id="Apache-2.0",
            homepage="https://example.com",
            pushed="2026-04-10T12:00:00Z",
        ),
        lines,
    )
    block = "\n".join(lines)
    assert "A full multi-sentence description that used to be truncated." in block
    assert "Topics: kubernetes, operator, postgres" in block
    assert "License: Apache-2.0" in block
    assert "Homepage: https://example.com" in block
    assert "pushed 2026-04-10" in block


def test_format_repo_suppresses_noassertion_license():
    # GitHub returns {"spdx_id": "NOASSERTION"} when it can't detect a
    # license — that's noise, not signal. Must not appear in output.
    lines: list[str] = []
    _format_repo(
        _repo(
            "example/repo",
            stars=10,
            license_id="NOASSERTION",
        ),
        lines,
    )
    block = "\n".join(lines)
    assert "NOASSERTION" not in block
    assert "License" not in block


def test_format_repo_surfaces_archived_marker():
    lines: list[str] = []
    _format_repo(
        _repo("deprecated/tool", stars=500, archived=True),
        lines,
    )
    block = "\n".join(lines)
    # The archived marker is the "don't pick this for production"
    # signal — it must be visible on the header.
    assert "archived" in block


# -- hint rule: multi-query nudge fires in single-query mode only -----------


def test_single_query_mode_nudges_toward_multi_query():
    from codesight.hints import generate_hints

    hints = generate_hints(
        "search_repos",
        params={"num_queries": 1},
        result={"total_count": 25},
    )
    # Top hint should be the multi-query nudge — that's the blind-spot
    # correction this whole feature exists for.
    assert any("queries=" in h for h in hints), (
        f"expected the multi-query nudge hint in single-query mode, "
        f"got: {hints}"
    )


def test_multi_query_mode_does_not_nudge():
    from codesight.hints import generate_hints

    hints = generate_hints(
        "search_repos",
        params={"num_queries": 3},
        result={"total_count": 25},
    )
    # In multi-query mode the caller already did the right thing —
    # don't nag them.
    assert not any("queries=" in h for h in hints), (
        f"expected NO multi-query nudge in multi-query mode, "
        f"got: {hints}"
    )
    # But the other search_repos hints should still fire.
    assert any("repo_tree" in h for h in hints)


def test_zero_result_single_query_does_not_nudge():
    from codesight.hints import generate_hints

    # No results → no hints at all, not even the nudge. A nudge on an
    # empty result list is confusing — if nothing was found, the
    # problem is query shape, not phrasing count.
    hints = generate_hints(
        "search_repos",
        params={"num_queries": 1},
        result={"total_count": 0},
    )
    assert hints == []


# -- fork filter: auto-append fork:false unless caller specified ------------


def test_has_qualifier_detects_plain_token():
    assert _has_qualifier("foo fork:false", "fork") is True
    assert _has_qualifier("foo bar", "fork") is False


def test_has_qualifier_is_case_insensitive():
    assert _has_qualifier("Fork:true", "fork") is True
    assert _has_qualifier("FORK:only", "fork") is True


def test_has_qualifier_ignores_qualifier_inside_quotes():
    # A quoted substring containing `fork:` is literal content, not
    # a qualifier — the validator already teaches this behavior on
    # the input side, the fork-filter helper mirrors it.
    assert _has_qualifier('foo "fork:true is a common example"', "fork") is False


def test_has_qualifier_ignores_qualifier_inside_regex_literal():
    assert _has_qualifier("/fork:\\w+/", "fork") is False


def test_has_qualifier_detects_negation_prefix():
    # `-fork:true` is still a fork qualifier; don't override it.
    assert _has_qualifier("foo -fork:true", "fork") is True


def test_has_qualifier_does_not_false_match_substring():
    # A word that happens to end in "fork" (like "pitchfork:") must
    # not trip the fork detector.
    assert _has_qualifier("pitchfork:handle", "fork") is False


def test_build_full_query_auto_appends_fork_false():
    # The canonical fix — GitHub search includes forks by default,
    # which pollutes discovery shortlists with zero-star clones. The
    # builder appends `fork:false` when the caller hasn't specified
    # a preference.
    assembled = _build_full_query(
        "topic:mcp", topic="", language="python", trending=False,
    )
    assert "fork:false" in assembled
    assert "topic:mcp" in assembled
    assert "language:python" in assembled


def test_build_full_query_preserves_caller_fork_preference():
    # If the caller explicitly wants forks (e.g. researching a
    # popular repo's ecosystem), don't override their choice.
    assembled = _build_full_query(
        "topic:mcp fork:only", topic="", language="", trending=False,
    )
    assert "fork:only" in assembled
    assert "fork:false" not in assembled


def test_build_full_query_preserves_fork_true():
    assembled = _build_full_query(
        "topic:mcp fork:true", topic="", language="", trending=False,
    )
    assert "fork:true" in assembled
    assert "fork:false" not in assembled


def test_build_full_query_default_fallback_still_gets_fork_filter():
    # When no query is supplied at all, the builder falls back to
    # "stars:>1000" — that fallback should also get fork:false
    # appended so the default behavior is clean.
    assembled = _build_full_query(
        "", topic="", language="", trending=False,
    )
    assert "stars:>1000" in assembled
    assert "fork:false" in assembled


# -- tier partitioning ------------------------------------------------------


def test_partition_by_tier_three_queries():
    # Three queries produces three distinct tiers by match count.
    ranked = [
        {"item": _repo("all/three", stars=1000), "matched_by": ["a", "b", "c"]},
        {"item": _repo("two/three", stars=800), "matched_by": ["a", "b"]},
        {"item": _repo("one/three", stars=5000), "matched_by": ["b"]},
    ]
    robust, majority, fragile = _partition_by_tier(ranked, num_queries=3)
    assert [e["item"]["full_name"] for e in robust] == ["all/three"]
    assert [e["item"]["full_name"] for e in majority] == ["two/three"]
    assert [e["item"]["full_name"] for e in fragile] == ["one/three"]


def test_partition_by_tier_two_queries_has_no_majority():
    # N=2 has no valid "majority" band (1 < k < 2 has no integer),
    # so a 2-query run produces robust (2/2) and fragile (1/2) only.
    ranked = [
        {"item": _repo("both/match", stars=100), "matched_by": ["a", "b"]},
        {"item": _repo("one/match", stars=500), "matched_by": ["a"]},
    ]
    robust, majority, fragile = _partition_by_tier(ranked, num_queries=2)
    assert len(robust) == 1
    assert majority == []
    assert len(fragile) == 1


def test_partition_preserves_input_order_within_tier():
    # The merge helper emits a flat list sorted by (match_count desc,
    # stars desc). Partition must preserve that within-tier order so
    # the fragile tier is already stars-desc by inheritance.
    ranked = [
        {"item": _repo("fragile/high", stars=8000), "matched_by": ["a"]},
        {"item": _repo("fragile/mid", stars=300), "matched_by": ["a"]},
        {"item": _repo("fragile/low", stars=10), "matched_by": ["a"]},
    ]
    _robust, _majority, fragile = _partition_by_tier(ranked, num_queries=3)
    names = [e["item"]["full_name"] for e in fragile]
    assert names == ["fragile/high", "fragile/mid", "fragile/low"]


def test_partition_empty_input_yields_empty_tiers():
    robust, majority, fragile = _partition_by_tier([], num_queries=3)
    assert robust == [] and majority == [] and fragile == []


# -- phrase-fragile high-star alert -----------------------------------------


def test_phrase_fragile_alerts_flags_high_star_fragile_over_robust_floor():
    # The CloudNativePG case: fragile 1/3 with 8400 stars above a
    # robust tier whose lowest entry has 5100 stars — must be alerted.
    robust = [
        {"item": _repo("robust/a", stars=5100), "matched_by": ["q1", "q2", "q3"]},
        {"item": _repo("robust/b", stars=6000), "matched_by": ["q1", "q2", "q3"]},
    ]
    fragile = [
        {"item": _repo("cloudnative-pg/cloudnative-pg", stars=8400), "matched_by": ["q2"]},
        {"item": _repo("tiny/demo", stars=50), "matched_by": ["q2"]},
    ]
    alerts = _phrase_fragile_alerts(robust, fragile)
    names = [e["item"]["full_name"] for e in alerts]
    assert "cloudnative-pg/cloudnative-pg" in names
    assert "tiny/demo" not in names


def test_phrase_fragile_alerts_skips_fragile_below_robust_floor():
    robust = [
        {"item": _repo("robust/a", stars=10_000), "matched_by": ["q1", "q2"]},
    ]
    fragile = [
        {"item": _repo("fragile/small", stars=500), "matched_by": ["q2"]},
    ]
    assert _phrase_fragile_alerts(robust, fragile) == []


def test_phrase_fragile_alerts_uses_fallback_threshold_when_no_robust():
    # When the robust tier is empty (no repo was matched by every
    # phrasing), the alert falls back to an absolute star threshold.
    robust: list[dict] = []
    fragile = [
        {"item": _repo("popular/fragile", stars=1500), "matched_by": ["q1"]},
        {"item": _repo("noise/fragile", stars=50), "matched_by": ["q1"]},
    ]
    alerts = _phrase_fragile_alerts(robust, fragile, fallback_threshold=1000)
    names = [e["item"]["full_name"] for e in alerts]
    assert names == ["popular/fragile"]


def test_phrase_fragile_alerts_empty_fragile_returns_empty():
    robust = [
        {"item": _repo("robust/a", stars=5000), "matched_by": ["q1", "q2"]},
    ]
    assert _phrase_fragile_alerts(robust, []) == []


def test_phrase_fragile_alerts_equality_at_threshold_included():
    # A fragile repo with stars exactly equal to the robust floor
    # still gets flagged — the threshold is inclusive.
    robust = [
        {"item": _repo("robust/a", stars=1000), "matched_by": ["q1", "q2"]},
    ]
    fragile = [
        {"item": _repo("fragile/match", stars=1000), "matched_by": ["q1"]},
    ]
    alerts = _phrase_fragile_alerts(robust, fragile)
    assert len(alerts) == 1
    assert alerts[0]["item"]["full_name"] == "fragile/match"
