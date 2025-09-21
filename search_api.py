"""
youtube_search_and_metadata.py

Search YouTube using google-api-python-client, paginate results,
then enrich with full video metadata (snippet, contentDetails, status, statistics).
Optionally write the results to a CSV.

Author: you
"""

from __future__ import annotations

import os
import csv
from typing import Dict, List, Iterable, Optional
import json
from pathlib import Path

from googleapiclient.discovery import build
from googleapiclient.errors import HttpError


# --------------------------- Configuration -----------------------------------

# Geo centers you used earlier (lat,long as strings)
LOCATIONS: Dict[str, str] = {
    "SA": "25.12018102679917,45.05583760793253",
    "EG": "29.683359712049995,29.93036511283135",
}
LOCATION_RADIUS = "400km"
region_code = "EG"  
# Parts to request from videos.list when enriching
VIDEO_PARTS = "snippet,contentDetails,status,statistics"
os.environ['API_KEY'] = "AIzaSyA97mcX8T-WpEJMZAycvypr2VOYwpa4hmg"


# --------------------------- Helpers -----------------------------------------

def youtube_service() -> "Resource":
    """
    Build and return a YouTube Data API service object using an API key from env.
    """
    api_key = os.environ.get("API_KEY")
    if not api_key:
        raise RuntimeError("Set API_KEY in your environment before running.")
    return build("youtube", "v3", developerKey=api_key)


def chunked(seq: List[str], size: int) -> Iterable[List[str]]:
    """
    Yield successive chunks of a list with a fixed maximum size.
    Used to batch up to 50 video IDs per videos.list call.
    """
    for i in range(0, len(seq), size):
        yield seq[i : i + size]


# --------------------------- Core Functions ----------------------------------

def search_videos(
    query: str = "شرح",
    *,
    loc: Optional[str] = "SA",
    max_pages: int = 5,
    per_page: int = 50,
    use_geo_location: bool = False,
    require_closed_captions: bool = True,
    license_creative_commons: bool = True,
    video_duration: str = "medium",     # "short" | "medium" | "long" | "any"
    video_dimension: str = "2d",        # "2d" | "3d" | "any"
    relevance_language: str = "ar",
    region_code: Optional[str] = "SA",  # broader than geo location; can be None
) -> List[dict]:
    """
    Perform a YouTube search with filters and automatic pagination.
    Returns the raw search items (each contains id.videoId + snippet).

    Notes:
    - `use_geo_location=True` applies 'location' & 'locationRadius' (rare because
      only geo-tagged uploads match). If you want broader results, set False and
      rely on `region_code` instead.
    - `require_closed_captions=True` restricts to videos with captions.
    - `license_creative_commons=True` restricts to CC; expect fewer results.
    """
    yt = youtube_service()

    params = {
        "q": query,
        "type": "video",
        "part": "snippet",               # search.list only supports snippet
        "maxResults": min(per_page, 50), # API cap
        "relevanceLanguage": relevance_language,
        "videoDimension": video_dimension,
        "videoDuration": video_duration,
        "order": "relevance",
    }

    if require_closed_captions:
        params["videoCaption"] = "closedCaption"

    if license_creative_commons:
        params["videoLicense"] = "creativeCommon"

    if region_code:
        params["regionCode"] = region_code

    if use_geo_location:
        if not loc or loc not in LOCATIONS:
            raise ValueError(f"Unknown loc='{loc}'. Use one of: {list(LOCATIONS)}")
        params["location"] = LOCATIONS[loc]
        params["locationRadius"] = LOCATION_RADIUS

    items: List[dict] = []
    req = yt.search().list(**params)

    for page in range(1, max_pages + 1):
        if req is None:
            break
        try:
            resp = req.execute()
        except HttpError as e:
            raise RuntimeError(f"YouTube API error during search: {e}") from e

        page_items = resp.get("items", [])
        print(f"Fetched page {page}: {len(page_items)} results")
        items.extend(page_items)

        req = yt.search().list_next(req, resp)

    return items


def enrich_videos(video_ids: List[str]) -> List[dict]:
    """
    Given a list of video IDs, call videos.list in batches to get full metadata.
    Returns a list of 'items', one per video found.
    """
    if not video_ids:
        return []

    yt = youtube_service()
    all_items: List[dict] = []

    for batch in chunked(video_ids, 50):  # API cap: 50 ids per call
        try:
            resp = yt.videos().list(
                id=",".join(batch),
                part=VIDEO_PARTS,
                maxResults=50,
            ).execute()
        except HttpError as e:
            raise RuntimeError(f"YouTube API error in videos.list: {e}") from e

        all_items.extend(resp.get("items", []))

    return all_items


