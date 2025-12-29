# #!/usr/bin/env python3
# """scrape_google_places.py

# Uses the Google Places API (via `googlemaps` client) to find businesses by
# city/state and company type. Saves results to JSON and does a lightweight
# website analysis to flag missing or possibly outdated sites.

# Usage:
#   - Set `GOOGLE_API_KEY` env var or pass `--api-key`.
#   - Example: `python scrape_google_places.py --city "Austin" --state "TX" --type "plumber" --max-results 100`

# Note: This uses the official Google Places API — do not attempt to scrape
# Google Maps HTML directly. Follow Google's terms of service and API quotas.
# """
# import argparse
# import json
# import os
# import time
# from datetime import datetime
# from typing import List, Dict, Optional

# import requests
# from bs4 import BeautifulSoup
# import googlemaps


# def parse_args():
#     p = argparse.ArgumentParser(description="Search Google Places for businesses and analyze websites.")
#     p.add_argument("--city", required=False)
#     p.add_argument("--state", required=False)
#     p.add_argument("--type", required=False, help="Business type (e.g., 'plumber', 'restaurant')")
#     p.add_argument("--interactive", action="store_true", help="Run in interactive prompt mode to enter multiple cities/types")
#     p.add_argument("--source", choices=["google", "osm"], default="osm", help="Data source: 'google' or 'osm' (Overpass). Defaults to 'osm' to avoid Google API use unless explicitly requested.")
#     p.add_argument("--api-key", help="Google API key (or set environment variable GOOGLE_API_KEY)")
#     p.add_argument("--max-results", type=int, default=100, help="Maximum number of place results to retrieve")
#     p.add_argument("--output", default=None, help="Output JSON file (default: <city>_<state>_<type>_<source>.json)")
#     p.add_argument("--no-prompt", action="store_true", help="If set, do not prompt on existing output files; create a timestamped file instead")
#     p.add_argument("--aggregate", action="store_true", help="Merge results into a single aggregate JSON file keyed by city")
#     p.add_argument("--aggregate-file", default=None, help="Path to aggregate JSON file (default: aggregated_results.json in project folder)")
#     p.add_argument("--delay", type=float, default=2.0, help="Delay between paginated requests (s)")
#     p.add_argument("--no-ai", action="store_true", help="Disable OpenAI assessment (AI is enabled by default)")
#     p.add_argument("--openai-key", default=None, help="OpenAI API key (or set OPENAI_API_KEY env var)")
#     p.add_argument("--ai-model", default="gpt-4o-mini", help="OpenAI model to use for assessment (default: gpt-4o-mini)")
#     p.add_argument("--ai-delay", type=float, default=1.0, help="Delay between calls to the AI to avoid rate limits (s)")
#     return p.parse_args()


# def build_client(api_key: str):
#     return googlemaps.Client(key=api_key)


# def build_overpass_query(city: str, state: str, business_type: str) -> str:
#     # This function builds an Overpass QL string. If a bbox is supplied to
#     # overpass_search we'll build a bbox-based query there instead. Here we
#     # keep the area-based query for fallback compatibility.
#     safe_type = (business_type or '').replace('"', '')
#     base = f'[out:json][timeout:60];\narea["name"="{city}"]["boundary"="administrative"]->.searchArea;\n(\n  node(area.searchArea)["shop"];\n  way(area.searchArea)["shop"];\n  node(area.searchArea)["amenity"];\n  way(area.searchArea)["amenity"];\n  node(area.searchArea)["office"];\n  way(area.searchArea)["office"];\n  node(area.searchArea)["craft"];\n  way(area.searchArea)["craft"];\n  node(area.searchArea)["tourism"];\n  way(area.searchArea)["tourism"];\n'
#     if safe_type and safe_type.lower() != 'all':
#         base += f'  node(area.searchArea)["name"~"{safe_type}",i];\n  way(area.searchArea)["name"~"{safe_type}",i];\n'
#     base += ')\nout center tags;'
#     return base


