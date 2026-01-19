#!/usr/bin/env python3
"""
Umboðsmaður Alþingis Scraper v3
Based on the working alternative scraper, with Supabase storage added.
"""

import asyncio
import json
import argparse
import re
import os
from datetime import datetime
from pathlib import Path
from bs4 import BeautifulSoup
from crawl4ai import AsyncWebCrawler, BrowserConfig, CrawlerRunConfig, CacheMode
from crawl4ai import JsonCssExtractionStrategy
from supabase import create_client
from dotenv import load_dotenv

load_dotenv()

BASE_URL = "https://www.umbodsmadur.is"
LISTING_URL = f"{BASE_URL}/alit-og-bref/"

# Supabase client
supabase = create_client(
    os.getenv("SUPABASE_URL"),
    os.getenv("SUPABASE_KEY")
)

# Schema for extracting case links from listing page
LISTING_SCHEMA = {
    "name": "CaseLinks",
    "baseSelector": "case.item",
    "fields": [
        {"name": "type", "selector": ".subHeader .type", "type": "text"},
        {"name": "case_id", "selector": ".header .date span:nth-child(2)", "type": "text"},
        {"name": "url", "selector": "a", "type": "attribute", "attribute": "href"},
    ]
}


def extract_year(case_id: str) -> int | None:
    """Extract year from case ID like '12549/2024' -> 2024"""
    match = re.search(r'/(\d{4})$', case_id)
    return int(match.group(1)) if match else None


async def scrape_listing(crawler, limit: int = 0, years: list[int] = None, verbose: bool = True):
    """Scroll and extract case links from listing page."""
    
    # Less scrolling for recent years only
    scroll_count = 5 if years else 15
    
    scroll_js = f"""
    (async () => {{
        for (let i = 0; i < {scroll_count}; i++) {{
            window.scrollTo(0, document.body.scrollHeight);
            await new Promise(r => setTimeout(r, 1000));
        }}
    }})();
    """
    
    config = CrawlerRunConfig(
        extraction_strategy=JsonCssExtractionStrategy(LISTING_SCHEMA),
        js_code=[scroll_js],
        cache_mode=CacheMode.BYPASS,
    )
    
    result = await crawler.arun(url=LISTING_URL, config=config)
    cases = json.loads(result.extracted_content) if result.extracted_content else []
    
    valid_cases = []
    min_year = min(years) if years else None
    
    for c in cases:
        if c.get("type") in ("Álit", "Bréf") and c.get("url"):
            year = extract_year(c.get("case_id", ""))
            
            # Stop if we hit cases older than our target (descending order)
            if min_year and year and year < min_year:
                break
            
            # Skip if not in target years
            if years and year not in years:
                continue
                
            c["full_url"] = BASE_URL + c["url"].replace("/skoda/reifun", "/skoda/mal/")
            c["year"] = year
            valid_cases.append(c)
    
    if limit > 0:
        valid_cases = valid_cases[:limit]
    
    if verbose:
        year_info = f" for years {years}" if years else ""
        print(f"📋 Found {len(valid_cases)} cases{year_info}")
    
    return valid_cases


async def scrape_case(crawler, case: dict):
    """Extract content from a single case page."""
    
    config = CrawlerRunConfig(cache_mode=CacheMode.BYPASS)
    result = await crawler.arun(url=case["full_url"], config=config)
    
    soup = BeautifulSoup(result.html, "html.parser")
    
    # Extract abstract
    abstract_el = soup.select_one(".reifun")
    abstract_paragraphs = []
    if abstract_el:
        for p in abstract_el.find_all("p"):
            text = p.get_text(strip=True)
            if text:
                abstract_paragraphs.append(text)
    abstract = "\n\n".join(abstract_paragraphs)
    
    # Extract body paragraphs
    body_el = soup.select_one(".alit") or abstract_el
    paragraphs = []
    if body_el:
        for p in body_el.find_all("p"):
            text = p.get_text(strip=True)
            if text:
                paragraphs.append(text)
    
    content = [{"index": i, "paragraphText": p} for i, p in enumerate(paragraphs)]
    full_text = abstract + "\n\n" + "\n\n".join(paragraphs)
    
    return {
        "case_number": case["case_id"],
        "title": f"{case['type']} UA {case['case_id']}",
        "type": case["type"],
        "year": case.get("year"),
        "original_url": case["full_url"],
        "abstract": abstract,
        "content": content,
        "full_text": full_text,
        "scraped_at": datetime.utcnow().isoformat()
    }


async def main():
    parser = argparse.ArgumentParser(description="Umboðsmaður Scraper v3 (Supabase)")
    parser.add_argument("--limit", type=int, default=0, help="Limit cases (0=all)")
    parser.add_argument("--full-history", action="store_true", help="Scrape all years")
    parser.add_argument("--quiet", action="store_true", help="Suppress output")
    args = parser.parse_args()
    
    verbose = not args.quiet
    years = None if args.full_history else [2025, 2026]
    
    if verbose:
        mode = "ALL YEARS (heavy traffic!)" if args.full_history else "2025-2026 only"
        print(f"🚀 Umboðsmaður Scraper v3 - {mode}")
    
    browser_config = BrowserConfig(headless=True, verbose=False)
    stats = {"new": 0, "updated": 0, "failed": 0}
    
    async with AsyncWebCrawler(config=browser_config) as crawler:
        cases = await scrape_listing(crawler, args.limit, years, verbose)
        
        for i, case in enumerate(cases):
            if verbose:
                print(f"[{i+1}/{len(cases)}] {case['type']} {case['case_id']}", end=" ")
            
            try:
                # Check if exists
                existing = supabase.table("cases").select("id").eq("case_number", case["case_id"]).execute()
                
                data = await scrape_case(crawler, case)
                supabase.table("cases").upsert(data, on_conflict="case_number").execute()
                
                if existing.data:
                    stats["updated"] += 1
                    if verbose:
                        print("📝 updated")
                else:
                    stats["new"] += 1
                    if verbose:
                        print("✅ new")
                        
            except Exception as e:
                stats["failed"] += 1
                if verbose:
                    print(f"❌ {e}")
            
            await asyncio.sleep(0.5)
    
    if verbose:
        print(f"\n📊 Done! New: {stats['new']} | Updated: {stats['updated']} | Failed: {stats['failed']}")


if __name__ == "__main__":
    asyncio.run(main())
