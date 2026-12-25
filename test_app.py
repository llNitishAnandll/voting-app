import socket
import threading
import time
import unittest
from unittest.mock import patch

import redis

import app


class RedisFailureTests(unittest.TestCase):
    def setUp(self):
        self.client = app.app.test_client()

    def test_vote_failure_does_not_claim_vote_was_lost(self):
        with patch.object(app.r, "hincrby", side_effect=redis.exceptions.TimeoutError):
            with self.assertLogs(app.app.logger, level="ERROR"):
                response = self.client.post("/vote", data={"option": app.OPTIONS[0]})

        self.assertEqual(response.status_code, 503)
        self.assertIn(b"confirm whether your vote was recorded", response.data)

    def test_results_failure_returns_helpful_message(self):
        with patch.object(app.r, "hgetall", side_effect=redis.exceptions.ConnectionError):
            with self.assertLogs(app.app.logger, level="ERROR"):
                response = self.client.get("/results")

        self.assertEqual(response.status_code, 503)
        self.assertIn(b"Results are temporarily unavailable", response.data)

    def test_vote_and_results_still_work(self):
        option = app.OPTIONS[0]
        with patch.object(app.r, "hincrby") as increment:
            response = self.client.post("/vote", data={"option": option})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.location, "/results")
        increment.assert_called_once_with("votes", option, 1)

        with patch.object(app.r, "hgetall", return_value={option.encode(): b"1"}):
            response = self.client.get("/results")
        self.assertEqual(response.status_code, 200)
        self.assertIn(f"{option}: 1".encode(), response.data)

    def test_health_does_not_depend_on_redis(self):
        with patch.object(app.r, "hgetall", side_effect=redis.exceptions.ConnectionError):
            response = self.client.get("/health")
        self.assertEqual(response.status_code, 200)

    def test_unresponsive_redis_times_out_without_retries(self):
        stop = threading.Event()
        with socket.socket() as server:
            server.bind(("127.0.0.1", 0))
            server.listen()
            server.settimeout(4)

            def wait_for_client():
                with server.accept()[0]:
                    stop.wait(5)

            thread = threading.Thread(target=wait_for_client, daemon=True)
            thread.start()
            settings = dict(app.r.connection_pool.connection_kwargs)
            settings.update(host="127.0.0.1", port=server.getsockname()[1])
            client = redis.Redis(connection_pool=redis.ConnectionPool(**settings))
            try:
                with patch.object(app, "r", client):
                    with self.assertLogs(app.app.logger, level="ERROR"):
                        start = time.monotonic()
                        response = self.client.post("/vote", data={"option": app.OPTIONS[0]})
                        elapsed = time.monotonic() - start
                self.assertEqual(response.status_code, 503)
                self.assertLess(elapsed, 3.5)
            finally:
                stop.set()
                thread.join(timeout=1)
                client.close()


class ThemeTests(unittest.TestCase):
    def test_theme_toggle_is_available_on_poll_results_and_error_pages(self):
        client = app.app.test_client()
        with patch.object(app.r, "hgetall", return_value={}):
            pages = [client.get("/"), client.get("/results")]
        with patch.object(app.r, "hgetall", side_effect=redis.exceptions.ConnectionError):
            with self.assertLogs(app.app.logger, level="ERROR"):
                pages.append(client.get("/results"))
        for response in pages:
            with self.subTest(status=response.status_code):
                self.assertIn(b'class="theme-toggle"', response.data)
                self.assertIn(b'aria-pressed="false"', response.data)


if __name__ == "__main__":
    unittest.main()