# def overpass_search(city: str, state: str, business_type: str, timeout: int = 60) -> List[Dict]:
#     # Try to geocode the city/state into a bounding box using Nominatim.
#     def geocode_city_state(city: str, state: str) -> Optional[tuple]:
#         try:
#             nom_url = "https://nominatim.openstreetmap.org/search"
#             params = {"city": city, "state": state, "format": "json", "limit": 1}
#             headers = {"User-Agent": "WebsiteFinder/1.0 (github.com)"}
#             r = requests.get(nom_url, params=params, headers=headers, timeout=10)
#             r.raise_for_status()
#             data = r.json()
#             if not data:
#                 return None
#             item = data[0]
#             bb = item.get("boundingbox")
#             # boundingbox is [south, north, west, east]
#             south = float(bb[0])
#             north = float(bb[1])
#             west = float(bb[2])
#             east = float(bb[3])
#             return (south, west, north, east)
#         except Exception:
#             return None

#     bbox = geocode_city_state(city, state)
#     url = "https://overpass-api.de/api/interpreter"
#     headers = {"User-Agent": "WebsiteFinder/1.0 (github.com)"}

#     if bbox:
#         south, west, north, east = bbox
#         safe_type = (business_type or '').replace('"', '')
#         q_parts = [f'[out:json][timeout:60];', '(',]
#         # search nodes/ways/rels in bbox with common business keys
#         keys = ["shop", "amenity", "office", "craft", "tourism"]
#         for k in keys:
#             q_parts.append(f'  node({south},{west},{north},{east})["{k}"];')
#             q_parts.append(f'  way({south},{west},{north},{east})["{k}"];')
#             q_parts.append(f'  relation({south},{west},{north},{east})["{k}"];')
#         if safe_type and safe_type.lower() != 'all':
#             q_parts.append(f'  node({south},{west},{north},{east})["name"~"{safe_type}",i];')
#             q_parts.append(f'  way({south},{west},{north},{east})["name"~"{safe_type}",i];')
#             q_parts.append(f'  relation({south},{west},{north},{east})["name"~"{safe_type}",i];')
#         q_parts.append(');')
#         q_parts.append('out center tags;')
#         q = "\n".join(q_parts)
#     else:
#         # fallback to area-based query
#         q = build_overpass_query(city, state, business_type)

#     try:
#         r = requests.post(url, data={"data": q}, headers=headers, timeout=timeout)
#         r.raise_for_status()
#         data = r.json()
#         elements = data.get("elements", [])
#         results = []
#         for el in elements:
#             tags = el.get("tags", {})
#             name = tags.get("name")
#             website = tags.get("website") or tags.get("contact:website")
#             phone = tags.get("phone") or tags.get("contact:phone")
#             addr = {
#                 "street": tags.get("addr:street"),
#                 "housenumber": tags.get("addr:housenumber"),
#                 "city": tags.get("addr:city"),
#                 "state": tags.get("addr:state"),
#                 "postcode": tags.get("addr:postcode"),
#             }
#             lat = el.get("lat")
#             lon = el.get("lon")
#             center = el.get("center")
#             if not lat and center:
#                 lat = center.get("lat")
#                 lon = center.get("lon")

#             results.append({
#                 "osm_type": el.get("type"),
#                 "osm_id": el.get("id"),
#                 "name": name,
#                 "website": website,
#                 "phone": phone,
#                 "tags": tags,
#                 "address": addr,
#                 "lat": lat,
#                 "lon": lon,
#             })
#         return results
#     except Exception as e:
#         # helpful debug: print query on failure
#         print(f"Overpass query failed: {e}")
#         if 'q' in locals():
#             print("Overpass QL (truncated):", q[:1000])
#         return []


# def places_text_search(client, query: str, max_results: int = 100, delay: float = 2.0) -> List[Dict]:
#     results = []
#     page_token = None
#     while len(results) < max_results:
#         if page_token:
#             # Need to wait before requesting next_page_token according to API docs
#             time.sleep(delay)
#             resp = client.places(query=query, page_token=page_token)
#         else:
#             resp = client.places(query=query)

