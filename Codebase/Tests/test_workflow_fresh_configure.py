"""User workflow: a fresh checkout, ./configure.sh (writes the example sites.json), then
./run.sh -- the first thing anyone does. It used to produce a config nginx refuses: the
example listed one domain twice as two `host` sites, a host site rendered `root None;`,
and its HTTP-01 site asked certbot --standalone for port 80 while nginx held it.

Now every example site is installed and served: the host site from its directory, the
HTTP-01 site gets its first certificate on the pass right after nginx starts answering
its challenge, and the plain-HTTP site is internal as it says."""
import re

from Codebase.Tests.workflow_harness import RepoCopy


class FreshConfigure(RepoCopy):
    def configure_and_run(self):
        r = self.run_script(self.repo / "configure.sh")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue((self.repo / "Config/sites.json").exists())
        r = self.run_sh()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r

    def test_every_example_site_is_installed_and_complete(self):
        r = self.configure_and_run()
        got = self.installed()
        self.assertEqual(sorted(got), ["api.example.net.conf", "app.example.com.conf",
                                       "files.example.com.conf"], r.stdout)
        for name, text in got.items():
            self.assertNotIn("None", text, name)
            for target in re.findall(r"proxy_pass (\S+);", text):
                self.assertRegex(target, r"^https?://", name)
        self.assertIn("alias /var/www/files.example.com/;", got["files.example.com.conf"])
        self.assertIn("listen 443 ssl;", got["files.example.com.conf"])
        app = got["app.example.com.conf"]
        self.assertIn("alias /var/www/downloads/;", app)
        self.assertIn("return 301 https://docs.example.com$request_uri;", app)
        api = got["api.example.net.conf"]
        main = api[api.rindex("\nserver {"):]
        self.assertIn("deny all;", main[:main.index("location")], "internal: true over HTTP")

    def test_the_http01_site_gets_its_first_certificate_with_nginx_running(self):
        r = self.configure_and_run()
        calls = self.calls()
        self.assertNotIn("--standalone", calls)
        webroot = [line for line in calls.splitlines() if "--webroot" in line]
        self.assertEqual(len(webroot), 1, calls)
        self.assertIn("-d app.example.com", webroot[0])
        self.assertIn("--webroot-path %s" % self.acme, webroot[0])
        # asked only AFTER a reload put the challenge location in front of the CA
        self.assertLess(calls.index("systemctl reload nginx"), calls.index(webroot[0]))
        self.assertIn("HTTP-01: nginx now answers the challenge for: app.example.com", r.stdout)
        self.assertIn("listen 443 ssl;", self.installed()["app.example.com.conf"])
        self.assertEqual(r.stdout.count("Deployment completed successfully."), 2)

    def test_a_second_run_asks_nobody_for_anything(self):
        self.configure_and_run()
        before = self.calls()
        r = self.run_sh()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        new = self.calls()[len(before):]
        self.assertNotIn("certbot", new)
        self.assertEqual(new.count("systemctl reload nginx"), 1, "no second pass")

    def test_while_the_ca_refuses_the_new_site_keeps_its_challenge_server(self):
        (self.tmp / "certbot-fails").touch()
        r = self.configure_and_run()
        app = self.installed()["app.example.com.conf"]
        self.assertIn("/.well-known/acme-challenge/", app)
        self.assertNotIn("listen 443", app)
        self.assertNotIn("files.example.com.conf", self.installed(), "no cert, no vhost")
        # one pass after the reload, never a loop
        self.assertEqual(sum("--webroot" in line for line in self.calls().splitlines()), 1,
                         r.stdout)