def search_and_get_full_metadata(
    query: str = "كبسة",
    *,
    loc: Optional[str] = "SA",
    max_pages: int = 5,
    per_page: int = 50,
    use_geo_location: bool = False,
    require_closed_captions: bool = True,
    license_creative_commons: bool = True,
    video_duration: str = "medium",
    video_dimension: str = "2d",
    relevance_language: str = "ar",
    region_code: Optional[str] = "SA",
) -> List[dict]:
    """
    Convenience function:
    1) search with pagination,
    2) de-duplicate IDs,
    3) fetch full metadata for those IDs,
    4) return the enriched items.
    """
    search_items = search_videos(
        query,
        loc=loc,
        max_pages=max_pages,
        per_page=per_page,
        use_geo_location=use_geo_location,
        require_closed_captions=require_closed_captions,
        license_creative_commons=license_creative_commons,
        video_duration=video_duration,
        video_dimension=video_dimension,
        relevance_language=relevance_language,
        region_code=region_code,
    )

    # Collect unique video IDs while preserving order
    seen = set()
    video_ids: List[str] = []
    for it in search_items:
        vid = (it.get("id") or {}).get("videoId")
        if vid and vid not in seen:
            seen.add(vid)
            print(f"https://youtu.be/{vid}" if vid else "")
            video_ids.append(vid)

    print(f"Unique video IDs: {len(video_ids)}")
    return enrich_videos(video_ids)


def read_terms(path: str | Path) -> List[str]:
    """
    Read search terms from a UTF-8 text file.
    - One term per line
    - Lines starting with '#' are comments
    - Empty lines ignored
    - De-duplicates while preserving order
    """
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"Terms file not found: {path}")
    seen, terms = set(), []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line not in seen:
            seen.add(line)
            terms.append(line)
    return terms

def load_json(path: str) -> List[dict]:
    """Load previously saved JSON file with full API responses."""
    p = Path(path)
    if not p.exists():
        return []
    data = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError(f"Expected JSON array in {p}, got {type(data)}")
    return data


def write_json(items: List[dict], path: str = "videos_metadata.json") -> None:
    """Save full API responses as JSON (no flattening)."""
    p = Path(path)
    tmp = p.with_suffix(p.suffix + ".tmp")

    # Write to a temporary file first
    tmp.write_text(
        json.dumps(items, ensure_ascii=False, indent=2),
        encoding="utf-8"
    )

    # Rename (or "replace") to the target path.
    # If the target doesn't exist yet, this just creates it.
    tmp.replace(p)

    # with open(path, "w", encoding="utf-8") as f:
    #     json.dump(items, f, ensure_ascii=False, indent=2)
    print(f"Wrote {len(items)} rows to {path}")
# --------------------------- Example Usage -----------------------------------

def merge_by_video_id(existing: List[dict], new_items: List[dict]) -> List[dict]:
    """
    Merge lists of items, keeping the first occurrence of each videoId.
    Returns a new list (does not mutate inputs).
    """
    out = []
    seen = set()
    # keep existing order first, then add new
    for it in existing + new_items:
        vid = it.get("id")
        if not vid:
            continue
        if vid in seen:
            continue
        seen.add(vid)
        out.append(it)
    return out

def already_searched(term: str, existing: list[dict]) -> bool:
    """Return True if `term` already appears in any item's 'searchTerm' field."""
    return any(term in it.get("searchTerm").split(',') for it in existing)
    
if __name__ == "__main__":

    # Config you can tweak:
    TERMS_TXT = "terms.txt"                       # one term per line
    REGION_CODE = "SA"                            # uses your earlier logic
    OUTPUT_JSON = f"videos_metadata_{REGION_CODE}.json"

    # How much to fetch per term:
    MAX_PAGES = 3         # up to 50 results per page
    PER_PAGE = 5         # API cap is 50

    # Load existing file (accumulator)
    accumulated: List[dict] = load_json(OUTPUT_JSON)

    # Read terms
    terms = read_terms(TERMS_TXT)
    if not terms:
        print("No search terms found in terms.txt")
        raise SystemExit(0)

    print(f"Found {len(terms)} search term(s): {terms}")

    # For each term, fetch & append
    for term in terms:
        if already_searched(term, accumulated):
            print(f"⏭️ Skipping '{term}' (already searched in {OUTPUT_JSON})")
            continue

        print(f"\n=== Searching term: {term} ===")
        enriched = search_and_get_full_metadata(
            query=term,
            loc=REGION_CODE,                 # used if use_geo_location=True
            max_pages=MAX_PAGES,
            per_page=PER_PAGE,
            use_geo_location=True,          # set False if you want broader results
            require_closed_captions=True,
            license_creative_commons=True,
            video_duration="medium",
            video_dimension="2d",
            relevance_language="ar",
            region_code=REGION_CODE,
        )

        # annotate with the term so you can trace how it was found
        for it in enriched:
            # do not overwrite existing labels if you run multiple passes
            if "searchTerm" not in it:
                it["searchTerm"] = term
            else:
                print(term)
                it["searchTerm"] += f", {term}"

        # merge into accumulator (de-dup by 'id')
        before = len(accumulated)
        accumulated = merge_by_video_id(accumulated, enriched)
        added = len(accumulated) - before
        print(f"Added {added} new video(s) (after de-dup). Total now: {len(accumulated)}")

        # persist after each term (safer if the script stops)
        write_json(accumulated, OUTPUT_JSON)
        print(f"Wrote {len(accumulated)} items to {OUTPUT_JSON}")

    print("\n✅ Done.")