#         batch = resp.get("results", [])
#         results.extend(batch)

#         page_token = resp.get("next_page_token")
#         if not page_token:
#             break

#     return results[:max_results]


# def fetch_place_details(client, place_id: str) -> Dict:
#     fields = [
#         "name",
#         "formatted_address",
#         "formatted_phone_number",
#         "website",
#         "rating",
#         "user_ratings_total",
#         "place_id",
#         "types",
#         "url",
#     ]
#     try:
#         return client.place(place_id=place_id, fields=fields).get("result", {})
#     except Exception:
#         return {}


# def is_valid_website(url: Optional[str]) -> bool:
#     """Return True if the provided website value looks like a usable URL.

#     Treat common placeholder values ("none", "n/a", "null", "#", empty)
#     as invalid to avoid wasting HTTP requests on them.
#     """
#     if not url:
#         return False
#     if not isinstance(url, str):
#         return False
#     u = url.strip()
#     if not u:
#         return False
#     low = u.lower()
#     if low in ("none", "null", "n/a", "na", "#"):
#         return False
#     # Basic heuristic: must contain a dot or start with http/www
#     if low.startswith("http://") or low.startswith("https://") or low.startswith("www."):
#         return True
#     if "." in low:
#         return True
#     return False


# def analyze_website(url: str, timeout: int = 10) -> Dict:
#     info = {"url": url, "reachable": False, "status_code": None, "last_modified": None, "has_analytics": False, "cms": None, "notes": []}
#     try:
#         # Use a GET because many sites block HEAD or return incomplete headers
#         r = requests.get(url, timeout=timeout, headers={"User-Agent": "Mozilla/5.0 (compatible)"})
#         info["status_code"] = r.status_code
#         if r.status_code == 200:
#             info["reachable"] = True
#             info["last_modified"] = r.headers.get("last-modified")
#             content = r.text.lower()
#             # Detect common analytics trackers
#             if "google-analytics" in content or "gtag('" in content or "gtag(" in content or "analytics.js" in content:
#                 info["has_analytics"] = True

#             # Simple CMS heuristics
#             if "wp-content" in content:
#                 info["cms"] = "WordPress"
#             elif "shopify" in content:
#                 info["cms"] = "Shopify"
#             elif "wix.com" in content or "wixstatic" in content:
#                 info["cms"] = "Wix"
#             elif "squarespace" in content:
#                 info["cms"] = "Squarespace"

#             # Basic outdatedness heuristics
#             if not info["has_analytics"]:
#                 info["notes"].append("No analytics detected — possibly low tracking/traffic")
#             if info["last_modified"] is None:
#                 info["notes"].append("No Last-Modified header — unable to judge recency")
#             # Very small pages may be placeholder / under-construction
#             if len(content) < 1000:
#                 info["notes"].append("Very small HTML size — may be placeholder/outdated")

#     except requests.RequestException as e:
#         info["notes"].append(f"Request failed: {e}")
#     return info


# def call_openai_assess(api_key: str, record: Dict, model: str = "gpt-4o-mini", timeout: int = 15) -> Dict:
#     """Call OpenAI Chat API to assess whether the business needs a website or has a poor website.

#     Returns a parsed dict with keys: include (bool), needs_website (bool), website_quality ("good"|"poor"|"none"), score (0-100), reason (str).
#     On failure returns a conservative default (include=False, reason=error).
#     """
#     if not api_key:
#         return {"include": False, "reason": "No OpenAI API key provided"}

#     system = (
#         "You are an assistant that judges small business web presence. "
#         "Given the business name, address, tags, and any website analysis, decide if the business needs a website or if the existing website is poor. "
#         "Return ONLY valid JSON (no surrounding text) with the following keys: \n"
#         "{\"include\": bool, \"needs_website\": bool, \"website_quality\": \"good\"|\"poor\"|\"none\", \"score\": int(0-100), \"reason\": string}.\n"
#         "Use include=true when the record should be added to the output (needs a website or has a poor website)."
#     )

