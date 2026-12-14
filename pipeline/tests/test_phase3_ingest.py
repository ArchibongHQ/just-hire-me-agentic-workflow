import io, unittest, zipfile
from pipeline import onboarding, profile_ingest as pi

class Ingest(unittest.TestCase):
    def test_github_profile_claims(self):
        text = pi.github_profile_text(
            {"login": "ada", "name": "Ada Lovelace", "bio": "Product manager",
             "location": "Lagos", "html_url": "https://github.com/ada"},
            [{"name": "tool", "description": "Built a roadmap tool", "language": "Python",
              "html_url": "https://github.com/ada/tool", "fork": False}])
        self.assertIn("Ada Lovelace", text)
        self.assertIn("roadmap tool", text)
    def test_ssrf_refusals(self):
        for url in ["http://127.0.0.1/admin", "https://10.0.0.5/", "https://[::1]/",
                    "https://localhost/", "file:///etc/passwd",
                    "https://user:pass@example.com/", "https://169.254.169.254/latest"]:
            with self.assertRaises(pi.SsrfError, msg=url):
                pi.assert_public_url(url, resolver=lambda h: ["93.184.216.34"])
        with self.assertRaises(pi.SsrfError):
            pi.assert_public_url("https://example.com/", resolver=lambda h: ["192.168.1.1"])
        self.assertTrue(pi.assert_public_url("https://example.com/about",
                                             resolver=lambda h: ["93.184.216.34"]))
    def test_portfolio_crawl_same_host_only(self):
        pages = {"https://example.com/": '<html><body><h1>Ada PM</h1><a href="/work">Work</a>'
                                         '<a href="https://evil.example/x">x</a></body></html>',
                 "https://example.com/work": "<html><body>Shipped payments product</body></html>"}
        class Resp:
            def __init__(self, body): self._b = body.encode()
            def read(self, n=-1): return self._b
        def opener(req, timeout=10):
            return Resp(pages[req.full_url])
        out = pi.crawl_portfolio("https://example.com/", opener=opener,
                                 resolver=lambda h: ["93.184.216.34"])
        self.assertIn("Shipped payments", out["text"])
        self.assertEqual(len(out["pages"]), 2)
    def test_linkedin_zip(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("Profile.csv", "First Name,Last Name,Headline\nAda,Lovelace,Product Manager\n")
            z.writestr("Positions.csv", "Company Name,Title,Description\nAcme,Senior PM,Led payments\n")
            z.writestr("../evil.csv", "x\n1\n")
            z.writestr("Connections.csv", "First Name\nSecret\n")
        text = pi.linkedin_zip_text(buf.getvalue())
        self.assertIn("Product Manager", text)
        self.assertIn("Led payments", text)
        self.assertNotIn("Secret", text)
        with self.assertRaises(ValueError):
            pi.linkedin_zip_text(b"not a zip")

class Onboarding(unittest.TestCase):
    ANSWERS = {"identity": {"name": "Ada", "email": "ada@example.com"},
               "target_roles": {"titles": ["Product Manager"]},
               "locations": {"home_country": "Nigeria", "remote": True},
               "sources": {"lanes": ["lever", "hn_who_is_hiring"]},
               "profile_sources": {"github": "ada"},
               "review": {"confirm": True}}
    def test_six_steps_dry_run_saves_nothing_replayable(self):
        self.assertEqual(len(onboarding.STEPS), 6)
        saved = []
        a = onboarding.run_onboarding(self.ANSWERS, dry_run=True, save=saved.append)
        b = onboarding.run_onboarding(self.ANSWERS, dry_run=True, save=saved.append)
        self.assertEqual(saved, [])
        self.assertTrue(a["complete"])
        self.assertEqual(a["summary"], b["summary"])
        c = onboarding.run_onboarding(self.ANSWERS, dry_run=False, save=saved.append)
        self.assertEqual(len(saved), 1)
        self.assertTrue(c["saved"])
    def test_incomplete(self):
        out = onboarding.run_onboarding({"identity": {"name": "Ada"}}, dry_run=True)
        self.assertFalse(out["complete"])
        self.assertIn("target_roles", out["missing"])

if __name__ == "__main__":
    unittest.main()
