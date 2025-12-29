import argparse
import json
import datetime
import os
import time
import requests
from typing import List, Dict, Optional

def parse_args():
    parser = argparse.ArgumentParser(description="Business lookup tool")

    parser.add_argument("--city", type=str, help="City name")
    parser.add_argument("--state", type=str, help="State name")
    parser.add_argument("--type", type=str, help="Business type")
    parser.add_argument("--source", type=str, default="osm", help="Data source: osm")
    parser.add_argument("--max_results", type=int, default=50, help="Maximum number of results")
    parser.add_argument("--output", type=str, help="Output filename")
    parser.add_argument("--delay", type=float, default=0.5, help="Delay between API calls")

    # AI options
    parser.add_argument("--no-ai", action="store_true", help="Disable AI processing")
    parser.add_argument("--openai_key", type=str, help="OpenAI API key")
    parser.add_argument("--ai_model", type=str, default="gpt-4o-mini", help="AI model to use")
    parser.add_argument("--ai_delay", type=float, default=1.0, help="Delay between AI calls")

    return parser.parse_args()

def is_valid_website(url: str) -> bool:
    if not url or not isinstance(url, str):
        return False
    u = url.strip().lower()
    if u in ("none", "null", "n/a", "na", "#", ""):
        return False
    if u.startswith("http://") or u.startswith("https://") or u.startswith("www."):
        return True
    return False

def analyze_website(url: str, timeout: int = 10) -> dict:
    info = {"url": url, "reachable": False, "status_code": None, "last_modified": None, "has_analytics": False, "cms": None, "notes": []}
    try:
        r = requests.get(url, timeout=timeout, headers={"User-Agent": "Mozilla/5.0"})
        info["status_code"] = r.status_code
        if r.status_code == 200:
            info["reachable"] = True
            info["last_modified"] = r.headers.get("last-modified")
            content = r.text.lower()
            # Analytics
            if "google-analytics" in content or "gtag(" in content:
                info["has_analytics"] = True
            # CMS detection
            if "wp-content" in content:
                info["cms"] = "WordPress"
            elif "shopify" in content:
                info["cms"] = "Shopify"
            elif "wix.com" in content:
                info["cms"] = "Wix"
            elif "squarespace" in content:
                info["cms"] = "Squarespace"
            # Page too small
            if len(content) < 1000:
                info["notes"].append("Very small HTML — possible placeholder")
            # No analytics
            if not info["has_analytics"]:
                info["notes"].append("No analytics detected — possibly low traffic")
            if info["last_modified"] is None:
                info["notes"].append("No Last-Modified header — unable to judge recency")
    except requests.RequestException as e:
        info["notes"].append(f"Request failed: {e}")
    return info

def call_openai_assess(api_key: str, record: dict, model: str = "gpt-4o-mini", timeout: int = 15) -> dict:
    if not api_key:
        return {"include": False, "reason": "No OpenAI API key provided"}
    
    system_message = (
        "You are an assistant that evaluates small business websites. "
        "Decide if the business needs a website or if the existing website is poor. "
        "Return ONLY valid JSON with these keys: "
        '{"include": bool, "needs_website": bool, "website_quality": "good"|"poor"|"none", "score": 0-100, "reason": str}.'
    )

    summary = []
    summary.append(f"Name: {record.get('name')}")
    if record.get('address'):
        summary.append(f"Address: {record.get('address')}")
    if record.get('phone'):
        summary.append(f"Phone: {record.get('phone')}")
    if record.get('tags'):
        tags = record['tags']
        if isinstance(tags, dict):
            summary.append("Tags: " + ", ".join([f"{k}={v}" for k, v in list(tags.items())[:10]]))
        else:
            summary.append(f"Tags: {tags}")
    website = record.get('website') or 'None'
    summary.append(f"Website: {website}")
    if record.get('website_analysis'):
        notes = record['website_analysis'].get('notes', [])
        summary.append("Website analysis notes: " + ", ".join(notes[:5]))

    user_message = "Evaluate this business record:\n" + "\n".join(summary)

    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_message},
            {"role": "user", "content": user_message}
        ],
        "temperature": 0.2,
        "max_tokens": 300
    }

    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}

    try:
        response = requests.post("https://api.openai.com/v1/chat/completions",
                                 json=payload, headers=headers, timeout=timeout)
        response.raise_for_status()
        content = response.json()['choices'][0]['message']['content'].strip()

        # Attempt to extract JSON from AI text
        start = content.find('{')
        end = content.rfind('}') + 1
        json_str = content[start:end] if start != -1 and end != -1 else content
        parsed = json.loads(json_str)

        return {
            "include": bool(parsed.get("include")),
            "needs_website": bool(parsed.get("needs_website")),
            "website_quality": parsed.get("website_quality") if parsed.get("website_quality") in ("good", "poor", "none") else ("none" if not website or website == "None" else "poor"),
            "score": int(parsed.get("score") or 0),
            "reason": parsed.get("reason") or ""
        }
    except Exception as e:
        return {"include": False, "reason": f"AI error: {e}"}
    