#     # Build short summary of record
#     summary_parts = []
#     summary_parts.append(f"Name: {record.get('name')}")
#     if record.get('address'):
#         summary_parts.append(f"Address: {record.get('address')}")
#     if record.get('phone'):
#         summary_parts.append(f"Phone: {record.get('phone')}")
#     tags = record.get('tags')
#     if tags:
#         # tags could be dict
#         if isinstance(tags, dict):
#             summary_parts.append("Tags: " + ", ".join([f"{k}={v}" for k, v in list(tags.items())[:10]]))
#         else:
#             summary_parts.append(f"Tags: {str(tags)}")
#     website = record.get('website') or 'None'
#     summary_parts.append(f"Website: {website}")
#     wa = record.get('website_analysis')
#     if wa:
#         # include simple analysis summary
#         summary_parts.append("Website analysis notes: " + ", ".join((wa.get('notes') or [])[:5]))

#     user_msg = (
#         "Decide whether this business needs a website or if its existing website is poor. "
#         "Consider whether the business has an online listing that suffices (social-only), whether site is placeholder/outdated, and if customer-facing functionality is missing.\n\n"
#         "Respond with valid JSON as specified.\n\nRecord:\n" + "\n".join(summary_parts)
#     )

#     url = "https://api.openai.com/v1/chat/completions"
#     headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
#     payload = {
#         "model": model,
#         "messages": [
#             {"role": "system", "content": system},
#             {"role": "user", "content": user_msg},
#         ],
#         "temperature": 0.2,
#         "max_tokens": 300,
#     }
#     try:
#         r = requests.post(url, json=payload, headers=headers, timeout=timeout)
#         r.raise_for_status()
#         j = r.json()
#         content = j.get('choices', [{}])[0].get('message', {}).get('content', '')
#         # Try to parse JSON from content
#         # Content may have surrounding whitespace/newlines
#         content_str = content.strip()
#         # Sometimes models include backticks or explanation; attempt to find first { and last }
#         first = content_str.find('{')
#         last = content_str.rfind('}')
#         if first != -1 and last != -1 and last > first:
#             json_str = content_str[first:last+1]
#         else:
#             json_str = content_str
#         parsed = json.loads(json_str)
#         # Normalize parsed fields
#         out = {
#             'include': bool(parsed.get('include')),
#             'needs_website': bool(parsed.get('needs_website')),
#             'website_quality': parsed.get('website_quality') if parsed.get('website_quality') in ('good', 'poor', 'none') else ('none' if not website or website == 'None' else 'poor'),
#             'score': int(parsed.get('score') or 0),
#             'reason': parsed.get('reason') or ''
#         }
#         return out
#     except Exception as e:
#         return {"include": False, "reason": f"AI error: {e}"}


# def run_query(args):
#     # Build default output filename if not provided
#     if not args.output:
#         safe_city = args.city.replace(' ', '_')
#         safe_state = args.state.replace(' ', '_')
#         safe_type = args.type.replace(' ', '_')
#         args.output = f"{safe_city}_{safe_state}_{safe_type}_{args.source}.json"

