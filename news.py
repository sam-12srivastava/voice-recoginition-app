"""
Nova News Engine
----------------
Real-time news from ANY country, ANY topic, ANY keyword, or ANY website.
Uses Google News RSS (no API key, no daily limit) + a smart article reader.

Voice examples this module understands:
  "news"                              -> top headlines for your home country
  "news from japan"                   -> Japan headlines
  "technology news in germany"        -> Germany tech headlines
  "news about elon musk"              -> live search on any keyword
  "news from bbc.com"                 -> headlines only from that website
  "sports news from australia"        -> country + topic together
  "read more" / "read number 2"       -> reads the full article aloud
  "summarize number 3"                -> 3-sentence summary of that article
  "next news" / "repeat"              -> navigation
"""

import re
import urllib.parse
from collections import Counter

import feedparser
import requests
from bs4 import BeautifulSoup

HOME_COUNTRY = "india"
HEADLINES_PER_BATCH = 5
HEADERS = {"User-Agent": "Mozilla/5.0 (Nova Voice Assistant)"}

# country name -> (Google News country code, language)
COUNTRIES = {
    "india": ("IN", "en"), "usa": ("US", "en"), "america": ("US", "en"),
    "united states": ("US", "en"), "uk": ("GB", "en"), "britain": ("GB", "en"),
    "england": ("GB", "en"), "united kingdom": ("GB", "en"),
    "australia": ("AU", "en"), "canada": ("CA", "en"), "ireland": ("IE", "en"),
    "new zealand": ("NZ", "en"), "singapore": ("SG", "en"),
    "pakistan": ("PK", "en"), "bangladesh": ("BD", "en"),
    "south africa": ("ZA", "en"), "nigeria": ("NG", "en"), "kenya": ("KE", "en"),
    "japan": ("JP", "ja"), "china": ("CN", "zh-Hans"), "korea": ("KR", "ko"),
    "south korea": ("KR", "ko"), "russia": ("RU", "ru"), "ukraine": ("UA", "uk"),
    "germany": ("DE", "de"), "france": ("FR", "fr"), "italy": ("IT", "it"),
    "spain": ("ES", "es"), "brazil": ("BR", "pt-419"), "mexico": ("MX", "es-419"),
    "argentina": ("AR", "es-419"), "uae": ("AE", "en"), "dubai": ("AE", "en"),
    "saudi arabia": ("SA", "ar"), "israel": ("IL", "en"), "turkey": ("TR", "tr"),
    "egypt": ("EG", "ar"), "indonesia": ("ID", "id"), "malaysia": ("MY", "en"),
    "thailand": ("TH", "th"), "philippines": ("PH", "en"), "vietnam": ("VN", "vi"),
    "sri lanka": ("LK", "en"), "nepal": ("NP", "en"),
}

# spoken word -> Google News topic
TOPICS = {
    "technology": "TECHNOLOGY", "tech": "TECHNOLOGY",
    "business": "BUSINESS", "finance": "BUSINESS", "market": "BUSINESS",
    "sports": "SPORTS", "sport": "SPORTS", "cricket": "SPORTS",
    "entertainment": "ENTERTAINMENT", "bollywood": "ENTERTAINMENT",
    "movie": "ENTERTAINMENT", "health": "HEALTH", "science": "SCIENCE",
    "world": "WORLD", "national": "NATION", "nation": "NATION",
}

# ---- session memory so "read number 2" works ----
_last_articles = []
_cursor = 0
_last_query = {}


def _base(country):
    code, lang = COUNTRIES.get(country, COUNTRIES[HOME_COUNTRY])
    return code, lang, f"hl={lang}-{code}&gl={code}&ceid={code}:{lang.split('-')[0]}"


def build_feed_url(country=None, topic=None, query=None, site=None):
    code, lang, params = _base(country or HOME_COUNTRY)
    root = "https://news.google.com/rss"
    if query or site:
        q = query or ""
        if site:
            q = f"{q} site:{site}".strip()
        return f"{root}/search?q={urllib.parse.quote(q)}&{params}"
    if topic:
        return f"{root}/headlines/section/topic/{topic}?{params}"
    return f"{root}?{params}"


def fetch_articles(country=None, topic=None, query=None, site=None, limit=25):
    """Return list of {title, source, link, published}. Never raises."""
    url = build_feed_url(country, topic, query, site)
    try:
        resp = requests.get(url, headers=HEADERS, timeout=10)
        resp.raise_for_status()
        feed = feedparser.parse(resp.content)
    except Exception as e:
        return [], f"network problem: {e}"

    out = []
    for e in feed.entries[:limit]:
        title = e.get("title", "")
        source = ""
        if " - " in title:                     # Google News: "Headline - Source"
            title, source = title.rsplit(" - ", 1)
        out.append({
            "title": title.strip(),
            "source": source.strip(),
            "link": e.get("link", ""),
            "published": e.get("published", ""),
        })
    return out, None


# ------------------------------------------------------------------
# Article reader: works on almost any website
# ------------------------------------------------------------------
def fetch_article_text(url):
    try:
        resp = requests.get(url, headers=HEADERS, timeout=12, allow_redirects=True)
        soup = BeautifulSoup(resp.text, "html.parser")
        for tag in soup(["script", "style", "nav", "footer", "header",
                         "aside", "form", "noscript"]):
            tag.decompose()
        container = soup.find("article") or soup
        paras = [p.get_text(" ", strip=True) for p in container.find_all("p")]
        paras = [p for p in paras if len(p.split()) > 8]
        return " ".join(paras)
    except Exception:
        return ""


