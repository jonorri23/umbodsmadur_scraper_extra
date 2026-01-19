import json
import os
from supabase import create_client
from dotenv import load_dotenv

load_dotenv()

# Initialize Supabase
supabase = create_client(
    os.getenv("SUPABASE_URL"),
    os.getenv("SUPABASE_KEY")
)

def import_cases():
    json_path = "../umbodsmadur_scraper/output/cases.json"
    
    if not os.path.exists(json_path):
        print(f"File not found: {json_path}")
        return

    with open(json_path, "r", encoding="utf-8") as f:
        cases = json.load(f)
        
    print(f"Found {len(cases)} cases in JSON. Importing...")
    
    for c in cases:
        # Map fields if necessary (logic from root scraper matches v3 schema mostly)
        # Root keys: case_number, year, title, type, original_url, abstract, content, full_text
        # DB keys: same + scraped_at
        
        # Ensure year is int
        if c.get("year"):
            c["year"] = int(c["year"])
            
        # Add scraped_at if missing
        if "scraped_at" not in c:
            from datetime import datetime, timezone
            c["scraped_at"] = datetime.now(timezone.utc).isoformat()
            
        try:
            supabase.table("cases").upsert(c, on_conflict="case_number").execute()
            print(f"✔ Imported: {c['case_number']}")
        except Exception as e:
            print(f"✖ Error importing {c['case_number']}: {e}")

if __name__ == "__main__":
    import_cases()