#     # If output exists, ask what to do (unless --no-prompt)
#     if os.path.exists(args.output):
#         if args.no_prompt:
#             ts = datetime.now().strftime('%Y%m%d_%H%M%S')
#             base, ext = os.path.splitext(args.output)
#             args.output = f"{base}_{ts}{ext or '.json'}"
#             print(f"Output exists; using timestamped file {args.output}")
#         else:
#             while True:
#                 try:
#                     resp = input(f"Output file '{args.output}' exists. Overwrite (O), create new timestamped file (N), or cancel (C)? [O/N/C]: ").strip().lower()
#                 except (EOFError, KeyboardInterrupt):
#                     print('\nCancelled by user')
#                     return
#                 if resp.startswith('o'):
#                     print(f"Overwriting {args.output}")
#                     break
#                 if resp.startswith('n'):
#                     ts = datetime.now().strftime('%Y%m%d_%H%M%S')
#                     base, ext = os.path.splitext(args.output)
#                     args.output = f"{base}_{ts}{ext or '.json'}"
#                     print(f"Using new file {args.output}")
#                     break
#                 if resp.startswith('c'):
#                     print("Cancelled by user")
#                     return
#                 print("Please answer O, N, or C.")
#     out = []
#     if args.source == "osm":
#         print(f"Searching OSM for: {args.type} in {args.city}, {args.state}")
#         raw_results = overpass_search(args.city, args.state, args.type)
#         print(f"Overpass returned {len(raw_results)} elements")

#         for i, r in enumerate(raw_results, start=1):
#             record = {
#                 "name": r.get("name"),
#                 "osm_type": r.get("osm_type"),
#                 "osm_id": r.get("osm_id"),
#                 "address": r.get("address"),
#                 "phone": r.get("phone"),
#                 "tags": r.get("tags"),
#                 "lat": r.get("lat"),
#                 "lon": r.get("lon"),
#                 "website": r.get("website"),
#             }

#             # Skip entries with no usable name
#             name_val = record.get("name")
#             if not name_val or not isinstance(name_val, str) or not name_val.strip():
#                 print(f"[{i}/{len(raw_results)}] Skipping unnamed entry (osm:{record.get('osm_type')}:{record.get('osm_id')})")
#                 continue

#             has_site = is_valid_website(record.get("website"))
#             ai_key = args.openai_key or os.environ.get("OPENAI_API_KEY")

#             if has_site:
#                 if args.use_ai:
#                     record["website_analysis"] = {"url": record.get("website"), "notes": []}
#                     ai_resp = call_openai_assess(ai_key, record, model=args.ai_model)
#                     record["ai_assessment"] = ai_resp
#                     time.sleep(args.ai_delay)
#                     if ai_resp.get("include"):
#                         out.append(record)
#                         print(f"[{i}/{len(raw_results)}] Included by AI (poor site): {name_val}")
#                     else:
#                         print(f"[{i}/{len(raw_results)}] Skipping '{name_val}' — AI judged site OK or not included")
#                 else:
#                     print(f"[{i}/{len(raw_results)}] Skipping '{name_val}' because it has a website")
#                 continue

#             # No usable site
#             record["website_analysis"] = {"url": None, "reason": "No valid website provided"}
#             if args.use_ai:
#                 ai_resp = call_openai_assess(ai_key, record, model=args.ai_model)
#                 record["ai_assessment"] = ai_resp
#                 time.sleep(args.ai_delay)
#                 if ai_resp.get("include"):
#                     out.append(record)
#                     print(f"[{i}/{len(raw_results)}] Included by AI (needs website): {name_val}")
#                 else:
#                     print(f"[{i}/{len(raw_results)}] Skipping '{name_val}' — AI judged no website needed")
#             else:
#                 out.append(record)
#                 print(f"[{i}/{len(raw_results)}] Included: {record.get('name')} — website: {has_site}")

#     else:
#         api_key = args.api_key or os.environ.get("GOOGLE_API_KEY")
#         if not api_key:
#             print("ERROR: Provide Google API key via --api-key or set GOOGLE_API_KEY environment variable")
#             return

#         client = build_client(api_key)

#         query = f"{args.type} in {args.city}, {args.state}"
#         print(f"Searching Places for: {query}")

#         raw_results = places_text_search(client, query=query, max_results=args.max_results, delay=args.delay)
#         print(f"Found {len(raw_results)} place results (raw)")

