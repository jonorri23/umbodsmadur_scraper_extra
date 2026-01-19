# Umboðsmaður Scraper v3

Web scraper with **Supabase storage** for the [Icelandic Parliamentary Ombudsman website](https://www.umbodsmadur.is/alit-og-bref/).

## Features

- 📊 **Database storage** - Cases stored in Supabase PostgreSQL
- 🔄 **Incremental updates** - Upsert logic prevents duplicates  
- 📅 **Year filtering** - Defaults to 2025-2026 only
- 🔮 **Embeddings-ready** - pgvector column for future RAG
- 📈 **Stats dashboard** - Simple HTML frontend

## Quick Start

```bash
# Create virtual environment
python -m venv venv
source venv/bin/activate

# Install dependencies
pip install -r requirements.txt

# Setup browser (first time only)
crawl4ai-setup

# Run scraper (2025-2026 only)
python scraper.py
```

## Options

```bash
python scraper.py --limit 5          # Test with 5 cases
python scraper.py --full-history     # Scrape ALL years (heavy traffic!)
python scraper.py --quiet            # Suppress output
```

## Dashboard

Open `frontend/index.html` in your browser to see:
- Total Álit/Bréf counts
- Breakdown by year
- Last scrape timestamp

## Schema

| Column | Type | Description |
|--------|------|-------------|
| case_number | TEXT | e.g., "12549/2024" |
| title | TEXT | e.g., "Álit UA 12549/2024" |
| type | TEXT | "Álit" or "Bréf" |
| year | INTEGER | Case year |
| abstract | TEXT | Summary text |
| content | JSONB | Indexed paragraphs |
| full_text | TEXT | For embeddings |
| embedding | vector(1536) | Future RAG |

## Architecture

```
┌─────────────────────┐     ┌─────────────────────┐
│  scraper.py         │────▶│  Supabase           │
│  (Crawl4AI)         │     │  - PostgreSQL       │
└─────────────────────┘     │  - pgvector         │
                            └──────────┬──────────┘
                                       │
┌─────────────────────┐                │
│  frontend/          │◀───────────────┘
│  index.html         │
└─────────────────────┘
```
