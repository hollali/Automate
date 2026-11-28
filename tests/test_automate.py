import io
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest.mock import MagicMock, patch

import Automate

FAKE_HTML = b"""
<html><body><table>
<tr><td class="title" valign=""><a href="item?id=1">A &amp; B &lt;tag&gt; caf\xc3\xa9</a></td></tr>
<tr><td class="title" valign=""><a href="https://example.com/x?a=1&amp;b=2">Second &amp; story</a></td></tr>
<tr><td class="title" valign=""><a href="?p=2">More</a></td></tr>
</table></body></html>
"""

EXPECTED_STORIES = [
    ("A & B <tag> café", "https://news.ycombinator.com/item?id=1"),
    ("Second & story", "https://example.com/x?a=1&b=2"),
]

CREDENTIALS = {
    "EMAIL_FROM": "from@example.com",
    "EMAIL_TO": "a@example.com",
    "EMAIL_PASSWORD": "app-password",
}

RSS_FEED = b"""<?xml version="1.0"?>
<rss version="2.0"><channel>
  <item><title>RSS one</title><link>/a</link></item>
  <item><title>RSS two</title><link>https://example.org/b</link></item>
  <item><title>RSS three</title><link>/c</link></item>
</channel></rss>
"""

ATOM_FEED = b"""<?xml version="1.0"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry>
    <title>Atom <b>title</b></title>
    <link rel="self" href="/feed.xml"/>
    <link rel="alternate" href="https://example.com/story"/>
  </entry>
</feed>
"""


def fake_response(content=FAKE_HTML):
    response = MagicMock()
    response.content = content
    return response


class ExtractStoriesTests(unittest.TestCase):
    def test_extracts_titles_and_links(self):
        with patch.object(
            Automate.requests, "get", return_value=fake_response()
        ) as get:
            stories = Automate.extract_stories()
        self.assertEqual(stories, EXPECTED_STORIES)
        kwargs = get.call_args.kwargs
        self.assertEqual(kwargs["timeout"], Automate.REQUEST_TIMEOUT)
        self.assertIn("User-Agent", kwargs["headers"])

    def test_retries_http_errors_then_raises(self):
        with (
            patch.object(
                Automate.requests,
                "get",
                side_effect=Automate.requests.ConnectionError("offline"),
            ) as get,
            patch.object(Automate.time, "sleep"),
            self.assertRaises(Automate.requests.ConnectionError),
        ):
            Automate.extract_stories()
        self.assertEqual(get.call_count, Automate.RETRIES)


class BuildContentTests(unittest.TestCase):
    def test_escapes_and_numbers_without_gaps(self):
        content = Automate.build_content(EXPECTED_STORIES)
        self.assertIn(
            '1:: <a href="https://news.ycombinator.com/item?id=1">'
            "A &amp; B &lt;tag&gt; café</a>",
            content,
        )
        self.assertIn(
            '2:: <a href="https://example.com/x?a=1&amp;b=2">Second &amp; story</a>',
            content,
        )
        self.assertNotIn("More", content)
        self.assertNotIn("3::", content)

    def test_handles_story_without_link(self):
        content = Automate.build_content([("Plain <title>", "")])
        self.assertIn("1:: Plain &lt;title&gt;", content)


class BuildMessageTests(unittest.TestCase):
    def setUp(self):
        self.message = Automate.build_message(
            Automate.build_content(EXPECTED_STORIES),
            "from@example.com",
            ["a@example.com", "b@example.com"],
        )

    def test_headers(self):
        self.assertEqual(self.message["From"], "from@example.com")
        self.assertEqual(self.message["To"], "a@example.com, b@example.com")
        self.assertIn("Automated Email", self.message["Subject"])

    def test_body_is_utf8(self):
        part = self.message.get_payload()[0]
        self.assertEqual(part.get_content_charset(), "utf-8")
        self.assertIn("café", part.get_payload(decode=True).decode("utf-8"))


