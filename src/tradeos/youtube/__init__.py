"""YouTube channel calls: find new videos from channels you follow, have Gemini watch each one and
pull out stock calls (with entry, target, stop and timeline), news and strategies, then log the
calls in the locked journal so they are graded like every other signal. Channel scorecards come
from those grades.

Terms (checked 15 Dec 2026): videos are never downloaded or scraped. New uploads are listed with the
official YouTube Data API (free quota), and Gemini reads a public video from its URL (a documented
Gemini API feature, free in preview, 8 hours of video a day on the free tier). Only the extracted
text is stored. Free-tier Gemini prompts may be used by Google to improve its products; the prompt
here is just the public video link and our instructions.
"""
