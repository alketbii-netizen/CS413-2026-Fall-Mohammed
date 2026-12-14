"""Area 9: login throttling is enforced but never permanent."""
from server.auth import ratelimit as R
from tests.helpers import API, ORIGIN, PASSWORD, Base


class TestThrottling(Base):
    def test_account_lockout_is_temporary(self):
        c = self.app.test_client()
        self.register(c, "alice")
        for _ in range(R.ACCOUNT_FAILURES):
            self.assertEqual(self.login(c, "alice", "wrong passphrase guess").status_code, 401)
        r = self.login(c, "alice")                       # even the right password waits
        self.assertEqual(r.status_code, 429)
        self.assertEqual(r.get_json()["error"]["code"], "rate_limited")
        self.assertIn("Retry-After", r.headers)
        self.mono.t += R.LOCK_BASE + 1
        self.assertEqual(self.login(c, "alice").status_code, 200)

    def test_attacker_cannot_lock_forever(self):
        c = self.app.test_client()
        self.register(c, "alice")
        for _ in range(40):                              # sustained attack, spread over time
            self.login(c, "alice", "wrong passphrase guess")
            self.mono.t += 61                            # stay under the per-IP limit
        self.mono.t += R.LOCK_MAX + R.ACCOUNT_WINDOW + 1  # attacker stops; window passes
        self.assertEqual(self.login(c, "alice").status_code, 200)

    def test_unknown_username_also_throttled_identically(self):
        c = self.app.test_client()
        for _ in range(R.ACCOUNT_FAILURES):
            self.login(c, "ghost", "wrong passphrase guess")
        self.assertEqual(self.login(c, "ghost", "wrong passphrase guess").status_code, 429)

    def test_per_ip_limit(self):
        c = self.app.test_client()
        codes = [self.login(c, f"user{i}", "wrong passphrase guess").status_code
                 for i in range(R.IP_ATTEMPTS + 1)]
        self.assertEqual(codes[-1], 429)
        self.mono.t += R.IP_WINDOW + 1
        self.assertEqual(self.login(c, "userx", "wrong passphrase guess").status_code, 401)