#         for i, r in enumerate(raw_results, start=1):
#             place_id = r.get("place_id")
#             if not place_id:
#                 continue
#             details = fetch_place_details(client, place_id)
#             record = {
#                 "name": details.get("name") or r.get("name"),
#                 "place_id": place_id,
#                 "address": details.get("formatted_address") or r.get("vicinity"),
#                 "phone": details.get("formatted_phone_number"),
#                 "types": details.get("types"),
#                 "rating": details.get("rating"),
#                 "user_ratings_total": details.get("user_ratings_total"),
#                 "maps_url": details.get("url"),
#                 "website": details.get("website"),
#             }
#             # Skip entries with no usable name
#             name_val = record.get("name")
#             if not name_val or not isinstance(name_val, str) or not name_val.strip():
#                 print(f"[{i}/{len(raw_results)}] Skipping unnamed place (place_id={place_id})")
#                 continue

#             has_site = is_valid_website(record.get("website"))
#             ai_key = args.openai_key or os.environ.get("OPENAI_API_KEY")

#             if has_site:
#                 if args.use_ai:
#                     record["website_analysis"] = {"url": record.get("website"), "notes": []}
#                     ai_resp = call_openai_assess(ai_key, record, model=args.ai_model)
#                     record["ai_assessment"] = ai_resp
#                     time.sleep(args.ai_delay)
#                     if ai_resp.get("include"):
#                         out.append(record)
#                         print(f"[{i}/{len(raw_results)}] Included by AI (poor site): {name_val}")
#                     else:
#                         print(f"[{i}/{len(raw_results)}] Skipping '{name_val}' — AI judged site OK or not included")
#                 else:
#                     print(f"[{i}/{len(raw_results)}] Skipping '{name_val}' because it has a website")
#                 continue

#             record["website_analysis"] = {"url": None, "reason": "No valid website listed in Place details"}
#             if args.use_ai:
#                 ai_resp = call_openai_assess(ai_key, record, model=args.ai_model)
#                 record["ai_assessment"] = ai_resp
#                 time.sleep(args.ai_delay)
#                 if ai_resp.get("include"):
#                     out.append(record)
#                     print(f"[{i}/{len(raw_results)}] Included by AI (needs website): {name_val}")
#                 else:
#                     print(f"[{i}/{len(raw_results)}] Skipping '{name_val}' — AI judged no website needed")
#             else:
#                 out.append(record)
#                 print(f"[{i}/{len(raw_results)}] Included: {record['name']} — website: {has_site}")

#     with open(args.output, "w", encoding="utf-8") as f:
#         json.dump(out, f, indent=2, ensure_ascii=False)

#     print(f"Saved {len(out)} records to {args.output}")

#     # Optionally merge into aggregate file
#     if args.aggregate:
#         agg_path = args.aggregate_file or os.path.join(os.path.dirname(__file__), '..', 'aggregated_results.json')
#         agg_path = os.path.abspath(agg_path)
#         try:
#             if os.path.exists(agg_path):
#                 with open(agg_path, 'r', encoding='utf-8') as af:
#                     agg = json.load(af)
#             else:
#                 agg = {}
#         except Exception:
#             agg = {}

#         city_key = f"{args.city}_{args.state}".replace(' ', '_')
#         query_key = f"{args.type}_{args.source}".replace(' ', '_')

#         existing_list = []
#         if city_key in agg and query_key in agg[city_key]:
#             existing_list = agg[city_key][query_key].get('records', [])

#         # Build maps by identifier for comparison
#         def make_id(rec):
#             if rec.get('place_id'):
#                 return f"google:{rec.get('place_id')}"
#             if rec.get('osm_type') and rec.get('osm_id'):
#                 return f"osm:{rec.get('osm_type')}:{rec.get('osm_id')}"
#             # fallback
#             return f"name:{rec.get('name') or ''}:{rec.get('website') or ''}"

#         exist_map = {make_id(r): r for r in existing_list}
#         new_map = {make_id(r): r for r in out}

#         added = [v for k, v in new_map.items() if k not in exist_map]
#         updated = []
#         for k, newr in new_map.items():
#             if k in exist_map:
#                 oldr = exist_map[k]
#                 if json.dumps(oldr, sort_keys=True) != json.dumps(newr, sort_keys=True):
#                     updated.append((oldr, newr))

