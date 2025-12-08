import requests 
from dataclasses import dataclass, asdict
from typing import List, Dict, Any, Optional
import re

from flask import Flask, request, jsonify
from flask_cors import CORS

app = Flask(__name__)
CORS(app)

TMDB_API_KEY = "d17c3dcdb19db2d371180492760ef3cb"
WATCHMODE_API_KEY = "QA8wJblJ4iPwW32jOn4pWW0uKLYvOGW1S1eKFIEw"


class TMDBClient:
    BASE_URL = "https://api.themoviedb.org/3"
    IMAGE_BASE = "https://image.tmdb.org/t/p/w500"

    def __init__(self, api_key: Optional[str] = None):
        self.api_key = api_key or TMDB_API_KEY
        if not self.api_key:
            raise ValueError("TMDB_API_KEY not set")

    def _get(self, path: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        url = f"{self.BASE_URL}{path}"
        params = params or {}
        params["api_key"] = self.api_key
        r = requests.get(url, params=params, timeout=20)
        r.raise_for_status()
        return r.json()

    def discover(
        self,
        media_type: str = "movie",
        sort_by: str = "popularity.desc",
        language: str = "en-US",
        with_genres: Optional[str] = None,
        with_original_language: Optional[str] = None,
        with_origin_country: Optional[str] = None,
        vote_average_gte: Optional[float] = None,
        vote_count_gte: Optional[int] = 50,
        page: int = 1,
    ) -> Dict[str, Any]:
        path = "/discover/movie" if media_type == "movie" else "/discover/tv"
        params: Dict[str, Any] = {
            "sort_by": sort_by,
            "language": language,
            "page": page,
            "include_adult": False,
        }
        if with_genres:
            params["with_genres"] = with_genres
        if with_original_language:
            params["with_original_language"] = with_original_language
        if with_origin_country:
            params["with_origin_country"] = with_origin_country
        if vote_average_gte is not None:
            params["vote_average.gte"] = vote_average_gte
        if vote_count_gte is not None:
            params["vote_count.gte"] = vote_count_gte
        return self._get(path, params=params)

    def upcoming_movies(
        self,
        language: str = "en-US",
        region: Optional[str] = None,
        page: int = 1,
    ) -> Dict[str, Any]:
        path = "/movie/upcoming"
        params: Dict[str, Any] = {
            "language": language,
            "page": page,
        }
        if region:
            params["region"] = region
        return self._get(path, params=params)

    def popular_tv(
        self,
        language: str = "en-US",
        page: int = 1,
    ) -> Dict[str, Any]:
        path = "/tv/popular"
        params = {
            "language": language,
            "page": page,
        }
        return self._get(path, params=params)

    def search_movie(self, query: str, language: str = "en-US") -> Dict[str, Any]:
        path = "/search/movie"
        params = {
            "query": query,
            "language": language,
            "page": 1,
            "include_adult": False,
        }
        return self._get(path, params=params)

    def similar_movies(self, movie_id: int, language: str = "en-US") -> Dict[str, Any]:
        path = f"/movie/{movie_id}/similar"
        params = {
            "language": language,
            "page": 1,
        }
        return self._get(path, params=params)

    def movie_external_ids(self, movie_id: int) -> Dict[str, Any]:
        path = f"/movie/{movie_id}/external_ids"
        return self._get(path)

    def tv_external_ids(self, tv_id: int) -> Dict[str, Any]:
        path = f"/tv/{tv_id}/external_ids"
        return self._get(path)


class WatchmodeClient:
    BASE_URL = "https://api.watchmode.com/v1"

    def __init__(self, api_key: Optional[str] = None):
        self.api_key = api_key or WATCHMODE_API_KEY
        if not self.api_key:
            raise ValueError("WATCHMODE_API_KEY not set")

    def _get(self, path: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        url = f"{self.BASE_URL}{path}"
        params = params or {}
        params["apiKey"] = self.api_key
        r = requests.get(url, params=params, timeout=15)
        r.raise_for_status()
        return r.json()

    def search_by_imdb(self, imdb_id: str) -> Optional[int]:
        try:
            data = self._get("/search/", {
                "search_field": "imdb_id",
                "search_value": imdb_id,
            })
        except Exception:
            return None
        results = data.get("title_results") or data.get("results") or []
        if not results:
            return None
        return results[0].get("id")

    def get_sources(self, title_id: int, regions: Optional[str] = None) -> List[Dict[str, Any]]:
        params: Dict[str, Any] = {}
        if regions:
            params["regions"] = regions
        data = self._get(f"/title/{title_id}/sources", params=params)
        return data if isinstance(data, list) else data.get("sources", [])

    @staticmethod
    def extract_platform_names(sources: List[Dict[str, Any]]) -> List[str]:
        names = set()
        for s in sources:
            name = s.get("name") or s.get("source_name")
            if name:
                names.add(name)
        return sorted(names)


@dataclass
class MovieResult:
    title: str
    year: Optional[int]
    rating: float
    is_series: bool
    poster_url: Optional[str]
    overview: str
    tmdb_id: int
    original_language: Optional[str] = None
    platforms: List[str] = None
    imdb_id: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class TMDBRecommender:
    def __init__(
        self,
        tmdb_client: Optional[TMDBClient] = None,
        watchmode_client: Optional[WatchmodeClient] = None,
        platform_region: Optional[str] = "IN",
    ):
        self.tmdb = tmdb_client or TMDBClient()
        self.watchmode = watchmode_client or WatchmodeClient()
        self.platform_region = platform_region
        self.GENRE_IDS = {
            "horror": 27,
            "romance": 10749,
            "comedy": 35,
            "thriller": 53,
            "action": 28,
            "drama": 18,
            "animation": 16,
        }
        self.LANG_CODES = {
            "english": "en",
            "eng": "en",
            "hindi": "hi",
            "hindhi": "hi",
            "telugu": "te",
            "tamil": "ta",
            "malayalam": "ml",
            "malyalam": "ml",
            "kannada": "kn",
            "korean": "ko",
            "japanese": "ja",
        }
        self.INDIA_KEYWORDS = {"indian", "bollywood", "tollywood", "kollywood"}
        self.QUALITY_WORDS = {
            "best", "top", "highly rated", "top rated", "must watch"
        }

    def _detect_language_code(self, text: str) -> Optional[str]:
        t = text.lower()
        for k, code in self.LANG_CODES.items():
            if k in t:
                return code
        return None

    def _detect_indian(self, text: str) -> bool:
        t = text.lower()
        return any(k in t for k in self.INDIA_KEYWORDS)

    def _detect_genre_key(self, text: str) -> Optional[str]:
        t = text.lower()
        if "anime" in t or "animation" in t or "cartoon" in t:
            return "animation"
        if "rom-com" in t or "rom com" in t:
            return "romance"
        if "divine" in t or "devotional" in t or "mytholog" in t:
            return "drama"
        if "horror" in t or "scary" in t:
            return "horror"
        if "thriller" in t or "suspense" in t:
            return "thriller"
        if "comedy" in t or "funny" in t:
            return "comedy"
        if "action" in t:
            return "action"
        if "romance" in t or "romantic" in t or "love" in t:
            return "romance"
        if "drama" in t:
            return "drama"
        return None

    def _is_series_request(self, text: str) -> bool:
        t = text.lower()
        return any(word in t for word in ["series", "web series", "tv show", "kdrama", "drama"])

    def _is_upcoming_request(self, text: str) -> bool:
        t = text.lower()
        return "upcoming" in t or "coming soon" in t

    def _is_popular_request(self, text: str) -> bool:
        t = text.lower()
        return "popular" in t or "trending" in t

    def _is_quality_request(self, text: str) -> bool:
        t = text.lower()
        return any(word in t for word in self.QUALITY_WORDS)

    def _extract_similar_title(self, text: str) -> Optional[str]:
        t = text.lower()
        m = re.search(r"(movies|films)\s+like\s+(.+)", t)
        if m:
            return m.group(2).strip()
        m = re.search(r"like\s+(.+)", t)
        if m:
            return m.group(1).strip()
        m = re.search(r"similar to\s+(.+)", t)
        if m:
            return m.group(1).strip()
        return None

    def recommend(self, query: str, top_n: int = 10) -> List[MovieResult]:
        q = query.strip()
        q_lower = q.lower()
        similar_title = self._extract_similar_title(q_lower)
        if similar_title:
            return self._recommend_similar_movies(similar_title, top_n)
        language_code = self._detect_language_code(q_lower)
        genre_key = self._detect_genre_key(q_lower)
        is_series = self._is_series_request(q_lower)
        is_upcoming = self._is_upcoming_request(q_lower)
        is_popular = self._is_popular_request(q_lower)
        is_quality = self._is_quality_request(q_lower)
        is_indian = self._detect_indian(q_lower)
        if is_upcoming:
            return self._recommend_upcoming_movies(
                language_code=language_code,
                genre_key=genre_key,
                top_n=top_n,
                is_indian=is_indian,
            )
        if is_popular and is_series:
            return self._recommend_popular_series(
                language_code=language_code,
                genre_key=genre_key,
                top_n=top_n,
            )
        return self._discover_general(
            is_series=is_series,
            language_code=language_code,
            genre_key=genre_key,
            is_quality=is_quality,
            is_indian=is_indian,
            top_n=top_n,
        )

    def _recommend_similar_movies(self, title: str, top_n: int) -> List[MovieResult]:
        print(f"[INFO] Similar-movie mode for: {title}")
        search_data = self.tmdb.search_movie(title)
        results = search_data.get("results", [])
        if not results:
            print("[WARN] No base movie found on TMDB for similar search.")
            return []
        base = results[0]
        base_id = base["id"]
        sim_data = self.tmdb.similar_movies(base_id)
        sim_results = sim_data.get("results", [])[:top_n]
        return [self._tmdb_movie_to_result(r) for r in sim_results]

    def _recommend_upcoming_movies(
        self,
        language_code: Optional[str],
        genre_key: Optional[str],
        top_n: int,
        is_indian: bool,
    ) -> List[MovieResult]:
        print("[INFO] Upcoming-movies mode")
        lang_for_call = "en-US"
        region = None
        orig_lang = None
        if language_code:
            orig_lang = language_code
        if is_indian:
            region = "IN"
        data = self.tmdb.upcoming_movies(language=lang_for_call, region=region)
        items = data.get("results", [])
        genre_id = self.GENRE_IDS.get(genre_key) if genre_key else None
        filtered = []
        for r in items:
            if orig_lang and r.get("original_language") != orig_lang:
                continue
            if genre_id and genre_id not in r.get("genre_ids", []):
                continue
            filtered.append(r)
        if not filtered:
            filtered = items
        return [self._tmdb_movie_to_result(r) for r in filtered[:top_n]]

    def _recommend_popular_series(
        self,
        language_code: Optional[str],
        genre_key: Optional[str],
        top_n: int,
    ) -> List[MovieResult]:
        print("[INFO] Popular-series mode")
        lang_for_call = "en-US"
        data = self.tmdb.popular_tv(language=lang_for_call)
        items = data.get("results", [])
        genre_id = self.GENRE_IDS.get(genre_key) if genre_key else None
        filtered = []
        for r in items:
            if language_code and r.get("original_language") != language_code:
                continue
            if genre_id and genre_id not in r.get("genre_ids", []):
                continue
            filtered.append(r)
        if not filtered:
            filtered = items
        return [self._tmdb_tv_to_result(r) for r in filtered[:top_n]]

    def _discover_general(
        self,
        is_series: bool,
        language_code: Optional[str],
        genre_key: Optional[str],
        is_quality: bool,
        is_indian: bool,
        top_n: int,
    ) -> List[MovieResult]:
        media_type = "tv" if is_series else "movie"
        genre_id = self.GENRE_IDS.get(genre_key) if genre_key else None
        sort_by = "vote_average.desc" if is_quality else "popularity.desc"
        vote_avg = 7.0 if is_quality else None
        vote_count = 100 if is_quality else 50
        orig_lang = language_code
        origin_country = "IN" if is_indian else None
        data = self.tmdb.discover(
            media_type=media_type,
            sort_by=sort_by,
            language="en-US",
            with_genres=str(genre_id) if genre_id else None,
            with_original_language=orig_lang,
            with_origin_country=origin_country,
            vote_average_gte=vote_avg,
            vote_count_gte=vote_count,
            page=1,
        )
        items = data.get("results", [])
        results = (
            [self._tmdb_tv_to_result(r) for r in items[:top_n]]
            if is_series
            else [self._tmdb_movie_to_result(r) for r in items[:top_n]]
        )
        if results:
            return results
        print("[INFO] No strict results. Relaxing filters...")
        data2 = self.tmdb.discover(
            media_type=media_type,
            sort_by="popularity.desc",
            language="en-US",
            with_genres=str(genre_id) if genre_id else None,
            with_original_language=orig_lang,
            with_origin_country=origin_country,
            vote_average_gte=None,
            vote_count_gte=20,
            page=1,
        )
        items2 = data2.get("results", [])
        results2 = (
            [self._tmdb_tv_to_result(r) for r in items2[:top_n]]
            if is_series
            else [self._tmdb_movie_to_result(r) for r in items2[:top_n]]
        )
        return results2

    def _get_platforms_for_imdb(self, imdb_id: Optional[str]) -> (List[str], Optional[str]):
        if not imdb_id:
            return [], None
        try:
            title_id = self.watchmode.search_by_imdb(imdb_id)
            if not title_id:
                return [], imdb_id
            sources = self.watchmode.get_sources(title_id, regions=self.platform_region)
            platforms = self.watchmode.extract_platform_names(sources)
            return platforms, imdb_id
        except Exception:
            return [], imdb_id

    def _tmdb_movie_to_result(self, r: Dict[str, Any]) -> MovieResult:
        title = r.get("title") or r.get("original_title") or "Unknown"
        release_date = r.get("release_date") or ""
        year = None
        if release_date and len(release_date) >= 4:
            try:
                year = int(release_date[:4])
            except Exception:
                year = None
        rating = float(r.get("vote_average") or 0.0)
        poster_path = r.get("poster_path")
        poster_url = f"{self.tmdb.IMAGE_BASE}{poster_path}" if poster_path else None
        overview = r.get("overview") or ""
        original_language = r.get("original_language")
        imdb_id = None
        try:
            ext = self.tmdb.movie_external_ids(r["id"])
            imdb_id = ext.get("imdb_id")
        except Exception:
            imdb_id = None
        platforms, imdb_id = self._get_platforms_for_imdb(imdb_id)
        return MovieResult(
            title=title,
            year=year,
            rating=rating,
            is_series=False,
            poster_url=poster_url,
            overview=overview,
            tmdb_id=r.get("id"),
            original_language=original_language,
            platforms=platforms,
            imdb_id=imdb_id,
        )

    def _tmdb_tv_to_result(self, r: Dict[str, Any]) -> MovieResult:
        title = r.get("name") or r.get("original_name") or "Unknown"
        first_air = r.get("first_air_date") or ""
        year = None
        if first_air and len(first_air) >= 4:
            try:
                year = int(first_air[:4])
            except Exception:
                year = None
        rating = float(r.get("vote_average") or 0.0)
        poster_path = r.get("poster_path")
        poster_url = f"{self.tmdb.IMAGE_BASE}{poster_path}" if poster_path else None
        overview = r.get("overview") or ""
        original_language = r.get("original_language")
        imdb_id = None
        try:
            ext = self.tmdb.tv_external_ids(r["id"])
            imdb_id = ext.get("imdb_id")
        except Exception:
            imdb_id = None
        platforms, imdb_id = self._get_platforms_for_imdb(imdb_id)
        return MovieResult(
            title=title,
            year=year,
            rating=rating,
            is_series=True,
            poster_url=poster_url,
            overview=overview,
            tmdb_id=r.get("id"),
            original_language=original_language,
            platforms=platforms,
            imdb_id=imdb_id,
        )


recommender = TMDBRecommender()


@app.route("/", methods=["GET"])
def health():
    return jsonify({"status": "ok", "message": "TMDB + Watchmode movie recommender running"})


@app.route("/recommend", methods=["POST"])
def recommend_endpoint():
    data = request.get_json() or {}
    query = data.get("query", "").strip()
    if not query:
        return jsonify({"error": "query is required"}), 400
    try:
        top_n = int(data.get("top_n", 10))
    except ValueError:
        top_n = 10
    movies = recommender.recommend(query=query, top_n=top_n)
    return jsonify({"results": [m.to_dict() for m in movies]})


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
