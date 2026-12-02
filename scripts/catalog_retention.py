"""Admission metadata and the staged active-card ceiling for catalog publication."""

from typing import Any


# Temporary live limit for one-card retirement validation in Actions.
# Check the current live entry count before enabling deletion. Raise this to
# TARGET_ACTIVE_CARDS after the live publication and cleanup are verified.
MAX_ACTIVE_CARDS = 808
TARGET_ACTIVE_CARDS = 1000
LOCAL_DEMONSTRATION_LIMIT = 2


def admission_metadata(
    base_manifest: dict[str, Any], entries: list[dict[str, Any]], generation: str
) -> list[str]:
    """Carry first-admission cohorts forward without changing card versions."""
    old_entries = base_manifest["entries"]
    old_by_id = {entry["id"]: entry for entry in old_entries}
    cohorts = list(base_manifest.get("admissionGenerations", []))

    if not cohorts:
        # Existing manifests append new entries after the carried-forward set.
        # Their catalog version identifies the demo, initial monthly batch and
        # subsequent Actions additions. This one-time reconstruction relies on
        # that historical layout, not on astronomical exposure time.
        for entry in old_entries:
            cohort = entry["versions"]["catalog"]
            if cohort not in cohorts:
                cohorts.append(cohort)

    if len(cohorts) != len(set(cohorts)):
        raise ValueError("Catalog admission generations must be unique.")

    for entry in entries:
        if entry["id"] in old_by_id:
            old = old_by_id[entry["id"]]
            admission = old.get("admissionGeneration", old["versions"]["catalog"])
        else:
            admission = generation
        if entry["id"] in old_by_id and admission not in cohorts:
            raise ValueError(f"Missing admission generation for {entry['id']}.")
        if admission not in cohorts:
            cohorts.append(admission)
        entry["admissionGeneration"] = admission

    return cohorts


def admission_sort_key(entry: dict[str, Any], cohorts: list[str]) -> tuple[int, str]:
    """Sort oldest first, with a stable ID tie-break inside each cohort."""
    return cohorts.index(entry["admissionGeneration"]), entry["id"]


def retire_to_limit(
    entries: list[dict[str, Any]],
    prior_retired: list[dict[str, str]],
    cohorts: list[str],
    limit: int,
) -> tuple[list[dict[str, Any]], list[dict[str, str]], list[dict[str, Any]]]:
    """Return active entries, durable retired identities, and newly retired entries."""
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise ValueError("Active-card limit must be a positive integer.")

    retired = list(prior_retired)
    retired_pairs = {(item["id"], item["cardVersion"]) for item in retired}
    if len(retired_pairs) != len(retired):
        raise ValueError("Prior retired catalog contains duplicate card identities.")
    if any((entry["id"], entry["cardVersion"]) in retired_pairs for entry in entries):
        raise ValueError("An active card is already recorded as retired.")

    departing_ids = {entry["id"] for entry in sorted(entries, key=lambda entry: admission_sort_key(entry, cohorts))[:max(0, len(entries) - limit)]}
    departing = [entry for entry in entries if entry["id"] in departing_ids]
    active = [entry for entry in entries if entry["id"] not in departing_ids]
    for entry in departing:
        pair = (entry["id"], entry["cardVersion"])
        if pair not in retired_pairs:
            retired.append({"id": pair[0], "cardVersion": pair[1]})
            retired_pairs.add(pair)
    return active, retired, departing
