# Google Places business finder

This small tool uses the Google Places API to find businesses by city, state, and business type, then gathers place details and does a lightweight analysis of each company's website (if present). Results are saved to JSON.

Important notes
- Always use the official Google Places API — do not scrape Google Maps HTML.
- Respect API quotas and terms of service: https://developers.google.com/maps/terms

Getting started

1. Create a Google Cloud project and enable the Places API (Places API / Maps Platform). Get an API key and optionally restrict it to your IP or referer.

2. Install dependencies (recommended in a venv). PowerShell example:

```powershell
python -m venv .venv; .\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

3. Run the script (set API key first):

```powershell
$env:GOOGLE_API_KEY = 'your_api_key_here'
python scrape_google_places.py --city "Austin" --state "TX" --type "plumber" --max-results 100 --output austin_plumbers.json
```

What the script does
- Uses a text search query like "plumber in Austin, TX" via the Places Text Search API.
- Fetches Place Details (website, phone, address, ratings).
- If a website is present, the script fetches the site and checks for:
  - Reachability (HTTP 200)
  - Presence of Google Analytics (approximate indicator of tracking)
  - Common CMS indicators (WordPress, Shopify, Wix, Squarespace)
  - Last-Modified header and page size hints to approximate recency/outdatedness

Limitations & Next steps
- Traffic estimates require third-party services (SimilarWeb, Semrush, Ahrefs) which are typically paid; integrate those APIs if you need accurate traffic numbers.
- The "outdated" and "low traffic" heuristics here are simple indicators — manual review or third-party metrics are recommended.
- Respect rate limits: the Places API paginates results with `next_page_token`; the script waits between paginated requests but you may need to tune delays or quotas.

If you'd like, I can:
- Add SimilarWeb integration (requires API key)
- Add CSV export or deduplication logic
- Add concurrency for website checks with rate-limiting
