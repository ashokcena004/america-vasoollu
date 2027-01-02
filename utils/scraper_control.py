"""Firebase-backed slot assignments and movie-picker catalog for cron scrapers."""

from datetime import datetime, timedelta
import re


SCRAPER_CONTROL_ROOT = "scraper_control/overseas"
SLOT_DEFINITIONS = {
    "slot_ist_00": {
        "scraper_id": "america-vasoollu-2",
        "minute_ist": 0,
        "minute_utc": 30,
    },
    "slot_ist_20": {
        "scraper_id": "america-vasoollu",
        "minute_ist": 20,
        "minute_utc": 50,
    },
    "slot_ist_30": {
        "scraper_id": "america-vasoollu-2",
        "minute_ist": 30,
        "minute_utc": 0,
    },
    "slot_ist_50": {
        "scraper_id": "america-vasoollu",
        "minute_ist": 50,
        "minute_utc": 20,
    },
}
SCRAPER_SLOT_IDS = {
    scraper_id: tuple(
        slot_id
        for slot_id, definition in SLOT_DEFINITIONS.items()
        if definition["scraper_id"] == scraper_id
    )
    for scraper_id in {entry["scraper_id"] for entry in SLOT_DEFINITIONS.values()}
}
FIREBASE_KEY_INVALID_CHARS = re.compile(r"[.#$\[\]/\x00-\x1f\x7f]")


def validate_date(value, field_name):
    if not isinstance(value, str):
        raise ValueError(f"{field_name} must be a date in YYYY-MM-DD format.")
    try:
        parsed = datetime.strptime(value, "%Y-%m-%d")
    except ValueError as error:
        raise ValueError(f"{field_name} must be a valid date in YYYY-MM-DD format.") from error
    if parsed.strftime("%Y-%m-%d") != value:
        raise ValueError(f"{field_name} must be a valid date in YYYY-MM-DD format.")
    return parsed


def validate_movie_slug(value):
    if (
        not isinstance(value, str)
        or not value.strip()
        or FIREBASE_KEY_INVALID_CHARS.search(value)
    ):
        raise ValueError("Movie slugs must be non-empty Firebase-safe keys.")
    return value.strip()


def movie_title_from_slug(slug):
    return re.sub(r"\s+", " ", re.sub(r"[-_]+", " ", slug)).strip().title()


def build_movie_catalog(movie_configs):
    if not isinstance(movie_configs, dict) or not movie_configs:
        raise ValueError("Movie configuration must be a non-empty object.")

    catalog = {}
    for raw_slug, config in movie_configs.items():
        slug = validate_movie_slug(raw_slug)
        if not isinstance(config, dict):
            raise ValueError(f"Movie configuration for {slug!r} must be an object.")
        release_date = config.get("release_date")
        validate_date(release_date, f"release_date for {slug!r}")
        configured_title = config.get("title")
        title = (
            configured_title.strip()
            if isinstance(configured_title, str) and configured_title.strip()
            else movie_title_from_slug(slug)
        )
        catalog[slug] = {
            "title": title,
            "release_date": release_date,
            "enabled": True,
        }
    return catalog


def merge_movie_catalog(existing_catalog, source_catalog):
    if existing_catalog is None:
        existing_catalog = {}
    if not isinstance(existing_catalog, dict):
        raise ValueError("Existing Firebase movie catalog must be an object.")

    merged = {}
    for slug, entry in existing_catalog.items():
        validate_movie_slug(slug)
        if not isinstance(entry, dict):
            raise ValueError(f"Existing Firebase catalog entry {slug!r} must be an object.")
        if slug not in source_catalog:
            merged[slug] = {
                "title": entry.get("title") or movie_title_from_slug(slug),
                "release_date": entry.get("release_date"),
                "enabled": False,
            }

    merged.update(source_catalog)
    return merged


def sync_movie_catalog(database, scraper_id, movie_configs):
    if scraper_id not in SCRAPER_SLOT_IDS:
        raise ValueError(f"Unsupported scraper id: {scraper_id!r}.")
    source_catalog = build_movie_catalog(movie_configs)
    catalog_ref = database.reference(
        f"{SCRAPER_CONTROL_ROOT}/repositories/{scraper_id}/movie_catalog"
    )
    catalog = merge_movie_catalog(catalog_ref.get(), source_catalog)
    catalog_ref.set(catalog)
    return catalog


def load_slot_assignment(database, slot_id, scraper_id, movie_configs):
    if scraper_id not in SCRAPER_SLOT_IDS:
        raise ValueError(f"Unsupported scraper id: {scraper_id!r}.")
    if slot_id not in SCRAPER_SLOT_IDS[scraper_id]:
        raise ValueError(
            f"Slot {slot_id!r} is not assigned to scraper {scraper_id!r}."
        )

    slot_ref = database.reference(f"{SCRAPER_CONTROL_ROOT}/slots/{slot_id}")
    slot = slot_ref.get()
    if not isinstance(slot, dict):
        raise RuntimeError(f"Firebase slot {slot_id!r} is not initialized.")

    definition = slot.get("definition")
    if not isinstance(definition, dict) or definition.get("scraper_id") != scraper_id:
        raise RuntimeError(
            f"Firebase slot {slot_id!r} is not configured for scraper {scraper_id!r}."
        )

    assignment = slot.get("assignment")
    if not isinstance(assignment, dict):
        raise RuntimeError(f"Firebase slot {slot_id!r} has no assignment.")
    global_slug = validate_movie_slug(assignment.get("global_slug"))
    show_date = assignment.get("show_date")
    parsed_show_date = validate_date(show_date, f"show_date for slot {slot_id!r}")

    movie_config = movie_configs.get(global_slug)
    if not isinstance(movie_config, dict):
        raise ValueError(
            f"Movie {global_slug!r} is not configured in scraper {scraper_id!r}."
        )
    release_date = validate_date(
        movie_config.get("release_date"),
        f"release_date for {global_slug!r}",
    )
    if parsed_show_date.date() < (release_date - timedelta(days=1)).date():
        minimum_date = (release_date - timedelta(days=1)).strftime("%Y-%m-%d")
        raise ValueError(
            f"Show date {show_date} is before the allowed minimum {minimum_date} "
            f"for movie {global_slug!r}."
        )

    settings = slot.get("settings") or {}
    if not isinstance(settings, dict):
        raise ValueError(f"Firebase settings for slot {slot_id!r} must be an object.")
    force_update_advance = settings.get("force_update_advance", False)
    if not isinstance(force_update_advance, bool):
        raise ValueError(
            f"Firebase force_update_advance for slot {slot_id!r} must be a boolean."
        )

    return global_slug, show_date, force_update_advance