def geocode_city_state(city: str, state: str) -> Optional[tuple]:
    try:
        r = requests.get(
            "https://nominatim.openstreetmap.org/search",
            params={"city": city, "state": state, "format": "json", "limit": 1},
            headers={"User-Agent": "WebsiteFinder/1.0"},
            timeout=10
        )
        r.raise_for_status()
        data = r.json()
        if not data:
            return None
        bb = data[0]["boundingbox"]
        return float(bb[0]), float(bb[2]), float(bb[1]), float(bb[3])  # south, west, north, east
    except Exception:
        return None

def overpass_search(city: str, state: str, business_type: str, timeout: int = 60) -> List[Dict]:
    bbox = geocode_city_state(city, state)
    overpass_url = "https://overpass-api.de/api/interpreter"
    headers = {"User-Agent": "WebsiteFinder/1.0"}

    if bbox:
        south, west, north, east = bbox
        safe_type = (business_type or "").replace('"', '')
        q_parts = ['[out:json][timeout:60];', '(']
        keys = ["shop", "amenity", "office", "craft", "tourism"]

        for k in keys:
            q_parts.extend([
                f'  node({south},{west},{north},{east})["{k}"];',
                f'  way({south},{west},{north},{east})["{k}"];',
                f'  relation({south},{west},{north},{east})["{k}"];'
            ])

        if safe_type.lower() != "all":
            for geom in ["node", "way", "relation"]:
                q_parts.append(f'  {geom}({south},{west},{north},{east})["name"~"{safe_type}",i];')

        q_parts.append(');')
        q_parts.append('out center tags;')
        query = "\n".join(q_parts)
    else:
        query = build_overpass_query(city, state, business_type)
    
    try:
        r = requests.post(overpass_url, data={"data": query}, headers=headers, timeout=timeout)
        r.raise_for_status()
        data = r.json()
        elements = data.get("elements", [])

        results = []

        for el in elements:
            tags = el.get("tags", {})
            name = tags.get("name")
            website = tags.get("website") or tags.get("contact:website")
            phone = tags.get("phone") or tags.get("contact:phone")
            addr = {
                "street": tags.get("addr:street"),
                "housenumber": tags.get("addr:housenumber"),
                "city": tags.get("addr:city"),
                "state": tags.get("addr:state"),
                "postcode": tags.get("addr:postcode"),
            }
            lat = el.get("lat") or (el.get("center") or {}).get("lat")
            lon = el.get("lon") or (el.get("center") or {}).get("lon")

            results.append({
                "osm_type": el.get("type"),
                "osm_id": el.get("id"),
                "name": name,
                "website": website,
                "phone": phone,
                "tags": tags,
                "address": addr,
                "lat": lat,
                "lon": lon,
            })
        return results

    except Exception as e:
        print(f"Overpass query failed: {e}")
        if 'query' in locals():
            print("Overpass QL (truncated):", query[:1000])
        return []

