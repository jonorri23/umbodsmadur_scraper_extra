#!/usr/bin/env python3
"""
Umboðsmaður Alþingis Scraper v3 (httpx + Supabase)
Ported from the robust "umbodsmadur_scraper" (root) and integrated with Supabase.
"""

import asyncio
import json
import re
import argparse
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Any
import httpx
from bs4 import BeautifulSoup
from rich.console import Console
from rich.progress import Progress, SpinnerColumn, TextColumn, BarColumn, TaskID
from supabase import create_client
from dotenv import load_dotenv

load_dotenv()

# Configuration
BASE_URL = "https://www.umbodsmadur.is/alit-og-bref/mal/nr/{id}/skoda/mal/"
OUTPUT_DIR = Path("output")
CONCURRENCY_LIMIT = 5 # Gentle concurrency
MAX_RETRIES = 3

# Supabase
supabase = create_client(
    os.getenv("SUPABASE_URL"),
    os.getenv("SUPABASE_KEY")
)

console = Console()

class Scraper:
    def __init__(self, start_id: int, min_year: int, count: int):
        self.start_id = start_id
        self.min_year = min_year
        self.count = count # Max records to find (optional limit)
        self.results: List[Dict[str, Any]] = []
        self.client = httpx.AsyncClient(
            timeout=15.0,
            follow_redirects=True,
            headers={"User-Agent": "Umbodsmadur Scraper/3.0"}
        )
        self.semaphore = asyncio.Semaphore(CONCURRENCY_LIMIT)
        self.consecutive_old_cases = 0

    async def close(self):
        await self.client.aclose()

    def clean_text(self, text: Optional[str]) -> str:
        if not text:
            return ""
        return " ".join(text.split())

    def extract_id_year(self, h4_text: str) -> str:
        # Matches "(Mál nr. F143/2023)" -> "F143/2023"
        match = re.search(r'Mál nr\. (.+?)\)', h4_text)
        if match:
            return match.group(1).strip()
        
        # Fallback simple slash match
        match_simple = re.search(r'([\w\d]+/\d{4})', h4_text)
        if match_simple:
            return match_simple.group(1)
            
        return "Unknown"

    async def scrape_id(self, case_id: int, progress: Optional[Progress], task_id: Optional[TaskID]) -> Optional[Dict]:
        url = BASE_URL.format(id=case_id)
        
        # Check Supabase first (Resume capability)
        try:
            # We assume 'case_number' isn't known yet, but we can check if we scraped this ID?
            # actually, our DB stores 'case_number' (e.g. 123/2025), not the internal ID.
            # But we can't key off internal ID unless we store it. 
            # V3 was checking `case_number` matches `str(current_id)`. 
            # Wait, V3 scraper assumed internal ID and case number were same? 
            # No, V3 extracted case number.
            
            # To properly resume by ID, we should ideally store the internal ID.
            # But for now, we'll fetch and see if the *resulting* case number exists?
            # That requires fetching. 
            # Optimization: If we want to skip fetch, we'd need to know the mapping.
            # We don't. So we scrape.
            pass
        except:
            pass

        async with self.semaphore:
            for attempt in range(MAX_RETRIES):
                try:
                    response = await self.client.get(url)
                    
                    if response.status_code == 404:
                        return None # Gap
                    
                    if response.status_code != 200:
                        if attempt == MAX_RETRIES - 1:
                            pass # Fail silently or log
                        await asyncio.sleep(1)
                        continue

                    soup = BeautifulSoup(response.text, "html.parser")
                    
                    # 1. Type
                    type_el = soup.select_one(".page-header h1")
                    case_type = self.clean_text(type_el.get_text()) if type_el else "Unknown"
                    if case_type not in ["Álit", "Bréf"]:
                        return None # Skip non-case pages

                    # 2. Case ID / Year
                    h4_el = soup.select_one("section.case h4")
                    h4_text = self.clean_text(h4_el.get_text()) if h4_el else ""
                    id_year = self.extract_id_year(h4_text)
                    
                    # 3. Title
                    title_h3 = soup.select_one("section.case h3")
                    title_text = self.clean_text(title_h3.get_text()) if title_h3 else "Untitled"
                    formatted_title = f"{case_type}: {title_text}"

                    # 4. Abstract
                    abstract_div = soup.select_one(".reifun")
                    abstract = ""
                    if abstract_div:
                        paras = [self.clean_text(p.get_text()) for p in abstract_div.find_all("p")]
                        abstract = "\n\n".join(filter(None, paras))

                    # 5. Body
                    body_div = soup.select_one(".alit")
                    content_list = []
                    
                    # Fallback if body is in abstract div (rare but possible)
                    target_div = body_div if body_div else abstract_div
                    
                    if target_div:
                        paras = target_div.find_all("p")
                        idx = 0
                        for p in paras:
                            txt = self.clean_text(p.get_text())
                            if txt:
                                content_list.append({
                                    "index": idx,
                                    "paragraphText": txt
                                })
                                idx += 1

                    # Structure
                    case_number_match = re.match(r'(.+)/(\d{4})', id_year)
                    case_number = case_number_match.group(1) if case_number_match else id_year
                    year = int(case_number_match.group(2)) if case_number_match else None
                    
                    full_text = f"{formatted_title}\n\n{abstract}\n\n" + "\n".join(p['paragraphText'] for p in content_list)

                    return {
                        "case_number": id_year, # Use full F123/2025 as unique ID
                        "year": year,
                        "title": formatted_title,
                        "type": case_type,
                        "original_url": url,
                        "abstract": abstract.strip(),
                        "content": content_list,
                        "full_text": full_text,
                        "scraped_at": datetime.now(timezone.utc).isoformat()
                    }

                except Exception as e:
                    if attempt == MAX_RETRIES - 1:
                        # print(f"Error {case_id}: {e}")
                        pass
                    await asyncio.sleep(1)
            
            return None

    async def run(self):
        console.print(f"[bold blue]🚀 Starting Parallel Scraper (httpx)[/bold blue]")
        console.print(f"Start ID: {self.start_id} | Min Year: {self.min_year}")

        current_id = self.start_id
        found_count = 0
        
        # We process in batches of 20
        BATCH_SIZE = 20
        
        # Setup progress bar
        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            BarColumn(),
            TextColumn("{task.completed} cases saved"),
        ) as progress:
            task = progress.add_task("[cyan]Scanning...", total=None)
            
            while True:
                # Generate batch
                ids = range(current_id, current_id - BATCH_SIZE, -1)
                
                tasks = [self.scrape_id(cid, progress, task) for cid in ids]
                results = await asyncio.gather(*tasks)
                
                # Process results
                batch_valid = 0
                for res in results:
                    if not res:
                        continue
                    
                    # Year check logic with tolerance
                    if res['year'] and res['year'] < self.min_year:
                        self.consecutive_old_cases += 1
                        # If we see too many old cases, we might want to stop
                        if self.consecutive_old_cases > 50:
                            console.print("[yellow]Stopped: Too many consecutive old cases.[/yellow]")
                            return 
                    else:
                        self.consecutive_old_cases = 0 # Reset
                    
                    # Upsert to Supabase
                    try:
                        # Check existance by case_number? Or just upsert.
                        # Upsert is safer.
                        supabase.table("cases").upsert(res, on_conflict="case_number").execute()
                        batch_valid += 1
                        found_count += 1
                        progress.update(task, completed=found_count)
                    except Exception as e:
                        console.print(f"[red]DB Write Error: {e}[/red]")

                current_id -= BATCH_SIZE
                
                if current_id < 0:
                    break
                    
                # Optional: limit total count (not strictly enforced by user, but good for dev)
                if self.count and found_count >= self.count:
                    console.print("[green]Desired count reached.[/green]")
                    return

async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--start-id", type=int, default=11150)
    parser.add_argument("--min-year", type=int, default=2025)
    parser.add_argument("--count", type=int, default=0, help="0 = unlimited")
    args = parser.parse_args()
    
    scraper = Scraper(args.start_id, args.min_year, args.count)
    try:
        await scraper.run()
    finally:
        await scraper.close()

if __name__ == "__main__":
    asyncio.run(main())
