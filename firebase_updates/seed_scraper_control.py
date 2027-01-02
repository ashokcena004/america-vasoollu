"""Seed fixed overseas scraper slots and movie-picker catalogs in Firebase."""

import argparse
from datetime import timedelta
import json
import os
from pathlib import Path
import sys

from dotenv import load_dotenv

PROJECT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_DIR))

from utils.scraper_control import (
    SCRAPER_CONTROL_ROOT,
    SLOT_DEFINITIONS,
    build_movie_catalog,
    merge_movie_catalog,
    validate_date,
    validate_movie_slug,
)


OVERSEAS_DIR = PROJECT_DIR.parent
DEFAULT_REPOSITORIES = {
    "america-vasoollu": OVERSEAS_DIR / "fandango-web-new",
    "america-vasoollu-2": OVERSEAS_DIR / "fandango-web-new-2",
}
SLOT_QUEUE_MAPPING = {
    "slot_ist_00": ("america-vasoollu-2", 1),
    "slot_ist_20": ("america-vasoollu", 1),
    "slot_ist_30": ("america-vasoollu-2", 0),
    "slot_ist_50": ("america-vasoollu", 0),
}


def load_json(path, description):
    try:
        with path.open("r", encoding="utf-8") as source_file:
            value = json.load(source_file)
    except (OSError, json.JSONDecodeError) as error:
        raise RuntimeError(f"Could not load {description} at {path}.") from error
    return value


def build_seed_data(repository_paths):
    configs_by_repository = {}
    queues_by_repository = {}
    for scraper_id, repository_path in repository_paths.items():
        configs = load_json(
            repository_path / "data" / "movie_config.json",
            f"{scraper_id} movie config",
        )
        queue_data = load_json(
            repository_path / "data" / "fandango_scrape_queue.json",
            f"{scraper_id} legacy queue",
        )
        if not isinstance(queue_data, dict) or not isinstance(queue_data.get("queue"), list):
            raise ValueError(f"{scraper_id} queue must contain a 'queue' list.")
        if len(queue_data["queue"]) != 2:
            raise ValueError(
                f"{scraper_id} queue must have exactly two items to seed its two slots."
            )
        build_movie_catalog(configs)
        configs_by_repository[scraper_id] = configs
        queues_by_repository[scraper_id] = queue_data["queue"]

    seed = {
        f"{SCRAPER_CONTROL_ROOT}/repositories/{scraper_id}/movie_catalog":
            build_movie_catalog(configs)
        for scraper_id, configs in configs_by_repository.items()
    }

    for slot_id, (scraper_id, queue_index) in SLOT_QUEUE_MAPPING.items():
        if scraper_id not in repository_paths:
            raise ValueError(f"Missing local repository for scraper {scraper_id!r}.")
        queue_item = queues_by_repository[scraper_id][queue_index]
        if not isinstance(queue_item, dict):
            raise ValueError(f"{scraper_id} queue item {queue_index + 1} must be an object.")
        global_slug = validate_movie_slug(queue_item.get("global_slug"))
        movie_config = configs_by_repository[scraper_id].get(global_slug)
        if not isinstance(movie_config, dict):
            raise ValueError(
                f"{global_slug!r} is not present in {scraper_id}'s movie_config.json."
            )
        show_date = queue_item.get("show_date")
        parsed_show_date = validate_date(show_date, f"show_date for {slot_id}")
        release_date = validate_date(
            movie_config.get("release_date"),
            f"release_date for {global_slug!r}",
        )
        if parsed_show_date.date() < (release_date - timedelta(days=1)).date():
            minimum_date = (release_date - timedelta(days=1)).strftime("%Y-%m-%d")
            raise ValueError(
                f"{slot_id} show date {show_date} is before the allowed minimum "
                f"{minimum_date} for {global_slug!r}."
            )
        force_update_advance = queue_item.get("force_update_advance", False)
        if not isinstance(force_update_advance, bool):
            raise ValueError(
                f"{slot_id} force_update_advance must be a boolean."
            )

        slot_definition = SLOT_DEFINITIONS[slot_id]
        seed[f"{SCRAPER_CONTROL_ROOT}/slots/{slot_id}"] = {
            "definition": {
                **slot_definition,
                "time_zone": "Asia/Kolkata",
                "label": f":{slot_definition['minute_ist']:02d} IST (hourly)",
            },
            "assignment": {
                "global_slug": global_slug,
                "show_date": show_date,
            },
            "settings": {
                "force_update_advance": force_update_advance,
            },
        }
    return seed


