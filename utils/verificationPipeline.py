"""Turn field evidence into review flags. No external clients are created at import."""

from datetime import timedelta
import logging
import math
from urllib.parse import urlparse

from botocore.exceptions import BotoCoreError, ClientError
from google import genai
from google.genai import errors, types
from httpx import HTTPError

from utils.helpers import nowIST, parse_ist

MAX_DISTANCE_METRES = 50
MAX_AGE = timedelta(hours=24)
IMAGE_TYPES = {"image/jpeg", "image/png"}
logger = logging.getLogger(__name__)


def haversine_distance(lat1, lon1, lat2, lon2):
    """
    Returns distance between two coordinates in meters
    """

    R = 6371000  # Earth radius in meters

    lat1 = math.radians(lat1)
    lon1 = math.radians(lon1)
    lat2 = math.radians(lat2)
    lon2 = math.radians(lon2)

    dlat = lat2 - lat1
    dlon = lon2 - lon1

    a = (
        math.sin(dlat / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    )

    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))

    return R * c


# ---------------- GEO VALIDATION ----------------


def validate_geo(photo_lat, photo_lon, plot_lat, plot_lon):
    """Treat missing or out-of-range coordinates as unchecked."""
    try:
        if not (abs(photo_lat) <= 90 and abs(plot_lat) <= 90
                and abs(photo_lon) <= 180 and abs(plot_lon) <= 180):
            return False
        return haversine_distance(photo_lat, photo_lon, plot_lat, plot_lon) <= MAX_DISTANCE_METRES
    except (TypeError, ValueError):
        return False


def validate_time(captured_time_str):
    """Expect the app's local IST timestamp and exclude future observations."""
    try:
        age = parse_ist(nowIST()) - parse_ist(captured_time_str)
        return timedelta(0) <= age < MAX_AGE
    except (TypeError, ValueError):
        return False


def _load_photo(url: str) -> types.Part | None:
    """Read only bounded image uploads from the configured project bucket."""
    from config import AWS_DEFAULT_REGION, BUCKET_NAME, MAX_FILE_SIZE_MB
    from routes.document import s3_client

    location = urlparse(url)
    origins = {
        ("s3", BUCKET_NAME),
        ("https", f"{BUCKET_NAME}.s3.{AWS_DEFAULT_REGION}.amazonaws.com"),
        ("https", f"{BUCKET_NAME}.s3.amazonaws.com"),
    }
    if (location.scheme, location.netloc) not in origins or not location.path.startswith("/uploads/"):
        return None
    limit = MAX_FILE_SIZE_MB * 1024 * 1024
    obj = s3_client.get_object(Bucket=BUCKET_NAME, Key=location.path[1:])
    with obj["Body"] as body:
        mime = obj.get("ContentType")
        if mime not in IMAGE_TYPES or obj["ContentLength"] > limit:
            return None
        data = body.read(limit + 1)
        if not data or len(data) > limit:
            return None
        return types.Part.from_bytes(data=data, mime_type=mime)


def classify_stage(image_url: str, stage_map: dict) -> str | None:
    """Return a known stage, or require human review when evidence is unavailable."""
    from config import GEMINI_API, GEMINI_MODEL

    if not GEMINI_API or not GEMINI_MODEL or not stage_map:
        return None
    try:
        photo = _load_photo(image_url)
        if photo is None:
            return None
        stages = "\n".join(
            f"{key} | {stage['name']} | {stage.get('desc', '')}"
            for key, stage in stage_map.items()
        )
        prompt = "Return one construction stage ID or UNKNOWN if uncertain.\n" + stages
        with genai.Client(api_key=GEMINI_API, http_options=types.HttpOptions(timeout=15000)) as client:
            response = client.models.generate_content(
                model=GEMINI_MODEL, contents=[prompt, photo],
                config=types.GenerateContentConfig(temperature=0),
            )
        result = (response.text or "").strip()
        return result if result in stage_map else None
    except (BotoCoreError, ClientError, errors.APIError, HTTPError, OSError, ValueError) as error:
        logger.warning("Stage evidence unavailable (%s)", type(error).__name__)
        return None


def validate_stage(docs, submitted_stage, stage_map):

    if not docs:
        return False

    predicted_stage = classify_stage(docs[0], stage_map)

    if not predicted_stage:
        return False

    return predicted_stage == submitted_stage

# ---------------- MAIN PIPELINE ----------------

def run_verification_pipeline(verification, plot, stage_map):

    geo_result = validate_geo(
        verification["latitude"],
        verification["longitude"],
        plot.get("latitude"),
        plot.get("longitude")
    )

    time_result = validate_time(
        verification["capturedAt"]
    )

    stage_result = validate_stage(
        verification.get("docs", []),
        verification["currentStage"],
        stage_map
    )

    fraud_score = (
        (0 if geo_result else 1) +
        (0 if time_result else 1) +
        (0 if stage_result else 1)
    )

    return {
        "geoFlag": geo_result,
        "timeFlag": time_result,
        "stageFlag": stage_result,
        "fraudScore": fraud_score,
        "flag": fraud_score > 0
    }
