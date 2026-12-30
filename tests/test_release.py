"""Exercise GitHub CLI publication guards without a live account."""
import unittest

import release


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.writes = []
        self.login = "jonah-davis"
        self.head = "original"
        self.tree = "old-tree"
        self.generated = "reviewed"
        self.visibility = "public"

    def api(self, path, method="GET", body=None):
        if method != "GET":
            self.writes.append(method)
        if path == "user":
            return dict(login=self.login)
        if path == release.API:
            return dict(full_name=release.REPO, visibility=self.visibility, default_branch="main")
        if path.endswith("/commits/main"):
            return dict(sha=self.head, commit=dict(tree=dict(sha=self.tree)))
        if path.endswith("/git/trees"):
            self.assertEqual(body["base_tree"], self.tree)
            return dict(sha=self.generated)
        if path.endswith("/git/commits"):
            self.assertEqual(body["parents"], [self.head])
            self.assertEqual(body["tree"], self.generated)
            return dict(sha="new")
        if path.endswith("/git/refs/heads/main"):
            self.assertEqual(body, dict(sha="new", force=False))
            self.head, self.tree = "new", self.generated
            return {}
        self.fail(path)

    def publish(self):
        return release.publish(self.api, [{"path":"README.md"}], "original", "reviewed")

    def test_idempotent_verified_update(self):
        self.assertEqual(self.publish(), "new")
        self.assertEqual(self.writes, ["POST", "POST", "PATCH"])
        self.writes.clear()
        self.assertEqual(self.publish(), "new")
        self.assertEqual(self.writes, [])

    def test_preconditions_are_read_only(self):
        for field in ("head", "login", "visibility"):
            with self.subTest(field=field):
                previous = getattr(self, field)
                setattr(self, field, "unexpected")
                with self.assertRaises(SystemExit):
                    self.publish()
                self.assertFalse(self.writes)
                setattr(self, field, previous)

    def test_tree_mismatch_never_updates_ref(self):
        self.generated = "other-file-preserved"
        with self.assertRaises(SystemExit):
            self.publish()
        self.assertEqual(self.writes, ["POST"])
        self.assertEqual(self.head, "original")
