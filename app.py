import requests
import os
from dataclasses import dataclass, asdict
from typing import List, Dict, Any, Optional

# >>> ADDED: Flask imports
from flask import Flask, request, jsonify
from flask_cors import CORS

# ================== CONFIG ==================

WATCHMODE_API_KEY = os.environ.get("WATCHMODE_API_KEY", "QA8wJblJ4iPwW32jOn4pWW0uKLYvOGW1S1eKFIEw")
OMDB_API_KEY = os.environ.get("OMDB_API_KEY", "d2b1f22b")
TMDB_API_KEY = os.environ.get("TMDB_API_KEY", "d17c3dcdb19db2d371180492760ef3cb")

# Optional: overrides for specific demo movies/series (custom display)
OVERRIDE_MOVIES: Dict[str, Dict[str, Any]] = {
    # you can add overrides here if needed
}

# ================== WATCHMODE CLIENT ==================

class WatchmodeClient:
    """
    Minimal Watchmode client.
    Docs: https://api.watchmode.com/docs
    """

    BASE_URL = "https://api.watchmode.com/v1"

    def __init__(self, api_key: Optional[str] = None):
        self.api_key = api_key or WATCHMODE_API_KEY
        if not self.api_key:
            raise ValueError("WATCHMODE_API_KEY not set")

    def _get(self, path: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        url = f"{self.BASE_URL}{path}"
        params = params or {}
        params["apiKey"] = self.api_key
        r = requests.get(url, params=params, timeout=20)
        r.raise_for_status()
        return r.json()

    def list_titles(
        self,
        types: str = "movie,tv_series",
        limit: int = 80,
        page: int = 1,
        sort_by: str = "popularity_desc",
        regions: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        List high-rated titles.
        - If regions is None, we don't send 'regions' param (global).
        - types: "movie", "tv_series", or "movie,tv_series".
        """
        params: Dict[str, Any] = {
            "types": types,
            "sort_by": sort_by,
            "page": page,
            "limit": limit,
        }
        if regions:
            params["regions"] = regions
        return self._get("/list-titles/", params=params)

    def get_title_sources(
        self,
        title_id: int,
        regions: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """
        Get streaming sources.
        - If regions is None, don't filter by region (all available sources).
        """
        params: Dict[str, Any] = {}
        if regions:
            params["regions"] = regions
        data = self._get(f"/title/{title_id}/sources", params=params)
        return data if isinstance(data, list) else data.get("sources", [])


# ================== OMDb CLIENT ==================

class OMDbClient:
    """
    Simple OMDb client.
    Docs: https://www.omdbapi.com/
    """

    BASE_URL = "http://www.omdbapi.com/"

    def __init__(self, api_key: Optional[str] = None):
        self.api_key = api_key or OMDB_API_KEY
        if not self.api_key:
            raise ValueError("OMDB_API_KEY not set")

    def get_by_imdb_id(self, imdb_id: str) -> Optional[Dict[str, Any]]:
        params = {
            "apikey": self.api_key,
            "i": imdb_id,
            "plot": "short",
            "r": "json",
        }
        r = requests.get(self.BASE_URL, params=params, timeout=20)
        r.raise_for_status()
        data = r.json()
        if data.get("Response") == "True":
            return data
        return None


# ================== TMDB CLIENT (for posters) ==================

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

    def search(self, title: str, year: Optional[int], is_series: bool) -> Optional[str]:
        """
        Search TMDB by title (+ optional year) and return poster URL if found.
        """
        if not title:
            return None

        path = "/search/tv" if is_series else "/search/movie"
        params: Dict[str, Any] = {
            "query": title,
            "include_adult": False,
            "page": 1,
        }
        if year:
            params["first_air_date_year" if is_series else "year"] = year

        try:
            data = self._get(path, params=params)
        except Exception:
            return None

        results = data.get("results", [])
        if not results:
            return None

        poster_path = results[0].get("poster_path")
        if not poster_path:
            return None

        return f"{self.IMAGE_BASE}{poster_path}"


# ================== DATA CLASS ==================

@dataclass
class MovieResult:
    title: str
    year: Optional[int]
    imdb_rating: float
    platforms: List[str]
    languages: List[str]
    genres: List[str]
    countries: List[str]   # country of origin (India, USA, etc.)
    is_series: bool        # True = series, False = movie
    poster_url: Optional[str] = None  # poster URL from TMDB

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


# ================== RECOMMENDER ==================

class MovieRecommender:
    """
    Natural-language → genre + language + type (+ optional Indian flag)
    Uses:
      - Watchmode list_titles() to get movies+series (no default region)
      - OMDb for IMDb rating + genres + languages + country
      - Watchmode title_sources() for OTT platforms
      - TMDB for posters (new)
    """

    # Query word → logical genre word (to match in OMDb Genre)
    GENRE_KEYWORDS = {
        "horror": "horror",
        "scary": "horror",
        "love": "romance",
        "romantic": "romance",
        "romance": "romance",
        "comedy": "comedy",
        "funny": "comedy",
        "thriller": "thriller",
        "action": "action",
        "sci fi": "sci-fi",
        "sci-fi": "sci-fi",
        "drama": "drama",
    }

    # Query word → language name (as in OMDb Language)
    LANGUAGE_KEYWORDS = {
        "english": "english",
        "eng": "english",
        "hindi": "hindi",
        "hindhi": "hindi",   # typo support
        "telugu": "telugu",
        "tamil": "tamil",
        "malayalam": "malayalam",
        "kannada": "kannada",
        "korean": "korean",
        "japanese": "japanese",
    }

    QUALITY_KEYWORDS = {
        "best",
        "top",
        "highly rated",
        "high rating",
        "good rating",
        "must watch",
    }

    INDIA_KEYWORDS = {
        "indian",
        "india",
        "bollywood",
        "tollywood",
        "kollywood",
    }

    def __init__(
        self,
        watchmode_client: Optional[WatchmodeClient] = None,
        omdb_client: Optional[OMDbClient] = None,
        tmdb_client: Optional[TMDBClient] = None,
    ):
        self.watchmode = watchmode_client or WatchmodeClient()
        self.omdb = omdb_client or OMDbClient()
        self.tmdb = tmdb_client or TMDBClient()

    # ---------- 1) PARSE QUERY TEXT ----------

    def parse_query(self, text: str) -> Dict[str, Any]:
        text_lower = text.lower()

        # genre
        wanted_genre: Optional[str] = None
        for key, val in self.GENRE_KEYWORDS.items():
            if key in text_lower:
                wanted_genre = val
                break

        # language
        wanted_language: Optional[str] = None
        for key, val in self.LANGUAGE_KEYWORDS.items():
            if key in text_lower:
                wanted_language = val
                break

        # rating
        min_imdb_rating: float = 0.0
        if any(k in text_lower for k in self.QUALITY_KEYWORDS):
            min_imdb_rating = 7.0

        # Indian-only?
        want_indian_only = any(k in text_lower for k in self.INDIA_KEYWORDS)

        # type: movie / series / both
        types = "movie,tv_series"
        if "series" in text_lower or "web series" in text_lower or "tv show" in text_lower:
            types = "tv_series,tv_miniseries"
        elif "movie" in text_lower or "film" in text_lower:
            types = "movie"

        return {
            "genre": wanted_genre,
            "language": wanted_language,
            "min_imdb_rating": min_imdb_rating,
            "indian_only": want_indian_only,
            "types": types,
        }

    # ---------- 2) MAIN RECOMMEND FUNCTION ----------

    def recommend(
        self,
        query: str,
        top_n: int = 10,
        region_for_platforms: Optional[str] = None,
    ) -> List[MovieResult]:
        """
        - Does NOT restrict by any country/region when selecting titles.
        - If region_for_platforms is set (like "IN"), we filter OTT sources for that.
          If None, we collect all available sources from Watchmode.
        """
        parsed = self.parse_query(query)
        wanted_genre = parsed["genre"]
        wanted_language = parsed["language"]
        min_imdb_rating = parsed["min_imdb_rating"]
        indian_only = parsed["indian_only"]
        types = parsed["types"]

        # 1) Get high-rated titles globally (no 'regions' parameter)
        wm_data = self.watchmode.list_titles(
            types=types,
            limit=100,
            page=1,
            sort_by="popularity_desc",
            regions=None,
        )

        wm_titles = wm_data.get("titles") or wm_data.get("results") or []
        results: List[MovieResult] = []

        for item in wm_titles:
            wm_id = item.get("id")
            wm_title = item.get("title") or ""
            wm_year = item.get("year")
            imdb_id = item.get("imdb_id")
            wm_type = item.get("type")

            if not wm_id or not imdb_id or not wm_title:
                continue

            # 2) OMDb enrichment
            omdb_data = self.omdb.get_by_imdb_id(imdb_id)
            if not omdb_data:
                continue

            title = omdb_data.get("Title") or wm_title
            year_str = omdb_data.get("Year") or (str(wm_year) if wm_year else "")
            try:
                year = int(year_str) if year_str.isdigit() else wm_year
            except Exception:
                year = wm_year

            imdb_rating_str = omdb_data.get("imdbRating", "0.0")
            try:
                imdb_rating = float(imdb_rating_str) if imdb_rating_str != "N/A" else 0.0
            except Exception:
                imdb_rating = 0.0

            genre_str = omdb_data.get("Genre", "")
            language_str = omdb_data.get("Language", "")
            country_str = omdb_data.get("Country", "")

            genres = [g.strip() for g in genre_str.split(",") if g.strip()]
            languages = [l.strip() for l in language_str.split(",") if l.strip()]
            countries = [c.strip() for c in country_str.split(",") if c.strip()]

            # 3) Filters

            if wanted_genre:
                if not any(wanted_genre.lower() in g.lower() for g in genres):
                    continue

            if wanted_language:
                if not any(wanted_language.lower() in l.lower() for l in languages):
                    continue

            if imdb_rating < min_imdb_rating:
                continue

            if indian_only:
                if not any("india" in c.lower() for c in countries):
                    continue

            # 4) Platforms from Watchmode
            sources_data = self.watchmode.get_title_sources(
                wm_id,
                regions=region_for_platforms,
            )
            platforms = self._extract_platform_names(sources_data)

            movie = MovieResult(
                title=title,
                year=year,
                imdb_rating=imdb_rating,
                platforms=platforms,
                languages=languages,
                genres=genres,
                countries=countries,
                is_series=(wm_type != "movie"),
            )

            movie = self._apply_overrides(movie)

            # poster from TMDB
            try:
                poster = self.tmdb.search(movie.title, movie.year, movie.is_series)
            except Exception:
                poster = None
            movie.poster_url = poster

            results.append(movie)

            if len(results) >= top_n:
                break

        return results

    # ---------- 3) HELPERS ----------

    @staticmethod
    def _extract_platform_names(sources: List[Dict[str, Any]]) -> List[str]:
        names = set()
        for s in sources:
            name = s.get("name") or s.get("source_name")
            if name:
                names.add(name)
        return sorted(names)

    @staticmethod
    def _apply_overrides(movie: MovieResult) -> MovieResult:
        key = movie.title.lower().strip()
        if key in OVERRIDE_MOVIES:
            o = OVERRIDE_MOVIES[key]
            movie.title = o.get("display_title", movie.title)
            movie.year = o.get("year", movie.year)
            movie.imdb_rating = o.get("imdb_rating", movie.imdb_rating)
            movie.platforms = o.get("platforms", movie.platforms)
        return movie


# ================== PRINT HELPER (for local testing) ==================

def pretty_print_movies(movies: List[MovieResult]) -> None:
    if not movies:
        print("No movies found for this query.")
        return

    for m in movies:
        kind = "Series" if m.is_series else "Film"
        name_line = f"name   : {m.title}"
        if m.year:
            name_line += f" ({m.year})"
        print(name_line)
        print(f"type   : {kind}")
        print(f"rating : {m.imdb_rating}")
        if m.platforms:
            print("available in :", ", ".join(m.platforms))
        else:
            print("available in : N/A")
        if m.poster_url:
            print(f"poster : {m.poster_url}")
        print("-" * 40)


# ================== FLASK API ==================

app = Flask(__name__)
CORS(app)

# single global recommender for API
recommender = MovieRecommender()


@app.route("/", methods=["GET"])
def health():
    return jsonify({
        "status": "ok",
        "message": "Movie recommender API running"
    })


@app.route("/recommend", methods=["POST"])
def recommend_endpoint():
    data = request.get_json() or {}

    query = data.get("query", "").strip()
    if not query:
        return jsonify({"error": "query is required"}), 400

    # optional top_n
    try:
        top_n = int(data.get("top_n", 10))
    except ValueError:
        top_n = 10

    region_for_platforms = data.get("region_for_platforms")  # e.g. "IN"

    movies = recommender.recommend(
        query=query,
        top_n=top_n,
        region_for_platforms=region_for_platforms,
    )

    return jsonify({
        "results": [m.to_dict() for m in movies]
    })


if __name__ == "__main__":
    # OMDb key test (already safe with try/except)
    print("Testing OMDb API key...")
    omdb = OMDbClient()
    test_imdb_id = "tt0111161"  # The Shawshank Redemption

    try:
        movie_data = omdb.get_by_imdb_id(test_imdb_id)
        if movie_data:
            print(f"OMDb API key is valid. Test movie: {movie_data.get('Title')} ({movie_data.get('Year')})")
        else:
            print("OMDb API key might be invalid or there was an issue fetching data.")
    except Exception as e:
        print(f"Error testing OMDb API key: {e}")
        print("Please ensure your OMDb API key is correct and active.")

    # >>> ONLY CHANGE: wrap sample recommender test in try/except
    print("\nSample recommender test:")
    try:
        sample_movies = recommender.recommend("i need best horror series in english", top_n=5)
        pretty_print_movies(sample_movies)
    except Exception as e:
        print(f"Error running sample recommender test: {e}")

    # run Flask server
    app.run(host="0.0.0.0", port=5000, debug=True)
