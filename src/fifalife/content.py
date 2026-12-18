"""Episode loading, schema validation, state tracking, and YouTube metadata formatting."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import json
import re
from typing import Any

from fifalife.config import CHANNEL_HANDLE, FORMAT_SPECS, SCENE_STYLES

_SMASHED_HASHTAG_RE = re.compile(r"[A-Za-z0-9]#")


@dataclass(frozen=True)
class Scene:
    """Single visual and spoken segment within an episode."""

    role: str
    badge: str
    headline: str
    body: str
    narration: str
    min_duration: float = 3.0


@dataclass(frozen=True)
class Episode:
    """Validated episode definition ready for rendering and upload."""

    id: str
    format: str
    kind: str
    title: str
    summary: str
    tags: tuple[str, ...]
    scenes: tuple[Scene, ...]


def validate_episode(raw: dict[str, Any]) -> Episode:
    """Validate a raw episode dictionary and return a typed Episode."""
    episode_id = str(raw.get("id", "")).strip()
    if not episode_id:
        raise ValueError("Episode is missing a non-empty 'id'.")

    fmt = str(raw.get("format", "")).strip().lower()
    if fmt not in FORMAT_SPECS:
        raise ValueError(f"Episode '{episode_id}' has unsupported format '{fmt}'.")

    kind = str(raw.get("kind", "fact")).strip().lower()
    title = str(raw.get("title", "")).strip()
    if not title:
        raise ValueError(f"Episode '{episode_id}' is missing 'title'.")
    if len(title) > 100:
        raise ValueError(f"Episode '{episode_id}' title exceeds 100 characters ({len(title)}).")
    if _SMASHED_HASHTAG_RE.search(title):
        raise ValueError(
            f"Episode '{episode_id}' title has unspaced hashtags ('{title}'). Keep hashtags clean."
        )

    summary = str(raw.get("summary", "")).strip()
    if not summary:
        raise ValueError(f"Episode '{episode_id}' is missing 'summary'.")

    tags = tuple(str(t).strip() for t in raw.get("tags", []) if str(t).strip())
    if not tags:
        raise ValueError(f"Episode '{episode_id}' must provide at least one tag.")

    raw_scenes = raw.get("scenes", [])
    if not isinstance(raw_scenes, list) or not raw_scenes:
        raise ValueError(f"Episode '{episode_id}' must contain at least one scene.")

    scenes: list[Scene] = []
    for idx, item in enumerate(raw_scenes, start=1):
        role = str(item.get("role", "")).strip().lower()
        if role not in SCENE_STYLES:
            raise ValueError(f"Episode '{episode_id}' scene {idx} has invalid role '{role}'.")
        badge = str(item.get("badge", role.upper())).strip()
        headline = str(item.get("headline", "")).strip()
        body = str(item.get("body", "")).strip()
        narration = str(item.get("narration", "")).strip()
        min_duration = float(item.get("min_duration", 3.0))
        if not headline or not narration:
            raise ValueError(
                f"Episode '{episode_id}' scene {idx} requires non-empty headline and narration."
            )
        if min_duration <= 0:
            raise ValueError(f"Episode '{episode_id}' scene {idx} min_duration must be > 0.")
        scenes.append(
            Scene(
                role=role,
                badge=badge,
                headline=headline,
                body=body,
                narration=narration,
                min_duration=min_duration,
            )
        )

    return Episode(
        id=episode_id,
        format=fmt,
        kind=kind,
        title=title,
        summary=summary,
        tags=tags,
        scenes=tuple(scenes),
    )


def load_episodes(path: Path) -> list[Episode]:
    """Load and validate all episodes from a JSON queue file."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError(f"Episodes file '{path}' must contain a JSON array.")
    seen_ids: set[str] = set()
    episodes: list[Episode] = []
    for item in data:
        ep = validate_episode(item)
        if ep.id in seen_ids:
            raise ValueError(f"Duplicate episode id '{ep.id}' in '{path}'.")
        seen_ids.add(ep.id)
        episodes.append(ep)
    return episodes


def load_published_state(path: Path) -> dict[str, Any]:
    """Load the published-episode history JSON, initializing if absent."""
    if not path.is_file():
        return {"published": []}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("published"), list):
        raise ValueError(f"State file '{path}' must be an object with a 'published' list.")
    return data


def get_published_ids(state: dict[str, Any]) -> set[str]:
    """Return the set of episode IDs already published."""
    return {str(entry["id"]) for entry in state.get("published", []) if "id" in entry}


def pick_next_episode(
    episodes: list[Episode],
    published_ids: set[str],
    preferred_format: str = "auto",
    episode_id: str | None = None,
) -> Episode:
    """Select an explicit episode ID or the next unpublished episode matching format."""
    if episode_id:
        for ep in episodes:
            if ep.id == episode_id:
                return ep
        raise KeyError(f"Episode '{episode_id}' was not found in queue.")

    fmt = preferred_format.strip().lower()
    for ep in episodes:
        if ep.id in published_ids:
            continue
        if fmt == "auto" or ep.format == fmt:
            return ep

    raise RuntimeError(
        f"No unpublished episodes remaining for format='{preferred_format}'. Add more entries to data/episodes.json."
    )


def mark_published(
    path: Path,
    episode: Episode,
    video_id: str,
    privacy_status: str,
) -> dict[str, Any]:
    """Record a successfully uploaded episode in the state JSON file."""
    state = load_published_state(path)
    state["published"].append(
        {
            "id": episode.id,
            "format": episode.format,
            "title": episode.title,
            "video_id": video_id,
            "privacy_status": privacy_status,
            "uploaded_at_utc": datetime.now(timezone.utc).isoformat(),
        }
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    return state


def build_youtube_metadata(episode: Episode) -> dict[str, Any]:
    """Build clean title, spaced hashtags, disclaimer description, and tag list."""
    hashtags = " ".join(f"#{tag.replace(' ', '')}" for tag in episode.tags[:5])
    shorts_note = "\n\nWatch in Shorts on " + CHANNEL_HANDLE if episode.format == "short" else ""
    description = (
        f"{episode.summary}{shorts_note}\n\n"
        "Created with original graphics and synthesized narration for educational and "
        "entertainment discussion. All football records referenced reflect public match "
        "history through December 2026.\n\n"
        f"{hashtags}"
    )
    return {
        "title": episode.title,
        "description": description,
        "tags": list(episode.tags),
        "format": episode.format,
    }