def build_overpass_query(city: str, state: str, business_type: str) -> str:
    safe_type = (business_type or '').replace('"', '')
    q_parts = ['[out:json][timeout:60];', 'area[name="{state}"]->.state_area;'.format(state=state)]
    q_parts.append('area[name="{city}"]->.city_area;'.format(city=city))
    q_parts.append('(')

    keys = ["shop", "amenity", "office", "craft", "tourism"]

    for k in keys:
        q_parts.append(f'  node(area.city_area)["{k}"];')
        q_parts.append(f'  way(area.city_area)["{k}"];')
        q_parts.append(f'  relation(area.city_area)["{k}"];')

    if safe_type and safe_type.lower() != 'all':
        for geom in ["node", "way", "relation"]:
            q_parts.append(f'  {geom}(area.city_area)["name"~"{safe_type}",i];')

    q_parts.append(');')
    q_parts.append('out center tags;')

    return "\n".join(q_parts)

def run_query(args):
    if not args.output:
        safe_city = args.city.replace(' ', '_')
        safe_state = args.state.replace(' ', '_')
        safe_type = args.type.replace(' ', '_')
        args.output = f"{safe_city}_{safe_state}_{safe_type}_{args.source}.json"


    if os.path.exists(args.output):
        ts = datetime.now().strftime('%Y%m%d_%H%M%S')
        base, ext = os.path.splitext(args.output)
        args.output = f"{base}_{ts}{ext or '.json'}"
        print(f"Output exists; using new timestamped file: {args.output}")

    print(f"Searching OSM for {args.type} in {args.city}, {args.state}")
    raw_results = overpass_search(args.city, args.state, args.type)
    print(f"Overpass returned {len(raw_results)} elements")

    out = []
    ai_key = os.environ.get("OPENAI_API_KEY")

    for i, r in enumerate(raw_results, start=1):
        record = {
            "name": r.get("name"),
            "osm_id": r.get("osm_id"),
            "address": r.get("address"),
            "website": r.get("website"),
        }

        name_val = record.get("name")
        if not name_val:
            print(f"[{i}] Skipping unnamed entry: {record.get('osm_id')})")
            continue

        if is_valid_website(record.get("website")):
            print(f"[{i}] Skipping '{name_val}' — already has a website")
            continue

        record["website_analysis"] = {"url": None, "notes": []}

        if args.use_ai:
            ai_resp = call_openai_assess(ai_key, record, model=args.ai_model)
            record["ai_assessment"] = ai_resp
            time.sleep(args.ai_delay)
            if ai_resp.get("include"):
                out.append(record)
                print(f"[{i}] Included by AI: {name_val}")
            else:
                print(f"[{i}] Skipping '{name_val}' — AI judged not included")
        else:
            out.append(record)
            print(f"[{i}] Included: {name_val}")


    with open(args.output, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=2, ensure_ascii=False)
    print(f"Saved {len(out)} records to {args.output}")

def main():
    args = parse_args()

    
    while True:
        try:
            city = input("City: ").strip()
            if len(city) == 0:
                print("City is required.")
                continue

            state = input("State: ").strip()
            if len(state) == 0:
                print("State is required.")
                continue

            ai_prompt = input(f"Use AI? (Y/n): ").strip().lower()
            if ai_prompt == 'n':
                use_ai = False
            else:
                use_ai = True

            run_args = argparse.Namespace(
                city=city,
                state=state,
                type='all',
                source='osm',       
                max_results=50,      
                output= None,
                delay=0.5,           
                use_ai=use_ai,
                openai_key=args.openai_key,
                ai_model=args.ai_model,
                ai_delay=args.ai_delay,
                aggregate=True   
            )

            run_query(run_args)

         
            print("Exiting interactive mode")
            break

        except KeyboardInterrupt:
            print("\nExiting interactive mode")
            break

if __name__ == "__main__":
    main()