def initialize_firebase():
    load_dotenv(PROJECT_DIR / ".env")
    firebase_db_url = os.environ.get("FIREBASE_DATABASE_URL")
    firebase_creds_json = os.environ.get("FIREBASE_CREDENTIALS")
    firebase_creds_file = os.environ.get("FIREBASE_CREDENTIALS_FILE")
    if not firebase_db_url or not (firebase_creds_json or firebase_creds_file):
        raise RuntimeError(
            "Set FIREBASE_DATABASE_URL and either FIREBASE_CREDENTIALS or "
            "FIREBASE_CREDENTIALS_FILE in the environment or project .env."
        )

    import firebase_admin
    from firebase_admin import credentials, db

    if not firebase_admin._apps:
        if firebase_creds_json:
            credentials_data = json.loads(firebase_creds_json)
            if not isinstance(credentials_data, dict):
                raise ValueError("FIREBASE_CREDENTIALS must contain a JSON object.")
            credential = credentials.Certificate(credentials_data)
        else:
            credentials_path = Path(firebase_creds_file)
            if not credentials_path.is_absolute():
                credentials_path = PROJECT_DIR / credentials_path
            credential = credentials.Certificate(str(credentials_path))
        firebase_admin.initialize_app(credential, {"databaseURL": firebase_db_url})
    return db


def seed_firebase(database, seed_data):
    for path, value in seed_data.items():
        reference = database.reference(path)
        existing = reference.get()
        if path.endswith("/movie_catalog"):
            catalog = merge_movie_catalog(existing, value)
            reference.set(catalog)
            print(f"Synced {len(value)} movie(s) at {path}.")
            continue

        if existing is None:
            reference.set(value)
            print(f"Created {path}.")
            continue
        if not isinstance(existing, dict):
            raise ValueError(f"Existing Firebase slot at {path} must be an object.")

        definition = value["definition"]
        if existing.get("definition") is None:
            reference.child("definition").set(definition)
        for section in ("assignment", "settings"):
            current_section = existing.get(section)
            if current_section is None:
                reference.child(section).set(value[section])
            elif not isinstance(current_section, dict):
                raise ValueError(f"Existing Firebase {section} at {path} must be an object.")
            elif section == "settings" and "force_update_advance" not in current_section:
                reference.child("settings").child("force_update_advance").set(
                    value["settings"]["force_update_advance"]
                )
        print(f"Preserved existing values and filled missing fields at {path}.")


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--repo-one-root",
        type=Path,
        default=DEFAULT_REPOSITORIES["america-vasoollu"],
        help="Local checkout containing the america-vasoollu scraper.",
    )
    parser.add_argument(
        "--repo-two-root",
        type=Path,
        default=DEFAULT_REPOSITORIES["america-vasoollu-2"],
        help="Local checkout containing the america-vasoollu-2 scraper.",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Write the seed data to Firebase. Without this flag, only preview it.",
    )
    return parser.parse_args()


def main():
    args = parse_args()
    repository_paths = {
        "america-vasoollu": args.repo_one_root.resolve(),
        "america-vasoollu-2": args.repo_two_root.resolve(),
    }
    seed_data = build_seed_data(repository_paths)
    print(f"Prepared {len(seed_data)} Firebase paths:")
    for path, value in sorted(seed_data.items()):
        count = len(value) if path.endswith("/movie_catalog") else 1
        print(f"  {path} ({count} entr{'y' if count == 1 else 'ies'})")

    if not args.apply:
        print("Dry run only; pass --apply to create/update these Firebase values.")
        return
    seed_firebase(initialize_firebase(), seed_data)


if __name__ == "__main__":
    main()
