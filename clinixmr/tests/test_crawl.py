"""Every screen, every role: starting at the dashboard, follow every internal link (GET only) and require that nothing answers 404 or 500, that no link points at a page the role cannot
open, and that every page is a complete, titled, responsive HTML page with one main heading and no inline style. A broken link, a dead end or a missing state fails here."""
import re
from html.parser import HTMLParser

from django.test import Client
from django.urls import reverse

from .helpers import sign_in
from .test_review import ReviewBase


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.hrefs, self.h1, self.title, self.viewport, self.lang, self.styles = [], 0, "", False, False, 0
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "a" and a.get("href"):
            self.hrefs.append(a["href"])
        if tag == "h1":
            self.h1 += 1
        if tag == "title":
            self._in_title = True
        if tag == "meta" and a.get("name") == "viewport":
            self.viewport = True
        if tag == "html" and a.get("lang"):
            self.lang = True
        if "style" in a or tag == "style":
            self.styles += 1

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._in_title:
            self.title += data


class Crawl(ReviewBase):
    def crawl(self, client, start="/", limit=120):
        seen, queue, problems, pages = set(), [start], [], 0
        while queue and pages < limit:
            url = queue.pop(0)
            if url in seen:
                continue
            seen.add(url)
            r = client.get(url)
            pages += 1
            if r.status_code in (301, 302):
                loc = r["Location"]
                if loc.startswith("/") and loc not in seen:
                    queue.append(loc)
                continue
            if r.status_code != 200:
                problems.append("%s -> %s" % (url, r.status_code))
                continue
            if "text/html" not in r["Content-Type"]:
                continue
            p = Links()
            p.feed(r.content.decode())
            if p.h1 != 1:
                problems.append("%s has %d h1" % (url, p.h1))
            if not (p.title.strip() and p.viewport and p.lang):
                problems.append("%s lacks title/viewport/lang" % url)
            if p.styles:
                problems.append("%s has inline style" % url)
            for h in p.hrefs:
                if h.startswith("/") and not h.startswith("//") and not h.startswith("/static/") and not re.match(r"^/(logout)/", h):
                    if h.split("#")[0] not in seen:
                        queue.append(h.split("#")[0])
        return pages, problems

    def test_every_link_a_coordinator_sees_leads_somewhere(self):
        pages, problems = self.crawl(self.client_coord)
        self.assertGreater(pages, 12)
        self.assertEqual(problems, [])

    def test_every_link_a_reviewer_sees_leads_somewhere(self):
        pages, problems = self.crawl(self.client_rev)
        self.assertGreater(pages, 10)
        self.assertEqual(problems, [])

    def test_every_link_a_viewer_and_an_auditor_see_leads_somewhere(self):
        for u in (self.viewer, self.auditor):
            pages, problems = self.crawl(sign_in(Client(), u))
            self.assertGreater(pages, 5)
            self.assertEqual(problems, [], u.username)

    def test_every_link_an_administrator_sees_leads_somewhere(self):
        pages, problems = self.crawl(sign_in(Client(), self.admin))
        self.assertGreater(pages, 3)
        self.assertEqual(problems, [])

    def test_an_empty_case_shows_a_next_step_not_an_empty_screen(self):
        from clinixmr.cases import services as case_services
        case = case_services.create_case(self.coord, "EMPTY-CASE")
        for name in ("cases:detail", "documents:list", "processing:status", "processing:findings"):
            page = self.client_coord.get(reverse(name, kwargs={"case_id": case.pk})).content.decode()
            self.assertRegex(page, r"(?i)upload|no analysis|not been|no files|nothing|No documents|has run", name)