class SendEmailTests(unittest.TestCase):
    def setUp(self):
        self.config = {
            "server": "smtp.example.com",
            "port": 587,
            "sender": "from@example.com",
            "recipients": ["a@example.com", "b@example.com"],
            "password": "app-password",
        }
        patcher = patch.object(Automate.smtplib, "SMTP")
        self.smtp_cls = patcher.start()
        self.addCleanup(patcher.stop)
        self.server = self.smtp_cls.return_value.__enter__.return_value

    def test_delivery_sequence(self):
        Automate.send_email(self.config, "<b>stories</b>")
        self.smtp_cls.assert_called_once_with(
            "smtp.example.com", 587, timeout=Automate.SMTP_TIMEOUT
        )
        self.server.ehlo.assert_called()
        self.server.starttls.assert_called_once_with()
        self.server.login.assert_called_once_with("from@example.com", "app-password")
        self.assertEqual(
            self.server.sendmail.call_args.args[:2],
            ("from@example.com", ["a@example.com", "b@example.com"]),
        )

    def test_no_login_without_password(self):
        Automate.send_email(dict(self.config, password=""), "<b>stories</b>")
        self.server.login.assert_not_called()

    def test_debug_logging_never_enabled(self):
        Automate.send_email(self.config, "<b>stories</b>")
        self.server.set_debuglevel.assert_not_called()


