"""Stock news: free headlines for watched stocks, sentiment, story threads and the sector view.

Sources (terms checked 15 Dec 2026, see docs/ARCHITECTURE.md):
  GDELT DOC 2.0 API   free for any use with a citation; searched by company name, Indian sources
  Business Standard   public RSS feeds (markets, companies, results); headline and link only
Only the headline, source, time and link are stored, never the article. You read it on the site.

Sentiment comes from a small finance word list by default (no download, no cost). If you install
`transformers` and set news.sentiment_model = "finbert", a free finance model runs on your PC instead.
"""