def summarize(text, sentences=3):
    """Simple extractive summarizer (no API/AI key needed)."""
    sents = re.split(r"(?<=[.!?])\s+", text)
    sents = [s for s in sents if 6 < len(s.split()) < 60]
    if len(sents) <= sentences:
        return " ".join(sents)
    stop = set("the a an and or but of to in on for with is are was were be "
               "by at as it this that from has have had not will would".split())
    words = [w for w in re.findall(r"[a-z']+", text.lower()) if w not in stop]
    freq = Counter(words)
    scored = []
    for i, s in enumerate(sents):
        toks = [w for w in re.findall(r"[a-z']+", s.lower()) if w not in stop]
        if toks:
            scored.append((sum(freq[w] for w in toks) / len(toks), i, s))
    top = sorted(sorted(scored, reverse=True)[:sentences], key=lambda x: x[1])
    return " ".join(s for _, _, s in top)


# ------------------------------------------------------------------
# Voice command parsing
# ------------------------------------------------------------------
NUMBER_WORDS = {"one": 1, "first": 1, "two": 2, "second": 2, "three": 3,
                "third": 3, "four": 4, "fourth": 4, "five": 5, "fifth": 5}


def _find_number(command):
    m = re.search(r"\b(\d+)\b", command)
    if m:
        return int(m.group(1))
    for w, n in NUMBER_WORDS.items():
        if re.search(rf"\b{w}\b", command):
            return n
    return None


def _parse(command):
    c = command.lower()
    country = next((name for name in sorted(COUNTRIES, key=len, reverse=True)
                    if re.search(rf"\b{name}\b", c)), None)
    topic = next((t for w, t in TOPICS.items() if re.search(rf"\b{w}\b", c)), None)
    site = None
    m = re.search(r"\b([a-z0-9-]+\.(?:com|in|org|net|co\.uk|co|io|news))\b", c)
    if m:
        site = m.group(1)
    else:  # spoken "dot com"
        m = re.search(r"\b([a-z0-9-]+) dot (com|in|org|net)\b", c)
        if m:
            site = f"{m.group(1)}.{m.group(2)}"
    query = None
    m = re.search(r"(?:news )?(?:about|on|regarding)\s+(.+)", c)
    if m:
        query = re.sub(r"\b(from|in)\s+\w+(\s\w+)?$", "", m.group(1)).strip()
        if site:
            query = query.replace(site, "").strip() or None
    return country, topic, site, query


def _speak_batch(speak):
    global _cursor
    batch = _last_articles[_cursor:_cursor + HEADLINES_PER_BATCH]
    if not batch:
        speak("That's all the news I have. Say a new topic or country.")
        return
    for i, a in enumerate(batch, _cursor + 1):
        src = f" from {a['source']}" if a["source"] else ""
        speak(f"Number {i}{src}: {a['title']}")
    _cursor += len(batch)
    speak("Say 'read number' and a number for details, 'summarize number', "
          "or 'next news' for more.")


def is_news_followup(command):
    """True when a command like 'read number 2' or 'next news' refers to the last batch."""
    return bool(_last_articles) and bool(re.search(
        r"\b(read|summar\w*|open|details|next|more|continue|repeat|again)\b",
        command.lower())) and ("number" in command.lower() or "news" in command.lower()
                               or _find_number(command) is not None)


def handle_news(command, speak):
    """Single entry point used by main_file.py. Returns True if handled."""
    global _last_articles, _cursor, _last_query
    c = command.lower()

    # ---- follow-up actions on the last batch ----
    if _last_articles and re.search(r"\b(read|summar\w*|open|details)\b", c):
        n = _find_number(c)
        if n is None or not (1 <= n <= len(_last_articles)):
            speak("Which number? For example, say 'summarize number two'.")
            return True
        art = _last_articles[n - 1]
        speak("Fetching the article.")
        text = fetch_article_text(art["link"])
        if len(text) < 200:
            speak("I couldn't read that site directly, so I'm opening it for you.")
            import webbrowser
            webbrowser.open(art["link"])
            return True
        if "summar" in c:
            speak(summarize(text, 3))
        else:
            speak(" ".join(text.split()[:180]))   # ~1 minute of speech
            speak("Say 'open number' and the number if you want the full page.")
        return True

    if _last_articles and re.search(r"\b(next|more|continue)\b", c):
        _speak_batch(speak)
        return True

    if _last_articles and re.search(r"\b(repeat|again)\b", c):
        _cursor = max(0, _cursor - HEADLINES_PER_BATCH)
        _speak_batch(speak)
        return True

    # ---- fresh news request ----
    country, topic, site, query = _parse(c)
    articles, err = fetch_articles(country, topic, query, site)
    if err:
        speak("I couldn't reach the news service. Please check your internet.")
        return True
    if not articles:
        speak("I couldn't find any news for that. Try another topic or country.")
        return True

    _last_articles, _cursor = articles, 0
    where = (country or HOME_COUNTRY).title()
    label = f"about {query}" if query else (f"in {topic.lower()}" if topic else "headlines")
    extra = f" from {site}" if site else ""
    speak(f"Here are the latest news {label}{extra}, {where}.")
    _speak_batch(speak)
    return True


if __name__ == "__main__":      # quick test without voice: python news.py
    handle_news("technology news from japan", print)

    elif "science" in command:
        category = "science"
    elif "world" in command or "india" in command or "indian" in command or "national" in command:
        category = "general"
    else:
        speak("I didn't catch the category. Showing general news.")
        category = "general"

    speak(f"Here are the latest {category} news headlines.")
    headlines = get_news(category)
    if headlines:
        for i, headline in enumerate(headlines, 1):
            speak(f"News {i}: {headline}")
    else:
        speak("Sorry, I couldn't find any news.")