class RetryTests(unittest.TestCase):
    def test_retries_until_success(self):
        calls = []

        def operation():
            calls.append(1)
            if len(calls) < 3:
                raise OSError("temporary")
            return "ok"

        with patch.object(Automate.time, "sleep") as sleep:
            self.assertEqual(Automate.retry(operation, exceptions=(OSError,)), "ok")
        self.assertEqual(len(calls), 3)
        self.assertEqual(sleep.call_count, 2)

    def test_gives_up_after_max_attempts(self):
        def operation():
            raise OSError("permanent")

        with patch.object(Automate.time, "sleep"), self.assertRaises(OSError):
            Automate.retry(operation, exceptions=(OSError,), attempts=2)


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        patcher = patch.object(
            Automate,
            "sent_db_path",
            return_value=os.path.join(self.temp_dir.name, "sent.sqlite3"),
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_loads_environment(self):
        env = dict(
            CREDENTIALS,
            SMTP_SERVER="smtp.example.com",
            SMTP_PORT="2525",
            EMAIL_TO="a@example.com, b@example.com",
        )
        with patch.dict(Automate.os.environ, env, clear=True):
            config = Automate.load_config()
        self.assertEqual(
            config,
            {
                "server": "smtp.example.com",
                "port": 2525,
                "sender": "from@example.com",
                "recipients": ["a@example.com", "b@example.com"],
                "password": "app-password",
            },
        )

    def test_main_requires_credentials(self):
        with patch.dict(Automate.os.environ, {}, clear=True):
            self.assertEqual(Automate.main(), 1)

    def test_main_rejects_invalid_port(self):
        with patch.dict(Automate.os.environ, {"SMTP_PORT": "nope"}, clear=True):
            self.assertEqual(Automate.main(), 1)

    def test_main_skips_email_when_no_stories(self):
        with (
            patch.dict(Automate.os.environ, CREDENTIALS, clear=True),
            patch.object(Automate, "extract_all_stories", return_value=[]),
            patch.object(Automate, "send_email") as send,
        ):
            self.assertEqual(Automate.main(), 1)
        send.assert_not_called()

    def test_main_sends_email(self):
        with (
            patch.dict(Automate.os.environ, CREDENTIALS, clear=True),
            patch.object(Automate, "extract_all_stories", return_value=EXPECTED_STORIES),
            patch.object(Automate, "send_email") as send,
        ):
            self.assertEqual(Automate.main(), 0)
        send.assert_called_once()


class FeedParsingTests(unittest.TestCase):
    def test_parses_rss_and_resolves_relative_links(self):
        with patch.object(
            Automate.requests, "get", return_value=fake_response(RSS_FEED)
        ):
            stories = Automate.extract_feed_stories(
                "https://example.com/feed", limit=2
            )
        self.assertEqual(
            stories,
            [
                ("RSS one", "https://example.com/a"),
                ("RSS two", "https://example.org/b"),
            ],
        )

    def test_atom_prefers_alternate_link_and_joins_nested_title(self):
        with patch.object(
            Automate.requests, "get", return_value=fake_response(ATOM_FEED)
        ):
            stories = Automate.extract_feed_stories("https://example.com/feed")
        self.assertEqual(stories, [("Atom title", "https://example.com/story")])

    def test_zero_limit_skips_fetch(self):
        with patch.object(Automate.requests, "get") as get:
            stories = Automate.extract_feed_stories("https://example.com/feed", limit=0)
        self.assertEqual(stories, [])
        get.assert_not_called()


class AggregationTests(unittest.TestCase):
    def test_dedups_across_sources_preserving_order(self):
        stories = [
            ("HN", "https://example.com/a"),
            ("Feed", "https://example.com/a"),
            ("Other", "https://example.com/b"),
        ]
        with (
            patch.dict(
                Automate.os.environ,
                {"NEWS_FEEDS": "https://feed.example/rss", "FEED_LIMIT": "5"},
                clear=True,
            ),
            patch.object(Automate, "extract_stories", return_value=[stories[0]]),
            patch.object(
                Automate, "extract_feed_stories", return_value=stories[1:]
            ) as extract_feed,
        ):
            result = Automate.extract_all_stories()
        self.assertEqual(result, [stories[0], stories[2]])
        extract_feed.assert_called_once_with("https://feed.example/rss", limit=5)

    def test_max_stories_does_not_truncate_before_filtering(self):
        stories = [
            ("A", "https://example.com/a"),
            ("B", "https://example.com/b"),
        ]
        with (
            patch.dict(
                Automate.os.environ,
                {"MAX_STORIES": "1", "FEED_LIMIT": "0"},
                clear=True,
            ),
            patch.object(Automate, "extract_stories", return_value=stories),
            patch.object(Automate, "extract_feed_stories", return_value=[]),
        ):
            self.assertEqual(Automate.extract_all_stories(), stories)


class FilterTests(unittest.TestCase):
    def test_include_and_exclude_keywords(self):
        stories = [
            ("Python release", "https://example.com/python"),
            ("Rust release", "https://example.com/rust"),
        ]
        self.assertEqual(
            Automate.filter_stories(stories, include=["python"]), stories[:1]
        )
        self.assertEqual(
            Automate.filter_stories(stories, exclude=["release"]), []
        )

    def test_unsafe_links_are_not_rendered(self):
        content = Automate.build_content([("Click", "javascript:alert(1)")])
        self.assertIn("1:: Click", content)
        self.assertNotIn("<a ", content)
        self.assertEqual(Automate.build_text([("Click", "javascript:alert(1)")]), "Tech News Digest\n\n1. Click")

    def test_protocol_relative_links_become_https(self):
        self.assertEqual(
            Automate.safe_link("//example.com/x"), "https://example.com/x"
        )
        self.assertEqual(Automate.safe_link("https://example.com/x"), "https://example.com/x")
        self.assertEqual(Automate.safe_link("/relative"), "")


class SentDbTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.db_path = os.path.join(self.temp_dir.name, "sent.sqlite3")

    def test_records_and_filters_unsent_stories(self):
        stories = [
            ("A", "https://example.com/a"),
            ("B", "https://example.com/b"),
        ]
        Automate.record_sent_stories(self.db_path, stories[:1])
        self.assertEqual(Automate.filter_unsent_stories(self.db_path, stories), stories[1:])


class MainBehaviourTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        patcher = patch.object(
            Automate,
            "sent_db_path",
            return_value=os.path.join(self.temp_dir.name, "sent.sqlite3"),
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_dry_run_needs_no_credentials_and_sends_nothing(self):
        output = io.StringIO()
        with (
            patch.dict(Automate.os.environ, {}, clear=True),
            patch.object(
                Automate, "extract_all_stories", return_value=EXPECTED_STORIES
            ),
            patch.object(Automate, "send_email") as send,
            patch.object(Automate, "record_sent_stories") as record,
            redirect_stdout(output),
        ):
            self.assertEqual(Automate.main(["--dry-run"]), 0)
        send.assert_not_called()
        record.assert_not_called()
        self.assertIn("1::", output.getvalue())

    def test_rejects_invalid_limit_settings(self):
        for extra in ({"FEED_LIMIT": "nope"}, {"MAX_STORIES": "-1"}):
            with patch.dict(Automate.os.environ, dict(CREDENTIALS, **extra), clear=True):
                self.assertEqual(Automate.main(), 1)

    def test_max_stories_applied_after_keyword_filtering(self):
        stories = [
            ("A story", "https://example.net/a"),
            ("B story", "https://example.net/b"),
            ("C story", "https://example.net/c"),
        ]
        with (
            patch.dict(
                Automate.os.environ,
                dict(CREDENTIALS, INCLUDE_KEYWORDS="b,c"),
                clear=True,
            ),
            patch.object(Automate, "extract_all_stories", return_value=stories),
            patch.object(Automate, "send_email") as send,
        ):
            self.assertEqual(
                Automate.main(["--max-stories", "1", "--no-dedup-db"]), 0
            )
        content = send.call_args.args[1]
        self.assertIn("B story", content)
        self.assertNotIn("C story", content)


if __name__ == "__main__":
    unittest.main()