#         # Ensure city structure exists
#         if city_key not in agg:
#             agg[city_key] = {}
#         agg[city_key][query_key] = {
#             'records': out,
#             'last_updated': datetime.utcnow().isoformat() + 'Z',
#             'count': len(out),
#         }

#         # Save aggregate
#         try:
#             with open(agg_path, 'w', encoding='utf-8') as af:
#                 json.dump(agg, af, indent=2, ensure_ascii=False)
#             print(f"Merged results into aggregate file: {agg_path}")
#             print(f"Summary: added={len(added)}, updated={len(updated)}, total={len(out)} for {city_key}/{query_key}")
#             if added:
#                 print("Added sample names:", [r.get('name') for r in added[:10]])
#             if updated:
#                 print("Updated sample names:", [n.get('name') for (_, n) in updated[:10]])
#         except Exception as e:
#             print(f"Failed to write aggregate file: {e}")


# def main():
#     args = parse_args()

#     # AI is enabled by default; allow disabling with --no-ai
#     args.use_ai = not getattr(args, 'no_ai', False)

#     if args.interactive:
#         try:
#             while True:
#                 try:
#                     city = input(f"City [{args.city or ''}]: ").strip() or args.city
#                 except (EOFError, KeyboardInterrupt):
#                     print('\nExiting interactive mode')
#                     break
#                 if not city:
#                     print("City is required.")
#                     continue
#                 state = input(f"State [{args.state or ''}]: ").strip() or args.state
#                 if not state:
#                     print("State is required.")
#                     continue
#                 # Business type is optional; default to 'all' (do not prompt)
#                 btype = args.type or 'all'
#                 source = input(f"Source (google/osm) [{args.source}]: ").strip() or args.source
#                 if source not in ("google", "osm"):
#                     print("Source must be 'google' or 'osm'")
#                     continue
#                 no_prompt_resp = input(f"No-prompt? (y/N) [{ 'Y' if args.no_prompt else 'N' }]: ").strip().lower()
#                 no_prompt = no_prompt_resp.startswith('y')
#                 output = input(f"Output filename (leave empty for default): ").strip() or None

#                 run_args = argparse.Namespace(**{
#                     'city': city,
#                     'state': state,
#                     'type': btype,
#                     'source': source,
#                     'api_key': args.api_key,
#                     'max_results': args.max_results,
#                     'output': output,
#                     'no_prompt': no_prompt,
#                     'delay': args.delay,
#                     'use_ai': args.use_ai,
#                     'openai_key': args.openai_key,
#                     'ai_model': args.ai_model,
#                     'ai_delay': args.ai_delay,
#                     'aggregate': args.aggregate,
#                     'aggregate_file': args.aggregate_file,
#                 })

#                 run_query(run_args)

#                 cont = input("Run another query? (Y/n): ").strip().lower()
#                 if cont.startswith('n'):
#                     print("Exiting interactive mode")
#                     break
#         except KeyboardInterrupt:
#             print('\nExiting interactive mode')
#         return

#     # non-interactive mode: prompt for missing values
#     if not args.city:
#         args.city = input("City: ").strip()
#     if not args.state:
#         args.state = input("State: ").strip()
#     # Ask whether to use AI for this run when prompting for city/state
#     try:
#         ai_prompt = input(f"Use AI? (Y/n) [{'Y' if args.use_ai else 'N'}]: ").strip().lower()
#         if ai_prompt != '':
#             args.use_ai = not ai_prompt.startswith('n')
#     except (EOFError, KeyboardInterrupt):
#         print('\nProceeding with current AI setting')
#     # If business type not provided, default to 'all' and do not prompt
#     if not args.type:
#         args.type = 'all'
#     if not (args.city and args.state and args.type):
#         print("ERROR: City, State, and Business type are required.")
#         return
#     run_query(args)


# if __name__ == "__main__":
#     main()
